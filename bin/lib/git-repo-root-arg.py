#!/usr/bin/env python3
"""Matcher behind bin/check-git-repo-root-arg (backlog#2403).

Flags a `git worktree` call that names no repo (-C or --git-dir) and a
get_worktree_path call with no repo argument. Reads shell files only, with the
scanner of the sibling git-name-only-quoting.py. Standard library only,
Python 3.9 compatible.

Usage: git-repo-root-arg.py --manifest FILE [--stats]

The manifest holds NUL-separated pairs: display, path.
"""
import argparse
import importlib.util
import os
import re
import sys

sys.dont_write_bytecode = True
_HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "git_name_only_quoting", os.path.join(_HERE, "git-name-only-quoting.py"))
shell = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(shell)
# The shared limit of 20 cuts a long awk program or quoted text in two, and the rest is then
# misread as code. This sets the limit on this module's own copy of the scanner.
SHORT_JOIN = shell.MAX_JOIN
shell.MAX_JOIN = 300

FUNC = "get_worktree_path"
PIN_OPTS = ("-C", "--git-dir")
VALUE_OPTS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env")
# git by path, or held in a variable: "$GIT", "${BD_GIT}", ${GIT:-git}. An array such as
# "${GIT[@]}" can carry its own -C, so it is not read.
GIT_WORD_RE = re.compile(
    r"^(?:(?:\S*/)?git|\$(?:\w+_)?GIT(?:_\w+)?|\$\{(?:\w+_)?GIT(?:_\w+)?(?::?[-=?][^}]*)?\}"
    r"|\$\{\w+:?[-=](?:[^}\s]*/)?git\})$")
# Words that run the command after them, with the options that take the next word as a value.
# Kept out of the shared WRAPPERS tuple, which would also change what
# bin/check-git-name-only-quoting flags.
WRAPPER_VALUE_OPTS = {
    "_gc_do": (), "eval": (), "command": (), "time": (), "nohup": (), "setsid": (),
    "env": ("-u", "--unset", "-C", "--chdir"),
    "exec": ("-a",),
    "ionice": ("-c", "--class", "-n", "--classdata"),
    "nice": ("-n", "--adjustment"),
    "stdbuf": ("-i", "-o", "-e", "--input", "--output", "--error"),
    "sudo": ("-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-D", "--chdir"),
    "timeout": ("-s", "--signal", "-k", "--kill-after"),
    "xargs": ("-I", "-J", "-R", "-a", "--arg-file", "-d", "--delimiter", "-E", "-L", "--max-lines",
              "-n", "--max-args", "-P", "--max-procs", "-s", "--max-chars"),
}
SHELL_DIRECTIVE_RE = re.compile(r"#\s*shellcheck\s+(?:\S+\s+)*?shell=(?:ba|da|k|z)?sh\b")
HEREDOC_ESCAPE_RE = re.compile(r"\\[\\$`]")
OPT_OUT_RE = re.compile(r"#\s*git-cwd-ok:(.*)$")
HINT = ("Fix: pass the repo, as in git -C \"$REPO_ROOT\" worktree ... or "
        "get_worktree_path \"$branch\" \"$REPO_ROOT\". When the script means the "
        "caller's cwd, end the statement with '# git-cwd-ok: <reason>'.")


def call_words(frame, idx):
    """Words after frame.items[idx] up to the end of that command, redirects dropped."""
    items = frame.items
    words = []
    j = idx + 1
    while j < len(items):
        it = items[j]
        if isinstance(it, shell.Op):
            if it.text in shell.SPAN_END_OPS or it.text in ("\n", ")"):
                break
            j += 1
            continue
        if isinstance(it, shell.Redir):
            has_target = j + 1 < len(items) and isinstance(items[j + 1], shell.Word)
            j += 2 if has_target else 1
            continue
        words.append(it.text)
        j += 1
    return words


def behind_local_wrapper(frame, idx):
    """True for `_gc_do git ...`, `env -u X A=b git ...` and `xargs -I {} git ...`, when the
    wrapper is itself run."""
    items = frame.items
    if not isinstance(items[idx], shell.Word):
        return False
    j = idx - 1
    while j >= 0 and isinstance(items[j], shell.Word):
        if items[j].text in WRAPPER_VALUE_OPTS and runs_word(items, j, idx) and (
                shell.is_command_position(frame, j) or behind_local_wrapper(frame, j)):
            return True
        j -= 1
    return False


def runs_word(items, wrapper, idx):
    """True when only the wrapper's own arguments sit between it and items[idx]."""
    name = items[wrapper].text
    if name == "command" and items[wrapper + 1].text in ("-v", "-V"):
        return False  # prints where the word is found, runs nothing
    needs_duration = name == "timeout"
    k = wrapper + 1
    while k < idx:
        text = items[k].text
        if text.startswith("-"):
            k += 2 if text in WRAPPER_VALUE_OPTS[name] else 1
            continue
        if not (text[:1].isdigit() or shell.ASSIGN_RE.match(text)):
            if not needs_duration:
                return False
        needs_duration = False
        k += 1
    return k == idx


def unpinned_worktree(words):
    k = 0
    while k < len(words) and words[k].startswith("-"):
        opt = words[k].split("=", 1)[0]
        if opt in PIN_OPTS:
            return False
        k += 2 if words[k] in VALUE_OPTS else 1
    return k < len(words) and words[k] == "worktree"


def missing_repo_arg(words):
    # An empty second argument falls back to the cwd inside get_worktree_path.
    return len(words) < 2 or words[1] == ""


def is_definition(frame, idx):
    """True for `name () {`. Without the space the parens are part of the word."""
    nxt = frame.items[idx + 1] if idx + 1 < len(frame.items) else None
    return isinstance(nxt, shell.Op) and nxt.text == "("


def marked_lines(sc):
    """Line numbers that carry an opt-out marker with a reason."""
    marked = set()
    for line, comment in sc.comments:
        m = OPT_OUT_RE.search(comment)
        if m and m.group(1).strip():
            marked.add(line)
    return marked


def last_code_line(buf):
    """Number of the last line of the statement that is not blank."""
    return next((line for line, text in reversed(buf) if text.strip()), buf[-1][0])


def scan_live(sc, start, end):
    """Scan each $(...) and backtick call in the literal text [start, end) as a frame."""
    at = start
    while at < end:
        sc.pos = at
        if sc.text.startswith("$(", at) and not sc.text.startswith("$((", at):
            sc.open_subst(at, 2)
        elif sc.text[at] == "`":
            sc.open_bt(at)
        at = max(sc.pos, at + 1)


def join_statements(lines):
    """Yield (buf, scanner, text, bodies) per statement. The shared iter_statements ends a
    statement at a heredoc even inside an open "$(", so the closing )" is then read as new
    code. Here each body is swapped for blank lines and the joining goes on. A line that ends
    in |, |&, && or || goes on too. bodies holds (delimiter, lines) for each heredoc."""
    i = 0
    while i < len(lines):
        buf = []
        bodies = []
        joined = 0
        read_to = 0  # last line whose heredocs are handled
        while i < len(lines):
            buf.append(lines[i])
            i += 1
            joined += 1
            sc, text = shell.scan_lines(buf)
            if not sc.cont:
                last = buf[-1][0]
                for delim in new_delimiters(sc, read_to):
                    end = next((j for j in range(i, len(lines)) if lines[j][1].strip() == delim),
                               None)
                    if end is None:
                        continue
                    bodies.append((delim, lines[i:end]))
                    buf += [(lineno, "") for lineno, _ in lines[i:end + 1]]
                    i = end + 1
                read_to = last
                if sc.balanced and not ends_open(sc):
                    break
            if joined >= shell.MAX_JOIN:
                break
        yield buf, sc, text, bodies


def ends_open(sc):
    """True when the code so far ends in |, |&, && or ||, so the next line belongs to it."""
    ops = []
    for item in reversed(sc.frames[0].items):
        if not isinstance(item, shell.Op):
            break
        if item.text != "\n":
            ops.append(item.text)
    ops.reverse()
    return bool(ops) and (ops[-1] in ("|", "||", "&&") or ops[-2:] == ["|", "&"])


def arith_command_spans(sc):
    """(start, end) of each (( ... )) command, where << is a shift. The scanner reads one as
    two nested subshells. One that ends in ") )" is two subshells."""
    spans = []
    for frame in sc.frames:
        start = frame.open_off
        if start < 1 or sc.text[start - 1:start + 1] != "((":
            continue
        depth = 0
        end = sc.n
        for at in range(start, sc.n):
            if sc.text[at] == "(":
                depth += 1
            elif sc.text[at] == ")":
                depth -= 1
                if depth == 0:
                    end = at
                    break
        if end == sc.n or sc.text[end + 1:end + 2] in ("", ")"):
            spans.append((start, end))
    return spans


def new_delimiters(sc, after):
    """Delimiters of the heredocs opened below line `after`."""
    found = []
    spans = arith_command_spans(sc)
    for frame in sc.frames:
        if any(start <= frame.open_off < end for start, end in spans):
            continue
        for item, target in zip(frame.items, frame.items[1:]):
            if (isinstance(item, shell.Redir) and item.op in ("<<", "<<-") and item.line > after
                    and isinstance(target, shell.Word)):
                found.append(target.text)
    return found


def heredoc_body_scan(bodies, text):
    """Scanner over the heredoc bodies that bash expands, or None."""
    live = []
    for delim, body_lines in bodies:
        # A quoted delimiter makes the body plain text.
        if re.search(r"<<-?\s*" + re.escape(delim) + r"(?![\w'\"\\])", text):
            live += body_lines
    if not live:
        return None
    body = shell.Scanner("", shell.make_line_of(live))
    body.text = HEREDOC_ESCAPE_RE.sub("  ", "\n".join(t for _, t in live))
    body.n = len(body.text)
    scan_live(body, 0, body.n)
    return body


def statement_hits(sc):
    hits = []
    # Not a copy: a $(...) scanned here can append nested arithmetic, visited in turn.
    for start, end in sc.arith:
        scan_live(sc, start, end)
    for frame in sc.frames:
        if frame.kind in ("dq", "sq"):
            continue  # message text; a $(...) inside it is its own frame
        for idx, item in enumerate(frame.items):
            if not isinstance(item, shell.Word) or not shell.is_command_position(frame, idx):
                if not behind_local_wrapper(frame, idx):
                    continue
            if item.text == FUNC and is_definition(frame, idx):
                continue
            if GIT_WORD_RE.match(item.text) and unpinned_worktree(call_words(frame, idx)):
                hits.append((item.line, "git-worktree-no-C"))
            elif item.text == FUNC and missing_repo_arg(call_words(frame, idx)):
                hits.append((item.line, "get_worktree_path-no-repo"))
    return hits


def line_hits(buf):
    """(hits, opted-out line numbers), each physical line scanned alone. For a statement the
    shared scanner lost track of."""
    found = []
    excused = set()
    for one in buf:
        alone, _text = shell.scan_lines([one])
        if marked_lines(alone):
            excused.add(one[0])
        else:
            found += statement_hits(alone)
    return found, excused


def is_shell(display, text):
    """Shell by name or shebang, or a sourced library that only names its shell in a
    shellcheck directive on line 1."""
    if shell.classify(display, text) == "shell":
        return True
    return SHELL_DIRECTIVE_RE.match(text) is not None


def main(argv):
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
    scanned = 0
    statements = 0
    hits = 0
    for base in range(0, len(fields) - 1, 2):
        display, path = fields[base:base + 2]
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if not is_shell(display, text):
            continue
        scanned += 1
        lines = shell.split_lines(text)
        by_line = dict(lines)
        for buf, sc, stmt, bodies in join_statements(lines):
            statements += 1
            # A marker that ends the statement covers all of it. Any other marker covers its
            # own line only, and so does one in a long statement with no end found, which can
            # hold unrelated code.
            excused = marked_lines(sc)
            if last_code_line(buf) in excused and (sc.balanced or len(buf) <= SHORT_JOIN):
                continue
            found = statement_hits(sc)
            if not sc.balanced:
                alone, alone_excused = line_hits(buf)
                found += alone
                excused |= alone_excused
            for line, kind in sorted({hit for hit in found if hit[0] not in excused}):
                print("%s:%d: %s: %s" % (display, line, kind, shell.statement_text(buf)))
                hits += 1
            body = heredoc_body_scan(bodies, stmt)
            if body is None:
                continue
            body_excused = marked_lines(body)
            for line, kind in sorted(h for h in statement_hits(body) if h[0] not in body_excused):
                print("%s:%d: %s: %s" % (
                    display, line, kind, shell.statement_text([(line, by_line[line])])))
                hits += 1
    if scanned == 0:
        print("no shell scripts to scan", file=sys.stderr)
        return 2
    if ns.stats:
        print("check-git-repo-root-arg: files=%d statements=%d hits=%d"
              % (scanned, statements, hits), file=sys.stderr)
    if hits:
        print(HINT, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
