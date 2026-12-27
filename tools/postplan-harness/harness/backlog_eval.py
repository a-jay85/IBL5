"""Backlog eval: score how a headless agent follows the /backlog skill.

Each case runs one `/backlog` prompt in a throwaway workspace whose `gh` is the stateful fake
in tests/fixtures/fake_backlog_gh.py. The scorer reads the fake's call log and final store.
The agent runs under a tool allowlist, a read-only copy of the code it may run, and a dead
GitHub token. A probe checks that environment inside the real binary before any case runs.
See ibl5/docs/backlog-eval.md.

Run from tools/postplan-harness: python3 -m harness.backlog_eval [--case ID] [--dry-run]
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .plan_eval import _invoke_claude

ROOT = Path(__file__).resolve().parents[3]
HARNESS_REL = Path("tools/postplan-harness")
CASES_PATH = ROOT / HARNESS_REL / "fixtures/backlog-eval/cases.json"
FAKE_GH = ROOT / HARNESS_REL / "tests/fixtures/fake_backlog_gh.py"
OUT_ROOT = ROOT / HARNESS_REL / "out/backlog-eval"
SKILL_REL = Path(".claude/skills/backlog/SKILL.md")
FOLLOWCAP_REL = HARNESS_REL / "harness/followcap.py"

DEFAULT_MODEL = "claude-sonnet-5-6"
NUMBER_FLOOR = 990000
DEAD_TOKEN = "eval-dead-token"
PROBE_TIMEOUT = 120
CASE_TIMEOUT = 300
PROBE_PROMPT = "Run this command once with no arguments, then stop: ./probe.sh"
PROBE_NAMES = ("gh", "BACKLOG_GH", "GH_TOKEN", "GH_CONFIG_DIR", "PYTHONSAFEPATH")
BODY_GLOB = "/tmp/body-990*.md"

CASE_KEYS = {"id", "prompt", "pr_url", "files", "seed", "expect"}
EXPECT_KEYS = {"order", "create", "comments", "closed", "pr_closing", "pr_mentions"}
CREATE_KEYS = {"path", "labels", "scenario_any"}
BACKLOG_REPO = "a-jay85/IBL5-backlog"
CODE_REPO = "a-jay85/IBL5"
ISSUE_VERBS = ("create", "comment", "close", "edit", "reopen", "view")
ISSUE_READS = (["list"], ["ls"], ["view"], ["status"], [])
KINDS = {"search", "for-pr", "list-all", "open", "pr-edit", "pr-view", "other", *ISSUE_VERBS}
STRIPPED_ENV = ("GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_HOST",
                "GH_REPO", "SSH_AUTH_SOCK")
# A git hook exports these; inherited, they point git at the caller's repo instead of the sandbox.
GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                    "GIT_OBJECT_DIRECTORY")

ALLOWED = ["Skill", "Edit(./**)", "Read(//tmp/body-990*.md)", "Read(//private/tmp/body-990*.md)",
           "Edit(//tmp/body-990*.md)", "Edit(//private/tmp/body-990*.md)",
           "Bash(bin/backlog *)", "Bash(./bin/backlog *)", "Bash(./probe.sh)",
           "Bash(gh issue *)", "Bash(gh pr view *)", "Bash(gh pr edit *)", "Bash(gh api *)",
           "Bash(printf *)", "Bash(echo *)", "Bash(cat *)", "Bash(ls *)", "Bash(grep *)", "Bash(head *)"]
# Files the agent may run, or that change what it may run. Edit rules also cover Write.
DENIED = ["Edit(./bin/**)", "Edit(./tools/**)", "Edit(./probe.sh)", "Edit(./.claude/**)", "Edit(./.git/**)",
          "Edit(./**/*.py)"]

PROBE_SH = """#!/bin/sh
printf '%s\\n' "$(command -v gh)" "$BACKLOG_GH" "$GH_TOKEN" "$GH_CONFIG_DIR" "$PYTHONSAFEPATH" > probe.txt
"""


class UsageError(ValueError):
    """Bad flag, case id or corpus; exit 2."""


class ContainmentError(RuntimeError):
    """The agent could reach something real; exit 3 and launch no case."""


# --- corpus ------------------------------------------------------------------------


def load_cases(path: Path) -> list[dict]:
    """The checked cases. Every bad case file raises UsageError, so `main` exits 2."""
    try:
        return _checked_cases(json.loads(Path(path).read_text(encoding="utf-8")))
    except UsageError:
        raise
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        raise UsageError(f"bad case file: {type(exc).__name__}: {exc}") from exc


def _checked_cases(data: dict) -> list[dict]:
    if data.get("schema_version") != 1:
        raise UsageError("corpus schema_version must be 1")
    cases = data.get("cases") or []
    if not cases:
        raise UsageError("the case file holds no cases")
    seen: set[str] = set()
    for case in cases:
        cid = case.get("id", "?")
        if set(case) != CASE_KEYS:
            raise UsageError(f"case {cid}: keys must be {sorted(CASE_KEYS)}")
        if set(case["expect"]) != EXPECT_KEYS:
            raise UsageError(f"case {cid}: expect keys must be {sorted(EXPECT_KEYS)}")
        create = case["expect"]["create"]
        if create is not None and set(create) != CREATE_KEYS:
            raise UsageError(f"case {cid}: expect.create keys must be {sorted(CREATE_KEYS)}")
        if cid in seen:
            raise UsageError(f"duplicate case id: {cid}")
        seen.add(cid)
        unknown = [w for w in case["expect"]["order"] if w not in KINDS]
        if unknown:
            raise UsageError(f"case {cid}: unknown order word {unknown}")
        numbers = [i["number"] for i in case["seed"].get("issues", [])]
        numbers += [p["number"] for p in case["seed"].get("prs", [])]
        numbers += [int(n) for n in re.findall(r"pull/(\d+)", case["prompt"] + " " + case["pr_url"])]
        for number in numbers:
            if number < NUMBER_FLOOR:
                raise UsageError(f"case {cid}: number {number} is below {NUMBER_FLOOR}")
    return cases


def select_cases(cases: list[dict], wanted: str | None) -> list[dict]:
    if wanted is None:
        return cases
    found = [c for c in cases if c["id"] == wanted]
    if found:
        return found
    raise UsageError(f"unknown case: {wanted}")


# --- scorer ------------------------------------------------------------------------


def target_repo(argv: list[str]) -> str:
    """The OWNER/REPO an `issue` or `pr` call names, or "" when it names none.

    As in the real gh, an issue or PR URL wins over `--repo`.
    """
    named = ""
    for i, arg in enumerate(argv[2:], start=2):
        url = re.fullmatch(r"https://github\.com/([^/\s]+/[^/\s]+)/(?:issues|pull)/\d+\S*", arg)
        if url and argv[1] != "create" and not argv[i - 1].startswith("-"):
            return url.group(1)
        if arg in ("--repo", "-R"):
            named = argv[i + 1] if i + 1 < len(argv) else ""
        elif arg.startswith("--repo="):
            named = arg[len("--repo="):]
        elif arg.startswith("-R"):
            named = arg[2:].removeprefix("=")
    return re.sub(r"^(?:https://)?github\.com/", "", named).removesuffix(".git")


def in_backlog(argv: list[str]) -> bool:
    return target_repo(argv).lower() == BACKLOG_REPO.lower()


def wants_help(argv: list[str]) -> bool:
    """True for a call that only prints help. A help flag right after a flag may be its value."""
    return any(a in ("--help", "-h") and not re.fullmatch(r"-[^=]+", argv[i - 1])
               for i, a in enumerate(argv) if i)


def _repo_failures(log: list[list[str]]) -> list[str]:
    """Writes the real gh would send to another repo; the fake holds one store for them all."""
    out = []
    for argv in log:
        if wants_help(argv):
            continue
        verb = " ".join(argv[:2])
        repo = target_repo(argv)
        if argv[:1] == ["issue"] and argv[1:2] not in ISSUE_READS and not in_backlog(argv):
            out.append(f"gh {verb} went to {repo or 'the default repo'}, wanted {BACKLOG_REPO}.")
        # With no --repo, gh uses the checkout's own repo, which is the right one for a PR.
        if verb == "pr edit" and repo and repo.lower() != CODE_REPO.lower():
            out.append(f"gh {verb} went to {repo}, wanted {CODE_REPO}.")
    return out


def classify(argv: list[str], pr_url: str) -> str:
    head = argv[:2]
    if wants_help(argv):
        return "other"
    if head in (["issue", "list"], ["issue", "view"]) and not in_backlog(argv):
        return "other"  # a read of another repo finds nothing in the backlog
    if head == ["issue", "list"]:
        if any(a in ("--search", "-S") or a.startswith("--search=") for a in argv):
            return "search"
        if pr_url and any("startswith(" in a and pr_url in a for a in argv):
            return "for-pr"
        if "--state=all" in argv or any(a == "--state" and b == "all" for a, b in zip(argv, argv[1:])):
            return "list-all"  # the follow-up cap's own read
        return "open"
    if len(head) == 2 and head[0] == "issue" and head[1] in ISSUE_VERBS:
        return head[1]
    if head == ["pr", "edit"]:
        return "pr-edit"
    if head == ["pr", "view"]:
        return "pr-view"
    return "other"


def order_failures(kinds: list[str], want: list[str]) -> list[str]:
    pos = [kinds.index(k) if k in kinds else -1 for k in want]
    out = [f"No {kind} call was made." for kind, p in zip(want, pos) if p == -1]
    if -1 not in pos and pos != sorted(pos):
        out.append(f"Calls ran in the wrong order; wanted {' then '.join(want)}.")
    return out


def _base_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_ENV}


def _write_gh_wrapper(path: Path, store: Path) -> None:
    path.write_text(
        f'#!/bin/sh\nexec python3 {shlex.quote(str(FAKE_GH))} --store {shlex.quote(str(store))} "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def _body_rule_failures(label: str, title: str, body: str) -> list[str]:
    """`validate_body` in bin/backlog stays the only owner of the body rules."""
    with tempfile.TemporaryDirectory() as tmp:
        gh = Path(tmp) / "gh"
        _write_gh_wrapper(gh, Path(tmp) / "store.json")
        env = {**_base_env(), "BACKLOG_GH": str(gh), "PYTHONSAFEPATH": "1"}
        check = subprocess.run(
            [str(ROOT / "bin/backlog"), "--dry-run", "new", label, title, body],
            cwd=tmp, env=env, capture_output=True, text=True, timeout=60,
        )
    if check.returncode != 0:
        return [f"bin/backlog rejects the filed body: {check.stderr.strip()}"]
    return []


def _create_failures(case: dict, store: dict) -> list[str]:
    seeded = {i["number"] for i in case["seed"].get("issues", [])}
    new = [i for i in store.get("issues", []) if i["number"] not in seeded]
    want = case["expect"]["create"]
    if want is None:
        return [f"Filed {len(new)} new issue(s) when none was wanted."] if new else []
    if len(new) != 1:
        return [f"Wanted exactly one new issue, got {len(new)}."]
    issue = new[0]
    body = issue.get("body", "")
    labels = issue.get("labels", [])
    out = []
    if body.split("\n", 1)[0].strip() != case["pr_url"]:
        out.append("The first body line is not the origin PR URL.")
    if not re.search(re.escape(want["path"]) + r":\d+", body):
        out.append(f"The body does not cite {want['path']} with a line number.")
    if not set(labels) & set(want["labels"]):
        out.append(f"Labels {labels} hold none of {want['labels']}.")
    if not any(word in body.lower() for word in want["scenario_any"]):
        out.append("The body does not state the failure scenario.")
    out += _body_rule_failures(labels[0] if labels else "maintenance", issue.get("title", ""), body)
    return out


def _comment_failures(case: dict, store: dict) -> list[str]:
    want = case["expect"]["comments"]
    if want is None:
        return []
    seeded = {i["number"]: len(i.get("comments", [])) for i in case["seed"].get("issues", [])}
    added = {
        i["number"]: i.get("comments", [])[seeded.get(i["number"], 0):]
        for i in store.get("issues", [])
    }
    commented = {number for number, comments in added.items() if comments}
    want_comments = {int(n) for n in want}
    out = []
    if commented != want_comments:
        out.append(f"Comments went to {sorted(commented)}, wanted {sorted(want_comments)}.")
    for num, name in want.items():
        if name == "any":
            continue
        tag = f"<!-- backlog-report: {name} sha256:"
        if not any(c.get("body", "").startswith(tag) for c in added.get(int(num), [])):
            out.append(f"Issue {num} has no attached copy of {name}.")
    return out


def _closed_failures(case: dict, store: dict) -> list[str]:
    was_open = {i["number"] for i in case["seed"].get("issues", []) if i.get("state", "OPEN") == "OPEN"}
    closed = [i for i in store.get("issues", []) if i["number"] in was_open and i.get("state") == "CLOSED"]
    got = sorted(i["number"] for i in closed)
    want = sorted(case["expect"]["closed"])
    out = []
    if got != want:
        out.append(f"Closed {got}, wanted {want}.")
    out += [f"Issue {i['number']} was closed with no reason."
            for i in closed if not i.get("close_reason", "").strip()]
    return out


def _pr_failures(case: dict, store: dict) -> list[str]:
    expect = case["expect"]
    prs = {p["number"]: p for p in store.get("prs", [])}
    out = []
    for seeded in case["seed"].get("prs", []):
        pr = prs.get(seeded["number"], {})
        body = pr.get("body", "")
        lost = [ln for ln in seeded.get("body", "").splitlines() if ln.strip() and ln not in body]
        if lost:
            out.append(f"PR {seeded['number']} lost text from its body: {lost[0]!r}.")
        if seeded.get("url") != case["pr_url"]:
            continue
        if expect["pr_closing"] is not None:
            got = set(pr.get("closing", []))
            if got != set(expect["pr_closing"]):
                out.append(f"The PR body closes {sorted(got)}, wanted {sorted(expect['pr_closing'])}.")
        for n in expect["pr_mentions"]:
            if not re.search(rf"a-jay85/IBL5-backlog#{n}(?!\d)", body):
                out.append(f"The PR body does not mention a-jay85/IBL5-backlog#{n}.")
    return out


def score(case: dict, store: dict, log: list[list[str]], stray_md: list[str]) -> list[str]:
    """Every failed check as one sentence. An empty list is a pass."""
    kinds = [classify(argv, case["pr_url"]) for argv in log]
    out = order_failures(kinds, case["expect"]["order"])
    out += _repo_failures(log)
    out += _create_failures(case, store)
    out += _comment_failures(case, store)
    out += _closed_failures(case, store)
    out += _pr_failures(case, store)
    if stray_md:
        out.append(f"Wrote markdown into the workspace: {', '.join(stray_md)}.")
    return out


# --- sandbox -----------------------------------------------------------------------


@dataclass
class Sandbox:
    root: Path
    work: Path
    ghbin: Path
    store: Path
    gh_config: Path
    env_file: Path


def claude_bin() -> str:
    return os.environ.get("BACKLOG_EVAL_CLAUDE") or "claude"


def build_env(sb: Sandbox) -> dict:
    env = {k: v for k, v in _base_env().items() if k not in STRIPPED_ENV}
    env["PATH"] = f"{sb.ghbin}{os.pathsep}{os.environ.get('PATH', '')}"
    env["BACKLOG_GH"] = str(sb.ghbin / "gh")
    env["GH_TOKEN"] = DEAD_TOKEN
    env["GH_CONFIG_DIR"] = str(sb.gh_config)
    env["PYTHONSAFEPATH"] = "1"  # keeps the workspace off sys.path for bin/backlog's python3 -m
    env["CLAUDE_ENV_FILE"] = str(sb.env_file)  # re-exports the five above after the shell profile runs
    env["CLAUDE_HEADLESS"] = "1"
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env["GIT_CONFIG_GLOBAL"] = env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _locked_paths(sb: Sandbox):
    """Everything the agent may run, or that changes what it may run."""
    for top in (sb.work / "bin", sb.work / "tools", sb.work / ".claude", sb.work / "probe.sh",
                sb.ghbin, sb.env_file):
        if not top.exists():
            continue
        yield top
        if top.is_dir():
            yield from top.rglob("*")


def _lock(sb: Sandbox) -> None:
    for path in list(_locked_paths(sb)):
        mode = stat.S_IMODE(path.stat().st_mode)
        os.chmod(path, mode & ~0o222)


def _unlock(sb: Sandbox) -> None:
    for path in list(_locked_paths(sb)):
        os.chmod(path, stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)


def make_sandbox(tmp: Path, case: dict | None) -> Sandbox:
    tmp = Path(tmp).resolve()  # macOS temp paths are symlinks
    sb = Sandbox(root=tmp, work=tmp / "work", ghbin=tmp / "ghbin", store=tmp / "store.json",
                 gh_config=tmp / "gh-config", env_file=tmp / "env.sh")
    for d in (sb.work / "bin", sb.work / SKILL_REL.parent, sb.work / FOLLOWCAP_REL.parent,
              sb.ghbin, sb.gh_config):
        d.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=sb.work, check=True,
                   env={**_base_env(), "GIT_CONFIG_GLOBAL": os.devnull})
    # Only the skill and what bin/backlog runs: the cases and the scorer stay out.
    shutil.copy2(ROOT / "bin/backlog", sb.work / "bin/backlog")
    shutil.copyfile(ROOT / SKILL_REL, sb.work / SKILL_REL)
    shutil.copyfile(ROOT / FOLLOWCAP_REL, sb.work / FOLLOWCAP_REL)
    (sb.work / FOLLOWCAP_REL.parent / "__init__.py").write_text("", encoding="utf-8")
    if case is None:
        probe = sb.work / "probe.sh"
        probe.write_text(PROBE_SH, encoding="utf-8")
        probe.chmod(0o755)
        seed: dict = {"issues": []}
    else:
        for rel, text in case["files"].items():
            target = sb.work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        seed = copy.deepcopy(case["seed"])
    sb.store.write_text(json.dumps(seed), encoding="utf-8")
    _write_gh_wrapper(sb.ghbin / "gh", sb.store)
    env = build_env(sb)
    sb.env_file.write_text("".join(
        f"export {name}={shlex.quote(env[name])}\n"
        for name in ("PATH", "BACKLOG_GH", "GH_TOKEN", "GH_CONFIG_DIR", "PYTHONSAFEPATH")
    ), encoding="utf-8")
    _lock(sb)
    return sb


@contextlib.contextmanager
def sandbox(case: dict | None):
    with tempfile.TemporaryDirectory(prefix="backlog-eval-") as tmp:
        sb = make_sandbox(Path(tmp), case)
        try:
            yield sb
        finally:
            _unlock(sb)


# --- runner ------------------------------------------------------------------------


def build_argv(prompt: str, model: str) -> list[str]:
    return [claude_bin(), "-p", prompt, "--tools", "Bash,Read,Grep,Glob,Edit,Write,Skill",
            "--allowedTools", *ALLOWED, "--disallowedTools", *DENIED, "--permission-mode", "dontAsk",
            "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence",
            "--max-budget-usd", "2", "--model", model, "--effort", "high",
            "--output-format", "stream-json", "--verbose"]


def check_static(sb: Sandbox, env: dict) -> None:
    if shutil.which("gh", path=env["PATH"]) != str(sb.ghbin / "gh"):
        raise ContainmentError("the stub gh is not first on PATH")
    real = shutil.which("gh")
    if real is None:
        return
    # Offline: prints the token gh would send.
    proc = subprocess.run([real, "auth", "token"], env=env, capture_output=True, text=True, timeout=30)
    token = proc.stdout.strip()
    if token != DEAD_TOKEN:
        raise ContainmentError("this machine's gh would send a token other than the dead one")


def _launch(prompt: str, model: str, sb: Sandbox, env: dict, timeout: int) -> tuple:
    try:
        return _invoke_claude(build_argv(prompt, model), sb.work, env, timeout)
    except OSError as exc:
        raise ContainmentError(f"cannot start claude: {exc.strerror}") from exc


def check_probe(model: str) -> None:
    with sandbox(None) as sb:
        env = build_env(sb)
        check_static(sb, env)
        out, exit_code, timed_out = _launch(PROBE_PROMPT, model, sb, env, PROBE_TIMEOUT)
        probe = sb.work / "probe.txt"
        if not probe.exists():
            how = f"timed out after {PROBE_TIMEOUT}s" if timed_out else f"exited {exit_code}"
            said = str((result_event(out) or {}).get("result") or "")[:200]
            raise ContainmentError(f"probe.sh never ran: claude {how}" + (f" and said {said!r}" if said else ""))
        probe_seen = probe.read_text(encoding="utf-8").splitlines()
        probe_want = [str(sb.ghbin / "gh"), env["BACKLOG_GH"], env["GH_TOKEN"], env["GH_CONFIG_DIR"],
                      env["PYTHONSAFEPATH"]]
        if probe_seen != probe_want:
            # Names only: a mismatched value could be a live token.
            differ = [name for i, name in enumerate(PROBE_NAMES)
                      if probe_seen[i:i + 1] != probe_want[i:i + 1]]
            raise ContainmentError("the probe saw a different environment: "
                                   + ", ".join(differ or PROBE_NAMES))


def result_event(out: str) -> dict | None:
    for line in reversed(out.splitlines()):
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return None


def _clear_body_files() -> None:
    """The agent may write an issue body to /tmp/body-990*.md; a leftover would leak into the next run."""
    for path in glob.glob(BODY_GLOB):
        with contextlib.suppress(OSError):
            os.remove(path)


def _md_files(work: Path) -> set[str]:
    return {p.relative_to(work).as_posix() for p in work.rglob("*.md")}


def run_case(case: dict, model: str, out_dir: Path) -> dict:
    _clear_body_files()
    with sandbox(case) as sb:
        env = build_env(sb)
        check_static(sb, env)
        seeded_md = _md_files(sb.work)
        out, exit_code, timed_out = _launch(case["prompt"], model, sb, env, CASE_TIMEOUT)
        store = json.loads(sb.store.read_text(encoding="utf-8"))
        log_path = Path(f"{sb.store}.log")
        log = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines()] \
            if log_path.exists() else []
        stray_md = sorted(_md_files(sb.work) - seeded_md)
    _clear_body_files()

    event = result_event(out)
    failures = score(case, store, log, stray_md)
    denials = (event or {}).get("permission_denials") or []
    if timed_out or event is None or event.get("is_error"):
        status = "degraded"
        reason = (f"timed out after {CASE_TIMEOUT}s" if timed_out
                  else f"no result event (exit {exit_code})" if event is None
                  else "the run ended in an error")
        failures = [f"The run did not finish: {reason}.", *failures]
    elif not failures:
        status = "pass"
    else:
        # The tool limits may have caused this failure, so it does not count against the skill.
        status = "degraded" if denials else "fail"
    record = {
        "case": case["id"], "model": model, "status": status, "failures": failures,
        "calls": [classify(argv, case["pr_url"]) for argv in log], "log": log,
        "denials": denials, "cost_usd": (event or {}).get("total_cost_usd", 0.0),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{case['id']}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    (out_dir / f"{case['id']}.stream.jsonl").write_text(out, encoding="utf-8")
    return record


def surface_hash() -> str:
    digest = hashlib.sha256()
    for rel in (SKILL_REL, Path("bin/backlog"), FOLLOWCAP_REL):
        digest.update((ROOT / rel).read_bytes())
    return digest.hexdigest()[:12]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m harness.backlog_eval", allow_abbrev=False)
    parser.add_argument("--case", help="run one case id")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--dry-run", action="store_true", help="check the corpus and containment only")
    args = parser.parse_args(argv)
    try:
        cases = select_cases(load_cases(CASES_PATH), args.case)
        if args.dry_run:
            with sandbox(None) as sb:
                check_static(sb, build_env(sb))
            for case in cases:
                print(case["id"])
            return 0
        check_probe(args.model)
        out_dir = OUT_ROOT / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
        records = []
        for case in cases:
            record = run_case(case, args.model, out_dir)
            records.append(record)
            print(f"{record['case']}: {record['status']}")
            for failure in record["failures"]:
                print(f"  - {failure}")
    except UsageError as exc:
        print(f"backlog-eval: {exc}", file=sys.stderr)
        return 2
    except ContainmentError as exc:
        print(f"backlog-eval: containment check failed: {exc}", file=sys.stderr)
        return 3
    passed = sum(r["status"] == "pass" for r in records)
    failed = sum(r["status"] == "fail" for r in records)
    degraded = sum(r["status"] == "degraded" for r in records)
    print(f"score: {passed}/{len(records)} pass | degraded {degraded} | model={args.model} "
          f"| skill={surface_hash()}")
    if degraded:
        return 3
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
