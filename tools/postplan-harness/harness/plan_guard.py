"""Plan-file guard (backlog#2424): no agent seat may change the plan file.

Every write-capable call_tooled runs between an in-memory snapshot of the plan
file and a byte compare. A change is restored at once and recorded as a hold
reason. A snapshot or restore failure is recorded as a hold too (fail closed).
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass

from . import usage_pause

CIFIX_PURPOSE = "ci-fix"
_DEFAULT_DENIED = ("Bash", "Agent")
_UNREADABLE = object()
REFUSAL_HOLD = ("ci-fix proposed a PR body that changes the plan-checks block; refused. "
                "A human must fix the stale plan-checks row")


@dataclass(frozen=True)
class GuardEvent:
    purpose: str
    kind: str      # restored | restore-failed | snapshot-failed | refused
    reason: str


def hold_reason(purpose: str, kind: str) -> str:
    if kind == "restored" and purpose == CIFIX_PURPOSE:
        return ("ci-fix edited the plan file's plan-checks rows; the harness restored it. "
                "A human must fix the stale plan-checks row")
    if kind == "restored":
        return (f"{purpose} edited the plan file; the harness restored it. "
                "A human must check the plan's plan-checks rows")
    if kind == "restore-failed":
        return (f"{purpose} edited the plan file and the harness could not restore it. "
                "A human must check the plan file")
    return (f"the harness could not read the plan file before {purpose} ran. "
            "A human must check the plan file")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path):
    """Plan bytes, or None when the file is absent. Other OSErrors propagate."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def restore(path, data) -> bool:
    """Put the snapshot back and prove it by re-reading. False on any failure."""
    try:
        if data is None:
            if os.path.exists(path):
                os.remove(path)
            return not os.path.exists(path)
        with open(path, "wb") as fh:
            fh.write(data)
        back = _read(path)
    except OSError:
        return False
    return back is not None and _sha(back) == _sha(data)


class _Guard:
    def __init__(self, inner, plan_path, audit_dir, log):
        self.inner, self.plan_path = inner, plan_path
        self.audit_dir, self.log = audit_dir, log
        self.events: list[GuardEvent] = []
        self.prior = None   # a prior run's reasons, read once (see standing())

    def __call__(self, *args, **kw):
        purpose = args[0] if args else kw.get("purpose", "?")
        if not self.plan_path:
            return self.inner(*args, **kw)
        if not usage_pause.tools_can_write(kw.get("allowed_tools", ()),
                                           kw.get("denied_tools", _DEFAULT_DENIED)):
            return self.inner(*args, **kw)
        try:
            before = _read(self.plan_path)
        except OSError:
            self._note(purpose, "snapshot-failed")
            return self.inner(*args, **kw)
        try:
            return self.inner(*args, **kw)
        finally:
            self._check(purpose, before)

    def _check(self, purpose, before):
        try:
            after = _read(self.plan_path)
        except OSError:
            after = _UNREADABLE
        if after == before:
            return
        self._save_audit(purpose, after)
        kind = "restored" if restore(self.plan_path, before) else "restore-failed"
        self._note(purpose, kind)

    def _save_audit(self, purpose, after):
        if not self.audit_dir or not isinstance(after, bytes):
            return
        try:
            os.makedirs(self.audit_dir, exist_ok=True)
            name = f"{purpose}-{len(self.events) + 1}.edited.md"
            with open(os.path.join(self.audit_dir, name), "wb") as fh:
                fh.write(after)
        except OSError:
            pass   # the audit copy is best-effort; the restore and hold are not

    def _note(self, purpose, kind, reason=None):
        self.events.append(GuardEvent(purpose, kind, reason or hold_reason(purpose, kind)))
        if self.log:
            self.log(f"plan-guard: {purpose} -> {kind}")


def install(llm, plan_path, audit_dir=None, log=None) -> None:
    """Wrap llm.call_tooled once. A plan-blind run is wrapped too, so a refused
    proposal is still recorded; it just takes no snapshot."""
    guard = getattr(llm, "_plan_guard", None)
    if guard is not None:
        if guard.plan_path != plan_path:
            guard.prior = None
        guard.plan_path, guard.audit_dir, guard.log = plan_path, audit_dir, log
        return
    inner = getattr(llm, "call_tooled", None)
    if not callable(inner):
        return
    guard = _Guard(inner, plan_path, audit_dir, log)
    llm._plan_guard = guard
    llm.call_tooled = guard


def _events(llm):
    guard = getattr(llm, "_plan_guard", None)
    return list(guard.events) if guard is not None else []


def note_refusal(llm) -> None:
    guard = getattr(llm, "_plan_guard", None)
    if guard is not None:
        guard._note(CIFIX_PURPOSE, "refused", REFUSAL_HOLD)


def cifix_stop(llm) -> str:
    """The first hold reason a ci-fix call produced this run, or ""."""
    for ev in _events(llm):
        if ev.purpose == CIFIX_PURPOSE:
            return ev.reason
    return ""


def hold_reasons(llm) -> tuple:
    return tuple(dict.fromkeys(ev.reason for ev in _events(llm)))


def merge_holds(holding, reasons):
    """Plan checks holds plus reasons, deduped. None (step did not run) stays None."""
    if holding is None:
        return None
    out = list(holding)
    out += [r for r in reasons if r not in out]
    return tuple(out)


def standing(llm, load) -> tuple:
    """A prior run's reasons, read once per run. The harness's own later commits
    change the diff, and they must not release a hold that stood at the start."""
    guard = getattr(llm, "_plan_guard", None)
    if guard is None:
        return load()
    if guard.prior is None:
        guard.prior = load()
    return guard.prior


def guard_arming(gh, blockers) -> None:
    """Register the callable that says why this PR must not be armed."""
    gh._plan_guard_blockers = blockers


def arm_blockers(gh) -> tuple:
    blockers = getattr(gh, "_plan_guard_blockers", None)
    if not callable(blockers):
        return ()
    try:
        return tuple(blockers())
    except Exception as exc:  # noqa: BLE001 - fail closed
        return (f"the plan-guard check failed ({type(exc).__name__}). "
                "A human must check the plan file",)


def standing_stop(gh) -> str:
    """Why ci-fix must not start while a plan-guard hold stands, or ""."""
    return "a plan-guard hold already stands on this PR" if arm_blockers(gh) else ""


def _record_path(state_dir, slug):
    return os.path.join(state_dir, "plan-guard", f"{slug}.json")


def has_record(state_dir, slug) -> bool:
    """True when a hold record exists (or cannot be ruled out) for this slug."""
    if not (state_dir and slug):
        return False
    try:
        os.stat(_record_path(state_dir, slug))
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True   # cannot tell; let persisted_reasons fail closed
    return True


def persist(state_dir, slug, key, reasons) -> bool:
    """Record the hold against the plan+diff key so a rerun holds too."""
    if not (state_dir and slug and key and reasons):
        return False
    path = _record_path(state_dir, slug)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"key": key, "reasons": list(reasons)}, fh)
        os.replace(path + ".tmp", path)
    except OSError:
        return False
    return True


def persisted_reasons(state_dir, slug, key) -> tuple:
    """Recorded reasons. () when no record exists or the plan or PR diff changed.
    An unreadable record holds. An unknown current key ("") keeps the hold."""
    if not (state_dir and slug):
        return ()
    path = _record_path(state_dir, slug)
    unreadable = (f"the plan-guard hold record at {path} is unreadable. "
                  "A human must check the plan file and delete the record",)
    try:
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
    except FileNotFoundError:
        return ()
    except (OSError, ValueError):
        return unreadable
    if not isinstance(rec, dict) or not isinstance(rec.get("reasons"), list):
        return unreadable
    if key and rec.get("key") != key:
        return ()
    return tuple(str(r) for r in rec["reasons"])
