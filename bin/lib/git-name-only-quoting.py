#!/usr/bin/env python3
"""Matcher behind bin/check-git-name-only-quoting (backlog#1628).

Flags a git call that lists paths (--name-only, --name-status, ls-files) without
-z when a line of the call is touched. Reads shell, workflow YAML and Python.
Standard library only, Python 3.9 compatible.

Usage: git-name-only-quoting.py --manifest FILE [--stats]

The manifest holds NUL-separated triples: display, path, hunks. hunks is the
path of a `git diff -U0` file for the path, or the literal ALL.
"""
import argparse
import ast
import bisect
import io
import re
import sys
import tokenize

NAME_FLAGS = ("--name-only", "--name-status")  # git-names-ok: matcher trigger table, not a git call
NAME_SUBCOMMANDS = ("ls-files",)  # git-names-ok: matcher trigger table, not a git call
SAFE_ARG = "-z"
QUOTEPATH_RE = re.compile(r"^core\.quotepath=(off|false|no|0)$", re.IGNORECASE)
OUTPUT_UNREAD_FLAGS = ("--quiet", "--exit-code", "--error-unmatch")
SPAN_END_OPS = ("|", "||", "&&", ";", "&")
COUNT_SINK = ("wc", "-l")
EMPTINESS_PREFIX_RE = re.compile(r"(?:\[\[?|\btest)\s+-[nz]\s+\"?$")
OPT_OUT_RE = re.compile(r"#\s*git-names-ok:(.*)$")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
YAML_RUN_PREFIX = "run:"
MAX_JOIN = 20

KEYWORDS = ("if", "then", "elif", "else", "do", "while", "until", "time", "command", "exec")
WRAPPERS = ("timeout", "sudo", "xargs", "nice", "nohup", "stdbuf", "ionice", "setsid")
LS_CLUSTER_Z_RE = re.compile(r"^-[cdmoiskuztvfe]*z[cdmoiskuztvfe]*$")
PY_PREFIX_RE = re.compile(r"^([A-Za-z]*)(['\"])")
PY_SHELL_GIT_RE = re.compile(r"(?:^|[;&|(]\s*)git\s")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHEBANG_RE = re.compile(r"^#!.*\b(ba|da|z)?sh\b")
PY_SHEBANG_RE = re.compile(r"^#!.*\bpython[0-9.]*\b")
BLOCK_SCALAR_RE = re.compile(r"^[|>][-+]?\s*(?:#.*)?$")
HINT = ("Fix: pass -z to git and split on NUL. -c core.quotepath=off fixes "
        "non-ASCII names only. Opt out with '# git-names-ok: <reason>'.")


# ------------------------------------------------------------------ shell scanner

class Word:
    __slots__ = ("text", "line")

    def __init__(self, text, line):
        self.text = text
        self.line = line


class Op:
    __slots__ = ("text", "line")

    def __init__(self, text, line):
        self.text = text
        self.line = line


class Redir:
    __slots__ = ("op", "fd", "line")

    def __init__(self, op, fd, line):
        self.op = op
        self.fd = fd
        self.line = line


class Frame:
    def __init__(self, kind, open_off=0):
        self.kind = kind  # top, subst, bt, dq, sq
        self.items = []
        self.open_off = open_off


class Scanner:
    """Parses one joined statement into frames of word, operator and redirect items."""

    def __init__(self, text, line_of):
        self.text = text
        self.n = len(text)
        self.pos = 0
        self.line_of = line_of
        self.frames = []
        self.comments = []
        self.arith = []  # (start, end) of each $((...)), read by git-repo-root-arg.py
        self.balanced = True
        self.cont = False
        self.top = self.new_frame("top", 0)
        self.parse_shell(self.top, None)

    def new_frame(self, kind, open_off):
        frame = Frame(kind, open_off)
        self.frames.append(frame)
        return frame

    def skip_braces(self):
        """pos is at '{' of ${...}: return the literal text through the matching '}'."""
        depth = 0
        start = self.pos
        while self.pos < self.n:
            c = self.text[self.pos]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    self.pos += 1
                    return self.text[start:self.pos]
            self.pos += 1
        return self.text[start:self.pos]

    def scan_brace_substs(self, start, end):
        """A $(...) inside the ${...} text [start, end) is live code: scan it as a frame."""
        keep = self.pos
        at = start
        while True:
            q = self.text.find("$(", at, end)
            if q < 0:
                break
            if self.text[q + 2:q + 3] == "(":
                at = q + 2
                continue
            self.pos = q
            self.open_subst(q, 2)
            at = max(self.pos, q + 2)
        self.pos = keep

    def skip_arith(self):
        """pos is at '((' of $((...)): return the literal text through the matching '))'."""
        depth = 0
        start = self.pos
        while self.pos < self.n:
            c = self.text[self.pos]
            self.pos += 1
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
        self.arith.append((start, self.pos))
        return self.text[start:self.pos]

    def open_subst(self, off, skip):
        frame = self.new_frame("subst", off)
        self.pos += skip
        self.parse_shell(frame, ")")
        return frame

    def open_bt(self, off):
        frame = self.new_frame("bt", off)
        self.pos += 1
        self.parse_shell(frame, "`")
        return frame

    def parse_sq(self, ansi):
        """pos is just after the opening quote. Returns the dequoted text."""
        frame = self.new_frame("sq", self.pos)
        out = []
        cur = []
        cur_off = self.pos
        while self.pos < self.n:
            c = self.text[self.pos]
            if c == "'":
                self.pos += 1
                self.flush_quoted(frame, cur, cur_off)
                return "".join(out)
            if ansi and c == "\\" and self.pos + 1 < self.n:
                out.append(self.text[self.pos + 1])
                cur.append(self.text[self.pos + 1])
                self.pos += 2
                continue
            if c in " \t\n":
                self.flush_quoted(frame, cur, cur_off)
                cur = []
                cur_off = self.pos + 1
            else:
                cur.append(c)
            out.append(c)
            self.pos += 1
        self.balanced = False
        self.flush_quoted(frame, cur, cur_off)
        return "".join(out)

    def flush_quoted(self, frame, cur, cur_off):
        if cur:
            frame.items.append(Word("".join(cur), self.line_of(cur_off)))
            del cur[:]

    def parse_dq(self):
        """pos is just after the opening quote. Returns (text, subframes)."""
        frame = self.new_frame("dq", self.pos)
        out = []
        cur = []
        cur_off = self.pos
        while self.pos < self.n:
            c = self.text[self.pos]
            nxt = self.text[self.pos + 1] if self.pos + 1 < self.n else ""
            if c == '"':
                self.pos += 1
                self.flush_quoted(frame, cur, cur_off)
                return "".join(out)
            if c == "\\":
                if nxt == "\n":
                    self.pos += 2
                    continue
                if nxt:
                    lit = nxt if nxt in '$`"\\' else c + nxt
                    out.append(lit)
                    cur.append(lit)
                    self.pos += 2
                    continue
                self.pos += 1
                continue
            if c == "$" and nxt == "(" and self.text[self.pos + 2:self.pos + 3] != "(":
                self.open_subst(self.pos, 2)
                out.append("\x00")
                cur.append("\x00")
                continue
            if c == "$" and nxt == "{":
                self.pos += 1
                begin = self.pos
                lit = "$" + self.skip_braces()
                self.scan_brace_substs(begin, self.pos)
                out.append(lit)
                cur.append(lit)
                continue
            if c == "`":
                self.open_bt(self.pos)
                out.append("\x00")
                cur.append("\x00")
                continue
            if c in " \t\n":
                self.flush_quoted(frame, cur, cur_off)
                cur = []
                cur_off = self.pos + 1
            else:
                cur.append(c)
            out.append(c)
            self.pos += 1
        self.balanced = False
        self.flush_quoted(frame, cur, cur_off)
        return "".join(out)

    def parse_shell(self, frame, closer):
        text, n = self.text, self.n
        word = None  # (list of text parts, start offset)

        def flush():
            nonlocal word
            if word is not None:
                frame.items.append(Word("".join(word[0]), self.line_of(word[1])))
                word = None

        def add(s):
            nonlocal word
            if word is None:
                word = ([], self.pos)
            word[0].append(s)

        while self.pos < n:
            c = text[self.pos]
            nxt = text[self.pos + 1] if self.pos + 1 < n else ""
            if closer == ")" and c == ")":
                flush()
                self.pos += 1
                return
            if closer == "`" and c == "`":
                flush()
                self.pos += 1
                return
            if c == "\\":
                if nxt == "\n":
                    self.pos += 2
                    continue
                if nxt:
                    add(nxt)
                    self.pos += 2
                    continue
                self.cont = True
                self.pos += 1
                continue
            if c in " \t":
                flush()
                self.pos += 1
                continue
            if c == "\n":
                flush()
                frame.items.append(Op("\n", self.line_of(self.pos)))
                self.pos += 1
                continue
            if c == "#" and word is None:
                end = text.find("\n", self.pos)
                if end < 0:
                    end = n
                self.comments.append((self.line_of(self.pos), text[self.pos:end]))
                self.pos = end
                continue
            if c == "'":
                self.pos += 1
                add("")
                word[0].append(self.parse_sq(False))
                continue
            if c == '"':
                self.pos += 1
                add("")
                word[0].append(self.parse_dq())
                continue
            if c == "$":
                if nxt == "(":
                    if text[self.pos + 2:self.pos + 3] == "(":
                        self.pos += 1
                        add("$" + self.skip_arith())
                    else:
                        add("\x00")
                        self.open_subst(self.pos, 2)
                    continue
                if nxt == "{":
                    self.pos += 1
                    begin = self.pos
                    lit = "$" + self.skip_braces()
                    self.scan_brace_substs(begin, self.pos)
                    add(lit)
                    continue
                if nxt == "'":
                    self.pos += 2
                    add("")
                    word[0].append(self.parse_sq(True))
                    continue
                if nxt and nxt in "#?$!@*-0123456789":
                    add("$" + nxt)
                    self.pos += 2
                    continue
                add("$")
                self.pos += 1
                continue
            if c == "`":
                add("\x00")
                self.open_bt(self.pos)
                continue
            if c == "(":
                if word is None:
                    frame.items.append(Op("(", self.line_of(self.pos)))
                else:
                    add("\x00")
                self.open_subst(self.pos, 1)
                continue
            if c == ")":
                flush()
                frame.items.append(Op(")", self.line_of(self.pos)))
                self.pos += 1
                continue
            if c in "|&;":
                if c == "&" and nxt == ">":
                    flush()
                    op = "&>>" if text[self.pos + 2:self.pos + 3] == ">" else "&>"
                    frame.items.append(Redir(op, None, self.line_of(self.pos)))
                    self.pos += len(op)
                    continue
                flush()
                if c in "|&" and nxt == c:
                    frame.items.append(Op(c + c, self.line_of(self.pos)))
                    self.pos += 2
                else:
                    frame.items.append(Op(c, self.line_of(self.pos)))
                    self.pos += 1
                continue
            if c in "<>":
                if nxt == "(":
                    # process substitution: a command frame, not a redirect
                    flush()
                    frame.items.append(Op("(", self.line_of(self.pos)))
                    self.open_subst(self.pos, 2)
                    continue
                fd = None
                if word is not None and "".join(word[0]).isdigit():
                    fd = "".join(word[0])
                    word = None
                else:
                    flush()
                op = c
                self.pos += 1
                if c == ">":
                    if nxt == ">":
                        op = ">>"
                        self.pos += 1
                    elif nxt in "&|":
                        op = ">" + nxt
                        self.pos += 1
                else:
                    if nxt == "<":
                        op = "<<"
                        self.pos += 1
                        after = text[self.pos:self.pos + 1]
                        if after in ("<", "-"):
                            op += after
                            self.pos += 1
                    elif nxt in "&>":
                        op = "<" + nxt
                        self.pos += 1
                frame.items.append(Redir(op, fd, self.line_of(self.pos)))
                continue
            add(c)
            self.pos += 1
        flush()
        if closer is not None:
            self.balanced = False

    def heredoc_delimiters(self):
        found = []
        for frame in self.frames:
            for i, item in enumerate(frame.items):
                if isinstance(item, Redir) and item.op in ("<<", "<<-"):
                    if i + 1 < len(frame.items) and isinstance(frame.items[i + 1], Word):
                        found.append(frame.items[i + 1].text)
        return found


def make_line_of(lines):
    starts = []
    off = 0
    for _, t in lines:
        starts.append(off)
        off += len(t) + 1

    def line_of(offset):
        idx = bisect.bisect_right(starts, offset) - 1
        if idx < 0:
            idx = 0
        return lines[idx][0]

    return line_of


def scan_lines(lines):
    text = "\n".join(t for _, t in lines)
    return Scanner(text, make_line_of(lines)), text


def is_command_position(frame, idx):
    if idx == 0:
        return True
    prev = frame.items[idx - 1]
    if isinstance(prev, Op):
        return prev.text in SPAN_END_OPS or prev.text in ("(", ")", "\n")
    if isinstance(prev, Word):
        if prev.text in ("{", "!") or prev.text in KEYWORDS:
            return True
        if ASSIGN_RE.match(prev.text) is not None:
            return True
        return after_wrapper(frame, idx)
    return False


def after_wrapper(frame, idx):
    """True for `timeout 5 git ...`, `sudo git ...`, `xargs -n1 git ...`: only flags,
    numbers and assignments sit between the wrapper and git."""
    j = idx - 1
    while j >= 0:
        it = frame.items[j]
        if not isinstance(it, Word):
            return False
        if it.text in WRAPPERS:
            return True
        if not (it.text.startswith("-") or it.text[:1].isdigit() or ASSIGN_RE.match(it.text)):
            return False
        j -= 1
    return False


def has_safe_z(subcommand, args):
    """-z, or an ls-files short-flag cluster such as -oz that carries it."""
    if SAFE_ARG in args:
        return True
    return subcommand == "ls-files" and any(LS_CLUSTER_Z_RE.match(a) for a in args)  # git-names-ok: matcher logic, not a git call


def analyze_call(frame, idx, text):
    """Return True when the git call at frame.items[idx] reads a name listing unsafely."""
    items = frame.items
    words = []
    redirs = []
    end_index = len(items)
    j = idx + 1
    while j < len(items):
        it = items[j]
        if isinstance(it, Op):
            if it.text in SPAN_END_OPS or it.text in ("\n", ")"):
                end_index = j
                break
            j += 1
            continue
        if isinstance(it, Redir):
            target = items[j + 1] if j + 1 < len(items) and isinstance(items[j + 1], Word) else None
            redirs.append((it, target))
            j += 2 if target is not None else 1
            continue
        words.append(it.text)
        j += 1
    config = []
    k = 0
    subcommand = None
    while k < len(words):
        w = words[k]
        if w == "-C":
            k += 2
            continue
        if w == "-c":
            if k + 1 < len(words):
                config.append(words[k + 1])
            k += 2
            continue
        if w.startswith("-c") and len(w) > 2 and not w.startswith("--"):
            config.append(w[2:])
            k += 1
            continue
        if w.startswith("-"):
            k += 1
            continue
        subcommand = w
        k += 1
        break
    args = words[k:]
    trigger = subcommand in NAME_SUBCOMMANDS or any(a in NAME_FLAGS for a in args)
    if not trigger:
        return False
    if has_safe_z(subcommand, args) or any(QUOTEPATH_RE.match(c) for c in config):
        return False
    if any(a in OUTPUT_UNREAD_FLAGS for a in args):
        return False
    for redir, target in redirs:
        if target is not None and target.text == "/dev/null" and redir.fd in (None, "1") \
                and redir.op in (">", ">>", "&>", "&>>"):
            return False
    if end_index < len(items) and isinstance(items[end_index], Op) and items[end_index].text == "|":
        following = []
        for it in items[end_index + 1:end_index + 1 + len(COUNT_SINK)]:
            if not isinstance(it, Word):
                break
            following.append(it.text)
        if tuple(following) == COUNT_SINK:
            return False
    if frame.kind in ("subst", "bt") and EMPTINESS_PREFIX_RE.search(text[:frame.open_off]):
        return False
    return True


def shell_statement_hits(lines, text_sc):
    """Return (hits, comments) for one assembled statement. hits are (line, kind)."""
    sc, text = text_sc
    hits = []
    for frame in sc.frames:
        for idx, item in enumerate(frame.items):
            if not (isinstance(item, Word) and item.text == "git"):
                continue
            quoted = frame.kind in ("dq", "sq")
            in_subst = frame.kind in ("subst", "bt")
            if quoted and not in_subst:
                continue  # message string: git inside quotes, outside $(...)
            if not is_command_position(frame, idx):
                continue
            if analyze_call(frame, idx, text):
                hits.append(item.line)
    return hits


def statement_text(lines):
    flat = " ".join(t.strip().rstrip("\\").strip() for _, t in lines)
    flat = re.sub(r"\s+", " ", flat).strip()
    return flat[:200]


def apply_opt_out(comments, display, out_hits, hits):
    """Return True when a non-empty marker suppresses the statement's hits."""
    suppressed = False
    for line, ctext in comments:
        m = OPT_OUT_RE.search(ctext)
        if m:
            reason = m.group(1)
            if not reason.strip():
                out_hits.append((line, 1, "%s:%d: git-names-ok marker has an empty reason" % (display, line)))
            else:
                suppressed = True
    return suppressed


def shell_groups_for(display, lines):
    """Yield groups of (lineno, text) shell lines. Shell files are one group."""
    if display.endswith((".yml", ".yaml")):
        return yaml_groups(lines)
    return [lines]


def yaml_groups(lines):
    groups = []
    block = None  # (run key column, group)
    for lineno, raw in lines:
        if block is not None:
            if raw.strip() == "":
                block[1].append((lineno, ""))
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if indent > block[0]:
                block[1].append((lineno, raw))
                continue
            block = None
        stripped = raw.lstrip(" ")
        col = len(raw) - len(stripped)
        while stripped.startswith("- "):
            col += 2
            stripped = stripped[2:].lstrip(" ")
        if not stripped.startswith(YAML_RUN_PREFIX):
            continue
        rest = stripped[len(YAML_RUN_PREFIX):].strip()
        if BLOCK_SCALAR_RE.match(rest):
            group = []
            groups.append(group)
            block = (col, group)
        elif rest:
            if len(rest) >= 2 and rest[0] in "'\"" and rest[-1] == rest[0]:
                rest = rest[1:-1]
            groups.append([(lineno, rest)])
    return groups


def iter_statements(group):
    """Yield (buf, (scanner, text)) per statement of a line group, heredoc bodies skipped."""
    i = 0
    skip_delims = []
    while i < len(group):
        if skip_delims:
            if group[i][1].strip() == skip_delims[0]:
                skip_delims.pop(0)
            i += 1
            continue
        buf = []
        while True:
            buf.append(group[i])
            i += 1
            sc, text = scan_lines(buf)
            if (sc.balanced and not sc.cont) or len(buf) >= MAX_JOIN or i >= len(group):
                break
            if sc.heredoc_delimiters():
                break  # the body starts on the next line, even inside an open $(
        for delim in sc.heredoc_delimiters():
            if any(t.strip() == delim for _, t in group[i:]):
                skip_delims.append(delim)
        yield buf, (sc, text)


def scan_shell_file(display, lines, touched, out_hits, counters):
    for group in shell_groups_for(display, lines):
        for buf, (sc, text) in iter_statements(group):
            counters["statements"] += 1
            stmt_lines = [ln for ln, _ in buf]
            hit_lines = shell_statement_hits(buf, (sc, text))
            stmt_hits = []
            suppressed = apply_opt_out(sc.comments, display, stmt_hits, hit_lines)
            if hit_lines and not suppressed:
                if touched is None or any(ln in touched for ln in stmt_lines):
                    summary = statement_text(buf)
                    for ln in hit_lines:
                        out_hits.append((ln, 0, "%s:%d: git name listing read without -z: %s"
                                         % (display, ln, summary)))
            if touched is None or any(ln in touched for ln in stmt_lines):
                out_hits.extend(h for h in stmt_hits)


# ------------------------------------------------------------------ python scanner

SIGNIFICANT_SKIP = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                    tokenize.DEDENT, tokenize.ENDMARKER)


def python_logical_lines(text):
    groups = []
    cur = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.NL and not any(t.type not in SIGNIFICANT_SKIP for t in cur):
            cur = []
            continue
        cur.append(tok)
        if tok.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def string_values(tok):
    """Literal text of a STRING token. An f-string keeps its {fields} as text."""
    try:
        value = ast.literal_eval(tok.string)
        return [value] if isinstance(value, str) else []
    except (ValueError, SyntaxError):
        pass
    m = PY_PREFIX_RE.match(tok.string)
    if m and "f" in m.group(1).lower():
        prefix = m.group(1).replace("f", "").replace("F", "")
        try:
            value = ast.literal_eval(prefix + tok.string[len(m.group(1)):])
        except (ValueError, SyntaxError):
            return []
        return [value] if isinstance(value, str) else []
    return []


def scan_python_file(display, text, touched, out_hits, counters):
    try:
        groups = python_logical_lines(text)
    except (tokenize.TokenError, SyntaxError) as exc:
        print(f"{display}: skipped, python tokenize failed: {exc}", file=sys.stderr)
        return False
    source_lines = text.splitlines()
    for toks in groups:
        significant = [t for t in toks if t.type not in SIGNIFICANT_SKIP]
        if not significant:
            continue
        counters["statements"] += 1
        if all(t.type == tokenize.STRING for t in significant):
            continue  # docstring or bare string expression
        values = []  # (value, line)
        fstring_middle = getattr(tokenize, "FSTRING_MIDDLE", None)
        for t in significant:
            if t.type == tokenize.STRING:
                found = string_values(t)
            elif fstring_middle is not None and t.type == fstring_middle:
                found = [t.string]
            else:
                continue
            for value in found:
                values.append((value, t.start[0]))
                if PY_SHELL_GIT_RE.search(value):
                    for word in value.split():
                        values.append((word, t.start[0]))
        names = [v for v, _ in values]
        trigger_lines = [ln for v, ln in values if v in NAME_FLAGS or v in NAME_SUBCOMMANDS]
        if not trigger_lines:
            continue
        lo = min(t.start[0] for t in toks)
        hi = max(t.end[0] for t in toks)
        stmt_lines = range(lo, hi + 1)
        if touched is not None and not any(ln in touched for ln in stmt_lines):
            continue
        comments = [(t.start[0], t.string) for t in toks if t.type == tokenize.COMMENT]
        marker_hits = []
        suppressed = apply_opt_out(comments, display, marker_hits, trigger_lines)
        out_hits.extend(marker_hits)
        if suppressed:
            continue
        sub = "ls-files" if "ls-files" in names else None  # git-names-ok: matcher logic, not a git call
        if has_safe_z(sub, names) or any(QUOTEPATH_RE.match(v) for v in names):
            continue
        if any(v in OUTPUT_UNREAD_FLAGS for v in names):
            continue
        ln = min(trigger_lines)
        shown = source_lines[ln - 1].strip()[:200] if ln <= len(source_lines) else ""
        out_hits.append((ln, 0, "%s:%d: git name listing read without -z: %s"
                         % (display, ln, shown)))
    return True


# ------------------------------------------------------------------ driver

def parse_touched(hunks_path):
    if hunks_path == "ALL":
        return None
    touched = set()
    with open(hunks_path, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            m = HUNK_RE.match(raw)
            if not m:
                continue
            start = int(m[1])
            count = 1 if m[2] is None else int(m[2])
            if count == 0:
                touched.update((start, start + 1))  # pure deletion: flag the seam
            else:
                touched.update(range(start, start + count))
    return touched


def classify(display, text):
    if display.endswith(".py"):
        return "python"
    if display.endswith((".yml", ".yaml")):
        return "shell"
    if display.endswith(".sh"):
        return "shell"
    first = text.split("\n", 1)[0]
    if PY_SHEBANG_RE.match(first):
        return "python"
    if SHEBANG_RE.match(first):
        return "shell"
    return None


def scan_kind(display, text):
    """The scanner a file gets: python, yaml run lines, whole-file shell, or None."""
    kind = classify(display, text)
    if kind == "shell" and display.endswith((".yml", ".yaml")):
        return "yaml"
    return kind


def same_kind(argv):
    """--same-kind OLDNAME OLDFILE NEWNAME NEWFILE: exit 0 when a rename keeps the
    scanner, 1 when it changes it (so the old lines were never checked)."""
    if len(argv) != 4:
        print("usage: --same-kind OLDNAME OLDFILE NEWNAME NEWFILE", file=sys.stderr)
        return 2
    kinds = []
    for display, path in ((argv[0], argv[1]), (argv[2], argv[3])):
        with open(path, encoding="utf-8", errors="replace") as fh:
            kinds.append(scan_kind(display, fh.read()))
    return 0 if kinds[0] is not None and kinds[0] == kinds[1] else 1


def split_lines(text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [(i + 1, line) for i, line in enumerate(lines)]


def main(argv):
    if argv[:1] == ["--same-kind"]:
        return same_kind(argv[1:])
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--stats", action="store_true")
    ns = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    with open(ns.manifest, "rb") as fh:
        raw = fh.read()
    fields = raw.decode("utf-8", errors="surrogateescape").split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    counters = {"files": 0, "statements": 0}
    hits = []
    for base in range(0, len(fields) - 2, 3):
        display, path, hunks = fields[base:base + 3]
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        kind = classify(display, text)
        if kind is None:
            continue
        counters["files"] += 1
        touched = parse_touched(hunks)
        file_hits = []
        if kind == "python":
            scan_python_file(display, text, touched, file_hits, counters)
        else:
            scan_shell_file(display, split_lines(text), touched, file_hits, counters)
        file_hits.sort(key=lambda h: (h[0], h[1]))
        hits.extend(file_hits)
    for _, _, message in hits:
        print(message)
    if ns.stats:
        print("check-git-name-only-quoting: files=%d statements=%d hits=%d"
              % (counters["files"], counters["statements"], len(hits)), file=sys.stderr)
    if hits:
        print(HINT, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
