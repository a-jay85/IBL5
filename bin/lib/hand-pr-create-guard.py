#!/usr/bin/env python3
"""PreToolUse Bash hook: deny a hand-run PR create on a-jay85/IBL5.

Wired in .claude/settings.json. A hand-opened PR skips the post-plan run, so the
deny prints the bin/post-plan-now route. IBL5_HAND_PR_OK="<reason>" on the same
simple command allows one create and logs the reason in the git common dir.

Every unreadable or unparseable input fails open (the call proceeds).

Modes:
  (no flag)                  read hook JSON on stdin; exit 2 denies the call
  --classify-corpus FILE     print <id><TAB><verdict> per fixture line
  --scan-transcripts [DIR]   classify the PR creates found in transcripts

Must run on Python 3.9 (/usr/bin/python3 on the Mac). Exercised by
bin/test-hand-pr-create-guard.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time

CREATE_ARGV = (["create"], ["new"])  # gh pr new is gh's own alias
TARGET_REPO = "a-jay85/ibl5"
OVERRIDE_VAR = "IBL5_HAND_PR_OK"
MIN_REASON_LEN = 15
OVERRIDE_LOG_NAME = "ibl5-hand-pr-overrides.jsonl"
PULLS_PATH_RE = re.compile(r"^/?repos/([^/]+/[^/]+)/pulls$")
ROUTE_POST_PLAN = "(cd {wt} && bin/post-plan-now --auto)"
ROUTE_TEST_ONLY = "(cd {wt} && bin/post-plan-now --auto --allow-test-only)"
NAIVE_RE = re.compile(r"(?:^|[;&|(\n])\s*gh\s+pr\s+(?:create|new)\b")
# Each wrapper's options that take a separate value, as in `env -u NAME gh`.
WRAPPERS = {
    "command": (),
    "env": ("-u", "--unset", "-C", "--chdir"),
    "time": ("-o", "-f"),
    "nohup": (),
    "exec": ("-a",),
}

# A `<<<` here-string is not a heredoc, hence the lookarounds.
HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)(-?)\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
SEPARATORS = ";&|()\n`"
COMMENT_LEADERS = " \t\n;&|("
SCAN_MARKERS = ("pr create", "pr new", "/pulls")


class Verdict:
    """The classifier's answer for one Bash command."""

    def __init__(self, kind, cwd, segment="", reason=""):
        self.kind = kind  # allow / deny / override
        self.cwd = cwd
        self.segment = segment
        self.reason = reason
        self.reason_len = len(reason)


def strip_heredoc_bodies(command):
    """Drop heredoc bodies so text inside them is never read as a command."""
    kept = []
    pending = []  # (terminator, strip_tabs) pairs still waiting to close
    for line in command.split("\n"):
        if pending:
            word, strip_tabs = pending[0]
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate == word:
                pending.pop(0)
            continue
        kept.append(line)
        for match in HEREDOC_RE.finditer(line):
            pending.append((match.group(2), match.group(1) == "-"))
    return "\n".join(kept)


def _closing_paren(text, start):
    """Index of the `)` that closes a `$(` whose body begins at start."""
    depth = 1
    for index in range(start, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(text)


def split_segments(text):
    """Split shell text into simple-command segments, honoring quotes."""
    segments = []
    substitutions = []  # bodies of $( ) found inside double quotes
    buf = []
    in_single = False
    in_double = False
    index = 0
    length = len(text)

    def flush():
        segment = "".join(buf)
        del buf[:]
        if segment.strip():
            segments.append(segment)

    while index < length:
        ch = text[index]
        if ch == "\\" and not in_single:
            escaped = text[index + 1:index + 2]
            buf.append(" " if escaped == "\n" else ch + escaped)
            index += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        if ch == '"' and not in_single:
            in_double = not in_double
        if in_double and text.startswith("$(", index):
            end = _closing_paren(text, index + 2)
            substitutions.append(text[index + 2:end])
        elif not in_single and not in_double:
            if ch == "#" and (index == 0 or text[index - 1] in COMMENT_LEADERS):
                newline = text.find("\n", index)
                index = length if newline == -1 else newline
                continue
            if text.startswith("$(", index):
                flush()
                index += 2
                continue
            if ch in SEPARATORS:
                flush()
                index += 1
                continue
        buf.append(ch)
        index += 1
    flush()
    for body in substitutions:
        segments.extend(split_segments(body))
    return segments


def parse_segment(seg):
    """Return (assigns, argv) for one segment, or None when it will not parse."""
    try:
        tokens = shlex.split(seg)
    except ValueError:
        return None
    assigns = {}
    start = 0
    while start < len(tokens):
        match = ASSIGN_RE.match(tokens[start])
        if match:
            assigns[match.group(1)] = match.group(2)
        elif tokens[start] in WRAPPERS:
            if tokens[start] == "command" and tokens[start + 1:start + 2] in (["-v"], ["-V"]):
                return assigns, []  # a lookup, which runs nothing
            value_opts = WRAPPERS[tokens[start]]
            while start + 1 < len(tokens) and tokens[start + 1].startswith("-"):
                start += 2 if tokens[start + 1] in value_opts else 1
        else:
            break
        start += 1
    return assigns, tokens[start:]


def normalize_repo(value):
    """Reduce a repo spec or remote URL to OWNER/REPO, or None."""
    if not value:
        return None
    path = value.strip()
    if "://" in path:  # https://host/o/r and ssh://git@host/o/r
        path = path.split("://", 1)[1]
    elif re.match(r"^(?:[^/@]+@)?[^/:]+:", path):  # git@host:o/r
        path = path.replace(":", "/", 1)
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-len(".git")]
    parts = path.split("/")
    if len(parts) not in (2, 3) or not all(parts):
        return None
    return "/".join(parts[-2:])


def is_target(repo):
    if repo is None:
        return False
    return repo.lower() == TARGET_REPO


def git_output(cwd, *args):
    """Stripped stdout of `git -C cwd <args>`, or None on any failure."""
    try:
        proc = subprocess.run(
            ["git", "-C", cwd] + list(args),
            capture_output=True,
            text=True,
            timeout=2,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def resolve_repo_from_git(cwd):
    return normalize_repo(git_output(cwd, "remote", "get-url", "origin"))


def pop_repo_flag(argv):
    """Remove every -R / --repo form from argv; return (argv, last value)."""
    rest = []
    repo_flag = None
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg in ("-R", "--repo"):
            repo_flag = argv[index + 1] if index + 1 < len(argv) else ""
            index += 2
            continue
        if arg.startswith("--repo="):
            repo_flag = arg[len("--repo="):]
        elif arg.startswith("-R"):
            repo_flag = arg[len("-R"):].lstrip("=")
        else:
            rest.append(arg)
        index += 1
    return rest, repo_flag


def rest_create_repo(argv):
    """The path repo of a `gh api` PR create (a POST to .../pulls), else None."""
    if argv[1:2] != ["api"]:
        return None
    repo = None
    method = None
    has_field = False
    index = 2
    while index < len(argv):
        arg = argv[index]
        if arg in ("-X", "--method"):
            method = argv[index + 1] if index + 1 < len(argv) else ""
            index += 2
            continue
        if arg.startswith("--method="):
            method = arg[len("--method="):]
        elif arg.startswith("-X"):
            method = arg[len("-X"):].lstrip("=")
        elif arg.startswith(("-f", "-F", "--field", "--raw-field", "--input")):
            has_field = True
        elif not arg.startswith("-"):
            match = PULLS_PATH_RE.match(arg)
            if match:
                repo = match.group(1)
        index += 1
    is_post = has_field if method is None else method.upper() == "POST"
    return repo if is_post else None


def target_repo(repo_flag, rest_repo, assigns, cwd, resolve_repo, env):
    """The repo a create would hit. First hit wins."""
    if repo_flag is not None:
        return normalize_repo(repo_flag)
    if rest_repo is not None:
        if rest_repo == "{owner}/{repo}":
            return resolve_repo(cwd)
        return normalize_repo(rest_repo)
    gh_repo = assigns.get("GH_REPO") or env.get("GH_REPO", "")
    if gh_repo:  # empty GH_REPO counts as unset
        return normalize_repo(gh_repo)
    return resolve_repo(cwd)


def classify(command, cwd, resolve_repo, env):
    """The one owner of "is this a hand-run IBL5 PR create"."""
    text = strip_heredoc_bodies(command)
    override = None
    for seg in split_segments(text):
        parsed = parse_segment(seg)
        if parsed is None or not parsed[1]:
            continue
        assigns, argv = parsed
        if argv[0] == "cd" and len(argv) > 1:
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(argv[1])))
            continue
        if os.path.basename(argv[0]) != "gh":
            continue
        argv, repo_flag = pop_repo_flag(argv)
        is_create = False
        rest_repo = None
        if argv[1:2] == ["pr"] and argv[2:3] in CREATE_ARGV:
            is_create = "-h" not in argv and "--help" not in argv
        else:
            rest_repo = rest_create_repo(argv)
            is_create = rest_repo is not None
        if not is_create:
            continue
        repo = target_repo(repo_flag, rest_repo, assigns, cwd, resolve_repo, env)
        if not is_target(repo):
            continue
        reason = assigns.get(OVERRIDE_VAR, "").strip()
        if len(reason) >= MIN_REASON_LEN:
            override = override or Verdict("override", cwd, seg.strip(), reason)
            continue
        return Verdict("deny", cwd, seg.strip(), reason)
    return override or Verdict("allow", cwd)


def deny_message(verdict, wt):
    lines = [
        "hand-pr-create-guard: a hand-run PR create on a-jay85/IBL5 skips the "
        "post-plan run, so the arming rules and the second reviewer never see "
        "the PR.",
        "Route it through post-plan instead:",
        "  plan-driven or fresh ad-hoc branch: " + ROUTE_POST_PLAN.format(wt=wt),
        "  ad-hoc work in a worktree that already existed: commit with "
        "/commit-commands:commit and hold for the owner "
        "(.claude/rules/workflow-continuity.md § Post-Plan)",
        "  test-only branch that already has an open PR: "
        + ROUTE_TEST_ONLY.format(wt=wt),
        "A hand PR fits only odd shapes, such as a branch stacked on a "
        "non-master base. Prefix the create with "
        '%s="<reason, %d+ characters>" and the guard records the reason.'
        % (OVERRIDE_VAR, MIN_REASON_LEN),
    ]
    if verdict.reason_len > 0:
        lines.append(
            "%s reason is %d characters; it needs %d+ characters."
            % (OVERRIDE_VAR, verdict.reason_len, MIN_REASON_LEN)
        )
    return "\n".join(lines)


def record_override(cwd, command, reason):
    """Append one JSON line to the override log; never blocks the create."""
    common = git_output(cwd, "rev-parse", "--git-common-dir")
    if common is None:
        return
    entry = {
        "ts": int(time.time()),
        "cwd": cwd,
        "reason": reason,
        "command": command[:500],
    }
    try:
        # join() keeps an absolute `common` as is.
        with open(os.path.join(cwd, common, OVERRIDE_LOG_NAME), "a") as handle:
            handle.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def hook_main():
    try:
        data = json.load(sys.stdin)
    except (ValueError, OSError):
        sys.exit(0)  # fail-open: unreadable hook input
    if not isinstance(data, dict) or data.get("tool_name") != "Bash":
        sys.exit(0)
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    # Fast path: most Bash calls never mention gh.
    if not isinstance(command, str) or "gh" not in command:
        sys.exit(0)
    try:
        cwd = data.get("cwd") or os.getcwd()
        verdict = classify(command, cwd, resolve_repo_from_git, os.environ)
    except Exception:  # fail-open: a parser bug must not block Bash
        sys.exit(0)
    if verdict.kind == "deny":
        wt = git_output(verdict.cwd, "rev-parse", "--show-toplevel")
        sys.stderr.write(deny_message(verdict, wt or "<abs worktree>") + "\n")
        sys.exit(2)
    if verdict.kind == "override":
        record_override(verdict.cwd, command, verdict.reason)
    sys.exit(0)


def classify_corpus(path):
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            if not raw.strip():
                continue
            line = json.loads(raw)
            verdict = classify(
                line["command"],
                line.get("cwd", "/w"),
                lambda _c: line["repo"],
                line.get("env", {}),
            )
            print("%s\t%s" % (line["id"], verdict.kind))


def bash_commands(node):
    """Every Bash tool_use command nested anywhere in one transcript record."""
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(reversed(item))
        elif isinstance(item, dict):
            if item.get("type") == "tool_use" and item.get("name") == "Bash":
                tool_input = item.get("input")
                if isinstance(tool_input, dict):
                    command = tool_input.get("command")
                    if isinstance(command, str):
                        yield command
            else:
                stack.extend(reversed(list(item.values())))


def transcript_commands(root, days):
    """Distinct candidate commands from transcripts touched in the window."""
    cutoff = time.time() - days * 86400
    commands = {}  # dict keeps first-seen order
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(dirpath, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    continue
                with open(path, encoding="utf-8", errors="replace") as handle:
                    for raw in handle:
                        if not any(marker in raw for marker in SCAN_MARKERS):
                            continue
                        try:
                            record = json.loads(raw)
                        except ValueError:
                            continue
                        for command in bash_commands(record):
                            commands[command] = None
            except OSError:
                continue
    return list(commands)


def scan_transcripts(root, days):
    commands = transcript_commands(root, days)
    counts = {"deny": 0, "override": 0, "allow": 0}
    naive = 0
    denied = []
    for command in commands:
        if NAIVE_RE.search(command):
            naive += 1
        # Old worktrees are deleted, so a git lookup would allow nearly all of
        # them. A fixed resolver makes the run measure the parser.
        try:
            verdict = classify(command, "/w", lambda _c: TARGET_REPO, {})
        except Exception:  # mirrors the hook's fail-open
            counts["allow"] += 1
            continue
        counts[verdict.kind] += 1
        if verdict.kind == "deny":
            denied.append(verdict.segment)
    print(
        "distinct=%d naive=%d deny=%d override=%d allow=%d"
        % (len(commands), naive, counts["deny"], counts["override"], counts["allow"])
    )
    for segment in denied:
        print("DENY\t" + segment[:120].replace("\n", "\\n"))


def main():
    parser = argparse.ArgumentParser(
        description="Deny a hand-run PR create on a-jay85/IBL5."
    )
    parser.add_argument("--classify-corpus", metavar="FILE")
    parser.add_argument(
        "--scan-transcripts",
        metavar="DIR",
        nargs="?",
        const=os.path.expanduser("~/.claude/projects"),
    )
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    if args.classify_corpus:
        classify_corpus(args.classify_corpus)
    elif args.scan_transcripts:
        scan_transcripts(args.scan_transcripts, args.days)
    else:
        hook_main()


if __name__ == "__main__":
    main()
