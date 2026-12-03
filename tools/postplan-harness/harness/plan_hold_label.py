"""The orange `auto-merge-held-by-plan` PR label.

A PR gets the label when its plan's line-1 frontmatter says `auto_merge: false` and
the second reviewer can never clear that hold. Then only the owner can release the
PR, so no post-plan run will ever arm auto-merge on its own.

A held plan whose `hold_trigger:` tokens are all reviewer-clearable gets no label,
because the second reviewer may clear those at arming time (armable.py
`plan_triggers_clearable`). A plan with no tokens fails closed there, so it is
labeled.

On a jsb-port-* or jsb-capture-* branch, arming's JSB parity lane (ADR-0292) can lift
the hold with no owner step. The label follows it through lane_lifts(), which reads the
same inputs arming reads: parity_lane.arm_input_value over LiveGit.conformance_files()
against origin/master, then armable.parity_lane_lifts. A held plan with no hold_trigger
token keeps the label, as condition (7) does. Any error keeps the label (fail closed).

Each run syncs the label both ways. A found plan that no longer holds loses it. A
plan-blind run leaves the label alone, since it cannot read the plan.
"""
from __future__ import annotations

from types import SimpleNamespace

from . import parity_lane
from .armable import CLEARABLE_PLAN_TRIGGERS, is_parity_branch, parity_lane_lifts

LABEL = "auto-merge-held-by-plan"
COLOR = "F9A03F"   # orange
DESCRIPTION = "The plan holds auto-merge (auto_merge: false); only the owner can merge it"


def plan_holds_for_owner(plan) -> bool:
    """True when the plan holds auto-merge and the second reviewer cannot clear it."""
    if not getattr(plan, "found", False):
        return False
    if not (getattr(plan, "auto_merge_false", False)
            or getattr(plan, "auto_merge_value", None) == "false"):
        return False
    tokens = set(getattr(plan, "hold_triggers", ()) or ())
    return not tokens or not tokens <= CLEARABLE_PLAN_TRIGGERS


def _conformance_files(worktree):
    from .adapters.gitad import LiveGit  # imported here so tests can swap gitad.LiveGit
    return LiveGit(worktree).conformance_files()


def lane_lifts(branch, worktree, plan, list_files=None) -> bool:
    """True when arming's JSB parity lane lifts this plan's hold (ADR-0292).

    Same inputs as runner.py's parity_lane arm input. A plan with no hold_trigger
    token keeps its hold, because condition (7)'s auto_merge: false branch needs a
    non-empty token set. Fails closed: a bad input or any error returns False."""
    try:
        tokens = tuple(getattr(plan, "hold_triggers", ()) or ())
        if not tokens or not is_parity_branch(branch):
            return False
        if not isinstance(worktree, str) or not worktree:
            return False
        files = list_files or (lambda: _conformance_files(worktree))
        lane = parity_lane.arm_input_value(worktree, branch, files)
        inp = SimpleNamespace(branch=branch, parity_lane=lane, plan_hold_triggers=tokens)
        return parity_lane_lifts(inp)
    except Exception:  # noqa: BLE001 - fail closed: the label stays
        return False


def sync(gh, pr, plan, log, *, list_files=None) -> str:
    """Add or remove the label on `pr`. Best-effort: never raises. Returns the action.

    list_files replaces the git file list for the parity-lane check (tests only)."""
    if not pr or not getattr(plan, "found", False):
        return "skip"
    try:
        if plan_holds_for_owner(plan):
            branch, worktree = getattr(gh, "branch", None), getattr(gh, "worktree", None)
            if lane_lifts(branch, worktree, plan, list_files):
                gh.pr_label_remove(pr, LABEL)
                log(f"plan-hold label: JSB parity lane lifts the hold; removed on PR #{pr}")
                return "lane-removed"
            gh.label_ensure(LABEL, COLOR, DESCRIPTION)
            ok = gh.pr_label_add_checked(pr, LABEL)
            log(f"plan-hold label: {'added' if ok else 'add failed'} on PR #{pr}")
            return "added" if ok else "add-failed"
        gh.pr_label_remove(pr, LABEL)
        return "removed"
    except Exception as exc:  # noqa: BLE001 - a label must never fail the run
        log(f"plan-hold label: error {exc!r}; ignored")
        return "error"
