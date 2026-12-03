"""Nit round: fix comment-only review nits in the same run, defer the rest to the backlog.

Runs once, after the hold-driven fix round and before the sticky verdict, when the selected
fidelity verdict is READY or READY WITH NOTES and review-posted nit threads are still open.
An armed run sends each eligible nit through ``thread_ingestion.disposition_thread`` in
deferred mode. A fix stands only when ``comment_diff`` proves from the real commit diff that
it touched comment lines alone, in files the branch already changed and outside every gate
path. Every other nit is filed as a backlog issue, and only once a real issue number comes
back is the thread replied ``Deferred to <link>`` and resolved. A held run, or one where a
commit could move the verdict or an owner approval, files and defers with no LLM call.

The outcome lives under ``res.fix_round["nit"]`` only, so the hold round's top-level keys and
``holdrepeat.record_fix_round`` never see it. ``POSTPLAN_FIX_ROUND=0`` disables it.
"""
from __future__ import annotations

import os
import re
import time

from . import armable, comment_diff, fix_round, thread_ingestion
from .fidelity import BACKLOG_ISSUES_URL, denied_local_gate_edits
from .labels import NIT_CAP, REVIEW_AGENTS
from .adapters.gitad import ApprovalFrozen
from .state import HarnessError

NIT_AGENTS = frozenset(k for k in REVIEW_AGENTS if k != fix_round.SECURITY_AGENT)
READY_VERDICTS = ("READY", "READY WITH NOTES")
PR_URL_FMT = "https://github.com/a-jay85/IBL5/pull/{}"
QUOTE_LIMIT = 1000


NIT_HEADER_RE = re.compile(r"\A<!-- label: nit -->\r?\n<!-- score: [0-9.]+ -->\r?\n(?:<!-- agent: [A-Za-z0-9_-]{1,32} -->\r?\n)?\*\*Nit\*\*")
_MARKER_RE = re.compile(r"\A(?:\s*<!--.*?-->[ \t]*\r?\n)+", re.S)


def eligible(t: dict) -> bool:
    """A review-posted nit thread nobody has answered (C3)."""
    body = t.get("body") or ""
    if not NIT_HEADER_RE.match(body):
        return False
    agent = t.get("agent")
    if agent is not None and agent not in NIT_AGENTS:
        return False
    if t.get("outdated") or thread_ingestion._is_gate_held(t):
        return False
    if (t.get("lastBody") or "") != body:
        return False
    return True


def commit_allowed(inputs, source, decision) -> bool:
    """Commit only on an armed run, where nothing later has to bind to the reviewed tree (C1, C5)."""
    if not getattr(decision, "armed", False):
        return False
    if source == "verdict-2":
        return False
    if getattr(inputs, "owner_approval", "") != "unchecked":
        return False
    return "human-approved" not in (getattr(inputs, "pr_labels", None) or [])


def _quote(body) -> str:
    text = _MARKER_RE.sub("", body or "", count=1).strip()[:QUOTE_LIMIT]
    return "\n".join(f"> {ln}" for ln in text.split("\n"))


def _defer_one(gh, pr, thread, note, log):
    cid, path, line = thread.get("commentId"), thread.get("path") or "", thread.get("line")
    title = f"PR #{pr} review nit (thread {cid}): {path}:{line}"
    body = (f"{PR_URL_FMT.format(pr)}\n\nDeferred review nit from thread {cid} on `{path}:{line}`.\n\n"
            f"{_quote(thread.get('body'))}\n\nNit round note: {note}\n")
    try:
        n = gh.followup_create(title, body, thread_ingestion.FOLLOWUP_LABEL)
    except HarnessError as e:
        log(f"nit round: thread {cid}: backlog filing failed ({e}); thread left open")
        return None
    if not (isinstance(n, int) and n > 0):
        log(f"nit round: thread {cid}: no issue number; thread left open")
        return None
    try:
        gh.resolve_review_thread(pr, cid, f"Deferred to {BACKLOG_ISSUES_URL}{n}")
    except HarnessError as e:
        log(f"nit round: thread {cid}: filed #{n} but resolve failed ({e}); thread left open")
        return None
    return n


def _reset(git, sha: str) -> None:
    if git.head() == sha:
        return
    err = git.drop_commit(sha)
    if err or git.head() != sha:
        raise HarnessError("nit-round-undo-failed",
                           f"nit round: undo to {sha[:12]} failed: {err or 'HEAD mismatch'}")


def _store(res, record: dict) -> dict:
    res.fix_round = {**(res.fix_round or {}), "nit": record}
    return record


def _restore_round_body(gh, pr, snap, out_dir, record: dict, log) -> None:
    """Write the round-start PR body back after a whole nit round is discarded."""
    if snap is None or out_dir is None:
        return
    record["pr_body"] = fix_round.restore_pr_body(
        gh, pr, snap, out_dir=os.path.join(out_dir, "nit-round-bodies", "round"), log=log)


def _mark_open(record: dict) -> None:
    for item in record["items"]:
        if not item.get("posted"):
            item["outcome"] = "open"


def _try_fix(t, item, *, llm, git, worktree, pr, gh, log, commit, allowed, deadline_at, clock, out_dir=None) -> None:
    pre = git.head()
    snap = fix_round.snapshot_pr_body(gh, pr, log) if out_dir is not None else None
    info: dict = {}
    out = thread_ingestion.disposition_thread(
        t, llm, git, worktree, pr, gh, log, commit=commit, push=lambda: "", info=info, defer=[],
        timeout=max(1, int(fix_round.time_left(deadline_at, clock))))
    if out == "fixed":
        changes = comment_diff.changes_between(worktree, pre, git.head())
        ok, why = comment_diff.comment_only(changes)
        paths = [c.path for c in changes or []]
        if ok and (denied_local_gate_edits(paths) or not set(paths) <= allowed):
            ok, why = False, "gate-or-new-path"
        if ok:
            item["outcome"], item["note"] = "fixed", info.get("reason", "")
            return
        item["note"] = f"fix discarded: {why}"
        log(f"nit round: thread {item['comment_id']}: fix discarded ({why})")
    elif info.get("gate_hold"):
        item["outcome"] = "held"
    else:
        item["note"] = f"not fixed: {out}"
    if snap is not None:  # nit thread not kept: put back this thread's pre-fixer body
        item["pr_body"] = fix_round.restore_pr_body(
            gh, pr, snap, out_dir=thread_ingestion.body_save_dir(out_dir, "nit-round-bodies", item["comment_id"]),
            log=log)
    fix_round.clean_tree(git)  # drop the fixer's leftovers
    _reset(git, pre)


def _post(gh, pr, record: dict, threads: list, log) -> None:
    for item, t in zip(record["items"], threads):
        if item["outcome"] == "held":
            continue
        cid = item["comment_id"]
        if item["outcome"] == "fixed":
            try:
                gh.resolve_review_thread(pr, cid, thread_ingestion.fixed_body(record["sha"], item["note"]))
            except HarnessError as e:
                log(f"nit round: thread {cid}: fixed reply failed ({e}); thread left open")
                item["outcome"] = "open"
                continue
            item["posted"] = True
        elif item["outcome"] == "defer":
            n = _defer_one(gh, pr, t, item["note"], log)
            if n is None:
                item["outcome"] = "open"
                continue
            item["outcome"], item["issue"], item["posted"] = "deferred", n, True


def maybe_run(*, res, inputs, decision, gh, llm, git, worktree, pr, log, commit, push, env=None,
              clock=time.monotonic, out_dir=None) -> dict | None:
    """Run the nit round once; returns its record, or None when it did not run."""
    if not pr or not fix_round.enabled(env):
        log("nit round: skipped (disabled or no PR)")
        return None
    if "nit" in (res.fix_round or {}):
        log("nit round: skipped (already ran)")
        return None
    selected, source = armable.select_fidelity_verdict(
        inputs.fidelity_verdict, inputs.fidelity_verdict_2, inputs.fidelity_tree_2, inputs.current_tree)
    if selected not in READY_VERDICTS:
        log(f"nit round: skipped (verdict {selected!r})")
        return None
    head_before = git.head()
    round_snap = None
    record = {"status": "error", "reason": "", "mode": "", "sha": "", "head_before": head_before, "items": []}
    try:
        fetched = thread_ingestion.fetch_trusted_threads(
            gh, pr, gh.pr_thread_ids(pr), include_outdated=True)
        if fetched is None:
            log("nit round: skipped (thread fetch failed)")
            return None
        threads = [t for t in fetched if eligible(t)]
        if not threads:
            return None
        mode = "commit" if commit_allowed(inputs, source, decision) and not git.is_dirty() else "defer-only"
        record["mode"] = mode
        round_snap = fix_round.snapshot_pr_body(gh, pr, log) if out_dir is not None and mode == "commit" else None
        allowed = set(git.changed_files())
        deadline_at = fix_round.shared_deadline(clock)
        record["items"] = [{"comment_id": t.get("commentId"), "path": t.get("path"), "line": t.get("line"),
                            "outcome": "defer", "note": "over-cap" if i >= NIT_CAP else "",
                            "issue": None, "posted": False}
                           for i, t in enumerate(threads)]
        log(f"nit round: {len(threads)} eligible nit thread(s), mode {mode}")
        if mode == "commit":
            for t, item in zip(threads[:NIT_CAP], record["items"]):
                if fix_round.time_left(deadline_at, clock) <= 0:
                    _restore_round_body(gh, pr, round_snap, out_dir, record, log)  # deadline discard
                    fix_round.clean_tree(git)
                    _reset(git, head_before)
                    _mark_open(record)
                    record["status"], record["reason"] = "aborted", "deadline"
                    log("nit round: deadline reached; round discarded")
                    return _store(res, record)
                _try_fix(t, item, llm=llm, git=git, worktree=worktree, pr=pr, gh=gh, log=log,
                         commit=commit, allowed=allowed, deadline_at=deadline_at, clock=clock, out_dir=out_dir)
            if comment_diff.worktree_dirty(worktree):
                _restore_round_body(gh, pr, round_snap, out_dir, record, log)  # dirty-tree discard
                fix_round.clean_tree(git)
                _reset(git, head_before)
                _mark_open(record)
                record["status"], record["reason"] = "aborted", "dirty-tree"
                log("nit round: tree left dirty; round discarded")
                return _store(res, record)
            if any(i["outcome"] == "fixed" for i in record["items"]):
                try:
                    record["sha"] = push() or git.head()
                except HarnessError as e:
                    log(f"nit round: push failed ({e}); round discarded")
                    _restore_round_body(gh, pr, round_snap, out_dir, record, log)  # push-failed discard
                    fix_round.clean_tree(git)
                    _reset(git, head_before)
                    _mark_open(record)
                    record["status"], record["reason"] = "rejected", "push-failed"
                    return _store(res, record)  # push failed: post nothing
                for item in record["items"]:
                    if item["outcome"] == "fixed":
                        item["fix_pushed"] = True  # outlives a failed thread reply
        _post(gh, pr, record, threads, log)
        record["status"] = "done"
        log("nit round: " + summary_line(record))
        return _store(res, record)
    except ApprovalFrozen:
        raise  # keep the fix commit: run() stacks it on <branch>-after-approval
    except Exception as e:  # fail closed: undo, post nothing more, keep the verdict
        if isinstance(e, HarnessError) and getattr(e, "kind", "") == "nit-round-undo-failed":
            _restore_round_body(gh, pr, round_snap, out_dir, record, log)  # undo-failed: nothing was pushed
            raise  # HEAD may carry an unreviewed commit; mirror the hold round's fix-round-undo-failed
        if record["mode"] == "commit" and not record["sha"]:
            _restore_round_body(gh, pr, round_snap, out_dir, record, log)  # error discard
            fix_round.clean_tree(git)
            _reset(git, head_before)
        _mark_open(record)
        record["status"], record["reason"] = "error", type(e).__name__
        log(f"nit round: error ({e!r}); stopped")
        return _store(res, record)


def summary_line(nit) -> str:
    """The sticky's nit-round line; empty when the round did not run."""
    if not nit:
        return ""
    items = nit.get("items") or []
    status, reason, sha = nit.get("status"), nit.get("reason") or "", nit.get("sha") or ""
    left = sum(1 for i in items if i.get("outcome") in ("open", "held"))
    deferred = sum(1 for i in items if i.get("outcome") == "deferred")
    if status != "done" and not sha:
        if any(i.get("posted") for i in items):  # filed and resolved threads outlive the error
            return f"Nit round: stopped ({reason or status}); {deferred} deferred, {left} left open."
        return f"Nit round: discarded ({reason or status}); {len(items)} left open."
    if status != "done":
        return (f"Nit round: stopped after pushing {sha[:7]} ({reason or status}); "
                f"{deferred} deferred, {left} left open.")
    fixed = sum(1 for i in items if i.get("outcome") == "fixed")
    sha_part = f" ({sha[:7]})" if fixed and sha else ""
    unreplied = sha and any(i.get("fix_pushed") and i.get("outcome") == "open" for i in items)
    note = f" (fix pushed in {sha[:7]}, reply failed)" if unreplied else ""
    return f"Nit round: {fixed} fixed{sha_part}, {deferred} deferred, {left} left open{note}."


def digest_rows(nit) -> list:
    """One merge-digest row per pushed fix or deferred nit, in ``fix_round._digest_rows_one``'s row shape."""
    if not nit:
        return []
    rows = []
    sha = (nit.get("sha") or "")[:7]
    for i in nit.get("items") or ():
        where = f"{i.get('path')}:{i.get('line')}"
        if i.get("outcome") == "fixed":
            rows.append(f"**Nit round ({where}):** nit fixed in {sha}")
        elif i.get("fix_pushed"):
            rows.append(f"**Nit round ({where}):** nit fixed in {sha}, thread left open")
        elif i.get("outcome") == "deferred":
            rows.append(f"**Nit round ({where}):** nit deferred to a-jay85/IBL5-backlog#{i.get('issue')}")
    return rows
