"""The tested-proof receipt: one PR comment that says what ran and what changed.

This module is the one owner of the marker format. Shell callers read it through
bin/outcome-verdict. The comment is public, so a receipt holds typed fields only. Each one is
checked against a closed set or a narrow pattern, and a value outside its shape raises
ValueError before anything posts. There is no free-text field, so no secret scan is needed.

Freshness is a patch key: `git patch-id --stable` over the proof paths and changed test files.
A clean rebase or a docs commit keeps the key. A change to a behavior path moves it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass, replace
from typing import Callable, Iterable, Mapping, Sequence

from .labels import TRUSTED_LOGIN
from .outcome_verdict import RUN_LEVELS, LevelReport, is_test_file, split_diff

# Report-only until the trial counts in the ADR meet the bar. This is the only flip site.
ENFORCE = False
OK_STATES = ("exempt", "wording", "pass")
LIMIT_CODES = ("github-actions", "discord", "email", "claude-api", "production", "launchd", "jsb-vm")
RESULTS = ("pass", "failed", "could-not-run")
STEP_KINDS = ("success", "repeat", "refuse", "planned-row")
MODES = ("browser", "cli", "sql")
# Why a run did not pass. A closed list, because the reason is printed on a public PR.
REASONS = (
    "needs-test-with-failing-side", "passes-without-change", "refactor-claim-with-test-change",
    "refactor-tests-fail", "tests-fail-with-change", "needs-dry-run-row", "real-run-exit",
    "bootstrap", "no-snapshot", "user-owned-stack", "snapshot-load-timeout", "stack-start",
    "fence-preflight", "step-not-in-fence-log", "live-check-failed", "session-ended-early",
    "stage-budget", "diff-unreadable", "other",
)
MARKER_PREFIX = "<!-- ibl5-proof:"
MARKER_OPEN = "<!-- ibl5-proof:v1 -->"
DATA_OPEN = "<!-- ibl5-proof-data "
TRUSTED_AUTHORS = (TRUSTED_LOGIN,)

DATA_SOURCE_RE = re.compile(r"^(fixture|snapshot:\d{4}-\d{2}-\d{2}|jsb-vm)$")
_CONTROL_RE = re.compile(r"^[A-Za-z0-9_./-]{1,200}$")
_ROW_RE = re.compile(r"^\d{1,3}$")
# The short uppercase suffix is for real names such as ibl_votes_ASG and ibl_votes_EOY.
_TABLE_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}(?:_[A-Z]{1,8})?$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_LOGIN_RE = re.compile(r"^[A-Za-z0-9-]{1,39}$")
_WORKFLOW_RE = re.compile(r"^\.github/workflows/[a-z0-9-]{1,80}\.ya?ml$")
_MAX_COUNT = 10 ** 9


def enforce_on() -> bool:
    """IBL5_PROOF_ENFORCE=1 forces the hold on. No value turns it off."""
    return ENFORCE or os.environ.get("IBL5_PROOF_ENFORCE") == "1"


@dataclass(frozen=True)
class Step:
    kind: str
    mode: str
    control: str                       # a diff control, or a plan row number
    tables: tuple[str, ...] = ()
    rows_before: int | None = None
    rows_after: int | None = None
    result: str = "pass"
    limit: str = ""                    # why this step could not run for real


@dataclass(frozen=True)
class Receipt:
    login: str
    head: str
    levels: tuple[str, ...]
    source: str
    patch_key: str
    steps: tuple[Step, ...] = ()
    result: str = "pass"
    reason: str = ""
    limits: tuple[str, ...] = ()
    workflows: tuple[str, ...] = ()    # workflow files whose own green run on the head counts
    controls: tuple[str, ...] = ()     # the diff controls the harness picked


# ---------------------------------------------------------------- validators

def _need(ok: bool, name: str) -> None:
    if not ok:
        raise ValueError(f"proof receipt: bad {name}")   # never echo the value


def _match(pattern: re.Pattern, value, name: str) -> None:
    _need(isinstance(value, str) and pattern.fullmatch(value) is not None, name)


def _member(value, allowed, name: str) -> None:
    _need(isinstance(value, str) and value in allowed, name)


def check_receipt(r: Receipt) -> None:
    """Raise ValueError when any field is outside its shape."""
    _match(_LOGIN_RE, r.login, "login")
    _match(_HEX40_RE, r.head, "head")
    _match(_HEX40_RE, r.patch_key, "patch_key")
    _match(DATA_SOURCE_RE, r.source, "source")
    _member(r.result, RESULTS, "result")
    _member(r.reason, ("",) + REASONS, "reason")
    _need(bool(r.levels), "levels")
    for lv in r.levels:
        _member(lv, RUN_LEVELS, "levels")
    for code in r.limits:
        _member(code, LIMIT_CODES, "limits")
    for wf in r.workflows:
        _match(_WORKFLOW_RE, wf, "workflows")
    for c in r.controls:
        _match(_CONTROL_RE, c, "controls")
        _need(c.startswith("ibl5/"), "controls")
    for s in r.steps:
        _member(s.kind, STEP_KINDS, "step kind")
        _member(s.mode, MODES, "step mode")
        _member(s.result, RESULTS, "step result")
        _member(s.limit, ("",) + LIMIT_CODES, "step limit")
        _need(isinstance(s.control, str)
              and (s.control in r.controls or _ROW_RE.fullmatch(s.control) is not None),
              "step control")
        for t in s.tables:
            _match(_TABLE_RE, t, "step table")
        for n in (s.rows_before, s.rows_after):
            _need(n is None or (type(n) is int and 0 <= n <= _MAX_COUNT), "step count")


# ---------------------------------------------------------------- write

def _counts(s: Step) -> str:
    if s.rows_before is None or s.rows_after is None:
        return ""
    return f"{s.rows_before} → {s.rows_after}"


def render(receipt: Receipt) -> str:
    """The whole comment, built from the typed fields. ValueError means nothing posts."""
    check_receipt(receipt)
    r = receipt
    lines = [MARKER_OPEN, "## Tested proof", "",
             "| What | Value |", "|---|---|",
             f"| Result | {r.result}{f' ({r.reason})' if r.reason else ''} |",
             f"| Level | {', '.join(r.levels)} |",
             f"| Ran by | {r.login} |",
             f"| Head | `{r.head[:12]}` |",
             f"| Data | {r.source} |",
             f"| Not run for real | {', '.join(r.limits) or 'none'} |"]
    if r.workflows:
        lines.append("| Own run on the head counts | "
                     + ", ".join(f"`{w}`" for w in r.workflows) + " |")
    if r.steps:
        lines += ["", "| Step | How | Control | Tables | Rows | Result |", "|---|---|---|---|---|---|"]
        lines += [f"| {s.kind} | {s.mode} | `{s.control}` | "
                  f"{', '.join(f'`{t}`' for t in s.tables)} | {_counts(s)} | "
                  f"{s.result}{f' (limit: {s.limit})' if s.limit else ''} |" for s in r.steps]
    data = json.dumps(asdict(r), sort_keys=True, separators=(",", ":"))
    return "\n".join(lines) + f"\n\n{DATA_OPEN}{data} -->\n"


# ---------------------------------------------------------------- freshness

def patch_key(pr_diff_text: str, report: LevelReport) -> str:
    """Freshness key of the behavior patch, or "" when no proof path changed."""
    proof = set(report.proof_paths)
    if not proof:
        return ""
    kept = [f for f in split_diff(pr_diff_text)
            if f.path in proof or f.old_path in proof or is_test_file(f.path)]
    if not kept:
        return ""
    text = "".join(f.text if f.text.endswith("\n") else f.text + "\n" for f in kept if f.hunks)
    pid = ""
    if text:
        out = subprocess.run(["git", "patch-id", "--stable"], input=text, capture_output=True,
                             text=True, errors="replace", timeout=60, check=True).stdout.split()
        pid = out[0] if out else ""
    # patch-id skips mode changes, pure renames and binary files. Fold their headers in.
    extra = [ln for f in kept for ln in f.text.split("\n")[:8]
             if ln.startswith(("old mode ", "new mode ", "rename "))
             or (not f.hunks and ln.startswith(("diff --git ", "index ")))]
    if not extra and _HEX40_RE.fullmatch(pid):
        return pid
    return hashlib.sha1("\n".join([pid, *extra]).encode("utf-8", "replace")).hexdigest()


# ---------------------------------------------------------------- live rules

def validate_live(receipt: Receipt, required_controls: Iterable[str],
                  changed_tables: Iterable[str] | None) -> list[str]:
    """Why a live receipt is no proof, or an empty list.

    `changed_tables` is what the harness saw move. None skips that one check, for a reader
    that only has the comment.
    """
    bad: list[str] = []
    required = set(required_controls)
    changed = None if changed_tables is None else set(changed_tables)
    for code in receipt.limits:
        if code not in LIMIT_CODES:
            bad.append("limit outside the closed list")
    covered: set[str] = set()
    for s in receipt.steps:
        if s.limit:
            if s.limit not in LIMIT_CODES:
                bad.append("limit outside the closed list")
            if s.control in required or s.control in receipt.controls or s.mode == "browser":
                bad.append("limit on a diff control or a browser step")
            continue
        if s.result != "pass":
            bad.append(f"a {s.kind} step did not pass")
        if s.kind != "success":
            continue
        if s.rows_before is None or s.rows_after is None or s.rows_before == s.rows_after:
            bad.append("a success step changed no row count")
        elif not s.tables or (changed is not None and not set(s.tables) <= changed):
            bad.append("a success step names a table that did not change")
        else:
            covered.add(s.control)
    if not any(s.kind == "success" and not s.limit for s in receipt.steps):
        bad.append("no success step")
    if required - covered:
        bad.append(f"{len(required - covered)} changed control(s) with no success step")
    return list(dict.fromkeys(bad))


# ---------------------------------------------------------------- read

def _author(c: Mapping) -> str:
    who = c.get("author") or c.get("user") or {}
    return str(who.get("login") or "") if isinstance(who, Mapping) else ""


def parse_receipt(body: str) -> Receipt:
    """The receipt inside a marker comment. ValueError on any other shape."""
    text = body.replace("\r\n", "\n").lstrip()
    _need(text.startswith(MARKER_OPEN + "\n"), "marker version")
    data = [ln for ln in text.split("\n") if ln.startswith(DATA_OPEN)]
    _need(len(data) == 1 and data[0].rstrip().endswith(" -->"), "data line")
    raw = json.loads(data[0].rstrip()[len(DATA_OPEN):-len(" -->")])
    _need(isinstance(raw, dict), "data line")
    try:
        steps = tuple(Step(**{**s, "tables": tuple(s["tables"])}) for s in raw.pop("steps"))
        for name in ("levels", "limits", "workflows", "controls"):
            _need(isinstance(raw[name], list), name)
            raw[name] = tuple(raw[name])
        receipt = Receipt(steps=steps, **raw)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("proof receipt: bad schema") from exc
    check_receipt(receipt)
    return receipt


def summary_of(r: Receipt) -> dict:
    changed = [f"{t}:{s.rows_before}->{s.rows_after}" for s in r.steps
               if s.kind == "success" and not s.limit for t in s.tables]
    limits = list(dict.fromkeys([*r.limits, *(s.limit for s in r.steps if s.limit)]))
    return {"by": r.login, "data": r.source, "pressed": len(r.steps),
            "changed": changed, "limits": limits}


def read_state(comments: Sequence[Mapping], current_patch_key: str, report: LevelReport,
               workflow_runs: Mapping[str, bool] | Callable[[], Mapping[str, bool]] | None,
               ) -> tuple[str, str, dict]:
    """(state, reason, summary) for a PR. States: exempt, wording, pass, stale, missing,
    garbled, untrusted, failed, could-not-run."""
    if not report.levels:
        return report.label, "", {}
    marked = [c for c in comments
              if str(c.get("body") or "").lstrip().startswith(MARKER_PREFIX)]
    trusted = [c for c in marked if _author(c) in TRUSTED_AUTHORS]
    if not trusted:
        if marked:
            return "untrusted", "the only proof comment is from another author", {}
        return "missing", "no proof comment", {}
    newest = max(enumerate(trusted),
                 key=lambda ic: (str(ic[1].get("createdAt") or ic[1].get("created_at") or ""),
                                 ic[0]))[1]
    try:
        r = parse_receipt(str(newest["body"]))
    except ValueError:
        return "garbled", "the proof comment cannot be read", {}
    summary = summary_of(r)
    if not current_patch_key or r.patch_key != current_patch_key:
        return "stale", "the code changed after the proof", summary
    if not set(report.levels) <= set(r.levels):
        return "stale", "the proof covers a lower level", summary
    if r.result != "pass":
        return r.result, r.reason or r.result, summary
    if "live" in report.levels:
        problems = validate_live(r, report.controls, None)
        if problems:
            return "failed", problems[0], summary
    if r.workflows:
        runs = workflow_runs() if callable(workflow_runs) else (workflow_runs or {})
        for wf in r.workflows:
            if not runs.get(wf):
                return "missing", f"no green run of {wf} on the head", summary
    return "pass", "", summary


def card_line(state: str, report: LevelReport, summary: Mapping) -> str:
    """One `tested:` line for a PR card."""
    limits = summary.get("limits") or []
    line = (f"tested: {state} | level: {report.label} | by: {summary.get('by') or 'none'}"
            f" | data: {summary.get('data') or 'none'} | pressed: {summary.get('pressed') or 0}"
            f" | changed: {','.join(summary.get('changed') or []) or 'none'}"
            f" | limits: {','.join(limits) or 'none'}")
    return line + "".join(f" | not run for real: {c}" for c in limits)


# ---------------------------------------------------------------- GitHub reads

def _gh_pages(path: str) -> list:
    out = subprocess.run(["gh", "api", path, "--paginate", "--slurp"], capture_output=True,
                         text=True, timeout=120, check=True).stdout
    pages = json.loads(out)
    if not isinstance(pages, list):
        raise ValueError("unexpected gh reply")
    return pages


def fetch_comments(pr: int) -> list[dict]:
    return [c for page in _gh_pages(f"repos/{{owner}}/{{repo}}/issues/{int(pr)}/comments?per_page=100")
            for c in page]


def fetch_workflow_runs(head: str) -> dict[str, bool]:
    """Workflow file to "its newest run on this head is green"."""
    _match(_HEX40_RE, head, "head")
    newest: dict[str, tuple[str, bool]] = {}
    for page in _gh_pages(f"repos/{{owner}}/{{repo}}/actions/runs?head_sha={head}&per_page=100"):
        for run in page.get("workflow_runs") or []:
            path = str(run.get("path") or "").split("@")[0]
            at = str(run.get("created_at") or "")
            if path not in newest or at >= newest[path][0]:
                newest[path] = (at, run.get("conclusion") == "success")
    return {p: ok for p, (_, ok) in newest.items()}


def failed_receipt(base: Receipt, result: str, reason: str) -> Receipt:
    """`base` with a result that did not pass. A reason outside REASONS becomes `other`."""
    return replace(base, result=result, reason=reason if reason in REASONS else "other")
