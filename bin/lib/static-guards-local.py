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

A guard that times out runs once more, alone.

A red guard runs again on <base>, if the job on <base> has the same step. When it fails there
with the same exit code and the same output (commit ids and some size counts aside), the
branch did not cause it, so it prints a WARN and does not fail the run.

Exit codes: 0 no guard is red because of the branch; 1 at least one is; 2 usage;
3 the job cannot be read, the clone cannot be made or the runner hit an unexpected error;
5 a guard timed out and none is red.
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
    known = {"github.event_name": "pull_request", "github.sha": sha}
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
    # A red guard, not a crash: the base commit may lack a directory the branch adds.
    if not os.path.isdir(cwd):
        return 1, f"no such working-directory: {step['working-directory']}", 0.0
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
        return list(pool.map(lambda g: run_step(g, clone, sha, timeout), guards))


def command(step):
    return (step["run"], step["env"], step.get("shell"), step.get("working-directory"))


def comparable(out, *shas):
    """Guard output without what differs between the two runs on its own.

    That is the commit ids, and the guards' size counts (files and what is in them), which grow
    with any file the branch adds. Hit and finding counts stay.
    """
    for s in shas:
        out = re.sub(rf"\b{s[:7]}[0-9a-f]*", "<commit>", out)
    out = re.sub(r"\b\d+(?= files? scanned\b)", "<n>", out)
    out = re.sub(r"(?<= files scanned, )\d+(?= name )", "<n>", out)  # check-dry-run-inert
    # check-loop-stdin-consumed-by-child and check-claude-cli-invocation under --stats
    out = re.sub(r"(?m)^(check-[\w-]+: scanned )\d+ files?, .*(?=, \d+ hits$)", r"\1<n>", out)
    # check-conflicting-utility-classes under --stats
    return re.sub(r"(?m)^stats: files=\d+ class_attrs=\d+ literals=\d+", "stats: <n>", out)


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
            # A busy machine can push a healthy guard past the limit, so each late one
            # gets a second run on its own, without the other guards competing with it.
            results = [run_step(g, clone, sha, a.timeout) if r[0] == TIMED_OUT else r
                       for g, r in zip(guards, results)]
            wall = time.monotonic() - began
            red = [(g, r) for g, r in zip(guards, results) if r[0] not in (0, TIMED_OUT)]
            late = [g for g, r in zip(guards, results) if r[0] == TIMED_OUT]
            on_base = [None] * len(red)
            if red:
                # A step the base job does not have cannot already be red there.
                try:
                    known = [command(g) for g in
                             select(job_steps(git(a.root, "show", f"{base}:{WORKFLOW}")), sha)[0]]
                except Unreadable:
                    known = []
                old = [g for g, _ in red if command(g) in known]
                git(clone, "checkout", "-q", "--force", "--detach", base)
                git(clone, "clean", "-fdq")
                ran = iter(run_all(old, clone, base, a.jobs, a.timeout))
                on_base = [next(ran) if command(g) in known else None for g, _ in red]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    except Unreadable as e:
        print(f"cannot run: {e}")
        return 3
    except Exception as e:
        # Python exits 1 on an uncaught error, which the caller reads as a red guard.
        print(f"cannot run: {type(e).__name__}: {e}")
        return 3
    mine = 0
    for (g, (rc, out, _)), before in zip(red, on_base):
        if before and before[0] == rc and comparable(before[1], sha, base) == comparable(out, sha, base):
            print(f"WARN {g['name']} (exit {rc}) is red on the base commit too, so this branch did not cause it")
            continue
        mine += 1
        print(f"RED {g['name']} (exit {rc}): {g['run'].strip()}")
        print("\n".join("    " + line for line in out.strip().splitlines()[-25:]))
    for g in late:
        print(f"TIMED OUT {g['name']} after {a.timeout:g} s: {g['run'].strip()}")
    print(f"{len(guards)} guards run in {wall:.0f} s, {mine} red, {len(late)} timed out")
    return 1 if mine else 5 if late else 0


if __name__ == "__main__":
    sys.exit(main())
