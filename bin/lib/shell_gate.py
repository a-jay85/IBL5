"""shell_gate: the shared command reader for the shell gates.

bin/lib/shell-words.py turns a script into a token stream through the pinned shfmt.
This module groups that stream into commands, so a gate asks "which commands run, and
what feeds them" and never reads shell text itself. It holds no parser of its own.

A gate loads it with bin/lib on sys.path. It is not a program: no exec bit, no main.
Runs on Python 3.9, the macOS system interpreter, with the standard library only.

It fails closed. A missing shfmt, an unknown node or an unknown keyword raises
GateError, and the gate exits 2. A script that does not parse sets Script.error.
"""

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

WALKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shell-words.py")
STDIN_REDIR_RE = re.compile(r"0?<")

MAX_JOBS = 4
BATCH_MIN = 50  # files that are worth one more walker process

HEREDOC_OPS = ("<<", "<<-")
CASE_ARM_OPS = (";;", ";&", ";;&", ";|")
LIST_END_OPS = (";", "&")
PIPE_OPS = ("|", "|&")
LOOP_WORDS = ("while", "until", "for", "select")
OPENERS = {"{": "brace", "(": "paren", "if": "if", "case": "case"}
OPENERS.update((word, "loop") for word in LOOP_WORDS)
CLOSERS = {"}": "brace", ")": "paren", "fi": "if", "esac": "case", "done": "loop"}


class GateError(Exception):
    """The gate cannot judge its input. Print the message and exit 2."""


class Word:
    """One shell word. value is decoded, raw is the source text."""

    def __init__(self, value, raw, line, dynamic):
        self.value = value
        self.raw = raw
        self.line = line
        self.dynamic = dynamic

    @property
    def end_line(self):
        return self.line + self.raw.count("\n")


class Unit:
    """One simple command or one compound command.

    kind      cmd subst procsubst paren brace loop if case func heredoc, or test for
              [[ ]], (( )) and let, which run no command of their own
    keyword   while, until or for on a loop (shfmt reports select as for), else ""
    parent    the enclosing Unit, or None. A substitution's parent is the command whose
              word holds it.
    region    its place in the parent: "cond" for the test of a loop or if, the word
              list of a for and the subject and patterns of a case; "redir" for a
              substitution in a compound command's own redirect; else "body"
    redirs    fd and operator of each redirect, such as "<", "0<&", "2>"
    piped_in  the operator before it is | or |&
    """

    def __init__(self, kind, line, parent, region, prev_op="", keyword=""):
        self.kind = kind
        self.keyword = keyword
        self.parent = parent
        self.region = region
        self.words = []
        self.assigns = []
        self.redirs = []
        self.line = line
        self.end_line = line
        self.prev_op = prev_op
        self.next_op = ""
        self.following = None
        self.list_start = line
        self.list_end = line
        self.last_in_parent = True
        self.slot = None  # a substitution's index among the command's words and assignments
        self._items = 0
        self._target = ""  # the redirect operator whose target word comes next
        self._value = False  # an assignment's value word comes next
        self._array = 0

    @property
    def piped_in(self):
        return self.prev_op in PIPE_OPS

    @property
    def in_last_word(self):
        """A substitution held by the last word or assignment of its command."""
        return (
            self.slot is not None
            and self.parent.kind == "cmd"
            and self.slot == self.parent._items - 1
        )


class Script:
    """The commands of one file. error is set when the file does not parse."""

    def __init__(self, path):
        self.path = path
        self.units = []
        self.comments = []  # (line, text)
        self.heredoc_words = []  # the delimiter Word of each heredoc
        self.error = None


class _Frame:
    """An open compound command, or the top of the file when unit is None."""

    def __init__(self, unit, region="body"):
        self.unit = unit
        self.region = region
        self.head = False  # in a for word list, a case subject or a case pattern
        self.func_kw = False
        self.coproc = False
        self.cur = None
        self.last = None
        self.restart()

    def restart(self):
        """Begin a new statement list, such as the body after `do`."""
        self.prev_op = ""
        self.prefix_line = None
        self.pending = []
        self.fresh = True


class _Grouper:
    def __init__(self, script):
        self.script = script
        self.stack = [_Frame(None)]

    @property
    def top(self):
        return self.stack[-1]

    def bad(self, what, line):
        raise GateError(f"{what} at {self.script.path}:{line}")

    def start(self, kind, line, keyword=""):
        """Open a Unit as the current command of the top frame."""
        frame = self.top
        if frame.cur is not None:
            self.bad(f"unexpected {keyword or kind}", line)
        unit = Unit(kind, line, frame.unit, frame.region, frame.prev_op, keyword)
        if frame.last is not None:
            frame.last.last_in_parent = False
            if not frame.fresh:
                frame.last.following = unit
        frame.last, frame.cur, frame.fresh = unit, unit, False
        frame.pending.append(unit)
        self.script.units.append(unit)
        return unit

    def command(self, line):
        return self.top.cur or self.start("cmd", line)

    def finish_list(self):
        frame = self.top
        if frame.pending:
            first = min(unit.line for unit in frame.pending)
            if frame.prefix_line is not None:
                first = min(first, frame.prefix_line)
            last = max(unit.end_line for unit in frame.pending)
            for unit in frame.pending:
                unit.list_start, unit.list_end = first, last
        frame.pending = []
        frame.prefix_line = None
        frame.cur = None

    def section(self, region, head=False):
        self.finish_list()
        self.top.restart()
        self.top.region = region
        self.top.head = head

    def close(self, kind, line):
        self.finish_list()
        unit = self.top.unit
        if len(self.stack) == 1 or unit.kind != kind:
            self.bad(f"unbalanced {kind}", line)
        unit.end_line = max(unit.end_line, line)
        self.stack.pop()

    def make_function(self):
        """The current command was a function name. Its body comes next."""
        frame = self.top
        frame.func_kw = False
        frame.cur.kind = "func"
        self.stack.append(_Frame(frame.cur))

    # -- one method per token kind

    def word(self, tok):
        word = Word(tok["value"], tok["raw"], tok["line"], tok["dyn"])
        frame = self.top
        if frame.head:
            frame.unit.words.append(word)
            return
        if frame.unit is not None and frame.unit.kind == "test":
            return
        unit = self.command(word.line)
        unit.end_line = max(unit.end_line, word.end_line)
        if unit._target:
            if unit._target.lstrip("0123456789") in HEREDOC_OPS:
                self.script.heredoc_words.append(word)
            unit._target = ""
        elif unit._value:
            unit._value = False
        elif unit._array:
            pass
        elif unit.kind == "cmd":
            unit.words.append(word)
            unit._items += 1
        else:
            self.bad("unexpected word", word.line)

    def assign(self, tok):
        unit = self.command(tok["line"])
        unit.end_line = max(unit.end_line, tok["line"])
        unit.assigns.append(tok["value"])
        unit._items += 1
        unit._value = tok["raw"] == "1"

    def array(self, tok, step):
        unit = self.command(tok["line"])
        unit.end_line = max(unit.end_line, tok["line"])
        unit._array += step

    def redir(self, tok):
        unit = self.command(tok["line"])
        unit.end_line = max(unit.end_line, tok["line"])
        unit.redirs.append(tok["value"])
        unit._target = tok["value"]

    def prefix(self, line):
        if self.top.prefix_line is None:
            self.top.prefix_line = line

    def op(self, tok):
        value, line = tok["value"], tok["line"]
        if value == "!":
            self.prefix(line)
            return
        if value in CASE_ARM_OPS:
            if self.top.unit is None or self.top.unit.kind != "case":
                self.bad(f"unexpected {value}", line)
            self.section("cond", head=True)
            return
        while self.top.unit is not None and self.top.unit.kind == "func":
            self.close("func", max(line, self.top.cur.end_line if self.top.cur else line))
        frame = self.top
        if frame.cur is not None:
            frame.cur.next_op = value
            frame.cur = None
        frame.func_kw = frame.coproc = False
        if value in LIST_END_OPS:
            self.finish_list()
        frame.prev_op = value

    def subst_open(self, tok):
        value, line = tok["value"], tok["line"]
        kind = "procsubst" if value[0] in "<>" else "subst"
        frame = self.top
        slot = None
        if frame.unit is not None and (frame.head or frame.unit.kind == "test"):
            holder, region = frame.unit, "cond"
        else:
            holder, region = self.command(line), "body"
            if holder.kind == "cmd":
                if not holder._target:
                    held = holder._value or holder._array
                    slot = holder._items - 1 if held else holder._items
            elif holder.kind != "test":
                region = "redir"
        unit = Unit(kind, line, holder, region)
        unit.slot = slot
        self.script.units.append(unit)
        self.stack.append(_Frame(unit))

    def subst_close(self, tok):
        unit = self.top.unit
        if unit is None or unit.kind not in ("subst", "procsubst"):
            self.bad("unbalanced substitution", tok["line"])
        self.close(unit.kind, tok["line"])
        unit.list_end = unit.end_line
        unit.parent.end_line = max(unit.parent.end_line, tok["line"])

    def kw(self, tok, after):
        value, line = tok["value"], tok["line"]
        frame = self.top
        kind = frame.unit.kind if frame.unit is not None else ""
        if kind == "test":  # test operators and grouping run nothing
            if value == "]]":
                self.close("test", line)
            return
        if value in ("time", "function", "coproc"):
            self.prefix(line)
            frame.func_kw = frame.func_kw or value == "function"
            frame.coproc = frame.coproc or value == "coproc"
        elif value in ("let", "(("):
            self.start("test", line)
        elif value == "))":
            if frame.cur is None:
                self.bad("unbalanced ))", line)
            frame.cur.end_line = line
        elif value == "[[":
            self.stack.append(_Frame(self.start("test", line)))
        elif value == "(" and frame.cur is not None and after == ("kw", ")"):
            self.make_function()
        elif value == ")" and kind == "func" and frame.cur is None:
            pass  # the second paren of `name()`
        elif value in OPENERS:
            self.open(value, line)
        elif value == "in" and kind in ("loop", "case"):
            if kind == "case":
                self.section("cond", head=True)
        elif value == "pat)" and kind == "case":
            self.section("body")
        elif value == "do" and kind == "loop":
            self.section("body")
        elif value in ("then", "else") and kind == "if":
            self.section("body")
        elif value == "elif" and kind == "if":
            self.section("cond")
        elif value in CLOSERS:
            self.close(CLOSERS[value], line)
        else:
            self.bad(f"unhandled keyword {value}", line)

    def open(self, value, line):
        frame = self.top
        if frame.cur is not None and frame.func_kw:
            self.make_function()  # `function name {`, with no parens
        elif frame.cur is not None and frame.coproc:
            # `coproc NAME {`: the word was the coprocess name, not a command.
            self.script.units.remove(frame.cur)
            frame.pending.remove(frame.cur)
            frame.cur = frame.last = None
        kind = OPENERS[value]
        unit = self.start(kind, line, value if kind == "loop" else "")
        inner = _Frame(unit, "cond" if kind in ("loop", "if", "case") else "body")
        inner.head = kind == "case" or value in ("for", "select")
        self.stack.append(inner)

    def heredoc_open(self, line):
        unit = Unit("heredoc", line, self.top.unit, "body")
        self.script.units.append(unit)
        self.stack.append(_Frame(unit))

    def feed(self, tok, after):
        rec = tok["rec"]
        if rec == "word":
            self.word(tok)
        elif rec == "op":
            self.op(tok)
        elif rec == "kw":
            self.kw(tok, after)
        elif rec == "assign":
            self.assign(tok)
        elif rec == "arr_open":
            self.array(tok, 1)
        elif rec == "arr_close":
            self.array(tok, -1)
        elif rec == "redir":
            self.redir(tok)
        elif rec == "subst_open":
            self.subst_open(tok)
        elif rec == "subst_close":
            self.subst_close(tok)
        elif rec == "comment":
            self.script.comments.append((tok["line"], tok["value"]))
        elif rec == "hdoc_open":
            self.heredoc_open(tok["line"])
        elif rec == "hdoc_close":
            self.close("heredoc", tok["line"])
        elif rec == "hdoc_unparsed":
            pass  # prose: a body that is not shell runs no command
        else:
            self.bad(f"unhandled record {rec}", tok.get("line", 0))

    def finish(self):
        self.finish_list()
        if len(self.stack) != 1:
            self.bad(f"unclosed {self.top.unit.kind}", self.top.unit.line)


def _group(path, toks):
    script = Script(path)
    grouper = _Grouper(script)
    for i, tok in enumerate(toks):
        if tok["rec"] == "parse_error":
            script.error = tok["msg"] or "parse error"
            return script
        nxt = toks[i + 1] if i + 1 < len(toks) else {}
        grouper.feed(tok, (nxt.get("rec"), nxt.get("value")))
    grouper.finish()
    return script


def _read_batch(paths, heredocs):
    argv = [
        sys.executable, "-I", WALKER, "--view=tokens", "--format=json",
        f"--heredocs={heredocs}", "--parse-errors=record", "--",
    ]
    done = subprocess.run(argv + paths, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0:
        why = done.stderr.decode("utf-8", "replace").strip()
        raise GateError(why or f"shell-words.py exited {done.returncode}")
    scripts = []
    toks = []
    ended = False
    # Split on newline only: a word may hold U+2028, which splitlines() cuts at.
    for row in done.stdout.decode("utf-8", "replace").split("\n"):
        tok = json.loads(row) if row else {"rec": ""}
        if tok["rec"] == "file":
            toks = []
        elif tok["rec"] == "end_file":
            scripts.append(_group(tok["file"], toks))
        elif tok["rec"] == "end":
            ended = True
        elif tok["rec"]:
            toks.append(tok)
    if not ended or len(scripts) != len(paths):
        raise GateError(f"shell-words.py returned {len(scripts)} of {len(paths)} files")
    return scripts


def read_scripts(paths, heredocs="skip"):
    """Parse every path. Returns one Script per path, in order.

    A long list goes to a few walker processes at once, because the walker decodes on
    one core and the whole tree is over 500 files.
    """
    paths = list(paths)
    if not paths:
        return []
    jobs = min(MAX_JOBS, os.cpu_count() or 1, -(-len(paths) // BATCH_MIN))
    batches = [paths[i::jobs] for i in range(jobs)]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        parts = list(pool.map(lambda batch: _read_batch(batch, heredocs), batches))
    scripts = [None] * len(paths)
    for i, part in enumerate(parts):
        scripts[i::jobs] = part
    return scripts


def stdin_fed(unit):
    """The unit's stdin comes from its own pipe or redirect."""
    return unit.piped_in or any(STDIN_REDIR_RE.match(op) for op in unit.redirs)


def commands(script):
    """Every simple command, at any depth, in source order."""
    return (unit for unit in script.units if unit.kind == "cmd")


def outer_statement(unit):
    """The command whose words hold this one, climbing out of $( ) and backticks only."""
    while unit.parent is not None and unit.parent.kind == "subst":
        unit = unit.parent.parent
    return unit
