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
     has to score and post the findings. The deny also creates the file named by
     PRF_CUT_SHORT_FLAG, which makes bin/lib/post-review-findings.sh mark the
     review degraded, so a review that was cut short never clears a PR.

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
CUT_SHORT_VAR = "PRF_CUT_SHORT_FLAG"
# The parent launches its scorer with this description, after every reviewer has reported
# (.claude/skills/pr-review/SKILL.md Step 4). From then on the cutoff has no one to stop.
SCORER_DESCRIPTION = "Score findings"
# `TCP_ONLY=gateOC bin/test-check-plan` picks one group of cases.
SELECTOR_VAR_RE = re.compile(r"(?:^|_)(?:ONLY|CASES?|TESTS?|FILTER|GROUP)$")
# Words after a JS test command that name everything, not one case.
WHOLE_TREE_WORDS = {".", "test", "tests", "src", "e2e"}
PROCESS_SUBSTITUTION_RE = re.compile(r"[<>]\(([^()]*)\)")

SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{"}
SHELLS = {"bash", "sh", "zsh"}
# Each wrapper with its options that take a separate value.
RUNNERS = {
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "gtimeout": {"-s", "-k", "--signal", "--kill-after"},
    "nice": {"-n"},
    "caffeinate": {"-t", "-w"},
    "env": {"-u", "-C", "-S", "--unset", "--chdir"},
    "command": set(),
    "time": set(),
    "nohup": set(),
    "exec": {"-a"},
}
XARGS_VALUE_OPTS = {"-I", "-J", "-L", "-n", "-P", "-R", "-S", "-s", "-d", "-a", "-E"}
PYTEST_VALUE_OPTS = {
    "-p", "-c", "-n", "-m", "-o", "-r", "-W", "--ignore", "--deselect", "--rootdir",
    "--tb", "--maxfail", "--durations", "--basetemp", "--junitxml", "--confcutdir",
    "--timeout", "--log-level", "--log-cli-level", "--color", "--dist", "--capture", "--cov",
}
PHPUNIT_VALUE_OPTS = {
    "-c", "-d", "-p", "--bootstrap", "--configuration", "--testsuite", "--group",
    "--exclude-group", "--processes", "--runner", "--log-junit", "--cache-directory",
    "--colors", "--order-by", "--random-order-seed",
}
JS_VALUE_OPTS = {
    "--prefix", "--cwd", "-C", "-w", "--workspace", "-c", "--config", "--project",
    "--workers", "--reporter", "-j", "--timeout", "--retries", "-p", "--package",
    # playwright test
    "--max-failures", "--shard", "--trace", "--repeat-each", "--output", "--global-timeout",
    "--grep-invert", "-G", "--tsconfig", "--ui-host", "--ui-port", "--update-source-method",
    "--only-changed", "--test-list", "--test-list-invert", "--add-reporter", "--browser",
    "--last-failed-file", "--run-agents",
    # vitest and jest
    "--environment", "--pool", "--maxWorkers", "--minWorkers", "--testTimeout",
    "--hookTimeout", "--teardownTimeout", "--bail", "--retry", "--outputFile", "--root",
    "-r", "--dir", "--mode", "--max-concurrency", "--maxConcurrency", "--exclude",
    "--attachmentsDir", "--changed", "--configLoader", "--diff", "--execArgv", "--repeats",
    "--fsModuleCachePath", "--sequence", "--slowTestThreshold", "--tagsFilter",
    "--vmMemoryLimit",
    # bun test
    "--rerun-each", "--preload", "--coverage-reporter", "--coverage-dir", "--reporter-outfile",
}
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
VARIABLE_RE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
HEREDOC_RE = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1.*?\n[ \t]*\2(?=\n|\Z)", re.S)
QUOTED_OR_COMMENT_RE = re.compile(
    r"\\.|'[^']*'|\"(?:\\.|[^\"\\])*\"|(?:(?<=\s)|\A)#[^\n]*", re.S
)
ARG_COUNT_TEST_RE = re.compile(r"^(?:if|while|\[\[?) [^\n]*\$#", re.M)
FUNCTION_BODY_RE = re.compile(
    r"^([ \t]*)(?:function[ \t]+)?[\w-]+[ \t]*\(\)[ \t]*[{(](?:[^\n]*[})][ \t]*$|.*?\n\1[})])",
    re.S | re.M,
)
# A line that starts by reading $1, $#, $@ or $*: a test, a case, a loop, an
# assignment, or `main "$@"`.
TOP_LEVEL_ARG_RE = re.compile(
    r"^[ \t]*(?:(?:if|elif|while)[ \t]+)?(?:"
    r"(?:\[\[?|\(\()[ \t]*(?:![ \t]*)?(?:-[nz][ \t]+)?\"?\$(?:\{?1\b|\#)"
    r"|case[ \t]+\"?\$\{?1\b"
    r"|for[ \t]+\w+[ \t]+in[ \t]+\"?\$[@*]"
    r"|\w+=\(?\"?\$(?:\{?1\b|\{?[@*])"
    r"|main[ \t]+\"?\$@"
    r")[^\n]*",
    re.M,
)
# `[ "${1:-}" = "--plan-refs" ]`: the script knows this one flag and no case names.
FLAG_TEST_RE = re.compile(r"\$\{?1(?::-)?\}?\"?[ \t]+(==?|!=)[ \t]+\"?(--?[\w-]+)")
TEST_FILE_RE = re.compile(r"\.(?:spec|test)\.[cm]?[jt]sx?(?::\d+)?$")
SUITE_SCRIPT_RE = re.compile(r"(?:^|/)test-[A-Za-z0-9_-]+$")
SUITE_NAME_IN_TEXT_RE = re.compile(r"(?:^|[\s/'\"=(])test-[a-z*]")
REDIRECT_RE = re.compile(r"^\d*(?:>>?|<)(.*)$", re.DOTALL)
REPO_RUNNERS = {"test", "e2e-wt", "e2e-local", "db-test-up", "visual-regression", "mutation-diff"}
# The engine/Makefile targets that run every Go test or a whole mutation pass.
MAKE_SUITE_TARGETS = {"test", "cover", "mutation", "mutation-diff"}
MAKE_VALUE_OPTS = {
    "-C", "-f", "-I", "-o", "-W", "--directory", "--file", "--makefile", "--include-dir",
    "--old-file", "--assume-old", "--new-file", "--assume-new", "--what-if", "--eval",
}
# -n, -q, -t, -h and -v, alone or after flags that take no value (`make -sn test`).
MAKE_NO_RUN_RE = re.compile(r"-[bBdeikLmprRsSw]*[nqthv]")
SYSTEM_BIN_DIRS = {"/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"}
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAX_TEST_FILES = 3  # more test files than this counts as a whole suite

SUITE_MESSAGE = (
    "review-time-guard: a review does not run whole test suites. CI runs them on "
    "this PR; read the result with `gh pr checks <N>`. To check one suspicion, run "
    "the changed script on a small input, or one test by name "
        "(`bin/test-x <case>` when that script takes a case, `pytest path/test_x.py -k name`, `phpunit --filter name`, "
    "`go test ./internal/x -run Name`)."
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


def skip_options(args, value_opts):
    """Drop leading options, with the value of each option that takes one."""
    index = 0
    while index < len(args) and args[index].startswith("-") and args[index] != "-":
        if args[index] == "--":
            return args[index + 1:]
        index += 2 if args[index] in value_opts else 1
    return args[index:]


def operands(args, value_opts):
    """The arguments that are neither options nor the value of an option."""
    kept = []
    index = 0
    while index < len(args):
        if args[index].startswith("-"):
            index += 2 if args[index] in value_opts else 1
        else:
            kept.append(args[index])
            index += 1
    return kept


def has_option(args, *names):
    return any(a == n or a.startswith(n + "=") for a in args for n in names)


def strip_runners(argv):
    """Drop shell keywords, assignments and wrappers such as `timeout -k 5 590`."""
    while argv:
        name = os.path.basename(argv[0])
        if argv[0] in SHELL_KEYWORDS or ASSIGN_RE.match(argv[0]):
            argv = argv[1:]
        elif name == "command" and argv[1:2] in (["-v"], ["-V"]):
            return []  # a lookup, which runs nothing
        elif name in RUNNERS:
            argv = skip_options(argv[1:], RUNNERS[name])
            if name in ("timeout", "gtimeout") and argv:
                argv = argv[1:]  # the duration
        else:
            break
    return argv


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


def names_few_files(files, suffixes):
    """True for one to three named test files, and no glob."""
    return (
        0 < len(files) <= MAX_TEST_FILES
        and all(f.endswith(suffixes) for f in files)
        and not any("*" in f for f in files)
    )


def is_whole_pytest(args):
    if has_option(args, "--version", "--help", "-h", "--collect-only", "--co", "--fixtures"):
        return False
    if any(re.match(r"-[qvsxl]*k", a) for a in args):  # -k, -qk
        return False
    targets = operands(args, PYTEST_VALUE_OPTS)
    if targets and all("::" in t for t in targets):
        return False
    return not names_few_files([t.split("::")[0] for t in targets], (".py",))


def is_whole_phpunit(args):
    if has_option(args, "--filter", "--version", "--help", "-h", "--list-tests", "--list-suites"):
        return False
    return not names_few_files(operands(args, PHPUNIT_VALUE_OPTS), (".php",))


def names_a_directory(word):
    """`tests/e2e` is a folder of tests with or without the last slash, not a name filter."""
    if word.endswith("/") or os.path.basename(os.path.normpath(word)) in WHOLE_TREE_WORDS:
        return True
    return any(
        os.path.isdir(os.path.join(base, word))
        for base in (os.getcwd(), REPO_ROOT, os.path.join(REPO_ROOT, "ibl5"))
    )


def is_whole_js(argv):
    """argv after a bun, bunx, npm or npx: a test run with no filter and no named file."""
    words = operands(argv, JS_VALUE_OPTS)
    while words[:1] in (["run"], ["exec"], ["x"]):
        words = words[1:]
    if not words:
        return False
    tool = os.path.basename(words[0])
    if tool == "playwright":
        if words[1:2] != ["test"]:
            return False
        files = words[2:]
    elif tool.startswith("test") or tool in ("vitest", "jest"):
        files = words[2:] if words[1:2] == ["run"] else words[1:]
    else:
        return False
    if has_option(argv, "-g", "--grep", "-t", "--test-name-pattern", "--testNamePattern", "--list", "--help", "--version"):
        return False
    if any(
        not TEST_FILE_RE.search(f) and not re.search(r"[*$]", f) and not names_a_directory(f)
        for f in files
    ):
        return False  # `vitest run trade` runs only the files with that name
    files = [f for f in files if TEST_FILE_RE.search(f) or "*" in f]
    return not files or len(files) > MAX_TEST_FILES or any("*" in f for f in files)


def is_whole_go_test(args):
    if has_option(args, "-run", "--run", "-list"):
        return False
    return any("..." in a for a in args)


def blank_quoted(match):
    """Keep double-quoted text, minus the single-quoted programs in a "$(awk '...')"."""
    text = match.group(0)
    if text[0] == '"':
        return re.sub(r"'[^']*'", "''", text) if "$(" in text else text
    return text if text[0] == "\\" else "''" if text[0] == "'" else ""


def argument_reads(script):
    """The top-level lines of a shell script that read its own arguments.

    Stub scripts in here-documents and quotes, comments and function bodies all have
    arguments of their own, so those go first."""
    script = HEREDOC_RE.sub("\n", script)
    counts = [m.group(0) for m in ARG_COUNT_TEST_RE.finditer(script)]
    script = QUOTED_OR_COMMENT_RE.sub(blank_quoted, script)
    script = FUNCTION_BODY_RE.sub("", script)
    # Nested quotes can hide a `$#` test from the two steps above, so add those back.
    return counts + [m.group(0) for m in TOP_LEVEL_ARG_RE.finditer(script)]


def arg_in_script(arg, script):
    """A case name appears as a whole word, `_` aside. A flag appears quoted or as a
    `case` arm, which keeps the `-v` of `command -v` from counting."""
    if arg.startswith("-"):
        flag = re.escape(arg.split("=", 1)[0])
        return bool(re.search(r"(?:[\"'|(]|^[ \t]*)%s(?:[\"'|)=]|$)" % flag, script, re.M))
    return len(arg) > 1 and bool(
        re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(arg), script)
    )


def names_a_case(script, args):
    """True when one of the arguments picks out part of this test script.

    The script has to read its arguments, and the text of the script has to contain
    the one given. A script that only looks for a flag takes only that flag."""
    reads = argument_reads(script)
    script = re.sub(r"^[ \t]*#.*$", "", script, flags=re.M)
    if not reads:
        return False
    if any("$" in arg or "*" in arg for arg in args):  # unknown until it runs
        return True
    if all(FLAG_TEST_RE.search(line) for line in reads):
        flags = [f for line in reads for op, f in FLAG_TEST_RE.findall(line) if op != "!="]
        return any(arg in flags for arg in args)
    return any(arg_in_script(arg, script) for arg in args)


def picks_one_case(path, args):
    """names_a_case for the script at `path`. The copy next to this file answers for a
    path that cannot be read. An unknown script gets the benefit of the doubt."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for candidate in (path, os.path.join(here, os.path.basename(path))):
        try:
            with open(candidate, encoding="utf-8", errors="replace") as handle:
                return names_a_case(handle.read(), args)
        except OSError:
            continue
    return True


def variable_values(name, text, depth=3):
    """The text a shell variable can stand for: its assignments and `for` lists.
    A variable filled by `read` or `mapfile` can hold anything the command names."""
    if re.search(r"\b(?:read|mapfile|readarray)\b[^;\n]*\b%s\b" % name, text):
        return text
    found = re.findall(r"\bfor\s+%s\s+in\s+([^;\n]*)" % name, text)
    found += re.findall(r"(?:^|[\s;(&|])%s\+?=(\([^)]*\)|\$\([^)]*\)|\"[^\"]*\"|'[^']*'|[^\s;&|]*)" % name, text)
    values = " ".join(found)
    if depth:
        for inner in VARIABLE_RE.findall(values):
            if inner != name:
                values += " " + variable_values(inner, text, depth - 1)
    return values


def repo_runner_runs_suite(name, args):
    """bin/test and the scripts it hands off to."""
    if has_option(args, "--help", "-h", "--dry-run", "-n", "--no-run"):
        return False
    if name in ("db-test-up", "mutation-diff"):
        return True  # neither takes a filter
    if name == "test":
        kind, args = (args[0], args[1:]) if args[:1] and not args[0].startswith("-") else ("unit", args)
        if kind != "e2e":
            return kind == "db" or is_whole_phpunit([a for a in args if a != "--"])
    if name == "e2e-wt":
        args = args[1:]  # the worktree name
    return is_whole_js(["playwright", "test"] + args)


def is_whole_make(args):
    """A make call that builds one of the suite targets. `make -n` only prints."""
    if any(MAKE_NO_RUN_RE.match(a) for a in args):
        return False
    if has_option(args, "--dry-run", "--just-print", "--recon", "--question", "--touch", "--help", "--version"):
        return False
    return any(t in MAKE_SUITE_TARGETS for t in operands(args, MAKE_VALUE_OPTS))


def is_whole_infection(args):
    """Infection runs the whole PHPUnit suite first, so only a --filter narrows it."""
    if args[:1] in (["describe"], ["list"], ["help"]):
        return False
    return not has_option(args, "--filter", "--help", "-h", "--version", "-V")


def reads_variable(path, names):
    """True when the test script at `path` reads one of these variables."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            found = VARIABLE_RE.findall(handle.read())
    except OSError:
        return bool(names)
    return any(name in found for name in names)


def argv_runs_suite(argv, text, parser):
    argv = strip_runners(argv)
    if not argv:
        return False
    program = argv[0]
    name = os.path.basename(program)
    args = drop_redirects(argv[1:])
    if name in SHELLS:
        while args and args[0].startswith("-"):
            flag, args = args[0], args[1:]
            if flag.startswith("--"):
                continue
            if "c" in flag:
                return bool(args) and runs_suite(args[0], parser)
            if "n" in flag:  # bash -n only checks syntax
                return False
            if flag.endswith(("o", "O")):  # bash -euo pipefail
                args = args[1:]
        return argv_runs_suite(args, text, parser)
    if name in ("xargs", "find"):
        if name == "xargs":
            inner = skip_options(args, XARGS_VALUE_OPTS)
        else:
            starts = [i for i, a in enumerate(args) if a in ("-exec", "-execdir", "-ok")]
            inner = args[starts[0] + 1:] if starts else []
        inner = strip_runners([a for a in inner if a not in (";", "+")])
        words = [a for a in inner[1:] if not a.startswith("-")]
        if "-n" in inner[1:]:  # `xargs bash -n` only checks syntax
            return False
        if inner and (inner[0] == "{}" or os.path.basename(inner[0]) in SHELLS and words in ([], ["{}"])):
            return bool(SUITE_NAME_IN_TEXT_RE.search(text))  # `ls bin/test-* | xargs bash`
        if inner and os.path.basename(inner[0]) in SHELLS and SUITE_NAME_IN_TEXT_RE.search(text):
            inner = [a.replace("{}", "bin/test-x") for a in inner]  # xargs sh -c "bash {}"
        return argv_runs_suite(inner, text, parser)
    if SUITE_SCRIPT_RE.search(program):
        return not args or not picks_one_case(program, args)
    if name == "run-shell-harnesses":
        return not has_option(args, "--check-coverage", "--help", "-h", "--shard-union")
    # `/usr/bin/test -f x` is the system's file check, not the repo's bin/test.
    if name in REPO_RUNNERS and "/" in program and os.path.dirname(program) not in SYSTEM_BIN_DIRS:
        return repo_runner_runs_suite(name, args)
    # Only the last part counts: `$W/vendor/bin/phpunit` is still phpunit.
    variables = VARIABLE_RE.findall(name)
    if variables:  # `for t in test-a test-b; do bin/$t; done`
        return any(SUITE_NAME_IN_TEXT_RE.search(" " + variable_values(v, text)) for v in variables)
    if name in ("pytest", "py.test"):
        return is_whole_pytest(args)
    if name.startswith("python"):
        rest = skip_options(args, {"-W", "-X"}) if args[:1] != ["-m"] else args
        module = args.index("-m") if "-m" in args else -1
        if module >= 0 and args[module + 1:module + 2] == ["pytest"] and (
            rest is args or len(rest) <= len(args) - module - 1
        ):
            return is_whole_pytest(args[module + 2:])
        return False
    if name == "uv":  # uv run pytest
        words = skip_options(args, set())
        return words[:1] == ["run"] and argv_runs_suite(
            skip_options(words[1:], {"--with", "-p", "--python", "--project"}), text, parser
        )
    if name == "php":
        return argv_runs_suite(skip_options(args, {"-d", "-c"}), text, parser)
    if name in ("phpunit", "paratest", "paratest.php"):
        return is_whole_phpunit(args)
    if name == "composer":
        words = [a for a in args if not a.startswith("-")]
        if words[:1] in (["run"], ["run-script"], ["exec"]):
            words = words[1:]
        if words[:1] in (["phpunit"], ["paratest"]) or (words and words[0].startswith("test")):
            extra = args[args.index(words[0]) + 1:]
            return is_whole_phpunit([a for a in extra if a != "--"])
        return False
    if name in ("bun", "bunx", "npm", "npx"):
        return is_whole_js(args)
    if name == "playwright":
        return is_whole_js(["playwright"] + args)
    if name in ("make", "gmake"):
        return is_whole_make(args)
    if name == "infection":
        return is_whole_infection(args)
    if name == "go":
        return args[:1] == ["test"] and is_whole_go_test(args[1:])
    return False


def runs_suite(command, parser, cwd=None):
    """True when any simple command in the shell text runs a whole test suite."""
    cwd = cwd or os.getcwd()
    assigned = {}
    exported = set()

    def expand(word):
        return re.sub(r"\$\{?(\w+)\}?", lambda m: assigned.get(m.group(1), m.group(0)), word)

    text = parser.strip_heredoc_bodies(command)
    inner = PROCESS_SUBSTITUTION_RE.findall(text)  # `diff <(one) two`: not a separator
    outer = PROCESS_SUBSTITUTION_RE.sub("/dev/fd/63", text)
    for part in [outer] + inner:
        for segment in parser.split_segments(part):
            parsed = parser.parse_segment(segment)
            if parsed and not parsed[1]:
                assigned.update(parsed[0])
            if not parsed:
                continue
            if parsed[1][:1] == ["export"]:
                exported.update(a.split("=", 1)[0] for a in parsed[1][1:])
            argv = strip_runners(parsed[1])
            if argv[:1] == ["cd"] and len(argv) > 1:
                cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(expand(argv[1]))))
                continue
            # Name a test script by its full path, so its own tree answers for its cases.
            argv = [
                os.path.join(cwd, expand(a))
                if SUITE_SCRIPT_RE.search(a) and os.path.isfile(os.path.join(cwd, expand(a)))
                else a
                for a in argv
            ]
            selectors = [n for n in exported.union(parsed[0]) if SELECTOR_VAR_RE.search(n)]
            script = argv[1:2] if os.path.basename(argv[0] if argv else "") in SHELLS else argv[:1]
            if script and SUITE_SCRIPT_RE.search(script[0]) and reads_variable(script[0], selectors):
                continue
            if argv_runs_suite(argv, text, parser):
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


def touch_flag(env, suffix=""):
    path = env.get(CUT_SHORT_VAR, "")
    if path:
        try:
            with open(path + suffix, "a", encoding="utf-8"):
                pass
        except OSError as exc:
            sys.stderr.write("review-time-guard: flag not written (%s)\n" % exc)


def scoring_started(env):
    path = env.get(CUT_SHORT_VAR, "")
    return bool(path) and os.path.exists(path + ".scoring")


def deny_reason(data, env, now):
    clock = read_clock(env)
    if clock is None or not isinstance(data, dict):
        return None
    start, cutoff = clock
    # Claude Code sets agent_id only on a sub-agent's tool calls.
    if data.get("agent_id") and now - start >= cutoff and not scoring_started(env):
        touch_flag(env)
        return CUTOFF_MESSAGE % ((now - start) // 60, cutoff // 60)
    tool_input = data.get("tool_input")
    if data.get("tool_name") in ("Agent", "Task") and not data.get("agent_id"):
        if isinstance(tool_input, dict) and tool_input.get("description") == SCORER_DESCRIPTION:
            touch_flag(env, ".scoring")
        return None
    if data.get("tool_name") not in ("Bash", "Monitor"):
        return None
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if isinstance(command, str) and runs_suite(command, _load_shell_parser(), data.get("cwd")):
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
