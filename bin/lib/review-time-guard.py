#!/usr/bin/env python3
"""PreToolUse hook: keep a headless /pr-review inside its 1-hour limit.

Wired in .claude/settings.json. bin/pr-review-now turns it on by exporting
IBL5_REVIEW_START_EPOCH and IBL5_REVIEW_CUTOFF_SECS, so it does nothing in any
other session. It denies two things:

  1. A whole test suite, in the parent session and in every reviewer. CI already
     runs the suites on each PR. A named case, a filter or up to three test files
     may run.
  2. Every tool call of a reviewer (a sub-agent) past the cutoff. The reviewer
     then writes up what it has. The parent keeps its tools, because it still
     has to score and post the findings.

Every unreadable input fails open (the call proceeds).

Modes:
  (no flag)        read hook JSON on stdin; exit 2 denies the call
  --classify FILE  print <id><TAB><suite|ok> per {"id", "command"} JSON line

Must run on Python 3.9 (/usr/bin/python3 on the Mac). Exercised by
bin/test-review-time-guard.
"""

import importlib.util
import json
import os
import re
import sys
import time

START_VAR = "IBL5_REVIEW_START_EPOCH"
CUTOFF_VAR = "IBL5_REVIEW_CUTOFF_SECS"

SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{"}
SHELLS = {"bash", "sh", "zsh"}
RUNNERS = {"timeout", "gtimeout", "nice", "caffeinate", "command", "env", "time", "nohup", "exec"}
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
DURATION_RE = re.compile(r"^\d+(?:\.\d+)?[smhd]?$")
SUITE_SCRIPT_RE = re.compile(r"(?:^|/)test-[A-Za-z0-9_-]+$")
SUITE_NAME_IN_TEXT_RE = re.compile(r"(?:^|[\s/'\"=(])test-[a-z*]")
REDIRECT_RE = re.compile(r"^\d*(?:>>?|<)(.*)$", re.DOTALL)
MAX_TEST_FILES = 3  # more test files than this counts as a whole suite

SUITE_MESSAGE = (
    "review-time-guard: a review does not run whole test suites. CI runs them on "
    "this PR; read the result with `gh pr checks <N>`. To check one suspicion, run "
    "the changed script on a small input, or one test by name "
    "(`bin/test-x <case>`, `pytest path/test_x.py -k name`, `phpunit --filter name`)."
)
CUTOFF_MESSAGE = (
    "review-time-guard: review time is up (%d of %d minutes used), so no more tool "
    "calls will run. Write your final report now from what you already know, in the "
    "output format you were given. End it with one line, `Not checked: <what you "
    "did not get to>`."
)


def _load_shell_parser():
    """The command splitter in hand-pr-create-guard.py, so there is one parser."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hand-pr-create-guard.py")
    spec = importlib.util.spec_from_file_location("hand_pr_create_guard", path)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


def strip_runners(argv):
    """Drop shell keywords, assignments and wrappers such as `timeout 590`."""
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg in SHELL_KEYWORDS or ASSIGN_RE.match(arg):
            index += 1
        elif os.path.basename(arg) in RUNNERS:
            index += 1
            while index < len(argv) and (
                argv[index].startswith("-") or DURATION_RE.match(argv[index])
            ):
                index += 1
        else:
            break
    return argv[index:]


def drop_redirects(args):
    """Remove `> file` and `2>` tokens, which shlex leaves among the arguments."""
    kept = []
    skip_target = False
    for arg in args:
        match = REDIRECT_RE.match(arg)
        if skip_target:
            skip_target = False
        elif match:
            skip_target = not match.group(1)
        else:
            kept.append(arg)
    return kept


def is_whole_pytest(args):
    if any(a.startswith("-k") or a == "--version" or "::" in a for a in args):
        return False
    files = [a for a in args if a.endswith(".py")]
    return not files or len(files) > MAX_TEST_FILES or any("*" in a for a in files)


def is_whole_phpunit(args):
    return not any(
        a.startswith("--filter") or a.startswith("--version") or a.endswith(".php")
        for a in args
    )


def argv_runs_suite(argv, text, parser):
    argv = strip_runners(argv)
    if not argv:
        return False
    name = os.path.basename(argv[0])
    args = drop_redirects(argv[1:])
    if name in SHELLS:
        for index, arg in enumerate(args):
            if not arg.startswith("-"):
                return argv_runs_suite(args[index:], text, parser)
            if arg.startswith("--"):
                continue
            if "c" in arg:
                return index + 1 < len(args) and runs_suite(args[index + 1], parser)
            if "n" in arg:  # bash -n only checks syntax
                return False
        return False
    if name == "xargs":
        while args and (args[0].startswith("-") or args[0].isdigit() or args[0] == "{}"):
            args = args[1:]
        if len(args) == 1 and os.path.basename(args[0]) in SHELLS:
            return bool(SUITE_NAME_IN_TEXT_RE.search(text))  # `ls bin/test-* | xargs bash`
        return argv_runs_suite(args, text, parser)
    if SUITE_SCRIPT_RE.search(argv[0]):
        return not args  # an argument names one case (or is --help)
    if name == "run-shell-harnesses":
        return True
    if "$" in argv[0]:  # `for t in test-a test-b; do bin/$t; done`
        return bool(SUITE_NAME_IN_TEXT_RE.search(text))
    if name in ("pytest", "py.test"):
        return is_whole_pytest(args)
    if name.startswith("python") and args[:2] == ["-m", "pytest"]:
        return is_whole_pytest(args[2:])
    if name == "phpunit":
        return is_whole_phpunit(args)
    if name == "composer":
        words = [a for a in args if not a.startswith("-")]
        if words[:1] in (["run"], ["run-script"]):
            words = words[1:]
        return bool(words) and words[0].startswith("test") and is_whole_phpunit(args)
    return False


def runs_suite(command, parser):
    """True when any simple command in the shell text runs a whole test suite."""
    text = parser.strip_heredoc_bodies(command)
    for segment in parser.split_segments(text):
        parsed = parser.parse_segment(segment)
        if parsed and argv_runs_suite(parsed[1], text, parser):
            return True
    return False


def read_clock(env):
    """(start, cutoff) in seconds, or None when the guard is off."""
    start, cutoff = env.get(START_VAR, ""), env.get(CUTOFF_VAR, "")
    if not re.match(r"^[0-9]+$", start) or not re.match(r"^[0-9]+$", cutoff):
        return None
    if int(cutoff) <= 0:
        return None
    return int(start), int(cutoff)


def deny_reason(data, env, now):
    clock = read_clock(env)
    if clock is None or not isinstance(data, dict):
        return None
    start, cutoff = clock
    # Claude Code sets agent_id only on a sub-agent's tool calls.
    if data.get("agent_id") and now - start >= cutoff:
        return CUTOFF_MESSAGE % ((now - start) // 60, cutoff // 60)
    if data.get("tool_name") not in ("Bash", "Monitor"):
        return None
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if isinstance(command, str) and runs_suite(command, _load_shell_parser()):
        return SUITE_MESSAGE
    return None


def main():
    if sys.argv[1:2] == ["--classify"] and len(sys.argv) == 3:
        parser = _load_shell_parser()
        with open(sys.argv[2], encoding="utf-8") as handle:
            for raw in handle:
                if raw.strip():
                    line = json.loads(raw)
                    verdict = "suite" if runs_suite(line["command"], parser) else "ok"
                    print("%s\t%s" % (line["id"], verdict))
        return 0
    if len(sys.argv) > 1:
        sys.stderr.write("usage: review-time-guard.py [--classify FILE]\n")
        return 1
    try:
        reason = deny_reason(json.load(sys.stdin), os.environ, int(time.time()))
    except Exception:  # fail open: a guard bug must not block a review
        return 0
    if reason:
        sys.stderr.write(reason + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
