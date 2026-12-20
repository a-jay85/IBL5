"""Prove from a real commit diff that a fix changes only comment lines.

The nit round uses this to decide whether an LLM nit fix may be pushed. It never trusts the
fixer's own claim. Python is checked with the stdlib tokenizer, so docstrings and ``#`` inside
strings count as code, and its syntax tree must be identical before and after. Shell is checked
with bash's own parser: the script re-printed from its parse tree (which drops every comment)
must be identical before and after. In both languages every changed line must be a comment or
blank. Every other language is "not comment-only", so its nit takes the backlog fallback. Any
doubt answers "not comment-only".
"""
from __future__ import annotations

import ast
import io
import os
import re
import shutil
import subprocess
import tempfile
import tokenize
from dataclasses import dataclass, field

LANGS = {".py": "python", ".sh": "shell", ".bash": "shell"}
SHELL_SHEBANGS = ("#!/usr/bin/env bash", "#!/bin/bash", "#!/usr/bin/env sh", "#!/bin/sh")
PY_SHEBANGS = ("#!/usr/bin/env python",)
DIRECTIVE_RE = re.compile(r"shellcheck|noqa|type:|pragma|pylint|fmt:|coding[:=]|phpstan|slop-ok|portability-ok|gate-backtest-argv|no-adr|@", re.I)
_PY_LAYOUT = {tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING}
PARSE_ENV = {"PATH": "/usr/bin:/bin"}

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FileChange:
    path: str
    status: str
    pre: str = ""
    post: str = ""
    removed: list[int] = field(default_factory=list)
    added: list[int] = field(default_factory=list)


def _git(worktree: str, args: list[str], timeout: int) -> str:
    return subprocess.run(["git", "-C", worktree, *args], capture_output=True, text=True,
                          timeout=timeout, check=True).stdout


def _hunk_rows(diff: str) -> tuple[list[int], list[int]]:
    removed: list[int] = []
    added: list[int] = []
    old = new = 0
    in_hunk = False
    for line in diff.split("\n"):
        m = _HUNK_RE.match(line)
        if m:
            old, new = int(m.group(1)), int(m.group(3))
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("-"):
            removed.append(old)
            old += 1
        elif line.startswith("+"):
            added.append(new)
            new += 1
        elif line.startswith(" "):
            old += 1
            new += 1
    return removed, added


def changes_between(worktree: str, base: str, head: str, timeout: int = 60) -> list[FileChange] | None:
    """Every file change from ``base`` to ``head``, or None when git cannot say."""
    try:
        names = _git(worktree, ["diff", "-z", "--no-color", "--no-renames", "--name-status", base, head], timeout)
        out: list[FileChange] = []
        toks = names.split("\0")
        idx = 0
        while idx + 1 < len(toks) and toks[idx]:
            # --no-renames: every record is exactly <status> NUL <path> NUL.
            status = toks[idx][0]
            path = toks[idx + 1]
            idx += 2
            diff = _git(worktree, ["diff", "--no-color", "--no-ext-diff", "--no-renames", "-U0",
                                   base, head, "--", path], timeout)
            removed, added = _hunk_rows(diff)
            pre = _git(worktree, ["show", f"{base}:{path}"], timeout) if status != "A" else ""
            post = _git(worktree, ["show", f"{head}:{path}"], timeout) if status != "D" else ""
            out.append(FileChange(path=path, status=status, pre=pre, post=post,
                                  removed=removed, added=added))
        return out
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, UnicodeDecodeError):
        return None


def worktree_dirty(worktree: str) -> bool:
    """True on any uncommitted change, and on any error (fail closed)."""
    try:
        return bool(_git(worktree, ["status", "--porcelain"], 60).strip())
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, UnicodeDecodeError):
        return True


def _lang_of(path: str, post: str) -> str | None:
    ext = os.path.splitext(os.path.basename(path))[1]
    if ext:
        return LANGS.get(ext)
    first = post.split("\n", 1)[0].strip()
    if first.startswith(SHELL_SHEBANGS):
        return "shell"
    if first.startswith(PY_SHEBANGS):
        return "python"
    return None


def _python_comment_rows(text: str) -> tuple[set[int], set[int]] | None:
    comment_rows: set[int] = set()
    code_rows: set[int] = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                comment_rows.add(tok.start[0])
            elif tok.type not in _PY_LAYOUT:
                code_rows.update(range(tok.start[0], tok.end[0] + 1))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return None
    return comment_rows, code_rows


def _python_code(text: str) -> str | None:
    """The syntax tree without comments or line numbers, or None when the text does not parse."""
    try:
        return ast.dump(ast.parse(text))
    except (SyntaxError, ValueError, RecursionError):
        return None


def _shell_code(text: str) -> bytes | None:
    bash = shutil.which("bash")
    if not bash:
        return None
    try:
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "script.sh")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
            proc = subprocess.run([bash, "--norc", "--noprofile", "--pretty-print", "-n", p],
                                  capture_output=True, timeout=30, env=PARSE_ENV)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        return None
    if proc.returncode != 0 or proc.stderr:
        return None
    return proc.stdout


def _rows_are_comments(lang: str, text: str, rows: list[int]) -> tuple[bool, str]:
    lines = text.split("\n")
    if lang == "python":
        scanned = _python_comment_rows(text)
        if scanned is None:
            return False, "unscannable"
        comment_rows, code_rows = scanned
    else:
        code_rows = set()
        comment_rows = {i + 1 for i, ln in enumerate(lines) if ln.strip().startswith("#")}
    for row in rows:
        stripped = lines[row - 1].strip() if 0 < row <= len(lines) else ""
        if stripped.startswith("#!"):
            return False, f"shebang line {row}"
        if row in code_rows:
            return False, f"code line {row}"
        if row in comment_rows and DIRECTIVE_RE.search(stripped):
            return False, f"directive line {row}"
        if stripped and row not in comment_rows:
            return False, f"non-comment line {row}"
    return True, ""


def comment_only(changes: list[FileChange] | None) -> tuple[bool, str]:
    """(True, "") only when every change provably touches comment or blank lines alone."""
    if not changes:
        return False, "no-diff"
    for ch in changes:
        if ch.status != "M":
            return False, f"{ch.path}: status {ch.status}"
        if not ch.removed and not ch.added:
            return False, f"{ch.path}: no text hunks"
        lang = _lang_of(ch.path, ch.post)
        if lang is None:
            return False, f"{ch.path}: unknown language"
        for text, rows in ((ch.pre, ch.removed), (ch.post, ch.added)):
            ok, why = _rows_are_comments(lang, text, rows)
            if not ok:
                return False, f"{ch.path}: {why}"
        parse = _shell_code if lang == "shell" else _python_code
        pre_code, post_code = parse(ch.pre), parse(ch.post)
        if pre_code is None or post_code is None:
            return False, f"{ch.path}: unparsed"
        if pre_code != post_code:
            return False, f"{ch.path}: code-changed"
    return True, ""
