#!/usr/bin/env python3
"""List the docs that Go code under engine/ reads.

Usage: jsb-engine-doc-reads.py <engine dir> [--known-good <file>]

bin/test-jsb-parity-watch runs this to prove that LOOP_READ_DOC_RE in bin/jsb-parity-watch
holds every engine doc Go code reads. Output, one line each:

  READ engine/docs/<path>              a doc a Go file reads or cites, by its full path
  UNRESOLVED <file>:<line>: <source>   a line that may read a doc this scan cannot place

The scan never guesses a path and never drops one it could not work out. It splits each Go
file into tokens, so comments are gone and escapes in strings are decoded. Then:

  - A string (or a path Join of strings) resolves only as the whole path argument of
    os.ReadFile or os.Open in a _test.go file, whose working dir is its own package.
  - engine/docs/<doc>.md standing alone in any string is a citation, and counts as a read.
  - Any other string that names docs or a .md file is UNRESOLVED. So is a string or glob
    that reaches engine/docs/ or a folder above it.
  - A recursive walk is UNRESOLVED unless its root is known and misses engine/docs/. A
    one-folder listing with an unknown path is UNRESOLVED when its file also names a doc.
  - A //go:embed pattern that covers engine/docs/ is a read of the one doc it names, else
    UNRESOLVED.

What it cannot see: a path that arrives from outside the file (an argument, the
environment, another package) or is spelled without "docs" or ".md", used in a file whose
code shows no walk.

--known-good holds "<file>: <source>" lines a person has checked. Each line excuses one
occurrence, so a copy of an excused line still counts.
"""
import collections
import fnmatch
import os
import re
import shlex
import sys

HOLE = "\0"  # a part of a path that is not a string constant
MENTION = re.compile(r"\bdocs\b|\.md\b", re.I)
CITE = re.compile(r"(?<![\w./\\*-])engine/docs/([\w./-]*?\.md)(?=\.?(?:[^\w./\\*\0-]|$))")
DIRECT_READS = {"ReadFile", "Open"}
WALKS = {"WalkDir", "Walk", "DirFS", "OpenRoot", "CopyFS"}
LISTINGS = {"ReadDir", "Glob"}
TOKEN = re.compile(
    r"""(?P<space>\s+)|(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<raw>`[^`]*`)"""
    r"""|(?P<str>"(?:\\.|[^"\\\n])*")|(?P<rune>'(?:\\.|[^'\\\n])+')|(?P<word>\w+)|(?P<punct>.)""",
    re.S,
)
Token = collections.namedtuple("Token", "kind text line")


def unquote(text):
    def one(m):
        e = m.group(1)
        if e[0] in "xuU":
            return chr(int(e[1:], 16))
        if e[0] in "01234567":
            return chr(int(e, 8))
        return {"n": "\n", "t": "\t", "r": "\r"}.get(e, e if e in "\\\"'" else " ")
    return re.sub(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|[0-7]{3}|.)", one, text[1:-1])


def tokenize(src):
    """Return (tokens, embeds). embeds holds (line, patterns) for each //go:embed."""
    tokens, embeds, line = [], [], 1
    for m in TOKEN.finditer(src):
        kind, text = m.lastgroup, m.group()
        if kind == "comment" and re.match(r"//go:embed\s", text):
            embeds.append((line, text[len("//go:embed"):]))
        elif kind == "raw":
            tokens.append(Token("str", text[1:-1].replace("\r", ""), line))
        elif kind == "str":
            tokens.append(Token("str", unquote(text), line))
        elif kind not in ("space", "comment"):
            tokens.append(Token(kind, text, line))
        line += text.count("\n")
    return tokens, embeds


class GoFile:
    def __init__(self, tokens):
        self.t = tokens
        self.close = {}
        stack = []
        for i, tok in enumerate(tokens):
            if tok.kind == "punct" and tok.text in "([{":
                stack.append(i)
            elif tok.kind == "punct" and tok.text in ")]}" and stack:
                self.close[stack.pop()] = i

    def text(self, i):
        return self.t[i].text if 0 <= i < len(self.t) and self.t[i].kind != "str" else None

    def split(self, lo, hi, sep):
        """Split tokens lo..hi on sep, outside any bracket."""
        parts, start, i = [], lo, lo
        while i < hi:
            if i in self.close:
                i = self.close[i]
            elif self.text(i) == sep:
                parts.append((start, i))
                start = i + 1
            i += 1
        if start < hi:
            parts.append((start, hi))
        return parts

    def is_join(self, i):
        return (self.text(i) in ("filepath", "path") and self.text(i + 1) == "."
                and self.text(i + 2) == "Join" and i + 3 in self.close and self.text(i + 3) == "(")

    def value(self, lo, hi):
        """The string that tokens lo..hi build, with HOLE for each part that is not constant."""
        out = ""
        for a, b in self.split(lo, hi, "+"):
            if b - a == 1 and self.t[a].kind == "str":
                out += self.t[a].text
            elif self.is_join(a) and self.close[a + 3] == b - 1:
                parts = [self.value(x, y) for x, y in self.split(a + 4, b - 1, ",")]
                out += "/".join(p for p in parts if p)
            else:
                out += HOLE
        return out

    def chain(self, lo, hi):
        """Widen lo..hi over the + operators beside it."""
        parts = [self.value(lo, hi)]
        while self.text(lo - 1) == "+":
            if self.t[lo - 2].kind != "str":
                parts.insert(0, HOLE)
                break
            lo -= 2
            parts.insert(0, self.t[lo].text)
        while self.text(hi) == "+":
            if hi + 1 < len(self.t) and self.t[hi + 1].kind == "str":
                parts.append(self.t[hi + 1].text)
                hi += 2
            else:
                parts.append(HOLE)
                break
        return lo, hi, "".join(parts)


class Scan:
    def __init__(self, engine):
        self.engine = engine
        self.docs = set()  # paths under engine/docs/
        root = os.path.join(engine, "docs")
        for d, _, names in os.walk(root):
            for n in names:
                self.docs.add(os.path.relpath(os.path.join(d, n), root).replace(os.sep, "/"))
        # Every path a listing could open to reach a doc, as parts below the engine dir.
        self.doc_dirs = {("docs",)}
        for doc in self.docs:
            parts = ("docs",) + tuple(doc.split("/"))
            self.doc_dirs.update(parts[:n] for n in range(1, len(parts)))
        self.targets = self.doc_dirs | {("docs",) + tuple(d.split("/")) for d in self.docs}
        self.reads = set()
        self.unresolved = []

    def place(self, pkg, path):
        """Return path, read from package dir pkg, as parts below the engine dir.
        A path that leaves the engine dir keeps its leading '..' parts."""
        return tuple(p for p in os.path.normpath(os.path.join(pkg, path)).split("/") if p != ".")

    def above_docs(self, parts):
        return all(p == ".." for p in parts)

    def reaches_docs(self, parts):
        if self.above_docs(parts) or parts[0].lower() == "docs":
            return True
        return any(len(t) == len(parts) and all(map(fnmatch.fnmatchcase, t, parts)) for t in self.targets)

    def doc_at(self, parts):
        doc = "/".join(parts[1:])
        return doc if parts[:1] == ("docs",) and doc in self.docs else None

    def suspicious(self, pkg, value):
        """Could this string, used in a way the scan cannot follow, lead to a doc?"""
        def cite(m):
            if m.group(1) not in self.docs:
                return m.group()
            self.reads.add(m.group(1))
            return " "
        value = CITE.sub(cite, value)
        if MENTION.search(value):
            return True
        if not value.strip() or re.search(r"\s", value) or value.startswith("/"):
            return False
        tail = value.rsplit(HOLE, 1)
        if len(tail) == 2:  # unknown base: judge the last two parts
            parts = [p for p in tail[1].split("/") if p]
            return (len(parts) > 1 and fnmatch.fnmatchcase("docs", parts[-2])
                    and any(fnmatch.fnmatchcase(d.split("/")[-1], parts[-1]) for d in self.docs))
        parts = self.place(pkg, value)
        if self.above_docs(parts):
            return ".." in value.split("/")
        return self.reaches_docs(parts) and (parts[0] != "docs" or parts in self.targets or "*" in value)

    def file(self, path, chdir_dirs):
        rel = os.path.relpath(path, self.engine).replace(os.sep, "/")
        pkg = os.path.dirname(rel)
        with open(path, encoding="utf-8", errors="replace") as fh:
            src = fh.read()
        tokens, embeds = tokenize(src)
        go = GoFile(tokens)
        # go test runs in the package dir. Other code, or a Chdir, can run anywhere.
        cwd_known = rel.endswith("_test.go") and pkg not in chdir_dirs
        names_doc = any(t.kind == "str" and MENTION.search(t.text) for t in tokens)
        bad, done = set(), set()

        for line, patterns in embeds:
            for pat in shlex.split(patterns.replace("`", '"')):
                parts = self.place(pkg, pat[4:] if pat.startswith("all:") else pat)
                if self.doc_at(parts):
                    self.reads.add(self.doc_at(parts))
                elif self.reaches_docs(parts):
                    bad.add(line)

        for i, tok in enumerate(tokens):
            if tok.kind != "word" or go.text(i - 1) != ".":
                continue
            direct = tok.text in DIRECT_READS and go.text(i - 2) == "os"
            if not direct and tok.text not in WALKS and tok.text not in LISTINGS:
                continue
            args = go.split(i + 2, go.close[i + 1], ",") if go.text(i + 1) == "(" and i + 1 in go.close else []
            value = go.value(*args[0]) if args else HOLE
            if cwd_known and HOLE not in value and not value.startswith("/"):
                done.update(range(*args[0]))
                parts = self.place(pkg, value)
                if direct and self.doc_at(parts):
                    self.reads.add(self.doc_at(parts))
                elif self.reaches_docs(parts):
                    bad.add(tok.line)
            elif tok.text in WALKS or (tok.text in LISTINGS and names_doc):
                bad.add(tok.line)

        i = 0
        while i < len(tokens):
            hi = go.close[i + 3] + 1 if go.is_join(i) else i + 1
            if i not in done and (tokens[i].kind == "str" or go.is_join(i)):
                lo, hi, value = go.chain(i, hi)
                if self.suspicious(pkg, value):
                    hits = [t.line for t in tokens[lo:hi] if t.kind == "str" and MENTION.search(t.text)]
                    bad.update(hits or [tokens[i].line])
                # A string inside a call inside this Join is judged on its own as well.
                if go.is_join(i):
                    for k in range(i, hi):
                        if tokens[k].kind == "str" and MENTION.search(tokens[k].text) and self.suspicious(pkg, tokens[k].text):
                            bad.add(tokens[k].line)
                i = hi
            else:
                i += 1

        lines = src.split("\n")
        self.unresolved += [(rel, n, lines[n - 1].strip()) for n in sorted(bad)]


def main(argv):
    if len(argv) not in (2, 4) or (len(argv) == 4 and argv[2] != "--known-good"):
        sys.exit("usage: jsb-engine-doc-reads.py <engine dir> [--known-good <file>]")
    known = collections.Counter()
    if len(argv) == 4:
        with open(argv[3], encoding="utf-8") as fh:
            known.update(line.strip() for line in fh if line.strip())
    engine = argv[1]
    files = sorted(os.path.join(d, n) for d, _, names in os.walk(engine) for n in names if n.endswith(".go"))
    if not files:
        sys.exit("jsb-engine-doc-reads.py: no Go files under " + engine)
    chdir_dirs = set()
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as fh:
            if "Chdir" in fh.read():
                chdir_dirs.add(os.path.relpath(os.path.dirname(path), engine).replace(os.sep, "/"))
    scan = Scan(engine)
    for path in files:
        scan.file(path, chdir_dirs)
    for doc in sorted(scan.reads):
        print("READ engine/docs/" + doc)
    for rel, line, text in scan.unresolved:
        if known[rel + ": " + text] > 0:
            known[rel + ": " + text] -= 1
        else:
            print("UNRESOLVED %s:%d: %s" % (rel, line, text))


if __name__ == "__main__":
    main(sys.argv)
