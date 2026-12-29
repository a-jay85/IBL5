"""Pre-fire code review record and its fail-closed carry predicate.

The implementation session runs post-plan's code review before it fires
(`bin/lib/prefire-verify --stage review` -> `runner.py --mode prefire-review`).
That run writes one record per branch under the running harness's `out/state/`.
Post-plan reuses the record's review arm only when every key field matches the
diff it is about to review; any other state declines into today's full review.

The `review` arm has the reviewcache arm shape, so `reviewcache.restore_review`
deserializes it unchanged. A pre-fire record has never been posted, so post-plan
posts it through `ReviewPhase.post_results` before it counts as reviewed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass

from harness import review_depth
from harness.statefile import safe_slug

SCHEMA_VERSION = 1
MAX_PREFIRE_RUNS = 2
FIX_BRANCH_RE = re.compile(r"(^|[-/])(bug)?fix(es|ed)?($|[-/])")
_ACTIONS = ("fixed", "declined")


def record_path(state_dir: str, slug: str) -> str:
    return os.path.join(state_dir, f"{safe_slug(slug)}.prefire-review.json")


def _git(worktree: str, args: list[str], env: dict | None = None) -> str:
    proc = subprocess.run(["git", "-C", worktree, *args], capture_output=True, text=True,
                          env=env, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout


def synth_commit(worktree: str) -> str:
    """Commit the dirty tree (untracked files included) without touching index, HEAD or refs.

    Built in a copy of the index, with the same `add -A` scope as `LiveGit.stage_all`,
    so its tree equals what post-plan Phase 2 commits.
    """
    index = _git(worktree, ["rev-parse", "--git-path", "index"]).strip()
    if not os.path.isabs(index):
        index = os.path.join(worktree, index)
    fd, tmp_index = tempfile.mkstemp(prefix="prefire-index.")
    os.close(fd)
    try:
        if os.path.exists(index):
            # copy2 keeps the mtime: git re-reads a file edited in the index's own second only
            # while the index is not newer than that edit.
            shutil.copy2(index, tmp_index)
        else:
            os.remove(tmp_index)
        env = dict(os.environ)
        env["GIT_INDEX_FILE"] = tmp_index  # synth-temp-index
        _git(worktree, ["add", "-A"], env)  # synth-add-all
        tree = _git(worktree, ["write-tree"], env).strip()
        return _git(worktree, ["commit-tree", tree, "-p", "HEAD", "-m", "prefire-review"], env).strip()
    finally:
        try:
            os.remove(tmp_index)
        except FileNotFoundError:
            pass


@dataclass(frozen=True)
class CarryKey:
    slug: str
    diff_id: str
    plan_hash: str
    review_version: str
    depth: str
    stacked: bool
    fix_title: bool


def load(state_dir: str, slug: str) -> tuple[dict | None, str]:
    try:
        with open(record_path(state_dir, slug)) as fh:
            doc = json.load(fh)
    except FileNotFoundError:
        return None, "no pre-fire record"
    except (OSError, ValueError) as e:
        return None, f"unreadable record: {e}"
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA_VERSION:  # load-schema
        return None, "record schema mismatch"
    return doc, ""


def save(state_dir: str, slug: str, doc: dict) -> None:
    """Atomic write (tmp file + os.replace). Raises OSError; the writer maps it to exit 3."""
    path = record_path(state_dir, slug)
    os.makedirs(state_dir, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w") as fh:
            fh.write(json.dumps(doc, indent=1, sort_keys=True))
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def consume(state_dir: str, slug: str) -> None:
    """Drop the record. Best effort: an unwritable state dir never fails the run."""
    try:
        os.remove(record_path(state_dir, slug))
    except OSError:
        pass


def same_cycle(record: dict, plan_hash: str) -> bool:
    """True when this run continues the record's fire attempt, so its run cap applies.

    Only a changed plan resets the cap. A changed diff never does, with or without
    `--dispositions`. Earlier findings carry into `retain_prior` either way.
    """
    return record.get("plan_hash") == plan_hash  # cycle-plan


def decline_reason_for(record: dict | None, current: CarryKey) -> str:
    if record is None:  # decline-missing
        return "no pre-fire record"
    if not current.plan_hash:  # decline-plan-blind
        return "plan-blind run"
    if (record.get("branch"), record.get("slug")) != (current.slug, current.slug):  # decline-branch
        return f"record for branch {record.get('branch')}"
    if current.stacked:  # decline-stacked
        return "stacked branch"
    if not current.diff_id or record.get("diff_id") != current.diff_id:  # decline-diff
        return "diff changed since pre-fire review"
    if record.get("plan_hash") != current.plan_hash:  # decline-plan
        return "plan changed"
    if record.get("review_version") != current.review_version:  # decline-version
        return "review code changed"
    if record.get("depth") not in (current.depth, review_depth.DEEP):  # decline-depth
        return f"review depth {record.get('depth')} shallower than {current.depth}"
    if current.fix_title and record.get("root_cause_checked") is not True:  # decline-root-cause
        return "post-plan title is fix: and the record ran no root-cause check"
    if not isinstance(record.get("review"), dict):  # decline-arm
        return "no review arm"
    return ""


def carry_predicate(record: dict | None, current: CarryKey) -> tuple[dict | None, str]:
    """(review arm, "") when the record may stand in for post-plan's review, else (None, reason)."""
    decline_reason = decline_reason_for(record, current)
    if decline_reason:  # carry-decline-gate
        return None, decline_reason
    return record["review"], ""  # carry-accept


def parse_dispositions(path: str) -> list[dict]:
    """A bare JSON list of {path, line, action: fixed|declined, reason}. Raises ValueError."""
    with open(path) as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError("dispositions must be a bare JSON list")
    out = []
    for i, d in enumerate(data):
        if not isinstance(d, dict):
            raise ValueError(f"disposition[{i}] is not an object")
        if not isinstance(d.get("path"), str) or not d["path"]:
            raise ValueError(f"disposition[{i}].path must be a non-empty string")
        line = d.get("line")
        if not isinstance(line, int) or isinstance(line, bool):
            raise ValueError(f"disposition[{i}].line must be an int")
        action = d.get("action")
        if action not in ("fixed", "declined"):  # disp-action
            raise ValueError(f"disposition[{i}].action must be fixed or declined")
        if not isinstance(d.get("reason", ""), str):
            raise ValueError(f"disposition[{i}].reason must be a string")
        out.append({"path": d["path"], "line": line, "action": action,
                    "reason": d.get("reason", "")})
    return out


def retain_prior(prior: dict, per_file: dict, findings: list, scored: list,
                 dispositions: list[dict]) -> tuple[list, list]:
    """Keep first-run findings a second review did not re-find.

    A prior finding drops only when the implementer marked it `fixed` AND its file's
    patch-id changed since the first run. A current finding with the same source, path and
    line also stands in for a prior one, so a reworded re-find is not posted twice. A
    `declined` prior is stood in for only by an exact-body match on that key, or by the
    moved-line match. Dispositions never drop a current finding.
    """
    from harness import reviewcache

    arm = prior.get("review")
    if not isinstance(arm, dict):
        raise ValueError("prior record has no review arm")
    restored = reviewcache.restore_review(arm, arm.get("gates"))
    if restored is None:
        raise ValueError("prior record's review arm does not restore")
    prior_findings, _gates, prior_scored, _deg = restored
    prior_per_file = prior.get("per_file") or {}
    # A disposition names only a line, so any `declined` on that line keeps all of it.
    declined = {(d["path"], d["line"]) for d in dispositions if d["action"] == "declined"}
    fixed = {(d["path"], d["line"]) for d in dispositions if d["action"] == "fixed"} - declined
    out_f, out_s = list(findings), list(scored)

    def key(f):
        return (f.source, f.path, f.line)

    def changed(f):
        return bool(prior_per_file) and bool(per_file) \
            and prior_per_file.get(f.path) != per_file.get(f.path)

    open_priors = [f for f in prior_findings
                   if not ((f.path, f.line) in fixed and changed(f))]  # retain-prior
    # Each current finding absorbs at most one same-source, same-line prior; exact bodies first.
    unclaimed = Counter(key(f) for f in findings)
    exact = Counter((key(f), f.body) for f in findings)
    absorbed: set[int] = set()
    for i, f in enumerate(open_priors):
        if exact[(key(f), f.body)] > 0:
            exact[(key(f), f.body)] -= 1
            unclaimed[key(f)] -= 1
            absorbed.add(i)
    for i, f in enumerate(open_priors):
        if i not in absorbed and (f.path, f.line) not in declined and unclaimed[key(f)] > 0:
            unclaimed[key(f)] -= 1
            absorbed.add(i)
    # Current findings with no same-line prior twin: each may absorb one prior whose line shifted.
    prior_keys = {key(f) for f in prior_findings}
    moved = Counter((f.path, f.body) for f in findings if key(f) not in prior_keys)
    # Only a prior appended below brings its scored row back.
    kept_rows: set[tuple] = set()
    for i, f in enumerate(open_priors):
        if i in absorbed:
            continue
        if changed(f) and moved[(f.path, f.body)] > 0:  # retain-moved
            moved[(f.path, f.body)] -= 1
            continue
        out_f.append(f)
        kept_rows.add((*key(f), f.body[:160]))
    for s in prior_scored:
        row = (s.get("source"), s.get("path"), s.get("line"), s.get("body_head"))
        if row in kept_rows and s not in out_s:
            out_s.append(s)
    return out_f, out_s
