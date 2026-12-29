"""shell-words: decode shell words and pipelines from the shfmt syntax tree.

Five shell gates read shell through this one walker, so a quoting spelling is decoded
once: bin/check-claude-cli-invocation, bin/check-pipefail-grep-q, bin/check-gh-list-limit,
bin/check-pipe-without-pipefail and bin/check-loop-stdin-consumed-by-child.

usage: python3 -I bin/lib/shell-words.py [--view=tokens|pipes] [--format=tsv|json]
           [--heredocs=skip|substs|parse|runner] [--parse-errors=fail|record] FILE...
       python3 -I bin/lib/shell-words.py --pin          # prints the pinned version
       python3 -I bin/lib/shell-words.py --check-shfmt  # exit 0 when the pinned shfmt resolves
defaults: --view=tokens --format=tsv --heredocs=skip --parse-errors=fail
exit: 0 ok, 2 usage, 3 shfmt missing or wrong version, 4 parse error,
      5 unknown shfmt node type

shfmt resolution (fail closed): the version comes from shfmt.pin beside this
script. The first of `shfmt` on PATH, then ~/.cache/ibl5/shfmt-<version>/shfmt,
whose --version equals the pin is used. A shfmt of another version is ignored.
No fallback parser exists. Install the pinned binary with bin/install-shfmt.

Output, one record per line. Fields are percent-encoded in TSV: '%', bytes 0x00
to 0x1F and 0x7F become %XX (uppercase hex).

tokens view, TSV: kind TAB line TAB flags TAB value TAB raw
  flags is '-' or any of d (dynamic word) and a (ANSI-C quoted part).
  Records: file (value = path), comment (value = '#' + text), then the token
  stream in source order, end_file, and one closing 'end'. Token kinds: word,
  assign (value NAME= or NAME+=), arr_open, arr_close, op (; & && || | |& !),
  redir (value = fd + operator, followed by its target word), kw (reserved
  words, grouping, test operators; a case pattern's closing paren is 'pat)'),
  subst_open, subst_close, glued (value = the next word's text when its
  expansions are empty; emitted only when that text starts with '-' and
  differs from the word's own value). A $(...) inside a
  word emits subst_open, the inner tokens, subst_close, then the enclosing word.
  A parse_error record (with --parse-errors=record) carries the message in value.
  --heredocs=runner (delimiter naming 'runner', or a body fed to bash, sh, zsh
  or dash) and --heredocs=parse (every heredoc) re-parse the bodies and add,
  before end_file, hdoc_open (value = delimiter), the body records on file
  lines, then hdoc_close. A body shfmt cannot parse gives one hdoc_unparsed
  record instead, with flags 'c' when it names claude and raw 'run' when a shell
  runs the body. With parse, each $(...)
  that bash runs in an unquoted body but the re-parse missed follows in its own
  hdoc_open and hdoc_close pair. The subst_open of each one has raw 'live<N>': the
  shell N heredocs out runs it, with that shell's options.
  --heredocs=substs reads no body as a script. It adds only each $(...) that bash runs
  in an unquoted body, in place: after the heredoc's redir record and before its
  delimiter word. The command that owns the heredoc therefore holds the $(...).

pipes view, TSV, per file: 'file TAB path', then for every pipeline
  'pipe TAB line TAB end_line TAB nstages TAB heredoc' followed by nstages lines
  'stage TAB line TAB end_line TAB compound TAB argv'. argv words are joined by
  byte 0x1F, and a dynamic word is written '%DYN:' plus its encoded raw text.
  A compound stage (compound is not '-') has an empty argv. When it is not the
  last stage, one more stage line with the same compound follows for each simple
  command inside it except grep, egrep and fgrep, because any of them can write
  into the pipe. nstages counts these lines too. Commands inside $(...), <(...)
  and function bodies are not listed.
  Then 'end_file', and one closing 'end'. A parse error under record gives
  'parse_error TAB message' in place of the pipes.

JSON (--format=json): one object per line, with the same records and fields.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))

USAGE = (
    "usage: shell-words.py [--view=tokens|pipes] [--format=tsv|json] "
    "[--heredocs=skip|substs|parse|runner] [--parse-errors=fail|record] FILE...\n"
    "       shell-words.py --pin | --check-shfmt\n"
)

DYN_PARTS = ("ParamExp", "CmdSubst", "ArithmExp", "ProcSubst", "ExtGlob")


class Unhandled(Exception):
    pass


class ParseError(Exception):
    pass


class Missing(Exception):
    pass


# ---------------------------------------------------------------- shfmt


def read_pin():
    path = os.path.join(HERE, "shfmt.pin")
    try:
        with open(path, "r") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "version":
                    return parts[1]
    except OSError:
        pass
    raise Missing("shell-words: no version line in %s. Install it: bin/install-shfmt" % path)


def shfmt_version(path):
    try:
        proc = subprocess.run([path, "--version"], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace").strip()


def resolve_shfmt(version):
    found = None
    path = shutil.which("shfmt")
    if path:
        got = shfmt_version(path)
        if got == version:
            return path
        found = got
    cache = os.environ.get("IBL5_SHFMT_CACHE")
    if not cache:
        home = os.environ.get("HOME") or os.path.expanduser("~")
        cache = os.path.join(home, ".cache", "ibl5") if home and home != "~" else None
    if cache:
        cand = os.path.join(cache, "shfmt-" + version, "shfmt")
        if os.access(cand, os.X_OK):
            got = shfmt_version(cand)
            if got == version:
                return cand
            if found is None:
                found = got
    raise Missing("shell-words: shfmt %s not found (PATH has %s). Install it: bin/install-shfmt"
                  % (version, found or "none"))


def run_shfmt(shfmt, data):
    proc = subprocess.run([shfmt, "-ln", "bash", "--to-json"], input=data,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        msg = proc.stderr.decode("utf-8", "replace").strip()
        if msg.startswith("<standard input>:"):
            msg = msg[len("<standard input>:"):]
        raise ParseError(msg.replace("\n", " "))
    return json.loads(proc.stdout.decode("utf-8", "surrogateescape"))


# ---------------------------------------------------------------- words


def text(b):
    return b.decode("utf-8", "surrogateescape")


HEX = "0123456789abcdefABCDEF"
SIMPLE = {"a": 7, "b": 8, "e": 27, "E": 27, "f": 12, "n": 10, "r": 13, "t": 9,
          "v": 11, "\\": 92, "'": 39, '"': 34, "?": 63}


def ansi_decode(s):
    out = bytearray()
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c != "\\" or i + 1 >= n:
            out += c.encode("utf-8", "surrogateescape")
            i += 1
            continue
        d = s[i + 1]
        if d in SIMPLE:
            out.append(SIMPLE[d])
            i += 2
        elif d in "01234567":
            k = i + 1
            while k < n and k < i + 4 and s[k] in "01234567":
                k += 1
            v = int(s[i + 1:k], 8) & 0xFF
            if v == 0:
                break
            out.append(v)
            i = k
        elif d == "x":
            k = i + 2
            while k < n and k < i + 4 and s[k] in HEX:
                k += 1
            if k == i + 2:
                out += b"\\x"
                i += 2
                continue
            v = int(s[i + 2:k], 16)
            if v == 0:
                break
            out.append(v)
            i = k
        elif d in "uU":
            width = 4 if d == "u" else 8
            k = i + 2
            while k < n and k < i + 2 + width and s[k] in HEX:
                k += 1
            if k == i + 2:
                out += ("\\" + d).encode()
                i += 2
                continue
            cp = int(s[i + 2:k], 16)
            if cp == 0:
                break
            try:
                out += chr(cp).encode("utf-8")
            except (ValueError, UnicodeEncodeError):
                out += s[i:k].encode("utf-8", "surrogateescape")
            i = k
        elif d == "c":
            if i + 2 < n:
                v = ord(s[i + 2]) & 0x1F
                if v == 0:
                    break
                out.append(v)
                i += 3
            else:
                out += b"\\c"
                i += 2
        else:
            out += ("\\" + d).encode("utf-8", "surrogateescape")
            i += 2
    return out.decode("utf-8", "surrogateescape")


UNQ_ESC = re.compile(r"\\(.)", re.S)
DQ_ESC = re.compile(r"\\(\n|[$`\"\\])")


def unq_lit(v):
    return UNQ_ESC.sub(lambda m: "" if m.group(1) == "\n" else m.group(1), v)


def dq_lit(v):
    return DQ_ESC.sub(lambda m: "" if m.group(1) == "\n" else m.group(1), v)


def slice_node(src, node):
    return text(src[node["Pos"]["Offset"]:node["End"]["Offset"]])


def decode_parts(src, parts, in_dq):
    out = []
    dyn = False
    ansi = False
    for p in parts:
        t = p.get("Type")
        if t == "Lit":
            v = p.get("Value", "")
            out.append(dq_lit(v) if in_dq else unq_lit(v))
        elif t == "SglQuoted":
            v = p.get("Value", "")
            if p.get("Dollar"):
                v = ansi_decode(v)
                ansi = True
            out.append(v)
        elif t == "DblQuoted":
            sv, sd, sa = decode_parts(src, p.get("Parts", []), True)
            out.append(sv)
            dyn = dyn or sd
            ansi = ansi or sa
        elif t in DYN_PARTS:
            out.append(slice_node(src, p))
            dyn = True
        else:
            raise Unhandled(str(t))
    return "".join(out), dyn, ansi


def decode_word(src, word):
    value, dyn, ansi = decode_parts(src, word.get("Parts", []), False)
    return value, slice_node(src, word), dyn, ansi


# empty_text: a word's text when each expansion in it is empty. "$e"--add-dir gives --add-dir.
# ${x:-W} gives W. An expansion that cannot be empty ($((..)), <(..), $#, $$, $?, ${#x},
# ${x:?}) gives "0", so nothing after it can start a flag. Once a --name= is complete, later
# expansions stay as written, so a reader still sees that the value is dynamic.
FLAG_EQ = re.compile(r"--?[A-Za-z][A-Za-z0-9-]*=")


# never_empty: 1 for a parameter expansion that always gives text. It reads shfmt's own fields,
# so any subscript (${a[$i]:?}) or indirect name (${!x:?}) counts like a plain name.
def never_empty(p):
    if p.get("Length") or (p.get("Exp") or {}).get("Op") == ":?":
        return True
    if p.get("Excl") or (p.get("Param") or {}).get("Value") not in ("$", "?", "#"):
        return False
    return not any(p.get(k) for k in ("Slice", "Repl", "Exp"))


def empty_text(src, parts, in_dq, out=""):
    for p in parts:
        t = p.get("Type")
        if t == "DblQuoted":
            out = empty_text(src, p.get("Parts", []), True, out)
        elif t == "SglQuoted" and in_dq and not p.get("Dollar"):
            # bash keeps these quotes: "${e:-'--add-dir'}" gives '--add-dir', quotes included.
            out += slice_node(src, p)
        elif t not in DYN_PARTS:
            out += decode_parts(src, [p], in_dq)[0]
        elif t == "ExtGlob" or FLAG_EQ.match(out):
            out += slice_node(src, p)
        elif t in ("ArithmExp", "ProcSubst"):
            out += "0"
        elif t == "ParamExp":
            exp = p.get("Exp") or {}
            if never_empty(p):
                out += "0"
            elif exp.get("Op") in (":-", ":="):
                word = exp.get("Word") or {}
                out = empty_text(src, word.get("Parts", []), in_dq, out)
    return out


def collect_comments(node, found):
    if isinstance(node, dict):
        if "Hash" in node and "Text" in node:
            found[node["Hash"]["Offset"]] = (node["Hash"]["Line"], "#" + node["Text"])
        for v in node.values():
            if isinstance(v, (dict, list)):
                collect_comments(v, found)
    elif isinstance(node, list):
        for v in node:
            collect_comments(v, found)


# ---------------------------------------------------------------- tokens view


class Tokens:
    def __init__(self, src, heredoc_substs=False):
        self.src = src
        self.heredoc_substs = heredoc_substs
        self.items = []
        self.seq = 0

    def add(self, off, rank, kind, line, value, raw="", dyn=False, ansi=False):
        self.seq += 1
        self.items.append(((off, rank, self.seq), (kind, line, value, raw, dyn, ansi)))

    def kw(self, pos, rank, value):
        self.add(pos["Offset"], rank, "kw", pos["Line"], value)

    def finish(self):
        self.items.sort(key=lambda it: it[0])
        return [it[1] for it in self.items]

    # -- words

    def word(self, w):
        value, raw, dyn, ansi = decode_word(self.src, w)
        if dyn:
            self.substs(w.get("Parts", []))
            bare = empty_text(self.src, w.get("Parts", []), False)
            if bare.startswith("-") and bare != value:
                self.add(w["End"]["Offset"], 1, "glued", w["Pos"]["Line"], bare)
        self.add(w["End"]["Offset"], 1, "word", w["Pos"]["Line"], value, raw, dyn, ansi)

    def substs(self, node):
        if isinstance(node, dict):
            t = node.get("Type")
            if t in ("CmdSubst", "ProcSubst"):
                self.subst(node)
                return
            for v in node.values():
                if isinstance(v, (dict, list)):
                    self.substs(v)
        elif isinstance(node, list):
            for v in node:
                self.substs(v)

    def subst(self, n):
        if n["Type"] == "CmdSubst":
            back = bool(n.get("Backquotes"))
            self.add(n["Left"]["Offset"], 0, "subst_open", n["Left"]["Line"], "`" if back else "$(")
            self.stmts(n.get("Stmts", []))
            self.add(n["Right"]["Offset"], 4, "subst_close", n["Right"]["Line"], "`" if back else ")")
        else:
            self.add(n["OpPos"]["Offset"], 0, "subst_open", n["OpPos"]["Line"], n["Op"])
            self.stmts(n.get("Stmts", []))
            self.add(n["Rparen"]["Offset"], 4, "subst_close", n["Rparen"]["Line"], ")")

    # -- statements

    def stmts(self, lst):
        for st in lst:
            self.stmt(st, True)

    def stmt(self, st, term):
        start = len(self.items)
        pos = st["Pos"]
        if st.get("Negated"):
            self.add(pos["Offset"], 0, "op", pos["Line"], "!")
        cmd = st.get("Cmd")
        if cmd:
            self.cmd(cmd)
        for r in st.get("Redirs", []):
            self.redir(r)
        if term:
            end = st["End"]
            lines = [it[1][1] for it in self.items[start:]]
            line = max(lines) if lines else end["Line"]
            # A written ; or & sits before End, where the next statement can start.
            at = st.get("Semicolon", end)
            self.add(at["Offset"], 3, "op", line, "&" if st.get("Background") else ";")

    def redir(self, r):
        n = r.get("N", {}).get("Value", "")
        self.add(r["OpPos"]["Offset"], 2, "redir", r["OpPos"]["Line"], n + r["Op"])
        if self.heredoc_substs:
            for node in subst_nodes(r.get("Hdoc", {}).get("Parts", [])):
                sub = Tokens(self.src, True)
                sub.subst(node)
                # The body sits lines below. These records sort in just after the redir.
                for rec in sub.finish():
                    self.add(r["OpPos"]["Offset"], 2, *rec)
        if "Word" in r:
            self.word(r["Word"])

    def assign(self, a):
        name = a.get("Name", {}).get("Value", "")
        at = a["Pos"]["Offset"]
        if "Index" in a:
            # The records of a $( ) in the index come first, so that a value still
            # follows its assignment directly.
            self.substs(a["Index"])
            at = a["Index"]["End"]["Offset"]
        if a.get("Naked"):
            if "Value" in a:
                self.word(a["Value"])
            elif name:
                nm = a["Name"]
                self.add(nm["End"]["Offset"], 1, "word", nm["Pos"]["Line"], name, name)
            return
        suffix = "+=" if a.get("Append") else "="
        self.add(at, 0, "assign", a["Pos"]["Line"], name + suffix, "1" if "Value" in a else "")
        if "Value" in a:
            self.word(a["Value"])
        arr = a.get("Array")
        if arr:
            self.add(arr["Lparen"]["Offset"], 0, "arr_open", arr["Lparen"]["Line"], "(")
            for e in arr.get("Elems", []):
                self.substs(e.get("Index"))
                if "Value" in e:
                    self.word(e["Value"])
            self.add(arr["Rparen"]["Offset"], 4, "arr_close", arr["Rparen"]["Line"], ")")

    def cmd(self, c):
        t = c.get("Type")
        if t == "CallExpr":
            for a in c.get("Assigns", []):
                self.assign(a)
            for w in c.get("Args", []):
                self.word(w)
        elif t == "BinaryCmd":
            self.stmt(c["X"], False)
            self.add(c["OpPos"]["Offset"], 2, "op", c["OpPos"]["Line"], c["Op"])
            self.stmt(c["Y"], False)
        elif t == "IfClause":
            self.if_clause(c, True, "if")
        elif t == "WhileClause":
            self.kw(c["WhilePos"], 0, "until" if c.get("Until") else "while")
            self.stmts(c.get("Cond", []))
            self.kw(c["DoPos"], 0, "do")
            self.stmts(c.get("Do", []))
            self.kw(c["DonePos"], 5, "done")
        elif t == "ForClause":
            self.for_clause(c)
        elif t == "CaseClause":
            self.case_clause(c)
        elif t == "Block":
            self.kw(c["Lbrace"], 0, "{")
            self.stmts(c.get("Stmts", []))
            self.kw(c["Rbrace"], 5, "}")
        elif t == "Subshell":
            self.kw(c["Lparen"], 0, "(")
            self.stmts(c.get("Stmts", []))
            self.kw(c["Rparen"], 5, ")")
        elif t == "FuncDecl":
            if c.get("RsrvWord"):
                self.kw(c["Position"], 0, "function")
            nm = c["Name"]
            self.add(nm["End"]["Offset"], 1, "word", nm["Pos"]["Line"], nm.get("Value", ""), nm.get("Value", ""))
            if c.get("Parens"):
                self.add(nm["End"]["Offset"], 2, "kw", nm["End"]["Line"], "(")
                self.add(nm["End"]["Offset"], 2, "kw", nm["End"]["Line"], ")")
            self.stmt(c["Body"], False)
        elif t == "DeclClause":
            v = c["Variant"]
            self.add(v["End"]["Offset"], 1, "word", v["Pos"]["Line"], v.get("Value", ""), v.get("Value", ""))
            for a in c.get("Args", []):
                self.assign(a)
        elif t == "TestClause":
            self.kw(c["Left"], 0, "[[")
            self.test_expr(c["X"])
            self.kw(c["Right"], 5, "]]")
        elif t == "ArithmCmd":
            self.kw(c["Left"], 0, "((")
            self.substs(c.get("X"))
            self.kw(c["Right"], 5, "))")
        elif t == "TimeClause":
            self.kw(c["Time"], 0, "time")
            if "Stmt" in c:
                self.stmt(c["Stmt"], False)
        elif t == "CoprocClause":
            self.kw(c["Pos"], 0, "coproc")
            if "Name" in c:
                self.word(c["Name"])
            if "Stmt" in c:
                self.stmt(c["Stmt"], False)
        elif t == "LetClause":
            self.kw(c["Pos"], 0, "let")
            self.substs(c.get("Exprs"))
        else:
            raise Unhandled(str(t))

    def if_clause(self, c, top, word):
        self.kw(c["Position"], 0, word)
        self.stmts(c.get("Cond", []))
        self.kw(c["ThenPos"], 0, "then")
        self.stmts(c.get("Then", []))
        el = c.get("Else")
        if el:
            if el.get("Cond"):
                self.if_clause(el, False, "elif")
            else:
                self.kw(el["Position"], 0, "else")
                self.stmts(el.get("Then", []))
        if top:
            self.kw(c["FiPos"], 5, "fi")

    def for_clause(self, c):
        self.kw(c["ForPos"], 0, "for")
        loop = c["Loop"]
        lt = loop.get("Type")
        if lt == "WordIter":
            nm = loop["Name"]
            self.add(nm["End"]["Offset"], 1, "word", nm["Pos"]["Line"], nm.get("Value", ""), nm.get("Value", ""))
            if loop.get("Items") is not None:
                self.kw(loop["InPos"], 0, "in")
                for w in loop["Items"]:
                    self.word(w)
        elif lt == "CStyleLoop":
            self.substs(loop)
        else:
            raise Unhandled(str(lt))
        self.kw(c["DoPos"], 0, "do")
        self.stmts(c.get("Do", []))
        self.kw(c["DonePos"], 5, "done")

    def case_clause(self, c):
        self.kw(c["Case"], 0, "case")
        self.word(c["Word"])
        self.kw(c["In"], 0, "in")
        for item in c.get("Items", []):
            pats = item.get("Patterns", [])
            for w in pats:
                self.word(w)
            if pats:
                last = pats[-1]
                # 'pat)' so a reader never takes it for a subshell or $(...) close.
                self.add(last["End"]["Offset"], 2, "kw", last["End"]["Line"], "pat)")
            self.stmts(item.get("Stmts", []))
            if "Op" in item and "OpPos" in item:
                self.add(item["OpPos"]["Offset"], 2, "op", item["OpPos"]["Line"], item["Op"])
        self.kw(c["Esac"], 5, "esac")

    def test_expr(self, n):
        t = n.get("Type")
        if t == "BinaryTest":
            self.test_expr(n["X"])
            self.add(n["OpPos"]["Offset"], 2, "kw", n["OpPos"]["Line"], n["Op"])
            self.test_expr(n["Y"])
        elif t == "UnaryTest":
            self.add(n["OpPos"]["Offset"], 0, "kw", n["OpPos"]["Line"], n["Op"])
            self.test_expr(n["X"])
        elif t == "ParenTest":
            self.kw(n["Lparen"], 0, "(")
            self.test_expr(n["X"])
            self.kw(n["Rparen"], 5, ")")
        elif t == "Word":
            self.word(n)
        else:
            raise Unhandled(str(t))


def tokens_view(src, tree, heredoc_substs=False):
    tk = Tokens(src, heredoc_substs)
    tk.stmts(tree.get("Stmts", []))
    found = {}
    collect_comments(tree, found)
    recs = []
    for off in sorted(found):
        line, value = found[off]
        recs.append(("comment", line, value, value, False, False))
    recs.extend(tk.finish())
    return recs


# ---------------------------------------------------------------- pipes view


def is_pipe(node):
    return isinstance(node, dict) and node.get("Type") == "BinaryCmd" and node.get("Op") in ("|", "|&")


def flatten_pipe(node, stages):
    for key in ("X", "Y"):
        st = node[key]
        inner = st.get("Cmd")
        if is_pipe(inner):
            flatten_pipe(inner, stages)
        else:
            stages.append(st)


def stage_info(src, st):
    pos = st.get("Pos") or st.get("Position")
    cmd = st.get("Cmd")
    end_line = pos["Line"]
    if cmd:
        end_line = max(end_line, cmd["End"]["Line"])
    for r in st.get("Redirs", []):
        w = r.get("Word")
        if w:
            end_line = max(end_line, w["End"]["Line"])
    if not cmd and not st.get("Redirs"):
        end_line = max(end_line, st["End"]["Line"])
    compound = "-"
    argv = []
    if cmd:
        if cmd.get("Type") == "CallExpr":
            for w in cmd.get("Args", []):
                value, raw, dyn, ansi = decode_word(src, w)
                argv.append((value, raw, dyn, ansi))
        else:
            compound = cmd.get("Type", "-")
    return {"line": pos["Line"], "end_line": end_line, "compound": compound, "argv": argv}


def inner_calls(node, found):
    """Collect the statements under a compound command whose output reaches its stdout."""
    if isinstance(node, dict):
        if node.get("Type") in ("CmdSubst", "ProcSubst", "FuncDecl"):
            return
        cmd = node.get("Cmd")
        if isinstance(cmd, dict) and cmd.get("Type") == "CallExpr":
            found.append(node)
            return
        for v in node.values():
            if isinstance(v, (dict, list)):
                inner_calls(v, found)
    elif isinstance(node, list):
        for v in node:
            inner_calls(v, found)


def producer_infos(src, st, info):
    """Extra stage rows for a compound stage that feeds a pipe."""
    if info["compound"] == "-":
        return []
    found = []
    inner_calls(st.get("Cmd"), found)
    rows = []
    for inner in found:
        row = stage_info(src, inner)
        if not row["argv"] or os.path.basename(row["argv"][0][0]) in ("grep", "egrep", "fgrep"):
            continue
        rows.append(dict(row, compound=info["compound"]))
    return rows


# The escapes bash removes from an unquoted heredoc body. Backslash-newline is
# left in place so line numbers do not move.
HEREDOC_ESC = re.compile(rb"\\([$`\\])")


def subst_nodes(node):
    """The outermost $( ), backtick and process substitution nodes under node."""
    if isinstance(node, dict):
        if node.get("Type") in ("CmdSubst", "ProcSubst"):
            return [node]
        node = list(node.values())
    if isinstance(node, list):
        return [found for v in node for found in subst_nodes(v)]
    return []


def unescape_heredoc(body, hd):
    """What bash writes out for an unquoted body. It keeps the text inside a
    substitution as it is, for the shell that runs the command."""
    base = hd["Pos"]["Offset"]
    out, at = [], 0
    for node in subst_nodes(hd.get("Parts", [])):
        start, end = node["Pos"]["Offset"] - base, node["End"]["Offset"] - base
        out += [HEREDOC_ESC.sub(rb"\1", body[at:start]), body[start:end]]
        at = end
    return b"".join(out) + HEREDOC_ESC.sub(rb"\1", body[at:])


class PipeWalker:
    def __init__(self, src, shfmt, heredocs, line_off, heredoc_flag, out):
        self.src = src
        self.shfmt = shfmt
        self.heredocs = heredocs
        self.line_off = line_off
        self.flag = heredoc_flag
        self.out = out

    def visit(self, node):
        if isinstance(node, dict):
            if is_pipe(node):
                stages = []
                flatten_pipe(node, stages)
                infos = [stage_info(self.src, s) for s in stages]
                rows = []
                for i, (s, info) in enumerate(zip(stages, infos)):
                    rows.append(info)
                    if i < len(stages) - 1:
                        rows.extend(producer_infos(self.src, s, info))
                self.out.append({
                    "line": infos[0]["line"] + self.line_off,
                    "end_line": infos[-1]["end_line"] + self.line_off,
                    "heredoc": self.flag,
                    "stages": [dict(i, line=i["line"] + self.line_off,
                                    end_line=i["end_line"] + self.line_off) for i in rows],
                })
                for s in stages:
                    self.visit(s)
                return
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    self.visit(v)
            if self.heredocs == "parse" and "Hdoc" in node:
                self.heredoc(node["Hdoc"], node.get("Word", {}))
        elif isinstance(node, list):
            for v in node:
                self.visit(v)

    def heredoc(self, hd, delim):
        found = heredoc_body_tree(self.src, hd, delim, self.shfmt)
        if found is None:
            return
        body, tree, off = found
        if tree is None:
            return
        sub = PipeWalker(body, self.shfmt, self.heredocs, self.line_off + off, 1, self.out)
        sub.visit(tree)


def heredoc_body_tree(src, hd, delim, shfmt):
    """Re-parse a heredoc body. Returns (body_text, tree_or_None, line_off), or
    None when there is no body. delim is the delimiter Word node: an unquoted one
    means bash unescapes the body before anything reads it."""
    if not isinstance(hd, dict) or "Pos" not in hd or "End" not in hd:
        return None
    body = src[hd["Pos"]["Offset"]:hd["End"]["Offset"]]
    # shfmt's span can take in the closing delimiter line; it is not body text.
    cut = body.rstrip(b"\n").rfind(b"\n") + 1
    closer = decode_word(src, delim)[0].encode("utf-8", "surrogateescape")
    if body[cut:].rstrip(b"\n").lstrip(b"\t") == closer:
        body = body[:cut]
    if not body.strip():
        return None
    texts = [body]
    quoted = any(p.get("Type") != "Lit" or "\\" in p.get("Value", "")
                 for p in delim.get("Parts", []))
    if not quoted:
        # Parse what bash writes out. The raw body stays as a second try,
        # for prose where an unescaped backtick no longer pairs up.
        texts.insert(0, unescape_heredoc(body, hd))
    line_off = hd["Pos"]["Line"] - 1
    for text_ in texts:
        try:
            return text_, run_shfmt(shfmt, text_), line_off
        except ParseError:
            pass
    return body, None, line_off


_RUNNER_DELIM_RE = re.compile(r"runner", re.I)
_RUNNER_SHELLS = ("bash", "sh", "zsh", "dash")


def is_runner_heredoc(delim, first):
    return bool(_RUNNER_DELIM_RE.search(delim)) or first in _RUNNER_SHELLS


# Prefix words that run the next word as the command (mirrors WRAP in
# bin/check-claude-cli-invocation).
_PREFIX_WRAPPERS = frozenset(
    "timeout gtimeout caffeinate env exec nohup command nice perl time sudo doas "
    "stdbuf setsid flock ionice chrt taskset xargs".split())
_DURATION_RE = re.compile(r"^[0-9]+(\.[0-9]+)?[smhd]?$")
_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def command_name(src, cmd):
    """The base name of the command a CallExpr runs once wrapper prefixes (timeout 600,
    env A=1, nohup, sudo -u x) are skipped; "" when it is not static."""
    if not (isinstance(cmd, dict) and cmd.get("Type") == "CallExpr" and cmd.get("Args")):
        return ""
    wrapped = False
    prev = ""
    for arg in cmd["Args"]:
        value, _raw, dyn, _ansi = decode_word(src, arg)
        if dyn:
            if not wrapped:
                return ""
            prev = ""
            continue  # a wrapper's dynamic argument, such as timeout "$TMO"
        base = os.path.basename(value)
        if base in _PREFIX_WRAPPERS:
            wrapped = True
        elif not wrapped or base in _RUNNER_SHELLS:
            return base  # a shell after a wrapper (env -i bash, sudo -E bash) is the command
        elif (value.startswith("-") or _DURATION_RE.match(value) or _ASSIGN_RE.match(value)
              or re.match(r"^-[A-Za-z]$", prev)):
            pass  # an option, a duration, NAME=value, or the value of -u / -s / -k
        else:
            return base
        prev = value
    return ""


def stmt_command_name(src, st):
    return command_name(src, st.get("Cmd")) if isinstance(st, dict) else ""


_SSH_VALUE_OPT_RE = re.compile(r"^-[46AaCfGgKkMNnqsTtVvXxYy]*[BbcDEeFIiJLlmOoPpQRSWw]$")

_SHELL_HOSTS = ("docker", "podman", "docker-compose", "kubectl", "su")


def runs_stdin(src, cmd):
    """True when the command hands its stdin to a shell as a script: bash, sudo bash -s,
    docker exec -i box sh, ssh host, ssh host 'bash -s'. False when the shell has a
    script of its own (bash x.sh, bash -c '...') and stdin is data."""
    if not (isinstance(cmd, dict) and cmd.get("Type") == "CallExpr" and cmd.get("Args")):
        return False
    words = []
    for arg in cmd["Args"]:
        value, _raw, dyn, _ansi = decode_word(src, arg)
        words.append("$dynamic" if dyn else value)
    name = command_name(src, cmd)
    if name == "ssh":
        rest = words[[os.path.basename(w) for w in words].index("ssh") + 1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2 if _SSH_VALUE_OPT_RE.match(rest[0]) else 1:]
        if len(rest) == 1:
            return True  # only a host: the login shell reads stdin
        words = " ".join(rest[1:]).split()
    elif name not in _RUNNER_SHELLS + _SHELL_HOSTS:
        return False
    for i, word in enumerate(words):
        if os.path.basename(word) in _RUNNER_SHELLS:
            args = words[i + 1:]
            while args and args[0].startswith("-") and args[0] != "-":
                if args[0].startswith("--"):
                    args = args[1:]
                elif "c" in args[0]:
                    return False
                elif "s" in args[0]:
                    return True
                else:
                    args = args[2 if args[0][-1] in "oO" else 1:]
            return not args or args[0] == "-"
    return False


def heredoc_redirs(src, node, found, fed="", run=False):
    """Collect (redirect, command name, whether a shell runs the body) for every redirect
    carrying a heredoc. A
    heredoc in a pipe stage that feeds a later shell stage (cat <<EOF | bash) takes
    that shell's name; fed carries it into the stage, and run says that a later stage
    runs its stdin."""
    if isinstance(node, dict):
        if is_pipe(node.get("Cmd")):
            stages = []
            flatten_pipe(node["Cmd"], stages)
            names = [stmt_command_name(src, st) for st in stages]
            for i, st in enumerate(stages):
                later = next((n for n in names[i + 1:] if n in _RUNNER_SHELLS), "")
                heredoc_redirs(src, st, found, later or fed, run or any(
                    runs_stdin(src, s.get("Cmd")) for s in stages[i + 1:]))
            for r in node.get("Redirs") or []:
                if "Hdoc" in r:
                    found.append((r, fed, run))
            return
        redirs = node.get("Redirs")
        if redirs:
            first = fed or command_name(src, node.get("Cmd"))
            for r in redirs:
                if "Hdoc" in r:
                    found.append((r, first, run or runs_stdin(src, node.get("Cmd"))))
        for v in node.values():
            if isinstance(v, (dict, list)):
                heredoc_redirs(src, v, found, fed, run)
    elif isinstance(node, list):
        for v in node:
            heredoc_redirs(src, v, found, fed, run)


def live_substs(src, hd, line_off):
    """Token records, on file lines, for each $( ) that bash runs in an unquoted
    heredoc body: one list per substitution, read from the tree of the file."""
    runs = []
    for node in subst_nodes(hd.get("Parts", [])):
        tk = Tokens(src)
        tk.subst(node)
        runs.append([(r[0], r[1] + line_off) + r[2:] for r in tk.finish()])
    return runs


def mark_live(recs, start, run, used):
    """Find the substitution run in recs from start on, and set the raw field of its
    subst_open to live<N>: the shell N heredocs out runs it. False when it is not there.
    used holds the places that earlier runs took."""
    bare = [r[:3] + (run[0][3],) + r[4:] if r[0] == "subst_open" else r for r in recs]
    for i in range(start, len(recs) - len(run) + 1):
        if i not in used and bare[i:i + len(run)] == run:
            used.add(i)
            kinds = [r[0] for r in recs[start:i]]
            depth = kinds.count("hdoc_open") - kinds.count("hdoc_close")
            recs[i] = recs[i][:3] + (f"live{depth}",) + recs[i][4:]
            return True
    return False


def heredoc_records(src, tree, shfmt, heredocs, line_off):
    """Token records for the heredoc bodies under tree, on file lines. A heredoc
    inside a selected body is walked too."""
    found = []
    heredoc_redirs(src, tree, found)
    found.sort(key=lambda it: it[0]["OpPos"]["Offset"])
    out = []
    for r, first, run in found:
        word = r.get("Word", {})
        delim = decode_word(src, word)[0] if word else ""
        if heredocs != "parse" and not is_runner_heredoc(delim, first):
            continue
        got = heredoc_body_tree(src, r["Hdoc"], word, shfmt)
        if got is None:
            continue
        body, sub, off = got
        opener = r["OpPos"]["Line"] + line_off
        off += line_off
        last = off + body.rstrip(b"\n").count(b"\n") + 1
        start = len(out)
        if sub is None:
            flag = "c" if b"claude" in body.lower() else "-"
            out.append(("hdoc_unparsed", opener, delim, "run" if run else "-", flag, False))
        else:
            out.append(("hdoc_open", opener, delim, "-", False, False))
            for kind, line, value, raw, dyn, ansi in tokens_view(body, sub):
                out.append((kind, line + off, value, raw, dyn, ansi))  # map body lines to file lines
            out.extend(heredoc_records(body, sub, shfmt, heredocs, off))
            out.append(("hdoc_close", last, "-", "-", False, False))
        if heredocs != "parse":
            continue
        # Prose can fail to parse, or parse with a $( ) hidden behind an apostrophe
        # or a #. Bash runs that $( ) either way, so it is added from the file's tree.
        used = set()
        missed = [found_run for found_run in live_substs(src, r["Hdoc"], line_off)
                  if not mark_live(out, start, found_run, used)]
        if missed:
            out.append(("hdoc_open", opener, delim, "-", False, False))
            for one in missed:
                out.append(one[0][:3] + ("live1",) + one[0][4:])
                out.extend(one[1:])
            out.append(("hdoc_close", last, "-", "-", False, False))
    return out


def pipes_view(src, tree, shfmt, heredocs):
    out = []
    PipeWalker(src, shfmt, heredocs, 0, 0, out).visit(tree)
    seen = set()
    result = []
    for rec in out:
        key = (rec["line"], rec["end_line"],
               tuple((s["line"], s["compound"], tuple(a[0] for a in s["argv"])) for s in rec["stages"]))
        if key in seen:
            continue
        seen.add(key)
        result.append(rec)
    return result


# ---------------------------------------------------------------- output


def enc(s):
    if not any(c == "%" or ord(c) < 0x20 or ord(c) == 0x7F for c in s):
        return s
    return "".join(("%%%02X" % ord(c)) if (c == "%" or ord(c) < 0x20 or ord(c) == 0x7F) else c for c in s)


def flags_of(dyn, ansi):
    f = ("d" if dyn else "") + ("a" if ansi else "")
    return f or "-"


def render_tokens(path, recs, fmt, perr):
    lines = []
    if fmt == "tsv":
        lines.append("file\t0\t-\t%s\t-" % enc(path))
        if perr is not None:
            lines.append("parse_error\t0\t-\t%s\t-" % enc(perr))
        for kind, line, value, raw, dyn, ansi in recs:
            flags = dyn if isinstance(dyn, str) else flags_of(dyn, ansi)  # hdoc_unparsed passes its flag as text
            lines.append("%s\t%d\t%s\t%s\t%s" % (kind, line, flags, enc(value), enc(raw)))
        lines.append("end_file\t0\t-\t-\t-")
    else:
        lines.append(json.dumps({"rec": "file", "file": path}, ensure_ascii=False, separators=(",", ":")))
        if perr is not None:
            lines.append(json.dumps({"rec": "parse_error", "file": path, "msg": perr},
                                    ensure_ascii=False, separators=(",", ":")))
        for kind, line, value, raw, dyn, ansi in recs:
            lines.append(json.dumps({"rec": kind, "file": path, "line": line, "value": value,
                                     "raw": raw, "dyn": dyn, "ansi": ansi},
                                    ensure_ascii=False, separators=(",", ":")))
        lines.append(json.dumps({"rec": "end_file", "file": path}, ensure_ascii=False, separators=(",", ":")))
    return lines


def argv_field(argv):
    return "\x1f".join(("%DYN:" + enc(raw)) if dyn else enc(value) for value, raw, dyn, ansi in argv)


def render_pipes(path, recs, fmt, perr):
    lines = []
    if fmt == "tsv":
        lines.append("file\t%s" % enc(path))
        if perr is not None:
            lines.append("parse_error\t%s" % enc(perr))
        for rec in recs:
            lines.append("pipe\t%d\t%d\t%d\t%d" % (rec["line"], rec["end_line"], len(rec["stages"]), rec["heredoc"]))
            for s in rec["stages"]:
                lines.append("stage\t%d\t%d\t%s\t%s" % (s["line"], s["end_line"], enc(s["compound"]), argv_field(s["argv"])))
        lines.append("end_file")
    else:
        lines.append(json.dumps({"rec": "file", "file": path}, ensure_ascii=False, separators=(",", ":")))
        if perr is not None:
            lines.append(json.dumps({"rec": "parse_error", "file": path, "msg": perr},
                                    ensure_ascii=False, separators=(",", ":")))
        for rec in recs:
            stages = [{"line": s["line"], "end_line": s["end_line"], "compound": s["compound"],
                       "argv": [{"value": v, "raw": r, "dyn": d, "ansi": a} for v, r, d, a in s["argv"]]}
                      for s in rec["stages"]]
            lines.append(json.dumps({"rec": "pipe", "file": path, "line": rec["line"],
                                     "end_line": rec["end_line"], "heredoc": rec["heredoc"],
                                     "stages": stages}, ensure_ascii=False, separators=(",", ":")))
        lines.append(json.dumps({"rec": "end_file", "file": path}, ensure_ascii=False, separators=(",", ":")))
    return lines


# ---------------------------------------------------------------- main


def process(path, opts, shfmt):
    """Return (lines, parse_error_message or None, unhandled type or None)."""
    try:
        with open(path, "rb") as fh:
            src = fh.read()
    except OSError as exc:
        raise Missing("shell-words: cannot read %s: %s" % (path, exc.strerror))
    try:
        tree = run_shfmt(shfmt, src)
    except ParseError as exc:
        msg = str(exc)
        if opts["parse_errors"] == "record":
            render = render_tokens if opts["view"] == "tokens" else render_pipes
            return render(path, [], opts["format"], msg), msg, None
        return [], msg, None
    try:
        if opts["view"] == "tokens":
            recs = tokens_view(src, tree, opts["heredocs"] == "substs")
            if opts["heredocs"] not in ("skip", "substs"):
                recs.extend(heredoc_records(src, tree, shfmt, opts["heredocs"], 0))
            lines = render_tokens(path, recs, opts["format"], None)
        else:
            lines = render_pipes(path, pipes_view(src, tree, shfmt, opts["heredocs"]), opts["format"], None)
    except Unhandled as exc:
        return [], None, str(exc)
    return lines, None, None


def parse_args(argv):
    opts = {"view": "tokens", "format": "tsv", "heredocs": "skip", "parse_errors": "fail",
            "pin": False, "check": False, "files": []}
    choices = {"--view": ("view", ("tokens", "pipes")),
               "--format": ("format", ("tsv", "json")),
               "--heredocs": ("heredocs", ("skip", "substs", "parse", "runner")),
               "--parse-errors": ("parse_errors", ("fail", "record"))}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            opts["files"].extend(argv[i + 1:])
            break
        if a == "--pin":
            opts["pin"] = True
        elif a == "--check-shfmt":
            opts["check"] = True
        elif a.startswith("--") and "=" in a and a.split("=", 1)[0] in choices:
            name, val = a.split("=", 1)
            key, allowed = choices[name]
            if val not in allowed:
                return None
            opts[key] = val
        elif a.startswith("-") and a != "-":
            return None
        else:
            opts["files"].append(a)
        i += 1
    if not opts["pin"] and not opts["check"] and not opts["files"]:
        return None
    return opts


def main(argv):
    opts = parse_args(argv)
    if opts is None:
        sys.stderr.write(USAGE)
        return 2
    try:
        version = read_pin()
        if opts["pin"]:
            sys.stdout.write(version + "\n")
            return 0
        shfmt = resolve_shfmt(version)
    except Missing as exc:
        sys.stderr.write(str(exc) + "\n")
        return 3
    if opts["check"]:
        sys.stdout.write(shfmt + "\n")
        return 0
    sys.setrecursionlimit(20000)
    threading.stack_size(64 * 1024 * 1024)
    files = opts["files"]
    try:
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
            results = list(pool.map(lambda f: process(f, opts, shfmt), files))
    except Missing as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    except subprocess.SubprocessError as exc:
        sys.stderr.write("shell-words: shfmt failed: %s\n" % exc)
        return 3
    out = []
    code = 0
    for path, (lines, perr, unhandled) in zip(files, results):
        if unhandled is not None:
            sys.stderr.write("shell-words: %s: unhandled shfmt node type %s\n" % (path, unhandled))
            code = max(code, 5)
            continue
        if perr is not None and opts["parse_errors"] == "fail":
            sys.stderr.write("shell-words: %s:%s\n" % (path, perr))
            code = code or 4
            continue
        out.extend(lines)
    if opts["format"] == "tsv":
        out.append("end\t0\t-\t-\t-" if opts["view"] == "tokens" else "end")
    else:
        out.append('{"rec":"end"}')
    sys.stdout.buffer.write(("\n".join(out) + "\n").encode("utf-8", "surrogateescape"))
    sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
