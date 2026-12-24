"""Plan-file guard (backlog#2424): no agent seat may change the plan file.

Every write-capable call_tooled runs between a snapshot of the plan files and a
compare. The snapshot covers every file the next run could pick for this branch
(backlog#2426). A change is undone at once, the changed copy is kept under a name no
run picks, and a hold is recorded. A snapshot or restore failure is a hold too.

The snapshot is also on disk while the call runs, so a killed run is finished by the
SIGTERM handler (settle) or by the next run (recover).

One carve-out (backlog#2441): under the ci-fix purpose, an edit to only the
match:/replace: lines of rows the harness found NOT-APPLIED is kept when
plan_reanchor.judge accepts it. A refused edit is restored and held.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass

from . import plan_reanchor, usage_pause

CIFIX_PURPOSE = "ci-fix"
_DEFAULT_DENIED = ("Bash", "Agent")
_UNREADABLE = object()
_ABSENT = (None, None)
KEY_PREFIX = "v2:"   # a record without it predates change_id and cannot be compared
REFUSAL_HOLD = ("ci-fix proposed a PR body that changes the plan-checks block; refused. "
                "A human must fix the stale plan-checks row")


@dataclass(frozen=True)
class GuardEvent:
    purpose: str
    kind: str      # a hold_reason kind, or "refused"
    reason: str


def hold_reason(purpose: str, kind: str, why: str = "") -> str:
    if kind == "reanchor-refused":
        return (f"{purpose} re-anchored plan mutation rows and the harness refused it "
                f"({why or 'no reason recorded'}); the plan was restored. "
                "A human must re-anchor the NOT-APPLIED rows")
    if kind == "set-aside":
        return (f"{purpose} wrote a new plan file that a later run could pick; the harness "
                "renamed it to an `.agent-edit-` copy in the plans folder. "
                "A human must check that copy")
    if kind == "marker-failed":
        return (f"the harness could not save the plan snapshot before {purpose} ran. "
                "A human must check the plan file")
    if kind == "marker-unreadable":
        return ("a killed run left a plan snapshot the harness cannot read. "
                "A human must check the plan file")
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


def _read(path):
    """Plan bytes, or None when the file is absent. Other OSErrors propagate."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def _state(path):
    """(link target or None, bytes or None). _ABSENT when nothing is there."""
    return (os.readlink(path) if os.path.islink(path) else None), _read(path)


@dataclass(frozen=True)
class Snapshot:
    files: dict    # path -> _state(path), or _UNREADABLE after a call
    drift: bool    # no own-named plan existed, so a `<prefix>-<slug>.md` could be picked


def take_snapshot(plan_path, candidates, before=None) -> Snapshot:
    """The state of every plan file a run could pick. With `before`, read the same paths
    again plus any new name; an unreadable path is then a value, since it is a change."""
    own, drifted = candidates() if candidates else ([], [])
    paths = ([plan_path] if plan_path else []) + own + list(before.files if before else ())
    files = {}

    def add(names):
        for path in names:
            if path in files:
                continue
            try:
                files[path] = _state(path)
            except OSError:
                if before is None:
                    raise
                files[path] = _UNREADABLE

    add(paths)
    # A drift name is picked only when no own name exists. Otherwise it belongs to another
    # branch, and the folder is shared, so leave it alone.
    drift = before.drift if before else all(files[p] == _ABSENT for p in own)
    if drift:
        add(drifted)
    return Snapshot(files, drift)


def _put_back(path, was, now, copy) -> bool:
    """Move what is at `path` to `copy`, then write `was` back. False on any failure. A
    rename keeps the bytes of a human who saved the file at the same moment."""
    if now is _UNREADABLE:
        return False
    link, data = now
    try:
        if link is not None:
            if data is not None:
                with open(copy, "xb") as fh:
                    fh.write(data)
            os.unlink(path)
        elif data is not None:
            os.rename(path, copy)
        if was[0] is not None:
            os.symlink(was[0], path)
        if was[1] is not None and _read(path) != was[1]:
            with open(path, "wb" if was[0] is not None else "xb") as fh:
                fh.write(was[1])
        return _state(path) == was
    except OSError:
        return False


class _Guard:
    def __init__(self, inner, plan_path, audit_dir, log, worktree=None, *, slug="",
                 state_dir=None, candidates=None):
        self.inner, self.plan_path = inner, plan_path
        self.audit_dir, self.log = audit_dir, log
        self.worktree = worktree
        self.slug, self.state_dir, self.candidates = slug, state_dir, candidates
        self._allowed: frozenset = frozenset()
        self.report = ""
        self.reanchored: list[str] = []
        self.events: list[GuardEvent] = []
        self.prior = None   # a prior run's reasons, read once (see standing())
        self._inflight = None   # (purpose, Snapshot) while a write-capable call is open

    def __call__(self, *args, **kw):
        purpose = args[0] if args else kw.get("purpose", "?")
        if not (self.plan_path or self.candidates):
            return self.inner(*args, **kw)
        if not usage_pause.tools_can_write(kw.get("allowed_tools", ()),
                                           kw.get("denied_tools", _DEFAULT_DENIED)):
            return self.inner(*args, **kw)
        self.settle()   # a check that raised must not turn its edit into this baseline
        try:
            before = take_snapshot(self.plan_path, self.candidates)
        except OSError:
            self._note(purpose, "snapshot-failed")
            return self.inner(*args, **kw)
        # The harness computes the re-anchor set from the pre-call plan and tree; the
        # agent never supplies it. _check applies it only under the ci-fix purpose.
        if self.worktree and self.plan_path:
            self._allowed, self.report = plan_reanchor.not_applied_rows(self.plan_path,
                                                                        self.worktree)
        else:
            self._allowed, self.report = frozenset(), ""
        self._inflight = (purpose, before)
        if self.state_dir and not _write_marker(self.state_dir, self.slug, purpose, before):
            self._note(purpose, "marker-failed")
        try:
            return self.inner(*args, **kw)
        finally:
            self._check(purpose, before)
            self._close()

    def settle(self) -> None:
        """Undo and record whatever an open call changed. Safe in a signal handler and safe
        to repeat: no lock, no child process, and it re-reads the files each time."""
        if self._inflight is None:
            return
        purpose, before = self._inflight
        self._check(purpose, before, reanchor=False)
        self._close()

    def _close(self):
        """End the open call. The marker stays when a hold could not be recorded."""
        if not self.events or self._record():
            _clear_marker(self.state_dir, self.slug)
        self._inflight = None

    def _check(self, purpose, before, *, reanchor=True):
        try:
            after = take_snapshot(self.plan_path, self.candidates, before)
        except OSError:
            self._note(purpose, "restore-failed")
            return
        for path, now in after.files.items():
            was = before.files.get(path, _ABSENT)
            if now == was:
                continue
            data = now if now is _UNREADABLE else now[1]
            why = ""
            if path == self.plan_path:
                self._save_audit(purpose, data)
                if reanchor and purpose == CIFIX_PURPOSE and self._allowed:
                    verdict = plan_reanchor.judge(was[1], data, self._allowed, self.worktree)
                    if verdict.ok:
                        self.reanchored.extend(verdict.rows)
                        if self.log:
                            self.log(f"plan-guard: {purpose} -> re-anchored rows "
                                     f"{','.join(verdict.rows)}")
                        continue
                    why = verdict.why
            kind = "set-aside" if was == _ABSENT else "restored"
            # Record before the restore: a kill between the two leaves nothing to compare.
            self._record(hold_reason(purpose, kind))
            copy = self._copy_path(path)
            if not _put_back(path, was, now, copy):
                kind = "restore-failed"
            elif why:
                kind = "reanchor-refused"
            if self.log and os.path.lexists(copy):
                self.log(f"plan-guard: the edited copy is kept at {copy}")
            self._note(purpose, kind, hold_reason(purpose, kind, why) if why else None)

    def _copy_path(self, path):
        """A free name beside `path` that no plan lookup matches. It is built from the
        branch, never from a name an agent chose."""
        stem = re.sub(r"[^A-Za-z0-9._-]", "-", self.slug) or "plan"
        stamp, n = time.strftime("%Y%m%dT%H%M%S"), 1
        while True:
            copy = os.path.join(os.path.dirname(path),
                                f"{stem}.agent-edit-{stamp}-{os.getpid()}-{n}")
            if not os.path.lexists(copy):
                return copy
            n += 1

    def _record(self, *extra) -> bool:
        """Write the hold to disk now, with no key, so a kill cannot lose it. The runner's
        next sync adds the key. True when there is nowhere to write (a dry run)."""
        if not self.state_dir:
            return True
        prior = self.prior
        if prior is None:
            prior = persisted_reasons(self.state_dir, self.slug, "")
        reasons = dict.fromkeys([*prior, *(ev.reason for ev in self.events), *extra])
        return persist(self.state_dir, self.slug, "", reasons)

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
        self._record()
        if self.log:
            self.log(f"plan-guard: {purpose} -> {kind}")


def install(llm, plan_path, audit_dir=None, log=None, worktree=None, *, slug="",
            state_dir=None, candidates=None, recovered=()) -> None:
    """Wrap llm.call_tooled once. `candidates` lists the plan files a run could pick; a
    plan-blind run is guarded through it. `state_dir` is where a hold survives a kill.
    `recovered` is recover()'s result, held for this run too."""
    guard = getattr(llm, "_plan_guard", None)
    if guard is not None:
        if guard.plan_path != plan_path:
            guard.prior = None
        guard.plan_path, guard.audit_dir, guard.log = plan_path, audit_dir, log
        guard.worktree = worktree
        guard.slug, guard.state_dir, guard.candidates = slug, state_dir, candidates
        guard.events.extend(recovered)
        return
    inner = getattr(llm, "call_tooled", None)
    if not callable(inner):
        return
    guard = _Guard(inner, plan_path, audit_dir, log, worktree, slug=slug,
                   state_dir=state_dir, candidates=candidates)
    guard.events.extend(recovered)
    llm._plan_guard = guard
    llm.call_tooled = guard


def _events(llm):
    guard = getattr(llm, "_plan_guard", None)
    return list(guard.events) if guard is not None else []


def note_refusal(llm) -> None:
    guard = getattr(llm, "_plan_guard", None)
    if guard is not None:
        guard._note(CIFIX_PURPOSE, "refused", REFUSAL_HOLD)


def take_reanchored(llm) -> list[str]:
    """The rows the guard accepted as re-anchored since the last take; clears the list."""
    guard = getattr(llm, "_plan_guard", None)
    if guard is None:
        return []
    rows, guard.reanchored = list(guard.reanchored), []
    return rows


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


def carried(llm) -> bool:
    """True when a prior run's hold stands on this run."""
    guard = getattr(llm, "_plan_guard", None)
    return bool(guard is not None and guard.prior)


def settle(llm) -> None:
    """Finish the open call, if any. For the SIGTERM handler, after the seat is killed."""
    guard = getattr(llm, "_plan_guard", None)
    if guard is not None:
        guard.settle()


def _marker_path(state_dir, slug):
    return os.path.join(state_dir, "plan-guard", f"{slug}.inflight.json")


def _write_marker(state_dir, slug, purpose, before) -> bool:
    """Save the snapshot before the seat starts, synced so a crash cannot truncate it."""
    path = _marker_path(state_dir, slug)
    files = {p: [link, None if data is None else base64.b64encode(data).decode()]
             for p, (link, data) in before.files.items()}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"purpose": purpose, "drift": before.drift, "files": files}, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(path + ".tmp", path)
    except OSError:
        return False
    return True


def _clear_marker(state_dir, slug) -> None:
    if state_dir:
        try:
            os.remove(_marker_path(state_dir, slug))
        except OSError:
            pass   # a marker left behind compares equal on the next run


def recover(llm, state_dir, slug, candidates, log=None) -> tuple:
    """Finish the call a killed run left open. Runs before the plan is chosen. Returns the
    hold events; they are on disk already, and install() holds this run with them."""
    if not (state_dir and slug):
        return ()
    path = _marker_path(state_dir, slug)
    guard = _Guard(None, None, None, log, slug=slug, state_dir=state_dir, candidates=candidates)
    try:
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
        files = {p: (link, None if data is None else base64.b64decode(data))
                 for p, (link, data) in rec["files"].items()}
        guard._inflight = (str(rec["purpose"]), Snapshot(files, bool(rec["drift"])))
    except FileNotFoundError:
        return ()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        guard._note("recovery", "marker-unreadable")
        try:
            os.replace(path, path + ".unreadable")
        except OSError:
            pass   # it reads as unreadable again next run, and holds again
        return _drop_cached_prior(llm, guard)
    if log:
        log(f"plan-guard: a killed run left a {guard._inflight[0]} call open; "
            "checking the plan files")
    guard.settle()
    return _drop_cached_prior(llm, guard)


def _drop_cached_prior(llm, found) -> tuple:
    """A restart pass reuses the adapter, whose cached prior predates this record."""
    guard = getattr(llm, "_plan_guard", None)
    if guard is not None and found.events:
        guard.prior = None
    return tuple(found.events)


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


def change_id(diff: str) -> str:
    """Hash of what a diff changes: per file, its header lines and its added and removed
    lines. Hunk positions and context lines are left out, so a rebase keeps the id. Line
    order is left out too: git may slide the same change when nearby lines differ. ""
    when `diff` holds no file, so the caller keeps a hold."""
    files, head, lines, blob, in_hunk = [], None, None, "", False
    for line in (diff or "").split("\n"):
        if line.startswith("diff --git "):
            head, lines, blob, in_hunk = [line], [], "", False
            files.append((head, lines))
        elif head is None:
            continue
        elif line.startswith("@@"):
            in_hunk, last = True, " "
        elif in_hunk:
            if line[:1] in ("+", "-"):
                lines.append(line)
            elif line[:1] == "\\" and last in ("+", "-"):
                lines[-1] += "\n\\"   # "No newline at end of file" belongs to its line
            last = line[:1]
        elif line.startswith("index "):
            blob = line.split()[1].rpartition("..")[2][:7]
        elif line.startswith("Binary files "):
            head += [line, blob]   # a binary change shows only in its blob id
        elif line and not line.startswith(("--- ", "+++ ", "similarity index ",
                                           "dissimilarity index ")):
            head.append(line)
    if not files:
        return ""
    doc = sorted([h, sorted(c)] for h, c in files)
    return hashlib.sha256(json.dumps(doc).encode()).hexdigest()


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
    """Record the hold against the plan+diff key so a rerun holds too. A record with key
    "" holds until a sync gives it a key or a human deletes it."""
    if not (state_dir and slug and reasons):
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
    An unreadable record holds. An unknown current key ("") keeps the hold. A record with
    no comparable key (a killed run's, or an old format) holds and says how to clear it."""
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
    reasons = tuple(str(r) for r in rec["reasons"])
    if not key or rec.get("key") == key:
        return reasons
    if not str(rec.get("key") or "").startswith(KEY_PREFIX):
        return reasons + (f"the run that recorded this hold did not finish, or it predates the "
                          f"current record format. After the check, a human must delete {path}",)
    return ()
