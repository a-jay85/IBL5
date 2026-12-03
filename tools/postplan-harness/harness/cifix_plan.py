"""Phase 7 plan guard: snapshot, restore, crash recovery and the row-edit proof.

The ci-fix LLM can write the plan file. This module is the only Phase 7 code that writes
it back. The harness copies the plan before each attempt and restores it in a `finally`
after the attempt, so an unproven fixer edit never outlives the attempt. A sidecar written
before the LLM call lets `recover` revert an edit a crashed run left behind.

`judge_edit` decides whether the fixer's version may republish. It mirrors the fix round's
stale-row repair and proof (`fix_round._repair_stale_rows`, `_prove_mutations`): only the
`match:` lines of at most `MAX_ROWS` stale rows may move, and every changed row must trip on
the repaired copy with nothing newly holding. With no proof runner the edit always holds.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass

from . import mutation_repair, statefile
from .state import HarnessError

RESTORE_FAILED = "ci-fix-plan-restore-failed"
SNAPSHOT_FAILED = "ci-fix-plan-snapshot-failed"
SIDECAR_SUFFIX, ORIG_SUFFIX = ".ci-fix-plan.json", ".ci-fix-plan.orig.md"
FIXER_COPY, REPAIRED_COPY, EDIT_DIFF = "plan-fixer.md", "ci-fix-repaired-plan.md", "plan-edit.diff"
ROW_NOTE = "plan-row-change.md"  # the fixer's needed-row note, written in the attempt dir
TEXT_CAP = 6000


@dataclass(frozen=True)
class PlanGuard:
    plan_path: str
    sha256: str
    orig_path: str
    sidecar: str


@dataclass(frozen=True)
class PlanEditVerdict:
    action: str      # "publish" or "hold"
    reason: str
    record: dict     # apply_plan_repair input; {} on hold
    diff: str        # unified diff, original vs fixer, capped at TEXT_CAP chars


def _log(log, msg: str) -> None:
    if log is not None:
        log(msg)


def _paths(state_dir: str, slug: str) -> tuple[str, str]:
    base = os.path.join(state_dir, statefile.safe_slug(slug))
    return base + SIDECAR_SUFFIX, base + ORIG_SUFFIX


def _atomic_write(path: str, data: bytes) -> None:
    """Write `data` to `path` through a temp file in the same dir, then os.replace."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".ci-fix-plan.")
    replaced = False
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if os.path.exists(path):
            try:
                os.chmod(tmp, os.stat(path).st_mode & 0o7777)
            except OSError:
                pass
        os.replace(tmp, path)
        replaced = True
    finally:
        if not replaced:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _read_or_none(path: str) -> bytes | None:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def snapshot(plan_path, state_dir, slug, log) -> PlanGuard | None:
    """Copy the plan aside and write the crash sidecar before the fixer runs.

    None when there is no plan file or no state dir to keep the copy in."""
    if not plan_path or not state_dir or not os.path.isfile(plan_path):
        return None
    recover(state_dir, slug, log=log)
    sidecar, orig_path = _paths(state_dir, slug)
    try:
        os.makedirs(state_dir, exist_ok=True)
        with open(plan_path, "rb") as fh:
            data = fh.read()
        digest = hashlib.sha256(data).hexdigest()
        _atomic_write(orig_path, data)
        meta = {"plan_path": os.path.abspath(plan_path), "sha256": digest,
                "orig": orig_path, "slug": slug,
                "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        _atomic_write(sidecar, json.dumps(meta).encode("utf-8"))
    except OSError as exc:
        raise HarnessError(SNAPSHOT_FAILED, f"could not snapshot plan {plan_path}: {exc}") from exc
    return PlanGuard(plan_path, digest, orig_path, sidecar)


def restore(guard, fix_dir, log) -> str | None:
    """Put the snapshot bytes back and clear the sidecar.

    Returns the path of the fixer's copy when the plan changed, else None."""
    if guard is None:
        return None
    fixer_path = None
    try:
        with open(guard.orig_path, "rb") as fh:
            orig = fh.read()
        current = _read_or_none(guard.plan_path)
        if current != orig:
            os.makedirs(fix_dir, exist_ok=True)
            fixer_path = os.path.join(fix_dir, FIXER_COPY)
            with open(fixer_path, "wb") as fh:
                fh.write(current if current is not None else b"")
            _atomic_write(guard.plan_path, orig)
        _remove(guard.sidecar)
        _remove(guard.orig_path)
    except OSError as exc:
        raise HarnessError(RESTORE_FAILED, f"could not restore plan {guard.plan_path}: {exc}") from exc
    if fixer_path:
        _log(log, f"phase7 ci-fix: plan file restored after the fixer edited it; fixer copy at {fixer_path}")
    return fixer_path


def recover(state_dir, slug, log=None) -> str | None:
    """Revert a plan edit a crashed ci-fix attempt left behind. Idempotent.

    Returns the path of the kept discarded copy, or None. An unreadable sidecar fails closed."""
    if not state_dir:
        return None
    sidecar, _ = _paths(state_dir, slug)
    if not os.path.exists(sidecar):
        return None
    try:
        with open(sidecar, encoding="utf-8") as fh:
            meta = json.load(fh)
        plan_path = meta["plan_path"]
        orig_path = meta["orig"]
        if not isinstance(plan_path, str) or not isinstance(orig_path, str) or not plan_path:
            raise TypeError("sidecar paths are not strings")
        with open(orig_path, "rb") as fh:
            saved = fh.read()
        if hashlib.sha256(saved).hexdigest() != meta["sha256"]:
            raise ValueError("orig copy does not match the recorded sha256")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HarnessError(RESTORE_FAILED, f"unreadable ci-fix plan sidecar {sidecar}: {exc}") from exc
    discarded = None
    try:
        current = _read_or_none(plan_path)
        if current != saved:
            if current is not None:
                stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
                discarded = os.path.join(
                    state_dir, f"{statefile.safe_slug(slug)}.ci-fix-plan.discarded-{stamp}.md")
                with open(discarded, "wb") as fh:
                    fh.write(current)
            _atomic_write(plan_path, saved)
        _remove(sidecar)
        _remove(orig_path)
    except OSError as exc:
        raise HarnessError(RESTORE_FAILED, f"could not recover plan {plan_path}: {exc}") from exc
    if current != saved:
        _log(log, f"postplan: reverted unproven ci-fix plan edit (kept as {discarded or 'nothing: plan was deleted'})")
    return discarded


def _hold(reason: str, diff: str) -> PlanEditVerdict:
    return PlanEditVerdict("hold", reason, {}, diff)


def judge_edit(plan_path, fixer_path, *, worktree, git, mutation_check, deadline, out_dir,
               now=time.time) -> PlanEditVerdict:
    """Publish the fixer's plan only when it is a proven match-only repair of stale rows."""
    try:
        with open(plan_path, "rb") as fh:
            orig_bytes = fh.read()
        with open(fixer_path, "rb") as fh:
            fixer_bytes = fh.read()
    except OSError:
        return _hold("unreadable", "")
    orig_text = orig_bytes.decode("utf-8", "surrogateescape")
    fixer_text = fixer_bytes.decode("utf-8", "surrogateescape")
    diff = "".join(difflib.unified_diff(orig_text.splitlines(keepends=True),
                                        fixer_text.splitlines(keepends=True),
                                        fromfile="plan.md", tofile="plan-fixer.md"))
    if len(diff) > TEXT_CAP:
        diff = diff[:TEXT_CAP] + "\n… (truncated)\n"
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, EDIT_DIFF), "w", encoding="utf-8",
                  errors="surrogateescape") as fh:
            fh.write(diff)
    except OSError:
        pass

    old_rows = mutation_repair.parse_rows(plan_path, worktree)
    new_rows = mutation_repair.parse_rows(fixer_path, worktree)
    if old_rows is None or new_rows is None:
        return _hold("reparse-failed", diff)
    old_by_id = {r.row: r for r in old_rows}
    changed = [n.row for n in new_rows if n.row in old_by_id and old_by_id[n.row].match != n.match]
    if len(changed) > mutation_repair.MAX_ROWS:
        return _hold("too-many-rows", diff)
    # Row-level checks first, so a changed replace/check/file names its row in the reason.
    try:
        repair_diff = git.diff_vs_base()
    except HarnessError:
        repair_diff = None
    reasons = mutation_repair.validate_repair(old_rows, new_rows, set(changed),
                                              read_file=git.read_worktree_file, diff=repair_diff)
    if reasons:
        return _hold("validate: " + "; ".join(reasons), diff)
    if not changed:
        return _hold("non-match-edit", diff)
    # Byte-exact rebuild: any byte outside the changed match lines holds the whole edit.
    new_by_id = {r.row: r for r in new_rows}
    rebuilt = orig_text
    for row_id in changed:
        rebuilt = mutation_repair.rewrite_match(rebuilt, row_id, new_by_id[row_id].match)
        if rebuilt is None:
            return _hold("rewrite-refused", diff)
    if rebuilt != fixer_text:
        return _hold("non-match-edit", diff)
    if mutation_check is None:
        return _hold("mutation-unproven", diff)
    remaining = int(deadline - now())
    if remaining <= 0:
        return _hold("no-time", diff)
    before = mutation_check(plan_path, remaining)
    if before is None:
        return _hold("mutation-unproven", diff)
    if before.tree_suspect:
        return _hold("tree-suspect", diff)
    _held, stale = mutation_repair.eligible_rows(before.holding)
    if not set(changed) <= set(stale):
        return _hold("row-not-stale", diff)
    copy_path = os.path.join(out_dir, REPAIRED_COPY)
    try:
        with open(copy_path, "wb") as fh:
            fh.write(fixer_bytes)
    except OSError:
        return _hold("unreadable", diff)
    before_ids = mutation_repair.holding_row_ids(before.holding)
    after = mutation_check(copy_path, max(1, int(deadline - now())))
    if not mutation_repair.proof_ok(after, changed, before_ids):
        return _hold("mutation-unproven", diff)
    record = {"row_repairs": [{"row": row_id, "file": new_by_id[row_id].file,
                               "old_match": old_by_id[row_id].match,
                               "new_match": new_by_id[row_id].match} for row_id in changed],
              "repaired_plan": copy_path,
              "plan_sha256": hashlib.sha256(orig_bytes).hexdigest()}
    return PlanEditVerdict("publish", "proven", record, diff)


def read_row_note(fix_dir) -> str:
    """The fixer's needed-row note, stripped and capped; "" when missing or unreadable."""
    if not fix_dir:
        return ""
    try:
        with open(os.path.join(fix_dir, ROW_NOTE), encoding="utf-8", errors="replace") as fh:
            text = fh.read().strip()
    except OSError:
        return ""
    if len(text) > TEXT_CAP:
        text = text[:TEXT_CAP] + "\n… (truncated)"
    return text
