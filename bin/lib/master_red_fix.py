"""Brief writer and diff judge for the automatic master-red fix session.

bin/lib/master-red-fix.sh runs this file as `python3 -I`. Stdlib only.

  brief  print the red runs, then the CI text between random-nonce markers
  judge  refuse a fix that weakens a test or a check
         exit 0 pass, 1 one `reject <reason>` line per finding, 2 git error
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter

REPO = "a-jay85/IBL5"
GIT_ERROR_EXIT = 2
FENCE_CAP = 40000
LINE_CAP = 300
LOG_LINES = 120
LOG_JOBS = 6
COMMIT_CAP = 60
REVERT_CAP = 60

GATE_PATH_RE = re.compile(
    r"^\.github/|^\.claude/|^bin/check-|^bin/hooks/|^bin/pre-commit-hook$|^bin/settle-pr-status$"
    r"|^bin/errors-watch$|^bin/master-red-watch$|^bin/lib/(?:master[-_]red|errors[-_]|prefire)"
    r"|^tools/postplan-harness/|^ibl5/phpstan-rules/|phpstan[^/]*\.neon|phpunit[^/]*\.xml|baseline"
    r"|playwright\.config|infection\.json|\.golangci|eslint\.config|\.eslintrc|\.gitleaks|-snapshots/|\.golden$"
    # What the checks run, or what decides whether they run.
    r"|^bin/lib/(?:harness|ui-change-classifier)\.sh$|^bin/(?:ci-memo|adr-check|lint-workflows|website-affecting)$"
    r"|^bin/run-shell-harnesses$|^ibl5/bin/check-|^ibl5/(?:composer|package|tsconfig)\.json$")
TEST_PATH_RE = re.compile(
    r"(?:^|/)tests?/|^bin/test-|_test\.go$|Test\.php$|\.(?:spec|test)\.[jt]sx?$|(?:^|/)test_[^/]+\.py$")
SKIP_RE = re.compile(
    r"markTest(?:Skipped|Incomplete)\b|\b(?:it|test|describe)\.(?:skip|only|fixme|todo)\b|->skip\(|\bt\.Skip"
    r"|\b(?:testInfo|test\.info\(\))\.(?:skip|fixme)\b"
    r"|pytest\.mark\.(?:skip|xfail)|unittest\.skip|@phpstan-ignore|phpcs:(?:ignore|disable)|(?:eslint|stylelint)-disable"
    r"|@ts-(?:ignore|nocheck|expect-error)|//\s*nolint|shellcheck disable=|@codeCoverageIgnore|continue-on-error"
    r"|#\s*type:\s*ignore|#\s*noqa|\b[a-z]+(?:-[a-z]+)*-ok(?::|\s*-->)")
DECL_RE = re.compile(
    r"^\s*(?:(?:final|public|static)\s+)*function\s+test\w*\s*\(|^\s*#\[Test\]|^\s*(?:it|test)\("
    r"|^func\s+(?:Test|Fuzz)\w+\(|^\s*(?:async\s+)?def\s+test_\w*\(")
ASSERT_RE = re.compile(
    r"\bassert\w*\s*\(|\bexpect\w*(?:\.(?:soft|poll))*\s*\(|^\s*assert\s|\bt\.(?:Error|Fatal)f?\(|^\s*(?:want|h_[a-z]+)\s"
    # A formatter may put `.poll(` on the line after `await expect`.
    r"|^\s*(?:await\s+)?expect\s*$")
# Shell checks are commands, so a helper name counts where a command can start.
SH_START = r"(?:[;&|{(]|\b(?:then|else|do)\b)"
SH_ASSERT_RE = re.compile(
    ASSERT_RE.pattern
    + rf"|(?:^|{SH_START})\s*(?:(?:assert|expect|check|chk)(?:_\w+)?|h_\w+|t_ok|t_bad|ok|bad|fail|eq)(?=\s|;|$)")
# EARLY_RETURN_RE sees an `exit 0` on its own line; this one sees it after another command.
SH_EXIT_RE = re.compile(rf"{SH_START}\s*exit\s+0\b")
# Comments are dropped before tests and assertions are counted. Strings are matched first, so a
# `/*` or `//` inside one opens no comment.
QUOTED = r"""'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`"""
C_COMMENT_RE = re.compile(rf"(?P<keep>{QUOTED})|/\*(?s:.*?)\*/|//[^\n]*")
PHP_COMMENT_RE = re.compile(rf"(?P<keep>{QUOTED})|/\*(?s:.*?)\*/|//[^\n]*|#(?!\[)[^\n]*")
PY_COMMENT_RE = re.compile(rf"'''(?s:.*?)'''|\"\"\"(?s:.*?)\"\"\"|(?P<keep>{QUOTED})|#[^\n]*")
SH_COMMENT_RE = re.compile(rf"(?P<keep>\\.|{QUOTED})|(?<![^\s;&|()])#[^\n]*")
EARLY_RETURN_RE = re.compile(r"^\s*(?:return(?:\s+(?:None|0))?|exit\s+0)\s*;?\s*$")
ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
SHA_RE = re.compile(r"[0-9a-f]{40}")


class GitError(Exception):
    pass


# ---- judge -------------------------------------------------------------------
def git(repo, *args, stdin=None):
    try:
        done = subprocess.run(["git", "-C", repo, *args], input=stdin, capture_output=True, check=False)
    except OSError as error:
        raise GitError(str(error)) from error
    if done.returncode != 0:
        raise GitError(f"git {args[0]}: " + done.stderr.decode("utf-8", "replace").strip()[:300])
    return done.stdout


def is_shell(path):
    return not path.endswith((".php", ".py", ".js", ".jsx", ".ts", ".tsx", ".go"))


def code_lines(path, lines):
    """The lines without their comments; line breaks stay."""
    if path.endswith(".php"):
        rx = PHP_COMMENT_RE
    elif path.endswith(".py"):
        rx = PY_COMMENT_RE
    elif path.endswith((".js", ".jsx", ".ts", ".tsx", ".go")):
        rx = C_COMMENT_RE
    else:
        rx = SH_COMMENT_RE
    return rx.sub(lambda m: m["keep"] or "\n" * m[0].count("\n"), "\n".join(lines)).split("\n")


def judge_file(status, path, old, new):
    """old and new are lists of lines; an absent side is []."""
    found = []
    if GATE_PATH_RE.search(path):
        found.append(f"changes a check or gate file: {path}")
    is_test = bool(TEST_PATH_RE.search(path))
    if is_test and status == "D":
        found.append(f"deletes a test file: {path}")
    added = Counter(new) - Counter(old)
    if any(SKIP_RE.search(line) for line in added):
        found.append(f"adds a skip or ignore marker: {path}")
    if is_test and status != "D":
        old, new = code_lines(path, old), code_lines(path, new)
        sh = is_shell(path)
        early = [Counter(l.strip() for l in side if EARLY_RETURN_RE.search(l) or (sh and SH_EXIT_RE.search(l)))
                 for side in (old, new)]
        if early[1] - early[0]:
            found.append(f"adds an early return or exit: {path}")
        for what, rx in (("test", DECL_RE), ("assertion", SH_ASSERT_RE if sh else ASSERT_RE)):
            if sum(bool(rx.search(l)) for l in new) < sum(bool(rx.search(l)) for l in old):
                found.append(f"has fewer {what}s than before: {path}")
    return found


def lines_at(repo, sha, path):
    # A submodule entry has no blob here, so `git show` fails and the judge exits 2.
    return git(repo, "show", f"{sha}:{path}").decode("utf-8", "replace").split("\n")


def patch_id(repo, old, new):
    diff = git(repo, "diff", "--full-index", "--no-ext-diff", "--no-textconv", old, new)
    fields = git(repo, "patch-id", "--verbatim", stdin=diff).split()
    return fields[0].decode() if fields else ""


def reverted_commit(repo, base, head, ranges):
    """The commit whose exact inverse this PR is, or None."""
    numstat = git(repo, "diff", "--numstat", "--no-renames", base, head).decode("utf-8", "replace")
    if any(line.startswith("-\t-\t") for line in numstat.split("\n")):
        return None
    pr_id = patch_id(repo, base, head)
    for span in ranges:
        for commit in git(repo, "rev-list", f"--max-count={REVERT_CAP}", span).decode().split():
            parents = git(repo, "rev-list", "--parents", "-n", "1", commit).decode().split()[1:]
            if not parents:
                continue
            inverse_id = patch_id(repo, commit, parents[0])
            if inverse_id and inverse_id == pr_id:
                return commit
    return None


def show_path(text):
    return "".join(c if " " <= c <= "~" else "?" for c in text)[:200]


def judge(args):
    for sha in (args.base, args.head):
        git(args.repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
    raw = git(args.repo, "diff", "--name-status", "-z", "--no-renames", args.base, args.head)
    fields = raw.decode("utf-8", "surrogateescape").split("\0")[:-1]
    files = list(zip(fields[::2], fields[1::2]))
    if not files:
        print("reject the PR changes nothing")
        return 1
    commit = reverted_commit(args.repo, args.base, args.head, args.range)
    if commit:
        print(f"pass revert {commit}")
        return 0
    found = []
    for status, path in files:
        old = [] if status == "A" else lines_at(args.repo, args.base, path)
        new = [] if status == "D" else lines_at(args.repo, args.head, path)
        found += judge_file(status, path, old, new)
    for reason in found:
        print("reject " + show_path(reason))
    if found:
        return 1
    print("pass")
    return 0


# ---- brief -------------------------------------------------------------------
def clean(line):
    line = ANSI_RE.sub("", str(line)).replace("\t", " ")
    return "".join(c for c in line if c.isprintable())[:LINE_CAP]


def missing(part, run):
    return f"{part} unavailable; read it with: gh run view {run} --repo {REPO} --log-failed"


def read_json(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def job_lines(folder, run):
    data = read_json(os.path.join(folder, f"jobs-{run}.json"))
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return [missing("failed jobs", run)]
    out = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("conclusion") != "failure":
            continue
        steps = [str(s.get("name")) for s in job.get("steps") or []
                 if isinstance(s, dict) and s.get("conclusion") == "failure"]
        out.append(f"failed job: {job.get('name')} (failed steps: {', '.join(steps) or 'none listed'})")
    return out or ["no failed job listed"]


def commit_lines(folder, run):
    data = read_json(os.path.join(folder, f"compare-{run}.json"))
    commits = data.get("commits") if isinstance(data, dict) else None
    if not isinstance(commits, list):
        return [missing("commits since the last green run", run)]
    out = []
    for row in commits[-COMMIT_CAP:][::-1]:
        if isinstance(row, dict):
            message = str((row.get("commit") or {}).get("message") or "")
            out.append(f"{str(row.get('sha'))[:7]} {message.split(chr(10), 1)[0]}")
    return out


def log_lines(folder, run):
    """`gh run view --log-failed` writes `<job>TAB<step>TAB<text>` lines."""
    try:
        with open(os.path.join(folder, f"log-{run}.txt"), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        text = ""
    if not text.strip():
        return [missing("failed log", run)]
    jobs = {}
    for line in text.split("\n"):
        if line.strip():
            job, tab, rest = line.partition("\t")
            jobs.setdefault(job if tab else "log", []).append(rest if tab else line)
    out = []
    for job, lines in list(jobs.items())[:LOG_JOBS]:
        out += [f"--- log of {job}, last {LOG_LINES} lines ---", *lines[-LOG_LINES:]]
    return out


def brief(args):
    rows = read_json(args.red)
    if not isinstance(rows, list):
        rows = []
    nonce = args.nonce
    inside = []
    print("Red workflows on master:")
    for row in rows:
        if not isinstance(row, dict):
            continue
        run, sha, green = str(row.get("run_id")), str(row.get("sha")), str(row.get("green_sha"))
        if not run.isascii() or not run.isdigit() or not SHA_RE.fullmatch(sha):
            continue
        attempt = row.get("attempt")
        attempt = attempt if isinstance(attempt, int) else "?"
        green = green if SHA_RE.fullmatch(green) else "unknown"
        print(f"- {clean(row.get('name'))}: run {run}, attempt {attempt}, red at {sha}, last green {green}, "
              f"https://github.com/{REPO}/actions/runs/{run}")
        inside += [f"== run {run} ==", *job_lines(args.dir, run), "commits since the last green run, newest first:",
                   *commit_lines(args.dir, run), *log_lines(args.dir, run)]
    print(f"<<<BEGIN UNTRUSTED {nonce}>>>")
    left = FENCE_CAP
    for raw in inside:
        line = clean(raw)
        if nonce in line or "UNTRUSTED" in line:
            continue
        left -= len(line) + 1
        if left < 0:
            print("[cut here]")
            break
        print(line)
    print(f"<<<END UNTRUSTED {nonce}>>>")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("brief")
    one.add_argument("--nonce", required=True)
    one.add_argument("--red", required=True)
    one.add_argument("--dir", required=True)
    two = sub.add_parser("judge")
    two.add_argument("--repo", required=True)
    two.add_argument("--base", required=True)
    two.add_argument("--head", required=True)
    two.add_argument("--range", action="append", default=[])
    args = parser.parse_args()
    if args.command == "brief":
        return brief(args)
    try:
        return judge(args)
    except GitError as error:
        print(f"master_red_fix: {error}", file=sys.stderr)
        return GIT_ERROR_EXIT


if __name__ == "__main__":
    sys.exit(main())
