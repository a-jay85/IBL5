#!/usr/bin/env python3
"""Run the `static-guards` job of .github/workflows/tests.yml on this Mac (ADR-0369).

bin/lib/prefire-verify calls this as its static-guards stage. The steps come from the
workflow file of the tree under test, so there is no second list to keep in step.

Usage: static-guards-local.py --root <repo> --tree <tree sha> --base <commit>
                              [--jobs N] [--timeout SECONDS]

The guards run in a throwaway clone whose HEAD holds <tree> with <base> as its parent, the
shape CI checks out for a pull request. The caller's working tree is never touched.

Left to CI: harness lines (bin/test-*, --self-test), tool installs, steps that read a GitHub
value this script does not have, and steps with their own if:. The output names each step
skipped whole and says why, except a step that only runs harnesses.

A guard that times out runs once more, alone, on either commit.

A red guard runs again on <base>, if the job on <base> has the same step. When it finds the
same things there (comparable() lists what may differ), the branch did not cause it, so it
prints a WARN and does not fail the run.

The guards exit 1 for a finding. could_not_run() says which other results mean the guard
checked nothing. When that happens on both commits, or on <base> alone, there is no verdict on
the branch: the guard prints COULD NOT RUN or COULD NOT COMPARE and the run fails. When <base>
ran and the branch did not, the branch broke the guard, so it is red.

Exit codes: 0 no guard is red because of the branch; 1 at least one is; 2 usage;
3 the job cannot be read, the clone cannot be made or the runner hit an unexpected error;
5 a guard timed out, could not run or could not be compared, and none is red.
"""
import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

WORKFLOW = ".github/workflows/tests.yml"
JOB = "static-guards"
ALWAYS_IF = "${{ !cancelled() }}"
TIMED_OUT = 124
HARNESS = re.compile(r"^(?:bin/test-\S+(?:\s[^;&|]*)?|\S+(?:\s[^;&|]*)?\s--self-test)$")
INSTALL = re.compile(r"(?m)^\s*(?:sudo\s|go install\s|\S*bin/install-)")


class Unreadable(Exception):
    """The workflow job does not have the shape this parser knows."""


def job_steps(text):
    lines = text.splitlines()
    try:
        start = lines.index(f"  {JOB}:")
    except ValueError:
        raise Unreadable(f"no {JOB} job in {WORKFLOW}") from None
    body = []
    for line in lines[start + 1:]:
        if re.match(r"  [\w-]+:", line) or re.match(r"\S", line) and not line.startswith("#"):
            break
        body.append(line)
    if "    steps:" not in body:
        raise Unreadable(f"the {JOB} job has no steps: list")
    body = body[body.index("    steps:") + 1:]
    steps, step, i = [], None, 0
    while i < len(body):
        line = body[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("      - "):
            step = {"env": {}}
            steps.append(step)
            line = "        " + line[8:]
        m = re.match(r"        ([\w-]+):(?:\s+(.*))?$", line)
        if step is None or not m:
            raise Unreadable(f"cannot read this {JOB} line: {line.strip()}")
        key, value = m.group(1), (m.group(2) or "").strip()
        block = []
        while i < len(body) and (not body[i].strip() or body[i].startswith("          ")):
            block.append(body[i][10:])
            i += 1
        if key == "run":
            if value in ("|", "|-", "|+"):
                value = "\n".join(block)
            elif any(b.strip() for b in block) or value[:1] in ('"', ">", ""):
                raise Unreadable(f"step '{step.get('name')}' has a run: form this parser does not know")
            elif re.fullmatch(r"'.*'", value):
                value = value[1:-1].replace("''", "'")
            step["run"] = value
        elif key == "env":
            for pair in block:
                if not pair.strip() or pair.lstrip().startswith("#"):
                    continue
                e = re.match(r"([A-Za-z_]\w*):\s*(.*)$", pair)
                if not e:
                    raise Unreadable(f"step '{step.get('name')}' has an env: line this parser does not know")
                step["env"][e.group(1)] = e.group(2).strip().strip("'\"")
        else:
            step[key] = value
    return steps


def without_harness_lines(run):
    kept = []
    for line in run.split("\n"):
        parts = line.strip().split(" && ")
        real = [p for p in parts if not HARNESS.match(p.strip())]
        if len(real) == len(parts):
            kept.append(line)
        elif real:
            kept.append(" && ".join(real))
    return "\n".join(kept)


def select(steps, sha):
    """Return ([runnable step], [(name, why it is left to CI)])."""
    # github.event.before is empty: only a step's push branch reads it, and this run acts as a pull request.
    known = {"github.event_name": "pull_request", "github.sha": sha, "github.event.before": ""}
    guards, left = [], []
    for step in steps:
        run = step.get("run")
        if run is None:
            continue
        name = step.get("name") or run.split("\n")[0]
        env = {
            k: re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", lambda m: known.get(m.group(1), m.group(0)), v)
            for k, v in step["env"].items()
        }
        if step.get("if", ALWAYS_IF) != ALWAYS_IF:
            left.append((name, "it has its own if: condition"))
        elif INSTALL.search(run):
            left.append((name, "it installs a tool"))
        elif "${{" in run or any("${{" in v for v in env.values()):
            left.append((name, "it reads a GitHub value"))
        elif not without_harness_lines(run).strip():
            left.append((name, "it only runs a test harness"))
        else:
            guards.append(dict(step, name=name, env=env, run=without_harness_lines(run)))
    return guards, left


def clean_env():
    # An inherited GIT_DIR beats -C and cwd, which would aim git at the caller's repository.
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(where, *args, env=None):
    p = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True,
                       env=dict(clean_env(), **(env or {})))
    if p.returncode != 0:
        raise Unreadable(f"git {args[0]} failed: {p.stderr.strip()[-300:]}")
    return p.stdout.strip()


def run_step(step, clone, sha, timeout):
    env = clean_env()
    env.update(step["env"],GITHUB_SHA=sha, GIT_OPTIONAL_LOCKS="0", PYTHONDONTWRITEBYTECODE="1")
    argv = ["bash", "-e"] + (["-o", "pipefail"] if step.get("shell") == "bash" else []) + ["-c", step["run"]]
    began = time.monotonic()
    cwd = os.path.join(clone, step.get("working-directory", "."))
    if not os.path.isdir(cwd):
        return 127, f"no such working-directory: {step['working-directory']}", 0.0
    # Its own process group, so a timeout also stops what the guard started.
    p = subprocess.Popen(argv, cwd=cwd, env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, errors="replace", start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        rc = p.returncode
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, _ = p.communicate()
        rc = TIMED_OUT
    return rc, out, time.monotonic() - began


def run_all(guards, clone, sha, jobs, timeout):
    with ThreadPoolExecutor(jobs) as pool:
        results = list(pool.map(lambda g: run_step(g, clone, sha, timeout), guards))
    # A busy machine can push a healthy guard past the limit, so each late one
    # gets a second run on its own, without the other guards competing with it.
    return [run_step(g, clone, sha, timeout) if r[0] == TIMED_OUT else r
            for g, r in zip(guards, results)]


def command(step):
    return (step["run"], step["env"], step.get("shell"), step.get("working-directory"))


def base_twins(text, sha, base):
    """Pair each guard of the base job, as it reads with the branch commit, with its base form."""
    try:
        return list(zip(select(job_steps(text), sha)[0], select(job_steps(text), base)[0]))
    except Unreadable:
        return []


# A guard that exits 1 without having checked anything: a crash, or a tool it did not find.
NOT_CHECKED = re.compile(
    r"(?m)^Traceback \(most recent call last\):"
    r"|^FAIL: (?:actionlint|shellcheck) not found"  # bin/lint-workflows
    r"|^\W*php not on PATH"  # ibl5/bin/check-config-example
    r"|^\S+: line \d+: .*: command not found$")


def could_not_run(result):
    """The guards exit 1 for a finding. 2 and up is a usage error, a missing tool or a crash."""
    rc, out = result[0], result[1]
    return rc not in (0, 1) or rc == 1 and bool(NOT_CHECKED.search(out))


# Lines a guard prints about things that are fine. A branch can add one with no new finding.
PASS_LINES = re.compile("|".join((
    r"\S+: (?:workflow|job \S+) concurrency: (?:pass|allowlisted)$",  # check-workflow-concurrency-key
    # check-orphan-css: a candidate missing from the baseline also prints a NEW line
    r"  \S+ -- candidate \(", r"=== Candidates for review: \d+ ===$",
    r"ok   \S+ \(allowlisted: ",  # check-gitignore-negated-data-files
    r"SKIP  \S+  out-of-repo glob: ",  # check-rules-byte-budget
    r"composite-contracts: (?:WARN |K1 OK |D1 n/a )",
    r"(?:check-docs-symbol-refs: )?note: ")))

# What moves with files the branch adds or edits, or from run to run. Hit counts are not here.
VARYING = [(re.compile(pattern), new) for pattern, new in (
    (r"\b\d+(?= files? scanned\b)", "<n>"),
    (r"(?<= files scanned, )\d+(?= name )", "<n>"),  # check-dry-run-inert
    # check-loop-stdin-consumed-by-child and check-claude-cli-invocation under --stats
    (r"(?m)^(check-[\w-]+: scanned )\d+ files?, .*(?=, \d+ hits$)", r"\1<n>"),
    # check-conflicting-utility-classes under --stats
    (r"(?m)^stats: files=\d+ class_attrs=\d+ literals=\d+", "stats: <n>"),
    (r"(?m)^(check-git-name-only-quoting: )files=\d+ statements=\d+", r"\1<n>"),
    (r"(?m)^(check-git-repo-root-arg: )files=\d+ statements=\d+", r"\1<n>"),
    (r"\(\d+ invocation\(s\) scanned in \d+ shell file\(s\)\)", "(<n>)"),  # check-lsof-usage
    (r"(?m)^(check-workflow-concurrency-key: scanned )\d+ files, \d+ in-scope blocks$", r"\1<n>"),
    # check-orphan-css
    (r"(?m)^  Found \d+(?= unique class selectors$)", "  Found <n>"),
    (r"(?m)^  \d+(?= classes found in source corpus | remain after source filter$)", "  <n>"),
    (r"(?m)(?<= \()\d+(?= file\(s\)\) \(U1\)$)", "<n>"),  # check-composite-contracts
    # An edit above an old finding moves its line number.
    (r"(?<=[\w)]):\d+(?=[:)\s]|$)", ":<line>"),
    (r"\bline \d+\b", "line <line>"),
    (r"\b\d+(?:\.\d+)?(?= ?(?:ms|s|sec|secs|seconds)\b)", "<time>"),
)]
# A mktemp name. The clone's own path is the same in both runs, so it stays readable.
TEMP_PATH = re.compile(
    r"(?:/private)?(?:%s|/var/folders/[^/\s]+/[^/\s]+/T|/tmp)/+(?!prefire-guards\.)[^/\s'\":,)]+"
    % re.escape(tempfile.gettempdir()))


def comparable(out, *shas):
    """Guard output without what differs between the two runs on its own.

    That is commit ids, temp paths, line numbers, times, lines about things that pass, and the
    guards' size counts (files and what is in them). Findings and their counts stay.
    """
    for s in shas:
        out = re.sub(rf"\b{s[:7]}[0-9a-f]*", "<commit>", out)
    out = "\n".join(line for line in out.splitlines() if not PASS_LINES.match(line))
    out = TEMP_PATH.sub("<tmp>", out)
    for pattern, new in VARYING:
        out = pattern.sub(new, out)
    return out


def verdict(result, before, *shas):
    """Judge one failed guard. before is its result on the base commit, None if it has no step there.

    Returns red, base-red, not-run or not-compared.
    """
    if before is None:
        return "red"
    if could_not_run(before):
        return "not-run" if could_not_run(result) else "not-compared"
    if not could_not_run(result) and before[0] == result[0] \
            and comparable(before[1], *shas) == comparable(result[1], *shas):
        return "base-red"
    return "red"


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--tree", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--timeout", type=float, default=240)
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    who = {f"GIT_{r}_{f}": v for r in ("AUTHOR", "COMMITTER")
           for f, v in (("NAME", "prefire"), ("EMAIL", "prefire@localhost"))}
    try:
        base = git(a.root, "rev-parse", "--verify", f"{a.base}^{{commit}}")
        sha = git(a.root, "commit-tree", a.tree, "-p", base, "-m", "prefire static guards",
                  env=who)
        guards, left = select(job_steps(git(a.root, "show", f"{sha}:{WORKFLOW}")), sha)
        if not guards:
            raise Unreadable(f"the {JOB} job has no guard to run")
        for name, why in left:
            if why != "it only runs a test harness":
                print(f"left to CI: {name} ({why})")
        # Not TemporaryDirectory(ignore_cleanup_errors=True): the Mac system python is 3.9.
        tmp = tempfile.mkdtemp(prefix="prefire-guards.")
        try:
            clone = os.path.join(tmp, "repo")
            git(a.root, "clone", "-q", "--shared", "--no-checkout", a.root, clone)
            git(clone, "update-ref", "refs/remotes/origin/master", base)
            git(clone, "checkout", "-q", "--detach", sha)
            began = time.monotonic()
            results = run_all(guards, clone, sha, a.jobs, a.timeout)
            wall = time.monotonic() - began
            red = [(g, r) for g, r in zip(guards, results) if r[0] not in (0, TIMED_OUT)]
            late = [g for g, r in zip(guards, results) if r[0] == TIMED_OUT]
            on_base = [None] * len(red)
            if red:
                # A step the base job does not have, or whose directory is not there, cannot
                # already be red there.
                git(clone, "checkout", "-q", "--force", "--detach", base)
                git(clone, "clean", "-ffdxq")
                try:
                    twins = base_twins(git(a.root, "show", f"{base}:{WORKFLOW}"), sha, base)
                except Unreadable:
                    twins = []
                old = [next((b for h, b in twins if command(h) == command(g) and os.path.isdir(
                    os.path.join(clone, b.get("working-directory", ".")))), None) for g, _ in red]
                ran = iter(run_all([b for b in old if b], clone, base, a.jobs, a.timeout))
                on_base = [next(ran) if b else None for b in old]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    except Unreadable as e:
        print(f"cannot run: {e}")
        return 3
    except Exception as e:
        # Python exits 1 on an uncaught error, which the caller reads as a red guard.
        print(f"cannot run: {type(e).__name__}: {e}")
        return 3
    mine = unknown = 0
    for (g, r), before in zip(red, on_base):
        rc, out = r[0], r[1]
        kind = verdict(r, before, sha, base)
        if kind == "base-red":
            print(f"WARN {g['name']} (exit {rc}) is red on the base commit too, so this branch did not cause it")
            continue
        if kind == "red":
            mine += 1
            print(f"RED {g['name']} (exit {rc}): {g['run'].strip()}")
        elif kind == "not-run":
            unknown += 1
            print(f"COULD NOT RUN {g['name']} (exit {rc}) here or on the base commit, so it checked nothing: "
                  f"{g['run'].strip()}")
        else:
            unknown += 1
            how = f"timed out twice, {a.timeout:g} s each" if before[0] == TIMED_OUT else f"could not run (exit {before[0]})"
            print(f"COULD NOT COMPARE {g['name']} (exit {rc}): on the base commit it {how}, so nothing shows "
                  f"whether this branch caused it: {g['run'].strip()}")
            if before[0] != TIMED_OUT:
                print("\n".join("    base: " + line for line in before[1].strip().splitlines()[-10:]))
        print("\n".join("    " + line for line in out.strip().splitlines()[-25:]))
    for g in late:
        print(f"TIMED OUT {g['name']} after {a.timeout:g} s: {g['run'].strip()}")
    print(f"{len(guards)} guards run in {wall:.0f} s, {mine} red, {len(late)} timed out, {unknown} without a verdict")
    return 1 if mine else 5 if late or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
