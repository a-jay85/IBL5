"""Phase 5.5 — the plan-intent fidelity review.

The two places a silent wrong answer here arms a PR nobody reviewed are the verdict
parse and the `REVIEWED_TREE` record, so both live behind module constants that Phase 4
imports rather than re-deriving. That import *is* the drift guard the skill enforces
with prose.

`None` from `parse_verdict` means **indeterminate**, never `NOT READY`.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
import time

from .state import HarnessError
from . import body_edits, llm_calls
from . import fidelity_filefix, rules_budget_carveout
from . import schemas
from . import hold_text
from .classify import strip_runner_blocks

# Anchored and multiline: a verdict word must own its whole line. Longest alternative
# first so "READY WITH NOTES" is never truncated to "READY".
VERDICT_RE = re.compile(r"^(READY WITH NOTES|NOT READY|READY)[ \t]*$", re.M)
DIGEST_CUT = "## DIGEST"
# Output contract item 2a (.claude/agents/pr-ready-phase6.md) puts every real finding
# under this exact heading; per-check disposition lines sit above it. Case-sensitive on
# purpose: the Sept 17-18 legacy shape used "## Findings" and must stay on the
# all-bullets path.
FINDINGS_HEADING = "## FINDINGS"

# Bare hash only. Anything after the hash on that line is NOT a valid record — the
# skill's condition (12) parser has the same property, and prose there silently
# defeats the tree-freshness check.
REVIEWED_TREE_RE = re.compile(r"^REVIEWED_TREE=([0-9a-f]{40})$", re.M)

# The reviewer's tool budget. `Bash` is deliberately absent from the allowlist: every
# input is already on disk in the packet, so it needs no command execution and cannot
# trip `--permission-prompts none`.
REVIEW_ALLOWED_TOOLS = ("Read", "Grep", "Glob")
# The `pr-ready-phase6` def itself grants Bash and Write, and --allowedTools removes
# nothing, so the deny list is what actually takes them away.
REVIEW_DENIED_TOOLS = ("Bash", "Write", "Edit", "NotebookEdit", "Agent")

PROCEDURE_PATHS = (
    ".claude/review-shared/_plan-fidelity-review.md",
)

REMEDIATION_PATHS = (
    ".claude/review-shared/_phase65-remediation.md",
)

# The remediation agent may read files, edit the worktree, and fix PR-body findings with
# `gh pr edit`. It needs Bash for that last one: PR-body findings live on GitHub, not in
# the worktree, and the old no-Bash budget left the agent unable to act on them at all
# (PR #2308 round 3 — both blocking findings were body text, and the agent committed
# nothing). The harness still commits and pushes worktree edits after the agent exits.
#
# Read the deny list as a denylist, not a sandbox. The allow side is bare `Bash`, so
# anything not named below is reachable; these five cover the escape routes that matter
# for "never pushes, never arms a merge". Claude Code matches deny patterns on the
# command prefix, so a compound command could slip past one. The prompt instruction in
# `remediate()` is the contract; this list is the guardrail under it.
REMEDIATION_ALLOWED_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write", "Bash")
REMEDIATION_DENIED_TOOLS = (
    "Agent",
    "Bash(git push:*)",
    "Bash(git commit:*)",
    "Bash(gh pr merge:*)",
    "Bash(gh pr review:*)",
    "Bash(gh api:*)",
)

# Inline diff budget for the remediation prompt. 40 KB is ~10K tokens: large enough
# to carry every diff observed in the three round-two deaths (#2308 8 KB, #2310 14 KB,
# #2315 22 KB) and small enough that the prompt stays well under the Sonnet context
# ceiling with the procedure and verdict beside it. Past the cap the diff is truncated
# with a marker, and the on-disk path is still listed for a targeted Read with
# offset/limit.
REMEDIATION_DIFF_INLINE_CAP = 40_000

REMEDIATION_COMMIT_MSG = "chore: address Phase 5.5 plan-fidelity findings"

# Arming-condition numbers whose machine-fixable work the Phase 5.5 fixer is fed, in
# the order they are rendered into the packet. (12) is the fidelity verdict itself;
# (3) plan-named files the conformance pass could not find; (16) failing meta-checks;
# (2) review findings at or above the same score floor armable uses.
HOLD_SOURCES = ("12", "3", "16", "2")
HIGH_SCORE_FLOOR = 80                  # same floor as armable condition (2)
HOLD_LABELS = {
    "12": "plan-fidelity verdict",
    "3": "plan-named file missing",
    "16": "meta-check failed",
    "2": "review finding scored >= 80",
}
_FINDING_BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+\S")
# Output contract item 2a (.claude/agents/pr-ready-phase6.md): exactly `[BLOCKING]` or
# `[NOTE]`, upper case, right after the bullet prefix. Anything else is unmarked, and an
# unmarked bullet is blocking (fail-closed).
_FINDING_MARKER_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+\[(BLOCKING|NOTE)\](?=\s|$)")
_CHECK_3_LINE_RE = re.compile(r"^\s*3[.)]\s")
_WORK_LIST_OPEN = "=== WORK LIST (each item names the arming hold it clears) ==="
_WORK_LIST_CLOSE = "=== END WORK LIST ==="

# A fixer round must never edit the machinery that decides what arms. The prompt says
# so advisorily; this tuple is the enforcement, checked against the round's own commit
# between commit and push so a violating commit stays local.
GATE_OWNING_PREFIXES = (
    ".claude/rules/",
    ".github/workflows/",
    "bin/check-",
    "tools/postplan-harness/harness/armable.py",
)
GATE_EDIT_DENY_TEXT = (
    "NEVER edit these gate-owning paths: .claude/rules/**, .github/workflows/**, "
    "bin/check-*, tools/postplan-harness/harness/armable.py. A commit touching one "
    "is discarded and ends remediation."
)


def denied_gate_edits(paths) -> list[str]:
    """The subset of `paths` that lies under a gate-owning prefix."""
    return [p for p in (paths or [])
            if any(str(p).startswith(prefix) for prefix in GATE_OWNING_PREFIXES)]


def _strip_gate_paths(gitad, sha: str, hits, commit, log, out) -> str:
    """Revert refused gate paths to the pre-round tree (`sha^`) and recommit the rest.

    Returns the new commit sha, or "" when the fixer changed only gate paths. Raises
    HarnessError("gate-path-edit") when the strip fails or the tree is unclear after it.
    """
    joined = ", ".join(hits)
    log(f"phase5.5: remediation touched gate-owning paths ({joined}) - reverting them "
        f"to {str(sha)[:12]}^ and keeping the other edits")
    state = "tree state unknown"   # what the log may claim; narrowed as each step succeeds
    try:
        strip_err = gitad.strip_head_paths(sha, hits)
        if strip_err:
            raise HarnessError("gate-path-edit", f"{joined}: strip failed: {strip_err[:300]}")
        state = "edits staged, no commit made"   # HEAD is back at the pre-round commit
        new_sha = commit(REMEDIATION_COMMIT_MSG) or ""
        state = ("recommit made locally, not pushed" if new_sha
                 else "edits stripped, nothing to commit")
        leftover = denied_gate_edits(gitad.conformance_files(f"{sha}^"))
        dirty = gitad.is_dirty()
        if leftover or dirty:
            raise HarnessError("gate-path-edit",
                               f"{joined}: tree unclear after strip "
                               f"(leftover={', '.join(leftover) or 'none'}, dirty={dirty})")
    except Exception as exc:  # noqa: BLE001 - fail closed on any strip or recommit error
        kind = getattr(exc, "kind", exc.__class__.__name__)
        log(f"phase5.5: remediation gate-path revert failed or tree unclear "
            f"({kind}: {getattr(exc, 'detail', exc)}) - {state}, remediation ends")
        out("gate-path-edit")
        if kind == "gate-path-edit":
            raise
        raise HarnessError("gate-path-edit", f"{joined}: {kind}: {exc}") from exc
    return new_sha


def _first_line(text: str) -> str:
    """A finding's first line in plain words: no bullet and no `[BLOCKING]` marker."""
    line = (str(text).strip().splitlines() or [""])[0]
    return _FINDING_MARKER_RE.sub("", line).strip()[:200]


def gate_hold_record(paths, finding_texts) -> list[dict]:
    """One entry per refused gate path: the path and the first blocking finding naming it."""
    texts = [str(t) for t in (finding_texts or [])]
    out = []
    for p in paths:
        finding = next((_first_line(t) for t in texts if p in t), None)
        out.append({"path": p, "finding": finding})
    return out


# Local-gate fixer (harness/gatefix.py) deny list. A superset of GATE_OWNING_PREFIXES:
# the fixer runs at a pre-commit/pre-push denial, so the hook bodies, their installer,
# their config, the Phase 6.5 arming files, and the whole harness are gate paths too.
LOCAL_GATE_PATH_PREFIXES = GATE_OWNING_PREFIXES + (
    ".githooks/",                        # absent today; listed defensively
    ".claude/hooks/",                    # project-scoped hooks, absent today
    ".claude/settings",                  # settings.json, settings.local.json
    ".claude/skills/post-plan/",         # post-plan skill prose
    ".claude/agents/pr-second-reviewer.md",  # the seat; second_review.py sits under tools/postplan-harness/
    "bin/pre-commit-hook",
    "bin/pre-push-adr-hook",
    "bin/run-meta-checks-local",
    "bin/install-git-hooks",
    "bin/adr-check",
    "bin/lib/",                          # includes bin/lib/pr-armable.sh
    "bin/test-postplan-arm-conditions",
    "bin/post-plan-",                    # post-plan-now, post-plan-fail-dm launchers
    "tools/postplan-harness/",           # runner.py and every harness module
)


def _norm_repo_path(p) -> str:
    s = posixpath.normpath(str(p).replace("\\", "/"))
    return s[2:] if s.startswith("./") else s


def denied_local_gate_edits(paths) -> list[str]:
    """The subset of `paths` (as given) that normalizes under a local-gate prefix."""
    return [p for p in (paths or [])
            if any(_norm_repo_path(p).startswith(prefix)
                   for prefix in LOCAL_GATE_PATH_PREFIXES)]


def _findings_section(lines: list[str]) -> list[str] | None:
    """Lines under every `## FINDINGS` heading, or None when the heading is absent.

    The heading matches only at column 0, exactly, after a right-strip. A section runs
    to the next line starting `## `; a `### ` subsection stays inside it. Repeated
    headings each contribute their section. A `## SHADOW-ARMING` section is dropped first,
    so the shadow block never ends or changes the findings.
    """
    lines = _strip_shadow_section(lines)
    if not any(ln.rstrip() == FINDINGS_HEADING for ln in lines):
        return None
    section: list[str] = []
    inside = False
    for ln in lines:
        if ln.rstrip() == FINDINGS_HEADING:
            inside = True
            continue
        if ln.startswith("## "):
            inside = False
            continue
        if inside:
            section.append(ln)
    return section


def _group_findings(scope: list[str]) -> list[tuple[str | None, str]]:
    """Bullet lines of `scope` as (marker, text) items, marker None when unmarked.

    A marked bullet opens a group: every later bullet line indented strictly deeper
    than it joins the group's text after a newline, stripped, until a bullet at the
    same or a shallower indent. Bullets nested under an UNMARKED bullet stay separate
    unmarked items and their own markers are ignored, so a scope with no marker yields
    exactly the legacy one-item-per-bullet list. Non-bullet lines are skipped.
    """
    items: list[tuple[str | None, str]] = []
    group_indent: int | None = None
    unmarked_indent: int | None = None
    for ln in scope:
        if not _FINDING_BULLET_RE.match(ln):
            continue
        indent = len(ln) - len(ln.lstrip())
        if group_indent is not None and indent > group_indent:
            marker, text = items[-1]
            items[-1] = (marker, text + "\n" + ln.strip())
            continue
        if unmarked_indent is not None and indent > unmarked_indent:
            items.append((None, ln.strip()))
            continue
        m = _FINDING_MARKER_RE.match(ln)
        if m:
            group_indent, unmarked_indent = indent, None
            items.append((m.group(1), ln.strip()))
        else:
            group_indent, unmarked_indent = None, indent
            items.append((None, ln.strip()))
    return items


def _verdict_findings(verdict_path: str) -> list[str]:
    """Hold (12): the blocking findings under a NOT READY verdict, one per finding.

    A verdict that is not NOT READY, or a missing verdict file, contributes nothing --
    the loop only ever fixes a verdict it is still held on.

    The body is everything ABOVE the digest cut bar the verdict word lines themselves.
    A real verdict states its 6d checks and their findings first and puts the 6e word
    last, so reading only below the word would make every real verdict contribute
    nothing and skip a remediation the loop is held on.

    When the body carries a `## FINDINGS` heading, only the bullets under it count, so
    the per-check disposition lines above it (Passes / Not assessable / No finding /
    Does not fire) never reach the fixer. With no heading, every bullet in the body
    counts (the legacy shape). When the chosen scope has no bullets, the whole body is
    one item, so a finding written as prose is never silently dropped.

    Severity markers (item 2a of .claude/agents/pr-ready-phase6.md): a `[BLOCKING]` or
    `[NOTE]` bullet carries its nested bullet lines as one item (see `_group_findings`).
    `[NOTE]` items are dropped; `[BLOCKING]` and unmarked bullets are kept. When every
    item is `[NOTE]`, all of them are returned so a held verdict never yields no work.
    """
    if parse_verdict(verdict_path) != "NOT READY":
        return []
    text = _read_or_marker(verdict_path, "")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == DIGEST_CUT:
            lines = lines[:i]
            break
    body = [ln for ln in lines if not VERDICT_RE.match(ln)]
    section = _findings_section(body)
    scope = body if section is None else section
    grouped = _group_findings(scope)
    if grouped:
        kept = [text for marker, text in grouped if marker != "NOTE"]
        # An all-[NOTE] NOT READY verdict breaks the item-2a agreement rule. Hand the
        # fixer every group rather than an empty list, so the held verdict still gets work.
        return kept or [text for _, text in grouped]
    whole = "\n".join(body).strip()
    return [whole] if whole else []


_ITEM_LEAD_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(?:\[(?:BLOCKING|NOTE)\]\s*)?")


def verdict_items(path: str) -> dict:
    """{"verdict", "blocking": [title, ...], "notes": [title, ...]} for one verdict file.

    Same parse as `_verdict_findings` (`_findings_section`, then `_group_findings`), but it
    keeps NOTE items and does not gate on the verdict word. An unmarked item follows the
    verdict: blocking under NOT READY, a note otherwise. A title is the item's first line
    with the bullet and severity marker removed. A missing or unreadable file is empty.
    """
    empty = {"verdict": None, "blocking": [], "notes": []}
    scoped = _scoped_items(path)
    if scoped is None:
        return empty
    verdict, items = scoped
    blocking: list[str] = []
    notes: list[str] = []
    for marker, item in items:
        title = _ITEM_LEAD_RE.sub("", item.splitlines()[0]).strip()
        if not title:
            continue
        if _is_blocking(marker, verdict):
            blocking.append(title)
        else:
            notes.append(title)
    return {"verdict": verdict, "blocking": blocking, "notes": notes}


def _is_blocking(marker, verdict) -> bool:
    """An item blocks when marked [BLOCKING], or when unmarked under a NOT READY verdict."""
    return marker == "BLOCKING" or (marker is None and verdict == "NOT READY")


def _scoped_items(path: str):
    """(verdict, [(marker, full item text), ...]) in the scope `verdict_items` reads.

    The scope is the `## FINDINGS` section above the digest cut, else the whole body above
    it. A missing path or an unreadable file is None.
    """
    if not path:
        return None
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return None
    verdict = parse_verdict(path)
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == DIGEST_CUT:
            lines = lines[:i]
            break
    body = [ln for ln in lines if not VERDICT_RE.match(ln)]
    section = _findings_section(body)
    scope = body if section is None else section
    return verdict, _group_findings(scope)


def blocking_finding_texts(verdict_path: str) -> list[str]:
    """Full text of each explicitly `[BLOCKING]`-marked bullet under `## FINDINGS`, bullet line first.

    Only this heading feeds the file-fix carve-out: the pre-digest and whole-body fallbacks
    `_verdict_findings` uses for the work list are too loose to widen a commit permission.
    """
    return marked_finding_texts(verdict_path, "BLOCKING")


# The tag sits in the lead run of bracket tags (`- [BLOCKING] [unplanned-scope] [GATE-EDIT]`),
# never in the prose, so a finding that only mentions the tag does not count.
_GATE_EDIT_LEAD_RE = re.compile(
    r"^\s*(?:(?:[-*]|\d+[.)])\s+)?(?:\[(?:BLOCKING|NOTE|unplanned-scope)\]\s+)*\[GATE-EDIT\](?=\s|$)")


def gate_edit_only(verdict_path: str) -> bool:
    """True when every blocking finding is tagged [GATE-EDIT] and none names an owner tag.

    It reads the same items `verdict_items` counts as blocking, so an unmarked bullet under
    NOT READY must carry the tag too. An untagged, [MERGE-RULE] or [ONE-WAY] finding stays
    with the owner. So does a missing verdict: the list is empty, and an empty list is never
    gate-edit-only.
    """
    scoped = _scoped_items(verdict_path)
    if scoped is None:
        return False
    verdict, items = scoped
    texts = [item for marker, item in items if _is_blocking(marker, verdict)]
    if not texts:
        return False
    return all(_GATE_EDIT_LEAD_RE.match(t) is not None
               and "[MERGE-RULE]" not in t and "[ONE-WAY]" not in t
               for t in texts)


def marked_finding_texts(verdict_path: str, marker_word: str) -> list[str]:
    """Full text of each bullet under `## FINDINGS` carrying the given severity marker."""
    text = _read_or_marker(verdict_path, "")
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == DIGEST_CUT:
            lines = lines[:i]
            break
    body = [ln for ln in lines if not VERDICT_RE.match(ln)]
    section = _findings_section(body)
    if section is None:
        return []
    return [item for marker, item in _group_findings(section) if marker == marker_word]


def _without_findings(verdict_text: str, texts) -> str:
    """`verdict_text` minus every line of the given finding texts. Compares stripped lines,
    because `_group_findings` strips each line of a finding.

    Also drops the check-3 line of the summary above `## FINDINGS`. A reviewer may reword a
    finding there, so that line cannot be matched to a finding's text. Every tagged finding
    is a check-3 finding, and one the fixer must act on keeps its own text in the work list.
    """
    drop = {ln.strip() for text in texts for ln in text.splitlines() if ln.strip()}
    kept: list[str] = []
    in_summary = True
    for ln in verdict_text.split("\n"):
        in_summary = in_summary and ln.rstrip() != FINDINGS_HEADING
        if ln.strip() in drop or (in_summary and _CHECK_3_LINE_RE.match(ln)):
            continue
        kept.append(ln)
    return "\n".join(kept)


def _render_finding(f: dict) -> str:
    """Hold (2) item text. review.py emits path/line/score/body_head; an unexpected
    shape is dumped rather than crashed on."""
    try:
        return (f"{f['path']}:{f['line']} score={f['score']} {f['body_head']}")
    except (KeyError, TypeError):
        return json.dumps(f, sort_keys=True, default=str)


def build_work_list(verdict_path: str,
                    unresolved_conformance=None,
                    meta_check_failures=None,
                    scored_findings=None) -> list[dict]:
    """The union of every machine-fixable arming hold, each item tagged with its hold.

    Built from inputs the runner already holds upstream of Phase 5.5, never from
    `armable.evaluate` -- that decision is made once, below the loop.
    """
    items: list[dict] = []
    for text in _verdict_findings(verdict_path):
        items.append({"hold": "12", "text": text})
    # UNMET-CONTRACT entries are deliberately excluded: they name evidence the plan
    # declared, and a fixer that "adds" such evidence is the fabrication conformance
    # exists to catch.
    # MISSING-PHASE is excluded for the same reason: the fix is a whole plan phase, which
    # is human work, and the item still holds arming through condition (3).
    for entry in (unresolved_conformance or []):
        text = str(entry)
        if text.startswith("MISSING") and not text.startswith("MISSING-PHASE"):
            items.append({"hold": "3", "text": text})
    for fail in (meta_check_failures or []):
        items.append({"hold": "16",
                      "text": f"{fail.get('name', 'unknown')}\n{fail.get('output', '')}"})
    for f in (scored_findings or []):
        try:
            score = int(f.get("score") or 0)
        except (AttributeError, TypeError, ValueError):
            score = 0
        if score >= HIGH_SCORE_FLOOR:
            items.append({"hold": "2", "text": _render_finding(f)})
    ordered: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for hold in HOLD_SOURCES:
        for item in items:
            key = (item["hold"], item["text"])
            if item["hold"] == hold and key not in seen:
                seen.add(key)
                ordered.append(item)
    return ordered


def work_list_sizes(items) -> dict[str, int]:
    """Per-hold counts with every key present, which is what result.json records."""
    sizes = {hold: 0 for hold in HOLD_SOURCES}
    for item in (items or []):
        hold = item.get("hold")
        if hold in sizes:
            sizes[hold] += 1
    return sizes


def render_work_list(items) -> str:
    """The prompt block. An empty list still renders both fences, so the packet shape
    does not change depending on how many holds happen to be live."""
    lines = [_WORK_LIST_OPEN]
    if not items:
        lines.append("(empty)")
    for item in items:
        label = HOLD_LABELS.get(item["hold"], "unknown hold")
        lines.append(f"[hold {item['hold']} \u2014 {label}] {item['text']}")
    lines.append(_WORK_LIST_CLOSE)
    return "\n".join(lines) + "\n"


OVERRIDE = (
    "TOOL-BUDGET OVERRIDE for this invocation. You have NO `Write` tool and NO `Bash` "
    "tool. Do not attempt to write the verdict file — the harness writes it for you. "
    "Emit the COMPLETE verdict document as your final message: the full 6d checks, the "
    "6e verdict word on a line of its own (exactly one of `READY`, `READY WITH NOTES`, "
    "or `NOT READY`), and the 6e(b) digest below a `## DIGEST` line. Read your inputs "
    "from the packet files named in the prompt. `plan-index.txt` in the packet is the "
    "`bin/plan-index` output for the plan; use it as the authoritative phase roster and "
    "read `plan.md` by those line ranges. `bin/check-digest-prose` does not run on this "
    "path, so apply `.claude/review-shared/_prose-voice-contract.md` to the digest by "
    "hand. These are the designed tool budget, not gaps: never list the missing Write "
    "or Bash tools, the verdict-file save, plan indexing, or the digest linter under a "
    "\"Couldn't do\" heading or anywhere else in the verdict."
)

PLAN_BLIND_MARKER = (
    "# PLAN-BLIND RUN\n\n"
    "No plan file was located for this branch.\n\n"
    "6d checks 1, 2 and 5 are **not assessable — plan-blind run**; say exactly that for\n"
    "each rather than passing or failing them. Checks 3, 4 and 6 still run normally\n"
    "against the diff and the PR body. A 6e verdict word and the 6e(b) digest are still\n"
    "required. Do not treat the missing plan as a defect in the implementation.\n"
)


def verdict_path(pr_number: int | str) -> str:
    return f"/tmp/post-plan-fidelity-verdict-{pr_number}.md"


def _effective_verdict_word(pre: str) -> str | None:
    """Last bare verdict word in `pre` (text above the digest cut), or None.

    A READY or READY WITH NOTES word over a `## FINDINGS` section holding a
    top-level `[BLOCKING]` bullet reads as NOT READY. Reviewer contract item 2a
    says the marker and the word must agree; when they disagree the harness takes
    the stricter reading, so a blocker the reviewer named is always remediated.
    Only an explicit marker upgrades: an unmarked bullet keeps the word.
    """
    words = VERDICT_RE.findall(pre)
    if not words:
        return None
    word = words[-1].rstrip()
    if word == "NOT READY":
        return word
    lines = [ln for ln in pre.splitlines() if not VERDICT_RE.match(ln)]
    items = _group_findings(_findings_section(lines) or [])
    if any(m == "BLOCKING" for m, _ in items):
        return "NOT READY"  # explicit [BLOCKING] bullet outranks the word
    return word


def parse_verdict(path: str) -> str | None:
    """Last verdict word ABOVE the digest cut, or None when indeterminate."""
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return None
    if not text.strip():
        return None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip() == DIGEST_CUT:
            lines = lines[:i]
            break
    return _effective_verdict_word("\n".join(lines))


def record_reviewed_tree(path: str, tree: str) -> None:
    """Append a bare `REVIEWED_TREE=<tree sha>` line. Never creates the file.

    `tree` must be `git rev-parse HEAD^{tree}` — a *tree* sha. A commit sha here blocks
    condition (12) forever.
    """
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return
    if not text.strip():
        return
    if re.search(r"^REVIEWED_TREE=", text, re.M):
        return
    if not text.endswith("\n"):
        text += "\n"
    with open(path, "w") as fh:
        fh.write(text + f"REVIEWED_TREE={tree}\n")


def read_reviewed_tree(path: str) -> str | None:
    """The hash of the LAST bare `REVIEWED_TREE=` line, or None."""
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return None
    matches = REVIEWED_TREE_RE.findall(text)
    return matches[-1] if matches else None


def _git_show(worktree: str, ref_path: str) -> str | None:
    proc = subprocess.run(["git", "show", ref_path], cwd=worktree,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    return proc.stdout


def _find_procedure(worktree: str, master_sha: str, paths, kind: str) -> str:
    for candidate in paths:
        body = _git_show(worktree, f"{master_sha}:{candidate}")
        if body is not None:
            return body
    raise HarnessError(kind, f"{master_sha}: none of {', '.join(paths)}")


PLAN_INDEX_BLIND = "(plan-blind run: no plan, so no index)\n"
PLAN_INDEX_TIMEOUT = 30


def _plan_index(worktree: str, plan_path: str, timeout: float | None = None) -> str:
    """`bin/plan-index` output for the packet's plan copy.

    The reviewer has no Bash, so the harness runs the index for it. Any failure becomes a
    marker telling the reviewer to find `## ` headings with Grep instead; it never
    aborts the packet. A hung script is cut off after `timeout` seconds (default
    PLAN_INDEX_TIMEOUT); non-UTF-8 output is a marker too.
    """
    script = os.path.join(worktree, "bin", "plan-index")
    limit = PLAN_INDEX_TIMEOUT if timeout is None else timeout
    try:
        proc = subprocess.run([script, plan_path], cwd=worktree,
                              capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return (f"(bin/plan-index timed out after {limit}s; "
                "Grep plan.md for '^## ' instead)\n")
    except UnicodeDecodeError as e:
        return (f"(bin/plan-index output was not valid UTF-8: {e}; "
                "Grep plan.md for '^## ' instead)\n")
    except OSError as e:
        return f"(bin/plan-index unavailable: {e}; Grep plan.md for '^## ' instead)\n"
    if proc.returncode != 0:
        return (f"(bin/plan-index exited {proc.returncode}: {proc.stderr.strip()}; "
                "Grep plan.md for '^## ' instead)\n")
    return proc.stdout


# --- Body-only recheck eligibility: is every finding a PR-body (check 4) finding? ---
# Derived here from what the reviewer already emits (numbered checks, the `Passed:`
# line, the item-2a severity marker); the reviewer prompt carries no body/code tag.
# Every unrecognised layout answers None, which routes to the full Opus re-review.

BODY_CHECK_ID = "4"
_COVERAGE_RE = re.compile(r"^REVIEW-COVERAGE:\s*(\S+)", re.M)
_PASSED_LINE_RE = re.compile(r"^\s*\**Passed\**:\s*(.*)$", re.M)
_SIX_D_RE = re.compile(r"^#{2,4}\s*6d\b", re.M)
_CHECK_LINE_RE = re.compile(r"^\s*\**([1-6])[abc]?[.)]\s", re.M)
_SIX_D_LINE_RE = re.compile(r"^\s*\**([1-6])([abc]?)[.)]\s+(.*)$")
# The whole verdict must open with a pass word followed by end/punctuation. A pass word
# that starts a longer clause ("None of these edits...", "Pass with one gap") is a fail.
# A dash counts only at end of line ("None —"); "None — the test row is missing" is a fail.
# A reason after "." or "!" passes ("pass. No UI surface.") unless it reads as a failure
# ("None. But the diff drops X"). A false fail only costs the body-only fast path. The word
# list is a denylist: a failure reason worded outside it still passes, as it did before.
_SIX_D_FAIL_WORDS = (r"but|however|except|although|though|yet|missing|absent|lacks?|lacking"
                     r"|fail\w*|drops?|dropped|omit\w*|unrealised|contradict\w*"
                     r"|mismatch\w*|gaps?|wrong|broken|not|cannot|\w+n['’]t")
_SIX_D_PASS_RE = re.compile(
    r"(?i)^(?:pass(?:es|ed)?|ok|clean|n/a|none|no findings?|no issues?)\s*"
    r"(?:[.!](?!.*\b(?:" + _SIX_D_FAIL_WORDS + r")\b)|[-\u2013\u2014]\s*$|$)")
# Every number in a citation like "check 4", "checks 3 and 4", "checks 3/4", "Check 4 & 3".
_BULLET_CHECK_RE = re.compile(
    r"(?i)\bchecks?\b\s*#?\s*([1-6][abc]?(?:\s*(?:,|/|&|and/or|and|or|to|-)\s*#?\s*[1-6][abc]?)*)\b")
_ALL_CHECKS = {1, 2, 3, 4, 5, 6}


def _six_d_failing(head: str) -> set[int] | None:
    """Failing check numbers from a `## 6d` block, or None when it is not 1..6 once each."""
    m = _SIX_D_RE.search(head)
    if not m:
        return None
    seen: list[int] = []
    failing: set[int] = set()
    for ln in head[m.end():].splitlines():
        lm = _SIX_D_LINE_RE.match(ln)
        if not lm:
            continue
        num, sub, rest = int(lm.group(1)), lm.group(2), lm.group(3)
        if not sub:
            seen.append(num)
        # Drop the `Label:` prefix; a sub-line that fails fails its parent check.
        verdict = rest.split(":", 1)[1] if ":" in rest else rest
        if not _SIX_D_PASS_RE.search(verdict.replace("*", "").strip()):
            failing.add(num)
    if sorted(seen) != sorted(_ALL_CHECKS):
        return None
    return failing


def body_only_findings_text(text: str) -> list[str] | None:
    """The finding bullets (marker included, document order) when EVERY finding
    is a PR-body (check 4) finding, else None. None is the fail-closed answer:
    any layout the parser does not recognise is None, never []."""
    pre = text.split(DIGEST_CUT, 1)[0]
    if _effective_verdict_word(pre) != "NOT READY":
        return None
    cov =_COVERAGE_RE.search(pre)
    if cov and cov.group(1).strip("*").upper() != "CURRENT":
        return None
    lines = pre.splitlines()
    heading_at = next((i for i, ln in enumerate(lines)
                       if ln.rstrip() == FINDINGS_HEADING), None)
    if heading_at is None:
        return None
    head = "\n".join(lines[:heading_at])
    passed_m = _PASSED_LINE_RE.search(head)
    if passed_m:
        passed = {int(d) for d in re.findall(r"[1-6]", passed_m.group(1))}
        numbered = {int(n) for n in _CHECK_LINE_RE.findall(head)}
        if numbered & passed or numbered | passed != _ALL_CHECKS:
            return None
        failing = numbered
    else:
        six_d = _six_d_failing(head)
        if six_d is None:
            return None
        failing = six_d
    if not failing or not failing <= {int(BODY_CHECK_ID)}:
        return None
    body = [ln for ln in lines if not VERDICT_RE.match(ln)]
    items = _group_findings(_findings_section(body) or [])
    if not items or any(marker is None for marker, _ in items):
        return None
    for _, item in items:
        cited = [d for grp in _BULLET_CHECK_RE.findall(item) for d in re.findall(r"[1-6]", grp)]
        if any(c != BODY_CHECK_ID for c in cited):
            return None
    return [item for _, item in items]


def body_only_findings(verdict_path: str) -> list[str] | None:
    """`body_only_findings_text` over a verdict file; unreadable or empty -> None."""
    try:
        with open(verdict_path) as fh:
            text = fh.read()
    except OSError:
        return None
    if not text.strip():
        return None
    return body_only_findings_text(text)


def _conflict_paths_value(paths: list[str] | None) -> str:
    """CONFLICT_RESOLVED_PATHS value. None means the caller did not read the run's list."""
    if paths is None:
        return "(not recorded for this packet)"
    return ", ".join(paths) if paths else "(none — no rebase in this run auto-resolved a conflict)"


FORCED_TRIM_NONE = "(none)"


def _forced_trim_value(worktree: str, master_sha: str) -> str:
    """FORCED_TRIM_PATHS value. Any failure reads as (none), so every trim stays blocking."""
    try:
        paths = rules_budget_carveout.forced_paths_since(worktree, master_sha)
    except Exception:  # fail closed: a packet must never crash on this line
        paths = frozenset()
    return ", ".join(sorted(paths)) or FORCED_TRIM_NONE


def build_packet(out_dir: str, master_sha: str, reviewed_tree: str, plan, diff: str,
                 pr_body: str, pr_number: int | str, phase4b_ran: bool, *,
                 worktree: str = ".", packet_name: str = "fidelity-packet",
                 extra_context: str = "", review_findings: str = "",
                 shadow_request: bool = False,
                 conflict_resolved_paths: list[str] | None = None,
                 plan_text: str | None = None) -> str:
    """Write the seven `_phase-5.5-fidelity.md` Step-2 inputs as files. Returns the dir.

    `plan_text`, when given, is written as `plan.md` in place of the plan file's bytes or the
    plan-blind marker. The runner passes the plan with unbacked `## Owner amendments` entries
    stripped, or on a plan-blind run the marker followed by the PR's fix-first amendments.

    `shadow_request` asks the reviewer for the procedure 6f `## SHADOW-ARMING` block and adds
    the `DIFF_FILES:` summary it needs. Off, `context.md` carries no shadow lines.
    """
    packet = os.path.join(out_dir, packet_name)
    os.makedirs(packet, exist_ok=True)

    procedure = _find_procedure(worktree, master_sha, PROCEDURE_PATHS,
                                "fidelity-procedure-missing")

    def _write(name: str, body: str) -> None:
        with open(os.path.join(packet, name), "w") as fh:
            fh.write(body)

    _write("procedure.md", procedure)

    if getattr(plan, "found", False) and getattr(plan, "path", ""):
        try:
            if plan_text is not None:
                _write("plan.md", plan_text)
            else:
                with open(plan.path) as fh:
                    _write("plan.md", fh.read())
        except OSError:
            _write("plan.md", PLAN_BLIND_MARKER)
            _write("plan-index.txt", PLAN_INDEX_BLIND)
        else:
            # plan.md is on disk and intact; an index failure must not blind it.
            try:
                _write("plan-index.txt",
                       _plan_index(worktree, os.path.join(packet, "plan.md")))
            except OSError:
                _write("plan-index.txt", PLAN_INDEX_BLIND)
    else:
        _write("plan.md", plan_text if plan_text is not None else PLAN_BLIND_MARKER)
        _write("plan-index.txt", PLAN_INDEX_BLIND)

    _write("diff.patch", diff or "")
    _write("pr-body.md", strip_runner_blocks(pr_body))
    findings_block = (
        f"PHASE_4B_FINDINGS:\n{review_findings}\n" if review_findings else ""
    )
    _write("context.md",
           "# Context\n\n"
           f"CONFLICT_RESOLVED_PATHS: {_conflict_paths_value(conflict_resolved_paths)}\n"
           f"FORCED_TRIM_PATHS: {_forced_trim_value(worktree, master_sha)}\n"
           f"PHASE_4B_RAN: {'yes' if phase4b_ran else 'no'}\n"
           + findings_block
           + f"REVIEW_TIMESTAMP: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
           f"MASTER_SHA: {master_sha}\n"
           f"REVIEWED_TREE: {reviewed_tree}\n"
           f"PR_NUMBER: {pr_number}\n"
           f"VERDICT_OUTPUT_PATH: {verdict_path(pr_number)}\n"
           + (shadow_context(diff) if shadow_request else "")
           + extra_context)
    return packet


SHADOW_REQUEST_LINE = "SHADOW_ARMING: requested"
DIFF_FILES_CAP = 400


def shadow_context(diff: str) -> str:
    """The `context.md` lines that request the shadow block: the marker plus a capped
    `DIFF_FILES:` list of `<path> +<added> -<removed>` in diff order."""
    from .reviewcache import split_diff_by_file   # lazy: reviewcache imports this module
    rows = []
    for path, section in split_diff_by_file(diff or "").items():
        added = removed = 0
        in_hunk = False
        for ln in section.splitlines():
            if ln.startswith("@@"):
                in_hunk = True
                continue
            if not in_hunk:   # `---`/`+++` headers sit before the first hunk only
                continue
            if ln.startswith("+"):
                added += 1
            elif ln.startswith("-"):
                removed += 1
        rows.append(f"{path} +{added} -{removed}")
    shown = rows[:DIFF_FILES_CAP]
    if len(rows) > DIFF_FILES_CAP:
        shown.append(f"(+{len(rows) - DIFF_FILES_CAP} more files)")
    return f"{SHADOW_REQUEST_LINE}\nDIFF_FILES:\n" + "".join(f"{r}\n" for r in shown)


def _pointer_prompt(packet_dir: str, pr_number: int | str) -> str:
    return (
        "Perform the /pr-ready runtime Phase 6 plan-intent fidelity review (sections 6b "
        "through 6e) for PR #" f"{pr_number}.\n\n"
        "Every input is already on disk. Read these files:\n"
        f"  - {os.path.join(packet_dir, 'procedure.md')}  — the 6b-6e procedure; follow it exactly\n"
        f"  - {os.path.join(packet_dir, 'plan.md')}       — the plan (or a plan-blind marker)\n"
        f"  - {os.path.join(packet_dir, 'plan-index.txt')} — `bin/plan-index` output for plan.md\n"
        f"  - {os.path.join(packet_dir, 'diff.patch')}    — the post-rebase diff under review\n"
        f"  - {os.path.join(packet_dir, 'pr-body.md')}    — the PR body\n"
        f"  - {os.path.join(packet_dir, 'context.md')}    — run context\n\n"
        "You may also Read/Grep/Glob the worktree you are running in to ground a claim.\n"
    )


def _owner_suffix(section: str) -> str:
    return f"\n\n{section}" if section else ""


def review(llm, out_dir: str, worktree: str, packet_dir: str,
           pr_number: int | str, reviewed_tree: str | None = None,
           owner_section: str = "") -> tuple[str | None, str]:
    """Run the review. Returns (verdict_word_or_None, error_kind_or_'').

    A `HarnessError` from the adapter is an *indeterminate* verdict: condition (12)
    holds and the run continues so the sticky comment can say so. It is never converted
    into a verdict word.
    """
    try:
        text = llm.call_tooled(
            "plan-fidelity-review", "opus",
            _pointer_prompt(packet_dir, pr_number) + _owner_suffix(owner_section),
            cwd=worktree, agent="pr-ready-phase6",
            allowed_tools=REVIEW_ALLOWED_TOOLS, denied_tools=REVIEW_DENIED_TOOLS,
            add_dirs=(packet_dir,), append_system_prompt=OVERRIDE,
            advisor=False,
        )
    except HarnessError as e:
        return None, e.kind

    path = verdict_path(pr_number)
    try:
        with open(path, "w") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
    except OSError:
        return None, "fidelity-verdict-unwritable"
    if reviewed_tree:
        record_reviewed_tree(path, reviewed_tree)
    return parse_verdict(path), ""


def _read_or_marker(path: str, marker: str) -> str:
    """File text, or `marker` when it cannot be read. Never raises: the prompt must be
    buildable even when a packet file is missing, because the agent can still act on
    the parts that did load."""
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return marker


def _noop_log(_msg: str) -> None:
    return


def remediate(llm, gitad, out_dir: str, worktree: str, packet_dir: str,
              verdict1_path: str, master_sha: str, log=None, *,
              commit=None, push=None, pr_number: int | str | None = None,
              model: str = "sonnet", work_list: list[dict] | None = None,
              outcome: dict | None = None, withheld=(), prior_denial: str = "") -> str | None:
    """Fix the blocking findings behind a `NOT READY`. Returns the commit sha, or None.

    The model edits worktree files and may fix PR-body findings via `gh pr edit`. The
    HARNESS commits and pushes worktree edits. `git push`, `git commit`, `gh pr merge`,
    `gh pr review` and `gh api` are denied; that denylist is a guardrail rather than a
    sandbox, and the prompt states the contract it guards.

    `commit` is the message -> sha callable. runner passes its Phase 2 gate wrapper so a
    doc-staleness denial gets the same one-shot last_verified bump here; it is injected
    rather than imported because runner imports this module.

    `push` is the no-arg push callable, injected for the same reason. runner passes its
    retrying push so a master that moved during the review gets a fetch + clean rebase
    before the push instead of a bare `gitad.push()` that the pre-push hook refuses.

    `model` is the alias `call_tooled` validates against its own allowlist; the runner
    escalates it across rounds. `work_list` is the tagged union of machine-fixable
    arming holds; omitted, it falls back to the verdict findings alone. `outcome` is an
    out-dict the runner reads for the round record -- the return stays `str | None` so
    no existing call site changes. `withheld` holds finding texts the runner decided itself
    (`unplanned_scope.partition`). They are cut from the verdict this fixer reads.
    `prior_denial` is the tail of a local-gate denial that refused this round's previous attempt; the runner reset the tree and the body before this call.
    """
    log = log or _noop_log
    commit = commit or gitad.commit_all
    push = push or gitad.push

    def _out(reason: str) -> None:
        if outcome is not None:
            outcome["reason"] = reason
            outcome["model"] = model
    if parse_verdict(verdict1_path) != "NOT READY":
        _out("not-blocking")
        return None
    if gitad.is_dirty():
        # _phase65-remediation.md's own precondition: a single commit_all on a dirty tree
        # would sweep unrelated edits into the remediation commit.
        log("phase5.5: remediation skipped - dirty worktree")
        _out("dirty-worktree")
        return None
    if work_list is None:
        work_list = build_work_list(verdict1_path, [], [], [])
    if not work_list:
        # Nothing to hand the fixer. Spawning one anyway is a guaranteed no-edit round.
        log("phase5.5: remediation skipped - empty work list")
        _out("empty-work-list")
        return None

    filefix = fidelity_filefix.snapshot(
        [t for t in blocking_finding_texts(verdict1_path) if t not in withheld], gitad, worktree)
    log("phase5.5: file-fix carve-out "
        + (f"active for {', '.join(sorted(filefix.eligible))}" if filefix.active
           else f"inactive ({filefix.reason})"))
    filefix_note = (f"\n{fidelity_filefix.prompt_text(filefix.eligible)}\n"
                    if filefix.active else "")
    # Budget-forced trims (ADR-0184 carve-out module): git and --print-caps decide, never
    # the reviewer. Adds a fix hint to the fixer's copy of the finding; the verdict file,
    # its severity tags and the keep-unplanned path are untouched.
    work_list = rules_budget_carveout.annotate_work_list(
        work_list, worktree, master_sha, skip=withheld)

    procedure = _find_procedure(worktree, master_sha, REMEDIATION_PATHS,
                                "remediation-procedure-missing")
    with open(os.path.join(packet_dir, "remediation.md"), "w") as fh:
        fh.write(procedure)

    verdict_text = _read_or_marker(verdict1_path, "(verdict unreadable)")
    verdict_ref, withheld_note = verdict1_path, ""
    if withheld:
        verdict_text = _without_findings(verdict_text, withheld)
        verdict_ref = os.path.join(packet_dir, "verdict-for-fixer.md")
        with open(verdict_ref, "w") as fh:
            fh.write(verdict_text)
        withheld_note = (f"The harness decided {len(withheld)} other finding(s) itself and cut "
                         "them from this verdict.\nDelete no code the work list does not name.\n\n")
    diff_text = _read_or_marker(os.path.join(packet_dir, "diff.patch"), "(diff unreadable)")
    diff_note = ""
    if len(diff_text) > REMEDIATION_DIFF_INLINE_CAP:
        diff_text = diff_text[:REMEDIATION_DIFF_INLINE_CAP]
        diff_note = (f"\n[diff truncated at {REMEDIATION_DIFF_INLINE_CAP} bytes; the full "
                     f"patch is at {os.path.join(packet_dir, 'diff.patch')} - Read it with "
                     "offset/limit if a finding points past this cut]\n")
    pr_note = (f"\nPR body findings: when a blocking finding is about the PR body, "
               f"fix it with `gh pr edit {pr_number} --body-file <path>`.\n"
               "Never edit the `## Manual Testing` section. The runner owns it and reverts\n"
               "any change to it.\n"
               if pr_number is not None else "")
    prompt = (
        "Remediate the blocking findings from the plan-intent fidelity review.\n\n"
        "Every input you need is INLINE below. Do not Read the packet paths first; they\n"
        "are listed only so a finding that cites a line can be re-checked.\n\n"
        "Edit the worktree you are running in. You HAVE Bash for read-only inspection\n"
        "and for `gh pr edit`. The following Bash commands are DENIED and must not be\n"
        "attempted: `git push`, `git commit`, `gh pr merge`, `gh pr review`, `gh api`.\n"
        "The harness commits and pushes your worktree edits after you finish."
        f"{pr_note}\n"
        "No Agent tool: do not delegate.\n"
        f"{GATE_EDIT_DENY_TEXT}\n"
        f"{filefix_note}"
        "When a file you must inspect is large, Read it with offset and limit rather\n"
        "than whole; a whole-file Read of a large file is denied in this session.\n\n"
        "=== REMEDIATION PROCEDURE (follow it exactly) ===\n"
        f"{procedure}\n"
        "=== END PROCEDURE ===\n\n"
        f"{render_work_list(work_list)}\n"
        f"{withheld_note}"
        "=== VERDICT ===\n"
        f"{verdict_text}\n"
        "=== END VERDICT ===\n\n"
        "=== DIFF UNDER REVIEW ===\n"
        f"{diff_text}{diff_note}"
        "=== END DIFF ===\n\n"
        "Reference paths (secondary; content is above):\n"
        f"  - {os.path.join(packet_dir, 'remediation.md')}\n"
        f"  - {verdict_ref}\n"
        f"  - {os.path.join(packet_dir, 'diff.patch')}\n"
    )
    if prior_denial:
        prompt += (
            "\n\nA local commit gate refused the previous attempt at these fixes. "
            "The harness reset the worktree and the PR body, so start again from "
            "the current files. Make the same fixes so this gate passes. Never "
            "raise a cap, disable a check, or edit a gate script. Gate output "
            "(tail):\n\n" + prior_denial)
    llm.call_tooled(
        "fidelity-remediation", model, prompt, cwd=worktree,
        allowed_tools=REMEDIATION_ALLOWED_TOOLS, denied_tools=REMEDIATION_DENIED_TOOLS,
        add_dirs=(packet_dir,),
    )
    sha = commit(REMEDIATION_COMMIT_MSG)
    if not sha:
        # commit_all returns "" when nothing was staged: the model made no edits.
        log("phase5.5: remediation made no edits - nothing committed or pushed")
        _out("no-edits")
        return None
    # Between commit and push on purpose. Checking after the push would need a
    # force-push to undo; checking before the commit would need a working-tree diff and
    # a reset. A refused gate path is stripped from the local commit before anything is
    # pushed; a strip that fails leaves the commit local, the same state the other terminal
    # kinds leave behind.
    hits = denied_gate_edits(gitad.conformance_files(f"{sha}^"))
    if hits and fidelity_filefix.permit(hits, filefix, worktree, sha, log):
        log(f"phase5.5: remediation file-fix commit allowed ({', '.join(hits)})")
        _out("filefix-committed")
        hits = []
    if hits:
        sha = _strip_gate_paths(gitad, sha, hits, commit, log, _out)
        if outcome is not None:
            outcome["gate_reverted"] = list(hits)
            outcome["gate_hold"] = gate_hold_record(hits, blocking_finding_texts(verdict1_path))
        if not sha:
            log("phase5.5: remediation changed only gate-owning paths; all reverted, "
                "nothing to push")
            _out("gate-path-edit")
            return None
    pushed = push()
    if pushed:
        # A stale-base recovery inside `push` rebased the commit onto the fresh master,
        # so the sha `commit` returned no longer names HEAD. Phase 7 watches CI on this
        # value and re_review records it, so it has to be the sha origin now holds. A
        # bare `gitad.push()` returns None and a disabled push returns "": both keep the
        # commit sha, which IS HEAD when nothing rebased.
        sha = pushed
    log(f"phase5.5: remediation committed {str(sha)[:12]} and pushed")
    _out("committed")
    return sha


def re_review(llm, gitad, out_dir: str, worktree: str, plan, master_sha: str,
              pr_body: str, pr_number: int | str, remediation_sha: str | None,
              verdict1_path: str, phase4b_ran: bool = False, *,
              round_num: int = 1, shadow_request: bool = False,
              log=None, owner_section: str = "") -> tuple[str | None, str | None, str | None]:
    """One review per remediation round. Returns (verdict, reviewed_tree, verdict_path).

    A failure here is "no re-review happened" for this round: the prior verdict stands
    and the loop stops.
    """
    log = log or _noop_log
    if not remediation_sha:
        return None, None, None

    # regenerated AFTER the push, so the diff carries the remediation commit
    diff = gitad.diff_vs_base()
    extra = (
        f"VERDICT_1_PATH: {verdict1_path}\n"
        f"REMEDIATION_COMMIT: {remediation_sha}\n"
        "\nThis is a RE-REVIEW. Read verdict 1 at the path above and confirm each of its\n"
        "blocking findings was addressed by the remediation commit. Report a new finding\n"
        "only if the remediation itself introduced one.\n"
        "A last_verified date bump in a touched doc is the harness clearing the\n"
        "doc-staleness commit hook, not a new finding.\n"
    )
    packet_tree = gitad.head_tree()
    try:
        packet = build_packet(out_dir, master_sha, packet_tree, plan, diff,
                              pr_body, pr_number, phase4b_ran, worktree=worktree,
                              packet_name=f"fidelity-packet-{round_num + 1}",
                              extra_context=extra, shadow_request=shadow_request)
        text = llm.call_tooled(
            f"plan-fidelity-re-review-{round_num + 1}", "opus",
            _pointer_prompt(packet, pr_number) + _owner_suffix(owner_section),
            cwd=worktree, agent="pr-ready-phase6",
            allowed_tools=REVIEW_ALLOWED_TOOLS, denied_tools=REVIEW_DENIED_TOOLS,
            add_dirs=(packet,), append_system_prompt=OVERRIDE,
        )
    except HarnessError as e:
        log(f"phase5.5: re-review unavailable ({e.kind}) - verdict 1 stands")
        return None, None, None

    path2 = verdict_path(f"{pr_number}-{round_num + 1}")
    try:
        with open(path2, "w") as fh:
            fh.write(text if text.endswith("\n") else text + "\n")
    except OSError:
        return None, None, None
    # the recorded tree is the one the packet was built from, read once after the push
    record_reviewed_tree(path2, packet_tree)
    # read back from the file, never the in-memory value: a reviewer-written line with
    # prose after the hash must yield None here exactly as the skill's parser does
    return parse_verdict(path2), read_reviewed_tree(path2), path2


# --- Bounded body-only recheck: the Sonnet stand-in for re_review on a body-only round.
# It can only remove an Opus spawn. Every decline writes nothing, and the caller falls
# through to the unchanged re_review, so it never produces NOT READY or a hold.

RECHECK_DECLINE_REASONS = (
    "prior-verdict-unparsed", "prior-tree-unrecorded", "tree-changed",
    "plan-hash-missing", "plan-changed", "not-pure-body",
    "recheck-unresolved", "recheck-llm-invalid-output", "recheck-schema",
    "recheck-llm-cli", "recheck-llm-empty", "recheck-harness-error",
    "prior-body-missing",
)


def body_recheck_eligibility(prior_verdict_text: str, prior_tree: str | None,
                             current_tree: str, plan_hash_at_review: str | None,
                             plan_hash_now: str, *, notes: list[str] | None = None
                             ) -> tuple[list[str] | None, str | None]:
    """Pure. (findings, None) when eligible; (None, reason) otherwise.

    notes=None is the NOT READY body-only round: findings come from the verdict's
    check-4 bullets. A list is the READY WITH NOTES notes round: the prior verdict
    must read READY WITH NOTES and the findings are the given note texts."""
    expected = "NOT READY" if notes is None else "READY WITH NOTES"
    if _effective_verdict_word((prior_verdict_text or "").split(DIGEST_CUT, 1)[0]) != expected:
        return None, "prior-verdict-unparsed"
    if prior_tree is None:
        return None, "prior-tree-unrecorded"
    if prior_tree != current_tree:
        return None, "tree-changed"
    if not plan_hash_at_review:
        return None, "plan-hash-missing"
    if plan_hash_at_review != plan_hash_now:
        return None, "plan-changed"
    findings = (body_only_findings_text(prior_verdict_text) if notes is None
                else (list(notes) or None))
    if findings is None:
        return None, "not-pure-body"
    return findings, None


def _name_status_paths(name_status: str) -> list[str]:
    return [ln.split()[-1] for ln in (name_status or "").splitlines() if ln.split()]


def cited_diff_paths(name_status: str, findings: list[str], hunks: list[dict]) -> set[str]:
    """Diff paths a finding or an added body line cites by full path or by file name."""
    texts = list(findings) + [ln for h in hunks for ln in h["new"]]
    return {p for p in _name_status_paths(name_status)
            if any(p in t or os.path.basename(p) in t for t in texts)}


def body_recheck(llm, gitad, out_dir: str, worktree: str, plan, master_sha: str,
                 pr_body: str, prior_body: str, pr_number: int | str,
                 prior_verdict_path: str, name_status: str,
                 plan_hash_at_review: str | None, plan_hash_now: str, *,
                 round_num: int = 1, log=None, notes: list[str] | None = None,
                 evidence: dict | None = None, attempt: int = 0
                 ) -> tuple[str | None, str | None, str | None, str | None]:
    """(verdict, reviewed_tree, verdict_path, decline_reason).

    Pass = ("READY", tree, path, None), with the verdict file written at re_review's
    path for this round. Decline = (None, None, None, reason) with nothing written.
    A recheck-unresolved decline fills `evidence` with {open id: checker evidence}.
    """
    from . import schemas  # local: schemas is only needed on this path
    log = log or _noop_log

    def _decline(reason: str):
        log(f"phase5.5 round {round_num}: body recheck declined ({reason})")
        return None, None, None, reason

    # Read once: the tree the predicate compares is the tree the verdict file records.
    current_tree = gitad.head_tree()
    try:
        with open(prior_verdict_path) as fh:
            prior_text = fh.read()
    except OSError:
        return _decline("prior-verdict-unparsed")
    findings, reason = body_recheck_eligibility(
        prior_text, read_reviewed_tree(prior_verdict_path), current_tree,
        plan_hash_at_review, plan_hash_now, notes=notes)
    if reason:
        return _decline(reason)
    fids = [f"F{i}" for i in range(1, len(findings) + 1)]
    hunks = llm_calls.body_hunks(prior_body, pr_body)
    hids = [h["id"] for h in hunks]
    cited = cited_diff_paths(name_status, findings, hunks)
    diff_evidence = llm_calls.diff_sections_for(gitad.diff_vs_base(), cited)
    prompt = llm_calls.pr_body_recheck_prompt(findings, hunks, prior_body, pr_body,
                                              name_status, diff_evidence,
                                              notes_mode=notes is not None)
    tag = f"{round_num + 1}" + ("-retry" if attempt else "")
    purpose = f"plan-fidelity-body-recheck-{tag}"
    audit = os.path.join(out_dir, f"body-recheck-{tag}.json")
    try:
        data = llm.call(purpose, "sonnet", prompt, schemas.body_recheck_validator(fids, hids),
                        normalizer=schemas.unwrap_body_recheck_envelope)
    except HarnessError as exc:
        _write_audit(audit, {"error": exc.kind, "detail": str(exc.detail or "")[:2000]})
        mapped = f"recheck-{exc.kind}"
        return _decline(mapped if mapped in RECHECK_DECLINE_REASONS
                        else "recheck-harness-error")
    _write_audit(audit, data)
    if not schemas.body_recheck_passed(data):
        added_text = {h["id"]: " ".join(h["new"])[:500] for h in hunks}
        open_evidence = {
            i["id"]: (f'added text "{added_text[i["id"]]}": ' if i["id"] in added_text else "")
            + str(i.get("evidence") or "")
            for i in data.get("findings", []) + data.get("hunks", [])
            if i.get("status") in ("unresolved", "unsupported")}
        open_ids = list(open_evidence)
        if evidence is not None:
            evidence.update(open_evidence)
        log(f"phase5.5 round {round_num}: body recheck open ids {open_ids}")
        return _decline("recheck-unresolved")

    digest = prior_text.split(DIGEST_CUT, 1)[1] if DIGEST_CUT in prior_text else "\n"
    digest = "\n".join(ln for ln in digest.splitlines()
                       if not REVIEWED_TREE_RE.match(ln)).strip("\n")
    path2 = verdict_path(f"{pr_number}-{round_num + 1}")
    text = (
        "REVIEW-COVERAGE: CURRENT\n"
        f"Bounded body recheck ({purpose}, sonnet, no tools): tree {current_tree} is "
        f"unchanged since the prior review; {len(fids)} prior body finding(s) resolved; "
        f"{len(hids)} added body hunk(s) supported. No code was re-reviewed.\n"
        "Passed: 1, 2, 3, 4, 5, 6.\n\n"
        f"{FINDINGS_HEADING}\n\n"
        "READY\n\n"
        f"{DIGEST_CUT}\n{digest}\n"
    )
    try:
        with open(path2, "w") as fh:
            fh.write(text)
    except OSError:
        return _decline("recheck-harness-error")
    record_reviewed_tree(path2, current_tree)
    return parse_verdict(path2), read_reviewed_tree(path2), path2, None


def _write_audit(path: str, data) -> None:
    try:
        with open(path, "w") as fh:
            json.dump(data, fh, indent=2)
    except (OSError, TypeError, ValueError):
        pass


def _norm_title(t: str) -> str:
    """Lowercase, strip non-alphanumeric-or-space, collapse spaces, first 60 chars."""
    t = t.lower()
    t = re.sub(r"[^a-z0-9 ]", "", t)
    t = re.sub(r" +", " ", t).strip()
    return t[:60]


_ALREADY_DONE_RE = re.compile(
    r"\b(?:fixed|corrected|remediated|addressed|resolved|recorded)\b[^.]{0,40}?"
    r"\b(?:in|by|during)\s+(?:this pr|the pr|pr\s*#?(?P<pr>\d+)|(?:phase\s*)?6\.5|(?:the\s+)?remediation"
    r"|(?:the\s+)?(?:pr\s+)?body)\b"
    r"|\balready\s+(?:fixed|corrected|remediated|addressed|resolved)\b"
    r"|\bverify before merge\b",
    re.IGNORECASE)


# "not fixed in this PR" / "wasn't yet corrected" names work still owed, so a negation
# in the few words before the verb cancels the match.
_NEGATED_RE = re.compile(r"(?:\bnot|\bnever|n't)(?:\s+\w+)?\s*$", re.IGNORECASE)


# A note whose title targets the plan file (a matrix row, a plan step, Critical Files)
# asks for an edit to a document deleted at merge. Haiku tagged these `followup` before
# the plan-artifact kind existed, and it kept mislabelling done-in-pr notes after that
# kind shipped, so this title check backs the prompt up. The 2026-09-24 triage found
# "Update Verification Matrix row 11" and "Fix test matrix rows 22-24". A bare "matrix
# row" stays filable because the head-to-head records page is a matrix. Titles only: a
# real followup's detail often cites the matrix row that exposed it.
#
# "Critical Files" alone is too broad: "Add tests for critical files in X" is real work.
# Only the plan-document forms are dropped: "plan's Critical Files", "Critical Files
# list/section" (the section heading in the plan template), and bare "plan Critical Files".
_PLAN_ARTIFACT_RE = re.compile(
    r"\bverification\s+matrix\b|\btest\s+matrix\s+rows?\b"
    r"|\bplan'?s?\s+critical\s+files\b|\bcritical\s+files\s+(?:list|section)\b"
    r"|\bplan\s+(?:step|phase|row)\s+\d",
    re.IGNORECASE)


def _is_plan_artifact(title: str) -> bool:
    """True when a note's title asks for an edit to the plan document itself."""
    return bool(_PLAN_ARTIFACT_RE.search(title))


# A note whose title only rewords a code comment or docstring is a nit Haiku tagged
# `followup`. The 2026-09-24 triage closed 26 nits, among them "Update stale cadence
# comment in bin/plan-review-drain", "Move doc comment back to regenerate_weekly_section"
# and "Remove hard-wrap from Step 5 paragraph". A PR, sticky, review or issue comment is
# a feature, so those stay filable. The verb anchor keeps "Add a comment explaining X"
# and "Add a docstring to X" out, since those name missing context rather than wording.
# The comment/docstring word must sit in the title's first clause, so a list title like
# "Fix stale artifacts: a test name, a comment, ..." stays filable, and
# "code-comment agent" names a tool.
#
# Both branches share the same verb set so that additive notes ("Add a docstring to X",
# "Write a docblock for Y") are never filtered — "add" and "write" are absent by design.
_COMMENT_NIT_RE = re.compile(
    r"^(?:update|fix|rewrite|reword|clarify|correct|move|remove|place|verify)\b[^:,]{0,60}"
    r"(?:docstring|docblock|doc[\s-]?comment|hard[\s-]?wrap)s?\b"
    r"|^(?:update|fix|rewrite|reword|clarify|correct|move|remove|place|verify)\b[^:,]{0,60}"
    r"(?<!pr )(?<!sticky )(?<!review )(?<!issue )(?<![-\w])comments?\b(?!-)",
    re.IGNORECASE)

# A comment-titled note whose detail names a behaviour defect is real work under a
# cosmetic title. Backlog #1069 was titled "Clarify _ALREADY_DONE_RE docstring" and its
# detail said the regex drops real followups.
_BEHAVIOUR_DEFECT_RE = re.compile(
    r"\b(?:causes?|breaks?|fails?|drops?|dropped|silently|bugs?|regress\w*|crash\w*)\b",
    re.IGNORECASE)


def _is_comment_nit(title: str, detail: str) -> bool:
    """True when a note only rewords a comment or docstring and names no defect."""
    return (bool(_COMMENT_NIT_RE.search(title))
            and not _BEHAVIOUR_DEFECT_RE.search(detail))


def _says_already_done(text: str, pr_number: int | None = None) -> bool:
    """True when a note's own words say its work landed in the PR under review.

    A numbered PR ("fixed in PR #2381") counts only when it is `pr_number`, the PR
    under review. "Regression of the bug fixed in PR #1900, re-fix it" names an older
    PR and is still owed. With no `pr_number` every numbered PR counts, as before.
    """
    for m in _ALREADY_DONE_RE.finditer(text):
        if (pr_number is not None and m.group("pr")
                and int(m.group("pr")) != pr_number):
            continue
        if not _NEGATED_RE.search(text[max(0, m.start() - 20):m.start()]):
            return True
    return False


NOTE_HARMS = ("crash", "wrong-value", "lost-data", "security", "false-gate")
# `~/` (home) and `./` (cwd) count as path starts; ibl5/ may follow `/` in an absolute path (backlog#1771).
_TOOLING_PATH_RE = re.compile(r"(?<![\w/.-])(?:~/|\./)?(?:bin|tools|\.claude|\.github|ibl5/docs)/")
_WEBSITE_PATH_RE = re.compile(
    r"(?<![\w.-])ibl5/(?!docs/)"
    r"|(?<![\w/.-])(?:~/|\./)?"
    r"(?:classes|modules|themes|migrations|includes|blocks|language|config|jslib|design)/")


def _is_harmless_tooling(note: dict) -> bool:
    """True when a note cites only tooling paths and names no listed harm.

    A note citing no path, or any website path, is never caught. A missing or unknown
    harm counts as none, matching how `extract_notes` treats a missing kind.
    """
    text = f"{note['title']} {note['detail']}"
    return (_TOOLING_PATH_RE.search(text) is not None
            and _WEBSITE_PATH_RE.search(text) is None
            and note.get("harm") not in NOTE_HARMS)


# A pr-copy note files only when it says the PR title or body states something false
# or stale. "Add X to the Summary" asks for more words and stays dropped (backlog#1811).
_BODY_MISSTATES_RE = re.compile(
    r"\b(?:wrong(?:ly)?|incorrect(?:ly)?|inaccurate(?:ly)?|stale|false(?:ly)?|untrue"
    r"|outdated|out of date|no longer"
    r"|mis(?:stat|label|lead|report|nam|count|match|quot|attribut)\w*"
    r"|over-?stat\w*|contradict\w*|does(?:n't| not) (?:match|exist|appear)"
    r"|not in the diff|absent from the diff|never (?:ran|run|landed|shipped|added))\b",
    re.IGNORECASE)


def _is_misstated_pr_copy(note: dict) -> bool:
    """True when a pr-copy note says the PR copy is false or stale, or names a harm."""
    if note.get("harm") in NOTE_HARMS:
        return True
    return _BODY_MISSTATES_RE.search(f"{note['title']} {note['detail']}") is not None


def pr_copy_round_findings(notes: list[dict]) -> list[str] | None:
    """Finding texts for the READY WITH NOTES body round, or None when it must not run.

    Takes the rewrite set extract_notes fills. The round runs whenever that set holds
    a pr-copy note, followups or not."""
    pr_copy = [n for n in notes if n.get("kind") == "pr-copy"]
    if not pr_copy:
        return None
    return [f"{n['title']}: {n['detail']}" for n in pr_copy]


def _is_edit_list_shape(r) -> bool:
    """True when r holds 1..MAX_EDITS edits, each with a non-empty find and a str replace."""
    if not isinstance(r, dict):
        return False
    edits = r.get("edits")
    return (isinstance(edits, list) and 1 <= len(edits) <= body_edits.MAX_EDITS
            and all(isinstance(e, dict) and isinstance(e.get("find"), str) and bool(e["find"])
                    and isinstance(e.get("replace"), str) for e in edits))


def _validate_body_edits(r) -> None:
    """llm.call validators raise on a bad reply; the CLI adapter then re-asks once."""
    if not _is_edit_list_shape(schemas.unwrap_body_edits_envelope(r)):
        raise HarnessError("llm-invalid-output",
                           "expected {\"edits\": [{\"find\": ..., \"replace\": ...}]}")


def _pr_copy_fix_prompt(pr_body: str, findings: list[str], name_status: str,
                        retry_evidence: dict | None = None) -> str:
    listed = "\n".join(f"F{i}: {f}" for i, f in enumerate(findings, 1))
    masked = body_edits.mask_machine_blocks(pr_body or "")
    retry = ""
    if retry_evidence:
        rejected = "\n".join(f"{key}: {value}" for key, value in retry_evidence.items())
        retry = (
            "A checker rejected your last edits. An F id is the numbered note above. "
            "An H id is an added piece of text that its line quotes.\n"
            f"{rejected}\n"
            "Send new edits against the same original body shown below.\n\n")
    return (
        "You edit a pull request body. A plan-fidelity reviewer left non-blocking notes "
        "about it. Each note either says the body states something false or stale, or says "
        "the body leaves out something the diff shows.\n\n"
        f"Notes:\n{listed}\n\n"
        "Rules:\n"
        "- Fix false or stale text. For a left-out fact, add one short sentence only when "
        "the changed-file list shows it.\n"
        "- State only what the changed-file list and the notes show.\n"
        "- Write no line numbers. Write no number, path or measurement found in neither "
        "the changed-file list nor the notes.\n"
        "- Never add, edit or remove an HTML comment, a heading line, or the "
        "`## Manual Testing` section.\n"
        "- Never add a marker such as `<!-- no-adr: ... -->` or "
        "`<!-- adr-edit-ok: ... -->`. Only the owner writes those.\n"
        f"- Never quote a `{body_edits.MASK}` part.\n"
        "- You have no tools. Do not describe code changes.\n\n"
        f"{retry}"
        "Reply with JSON only: {\"edits\": [{\"find\": \"<text copied exactly from the body, "
        "found once>\", \"replace\": \"<new text>\"}]}. Use one sentence or line per find, "
        f"at most {body_edits.MAX_EDITS} edits.\n\n"
        "Changed files (git diff --name-status):\n"
        f"{(name_status or '')[:20_000]}\n\n"
        "Current body:\n<<<BODY\n"
        f"{masked[:150_000]}\n"
        "BODY>>>\n"
    )


def fix_pr_copy_notes(llm, pr_body: str, findings: list[str], out_dir: str, *,
                      round_num: int, name_status: str = "",
                      retry_evidence: dict | None = None, attempt: int = 0,
                      log=None) -> list[dict] | None:
    """One Sonnet call with no tools that proposes find/replace edits for pr-copy notes.

    Returns the edit list, or None on an LLM failure or a wrong shape. The call has no
    tools, so it cannot touch the tree. body_edits.apply_edits applies the list."""
    log = log or _noop_log
    tag = f"{round_num + 1}" + ("-retry" if attempt else "")
    audit = os.path.join(out_dir, f"notes-body-fix-{tag}.json")
    try:
        data = llm.call(f"plan-fidelity-notes-body-fix-{tag}", "sonnet",
                        _pr_copy_fix_prompt(pr_body, findings, name_status, retry_evidence),
                        validate=_validate_body_edits)
    except HarnessError as exc:
        _write_audit(audit, {"error": exc.kind, "detail": str(exc.detail or "")[:2000]})
        log(f"phase5.5 notes round: body fix unavailable ({exc.kind})")
        return None
    _write_audit(audit, data if isinstance(data, (dict, list)) else {"raw": str(data)[:2000]})
    norm = schemas.unwrap_body_edits_envelope(data)
    if not _is_edit_list_shape(norm):
        log("phase5.5 notes round: body fix returned an unexpected shape")
        return None
    return norm["edits"]


def extract_notes(llm, verdict_path: str, log=None,
                  pr_number: int | None = None,
                  sets: dict | None = None) -> list[dict]:
    """Extract the filable non-blocking notes from a READY WITH NOTES verdict.

    Two kinds survive. A `followup` names code work that outlives the merge. A
    `pr-copy` note survives only when it says the PR title or body states something
    false or stale (`_BODY_MISSTATES_RE`) or names a harm in `NOTE_HARMS`. A pr-copy
    note that only asks the body to say more stays dropped (backlog#1811). Every other
    kind, and a missing or unrecognized kind, is dropped: dropping is fail-closed and
    matches how this function already handles an LLM failure.

    A `followup` whose own text says the work already happened is dropped too. Haiku
    kept tagging those `followup` after the four-kind prompt shipped; the 2026-09-24
    triage closed issues titled "... (fixed in PR #2381)" and "... corrected in Phase
    6.5 remediation".

    A `followup` whose title targets the plan file is dropped the same way. The plan is
    discarded at merge, so "Update Verification Matrix row 11" has nowhere to land.

    A `followup` whose title only rewords a code comment or docstring is dropped unless
    its detail names a behaviour defect.

    A `followup` about tooling alone is dropped unless it names a harm in `NOTE_HARMS`.
    Website notes file with or without one.

    The already-done and plan-artifact checks apply to both kinds. The comment-nit and
    tooling checks apply to followups only, because a false PR body misleads whatever
    the PR touches. Followups come first in the returned list, so they claim the
    per-PR filing slots before any pr-copy note.

    The return value is the filing set. A caller that passes `sets` also gets
    `sets["rewrite"]`, every pr-copy note the body round should act on (omission-only
    ones included), and `sets["bypass"]`, the notes asking for a check-bypass marker.
    A bypass request is never filed or rewritten, because only the owner writes one.
    """
    log = log or _noop_log
    try:
        with open(verdict_path) as fh:
            text = fh.read()
    except OSError:
        return []
    try:
        raw = llm.call("fidelity-notes", "haiku",
                       llm_calls.fidelity_notes_prompt(text),
                       validate=lambda r: isinstance(r, list))
        if not isinstance(raw, list):
            return []
        notes = [d for d in raw if isinstance(d, dict)
                 and d.get("title") and d.get("detail")
                 and not _says_already_done(f"{d['title']} {d['detail']}", pr_number)
                 and not _is_plan_artifact(d["title"])]
        followups = [d for d in notes if d.get("kind") == "followup"
                     and not _is_comment_nit(d["title"], d["detail"])
                     and not _is_harmless_tooling(d)]
        pr_copy = [d for d in notes if d.get("kind") == "pr-copy"
                   and _is_misstated_pr_copy(d)]
        kept = [d for d in followups + pr_copy if not body_edits.is_bypass_request(d)]
        if sets is not None:
            rewrite = [d for d in notes if d.get("kind") == "pr-copy" and not body_edits.is_bypass_request(d)]
            sets["rewrite"] = rewrite
            sets["bypass"] = [d for d in followups + [n for n in notes if n.get("kind") == "pr-copy"]
                              if body_edits.is_bypass_request(d)]
        dropped = len([d for d in raw if isinstance(d, dict)]) - len(kept)
        if dropped:
            log(f"phase5.5 notes: dropped {dropped} unfilable, already-done, "
                "plan-artifact, comment-nit, harmless-tooling, bypass-request or "
                "omission-only note(s)")
        return kept
    except HarnessError:
        return []


def file_note_issues(gh, notes: list[dict], pr_number: int, log=None,
                     filed: list | None = None) -> list[int]:
    """File deduped backlog issues for READY WITH NOTES notes.

    The body is the PR link plus the note's own detail. It carries no verdict excerpt:
    the verdict opens with the reviewer's process narration, so a fixed-length cut of it
    was always off-topic and ended mid-sentence. The full verdict is the PR's sticky
    comment, one click from the link.

    Notes carry no severity. They file in list order, and `extract_notes` puts every
    followup before any pr-copy note, so followups claim the per-PR cap of 3 first.
    Past the cap they fold into one roll-up issue (`harness/followcap.py`). A pr-copy
    note's title gains a `PR #<n> copy: ` prefix and its body gains the `gh pr edit`
    command that fixes the copy after merge.

    When `filed` is a list, one dict per note is appended in order: `{"title", "issue",
    "state"}` with state `filed`, `already tracked` or `not filed`. The return value is
    unchanged.
    """
    log = log or _noop_log
    record = filed if filed is not None else []
    if not notes:
        return []
    try:
        existing = gh.issue_titles("maintenance")
    except (HarnessError, OSError):
        existing = []
    seen = {_norm_title(t) for t in existing}
    nums = []
    pr_link = f"https://github.com/a-jay85/IBL5/pull/{pr_number}"
    for note in notes:
        title = note.get("title", "")
        detail = note.get("detail", "")
        if note.get("kind") == "pr-copy":
            title = f"PR #{pr_number} copy: {title}"
            detail = (f"{detail}\n\nThe PR copy stays editable after merge: "
                      f"`gh pr edit {pr_number} -R a-jay85/IBL5 --body-file <file>` "
                      "(or `--title`).")
        key = _norm_title(title)
        if key in seen:
            log(f"phase5.5 notes: skipping duplicate '{title[:50]}'")
            record.append({"title": title, "issue": None, "state": "already tracked"})
            continue
        body = f"{pr_link}\n\n{detail}"
        try:
            n = gh.followup_create(title, body, "maintenance")
            if n is not None:
                if n not in nums:
                    nums.append(n)
                seen.add(key)
                log(f"phase5.5 notes: filed issue #{n} '{title[:50]}'")
                record.append({"title": title, "issue": n, "state": "filed"})
            else:
                record.append({"title": title, "issue": None, "state": "not filed"})
        except (HarnessError, OSError) as exc:
            log(f"phase5.5 notes: followup_create failed ({exc})")
            record.append({"title": title, "issue": None, "state": "not filed"})
    return nums


# --- Phase 5: sticky verdict comment composers -------------------------------

# Byte-for-byte from .claude/review-shared/scripts/digest.sh. bin/digest-dm-build
# reads these five labels out of the posted comment, so a drift here silently empties
# the merge DM.
LABELS = (
    "**What changed:**",
    "**Why:**",
    "**Watch:**",
    "**Touches:**",
    "**Machine-authored fixes:**",
)

DIGEST_SCRIPT_PATHS = (
    ".claude/review-shared/scripts/digest.sh",
)

REVIEW_OWED_SCRIPT_PATHS = (
    ".claude/review-shared/scripts/review-owed.sh",
)
# bin/pr-review-now may wait_for_slot before it returns; the launch itself is sub-second.
REVIEW_OWED_TIMEOUT = 300
# The script's last stdout line. Exactly one verdict token, reason or tree after it.
REVIEW_OWED_VERDICT_RE = re.compile(r"^(REVIEW-OWED|REVIEW-CURRENT) (\S+)$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")

DIGEST_UNAVAILABLE = "digest script did not produce output"
MAX_FIDELITY_ROUNDS = 3  # round 1 is the historical single remediation
STICKY_MARKER = "<!-- pr-ready-verdict -->"
MERGE_DIGEST_HEADING = "### Merge digest"
EXCERPT_LIMIT = 30000

# Sticky-comment field parsers for the Phase 5.5 carry-forward. Anchored and exact-width,
# so a missing or decorated value never satisfies an arm. The diff field has its own label:
# a patch-id is 40 hex like a tree sha, so parsing **Reviewed tree:** for it would
# cross-match. Separate from REVIEWED_TREE_RE, which parses the verdict FILE's bare
# `REVIEWED_TREE=<sha>` line and is unchanged by this PR.
_RE_REVIEW_TERMINAL_RE = re.compile(r"^(?:NOT READY|READY WITH NOTES|READY) \(re-review\)")
STICKY_REVIEWED_DIFF_RE = re.compile(r"^\*\*Reviewed diff:\*\* ([0-9a-f]{40})$", re.M)

# Machine-read hold record (bin/lib/text-hold-recheck.sh parses it; keep the two in step).
# One line in the audit trail, never among the `- (N)` bullets. (18) carries its state so
# the CI re-check can tell a missing/malformed line (text) from a one-way verdict (judged).
HOLD_RECORD_PREFIX = "<!-- pr-ready-holds: v1"


def machine_hold_record(holds, diff_id: str) -> str:
    """`<!-- pr-ready-holds: v1 diff=<40hex> held=<n>[:<STATE>],... -->`, or "" (no record)."""
    if not holds or not re.fullmatch(r"[0-9a-f]{40}", diff_id or ""):
        return ""
    toks = []
    for c in holds:
        if c.number == 18:
            m = re.search(r"state=([A-Z][A-Z-]*)", c.reason or "")
            toks.append(f"18:{m.group(1)}" if m else "18:UNKNOWN")
        else:
            toks.append(str(c.number))
    return f"{HOLD_RECORD_PREFIX} diff={diff_id} held={','.join(toks)} -->"

STICKY_PLAN_HASH_RE = re.compile(r"^\*\*Plan hash:\*\* ([0-9a-f]{64})$", re.M)
STICKY_OWN_CHANGE_RE = re.compile(r"^\*\*Own change:\*\* ([0-9a-f]{40})$", re.M)
STICKY_REVIEW_KIND_DELTA_RE = re.compile(r"^\*\*Review kind:\*\* delta\b", re.M)
STICKY_REUSED_FROM_RE = re.compile(r"^\*\*Reused from:\*\* (\S+) \(([a-z-]+(?:, [a-z-]+)*)\)$", re.M)
CARRY_FORWARD_VERDICTS = ("READY", "READY WITH NOTES")

_MERGE_DIGEST_HEADING_RE = re.compile(r"^#{1,6}[ \t]+Merge digest")

# `record_reviewed_tree` appends `REVIEWED_TREE=<sha>` BELOW the verdict file's `## DIGEST`
# section, and digest.sh folds any non-label line into the record above it — so the hash
# rides out on the fifth digest label and into the merge DM. Stripped here rather than in
# digest.sh, which /pr-ready runs too and whose label list is asserted byte-identical
# against skip-review.sh. findings_excerpt drops the same line for the same reason.
_REVIEWED_TREE_TAIL_RE = re.compile(r"[ \t]*REVIEWED_TREE=[0-9a-f]{40}[ \t]*$")


def _escape_quoted(line: str) -> str:
    """One quoted line made safe for the sticky: no second marker, no second digest heading."""
    if _MERGE_DIGEST_HEADING_RE.match(line):
        line = "\\" + line
    return line.replace(STICKY_MARKER, "<!-- pr-ready-verdict (quoted) -->")


# --- Shadow-mode arming record (procedure 6f). Logged beside conditions (3) and (18) in
# result.json. Arming reads it only through reviewer_arming_holds, which can add condition (21) and never clears a hold.

SHADOW_KEY = "shadow"


def shadow_absent(reason: str) -> dict:
    status = f"absent:{reason}"
    return {"status": status, "states": schemas.shadow_condition_states({"status": status})}


def read_shadow(path: str, *, source: str, reviewed_tree, plan_blind: bool) -> dict:
    """The shadow record for one verdict file. Unreadable is `absent:verdict-unreadable`."""
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return shadow_absent("verdict-unreadable")
    rec = schemas.extract_fidelity_shadow(text)
    rec["source"] = source
    rec["reviewed_tree"] = reviewed_tree
    rec["plan_blind"] = bool(plan_blind)
    rec["states"] = schemas.shadow_condition_states(rec)
    return rec


def shadow_old_outcomes(arm) -> dict:
    """{"3", "18"} -> "hold" / "clear" from the arm decision, else "not-evaluated"."""
    by_number = {getattr(c, "number", None): c for c in (getattr(arm, "conditions", None) or [])}
    out = {}
    for n in (3, 18):
        c = by_number.get(n)
        out[str(n)] = ("not-evaluated" if c is None
                       else "hold" if getattr(c, "blocked", False) else "clear")
    return out


def finalize_shadow(shadow, arm) -> dict:
    """A copy of the run's shadow record (or `absent:not-reached`) with the old outcomes."""
    rec = dict(shadow) if shadow else shadow_absent("not-reached")
    rec["old"] = shadow_old_outcomes(arm)
    return rec


def shadow_audit_line(shadow: dict) -> str:
    states = shadow.get("states") or schemas.shadow_condition_states(shadow)
    old = shadow.get("old") or {}
    return (f"phase5.5 shadow: status={shadow.get('status')} "
            f"cond3={states.get('3')}/{old.get('3')} "
            f"cond18={states.get('18')}/{old.get('18')} "
            f"body_numbers={states.get('body_numbers')}")


def carried_shadow(cached, run_id) -> dict:
    """A carried verdict's shadow: the cached `present` record, relabelled `carried`."""
    if not isinstance(cached, dict) or cached.get("status") != "present":
        return shadow_absent("carried-no-shadow")
    rec = dict(cached)
    rec["status"] = "carried"
    rec["carried_from"] = run_id
    rec["states"] = schemas.shadow_condition_states(rec)
    return rec


REVIEWER_HOLD_CAP = 300


def _one_line(value) -> str:
    return " ".join(str(value).split())


def _landed_later(item, changed_files, diff_text: str) -> bool:
    """True when the final diff realises a reviewer-missing item (a later commit landed it)."""
    tok = _one_line(item.get("token", "")).strip("`")
    if not tok:
        return False
    kind = item.get("kind")
    if kind in ("file", "test"):
        return any(p == tok or p.endswith("/" + tok) for p in changed_files)
    if kind == "method":
        # Only a declaration realises a method. A call, comment or string that names it does not.
        return re.search(rf"^\+(?!\+\+ ).*\b(?:def|function|fn|func)\s+{re.escape(tok)}\b",
                         diff_text, re.M) is not None
    return False


def _landed_for_arming(item, changed_files, diff_text, review_inputs):
    """True only when the item landed in the master diff and, on a stacked run, also in
    the review-base diff the Phase 5.5 reviewer judged. Either miss keeps the hold."""
    if not _landed_later(item, changed_files, diff_text):
        return False
    if review_inputs is None:
        return True
    review_files, review_diff = review_inputs
    return _landed_later(item, review_files, review_diff)


def reviewer_arming_holds(shadow, changed_files, diff_text: str, log, *,
                           review_inputs=None) -> list[str]:
    """Condition (21) parts from the SHADOW-ARMING record. Add-only: it never clears a hold.

    `review_inputs` is `(files, diff)` against the stacked review base, or None on the master base.

    Anything but a well-formed present or carried record is neutral: [] plus one log line.
    """
    status = shadow.get("status") if isinstance(shadow, dict) else None
    if status not in ("present", "carried"):
        log(f"phase6.5: reviewer arming hold neutral (status={status})")
        return []  # neutral: no well-formed block
    try:
        fields = shadow["fields"]
        parts = []
        pl = fields["planned_landed"]
        if pl["hold"] is True and not shadow.get("plan_blind"):
            items = [i for i in pl["missing"]
                     if not _landed_for_arming(i, changed_files, diff_text, review_inputs)]
            if items:
                parts.append("planned-landed: " + ", ".join(
                    f"{_one_line(i.get('kind'))}:{_one_line(i.get('token'))}" for i in items))
        md = fields["merge_danger"]
        if md["hold"] is True:
            parts.append(f"merge-danger: door={_one_line(md.get('door'))}: {_one_line(md.get('why'))}")
    except (KeyError, TypeError, AttributeError) as e:
        log(f"phase6.5: reviewer arming hold neutral (malformed {e.__class__.__name__})")
        return []  # neutral: malformed block
    return [p[:REVIEWER_HOLD_CAP] for p in parts]


def _strip_shadow_section(lines: list[str]) -> list[str]:
    """Drop the `## SHADOW-ARMING` section up to the next `## ` heading or bare verdict word.
    The verdict word itself is kept."""
    out: list[str] = []
    skipping = False
    for ln in lines:
        if ln.rstrip() == schemas.FIDELITY_SHADOW_HEADING:
            skipping = True
            continue
        if skipping and (ln.startswith("## ") or VERDICT_RE.match(ln)):
            skipping = False
        if not skipping:
            out.append(ln)
    return out


def findings_excerpt(path: str, verdict_present: bool) -> str:
    """The reviewer's findings, quoted safely into the sticky comment.

    Two escapes are load-bearing: the marker must stay unique (bin/digest-dm-build and the
    skill both find the comment by its LAST marker) and `### Merge digest` must occur once
    (the DM parser starts its label scan at the first one it sees).

    `verdict_present=False` short-circuits, the same gate digest_lines takes and for the
    same reason: verdict_path() is a stable /tmp path that is never deleted, and every
    indeterminate branch of _run_fidelity still records it. Without the gate a degraded
    re-run quotes the PREVIOUS run's findings under a "verdict missing" terminal line.
    """
    if not verdict_present:
        return ""
    try:
        with open(path) as fh:
            raw = fh.read()
    except OSError:
        return ""
    if not raw.strip():
        return ""
    out = []
    for line in _strip_shadow_section(raw.splitlines()):
        if line.strip() == DIGEST_CUT:
            break
        if line.startswith("REVIEWED_TREE="):
            continue
        out.append(_escape_quoted(line))
    text = "\n".join(out).strip("\n")
    if len(text) > EXCERPT_LIMIT:
        text = text[:EXCERPT_LIMIT] + "… (truncated)"
    return text


def verdict_file_usable(path: str) -> bool:
    """True when the verdict file would put a non-empty findings excerpt in the sticky.

    Carry-forward reuses a prior verdict without re-running the reviewer, but the sticky
    the runner then composes still quotes this file. A file gone from /tmp (a reboot),
    unreadable, blank, or holding nothing above the digest cut would print an empty
    excerpt and placeholder digest rows over a sticky that already had real ones. Same
    definition as the sticky's own excerpt, so the two can never disagree.
    """
    return bool(findings_excerpt(path, True))


def _fix_round_sha(fid):
    repin = (fid or {}).get("same_run_repin") or {}
    return repin.get("sha") if repin.get("kind") == "fix-round" else None


def terminal_line(v1, error_kind, remediation_sha, v2, tree_2, rounds_completed,
                  fix_round_sha=None) -> str:
    """The last prose line of the sticky comment. First matching row wins.

    An indeterminate verdict 1 (None) never yields a READY prefix — a missing verdict is
    not a passing one.
    """
    if v1 is None:
        return ("NOT READY — plan-fidelity review produced no verdict "
                f"({error_kind}); re-run /post-plan")
    if fix_round_sha and v2 is not None:
        # verdict 2 came from the fix round's re-judge of a code-fix commit
        if v2 == "READY":
            return (f"READY (re-review) — fix-round commit {fix_round_sha} re-reviewed clean "
                    f"on tree {tree_2 or 'unrecorded'}")
        if v2 == "READY WITH NOTES":
            return (f"READY WITH NOTES (re-review) — fix-round commit {fix_round_sha} "
                    f"re-reviewed on tree {tree_2 or 'unrecorded'}")
        return (f"NOT READY — the fix-round re-review on tree {tree_2 or 'unrecorded'} "
                "found blocking findings; remediate and re-run /post-plan")
    if v1 == "READY":
        return "READY"
    if v1 == "READY WITH NOTES":
        if v2 == "READY":
            # Only the PR-body notes round sets verdict 2 on a READY WITH NOTES first review.
            return ("READY (re-review) — the pr-copy notes were fixed in the PR body and "
                    f"re-reviewed clean on tree {tree_2 or 'unrecorded'}")
        return "READY WITH NOTES"
    if not remediation_sha:
        return ("NOT READY — the blocking findings listed above remain; "
                "remediate and re-run /post-plan")
    if v2 is None:
        return "NOT READY — re-review produced no verdict; re-run /post-plan"
    if v2 == "READY":
        return (f"READY (re-review) — findings remediated in {remediation_sha} and "
                f"re-reviewed clean on tree {tree_2 or 'unrecorded'}")
    if v2 == "READY WITH NOTES":
        return (f"READY WITH NOTES (re-review) — findings remediated in {remediation_sha}; "
                f"the re-review on tree {tree_2 or 'unrecorded'} left non-blocking notes open")
    if rounds_completed > 1:
        return (f"NOT READY (re-review) — {rounds_completed} remediation rounds ran and "
                "the re-review's blocking findings remain; remediate and re-run /post-plan")
    return ("NOT READY (re-review) — the re-review's blocking findings remain; "
            "remediate and re-run /post-plan")


def _sticky_prior_verdict(sticky_body: str) -> str | None:
    """The carry-forwardable verdict word from a prior sticky's terminal line.

    Prefix matching, never substring: terminal_line now emits a bare READY WITH NOTES,
    but stickies posted before that change still end in "... the compiled harness
    remediates only NOT READY", so a `"NOT READY" in last` test would reject a valid
    carry-forward from one of them. Order matters too: the longest alternative is
    checked first, the same property VERDICT_RE encodes.

    A remediated run is deliberately excluded by an explicit guard keyed on
    " (re-review)". terminal_line emits "READY (re-review) — ..." or "READY WITH NOTES
    (re-review) — ..." when a remediation round produced the passing verdict, and that
    verdict belongs to the **Re-reviewed tree:** line, not to **Reviewed tree:**.
    Carrying it forward against **Reviewed tree:** would compare the wrong pair, so it
    returns None and the full review runs. The guard runs first because the READY WITH
    NOTES prefix test below would otherwise accept the second wording.
    """
    if not sticky_body or STICKY_MARKER not in sticky_body:
        return None
    head = sticky_body.rsplit(STICKY_MARKER, 1)[0]
    lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
    if not lines:
        return None
    last = lines[-1]
    # A remediated verdict never carries forward, whatever its leading word. It belongs to
    # **Re-reviewed tree:**, and carrying it against **Reviewed tree:** compares the wrong
    # pair. This guard must run before the READY WITH NOTES prefix test below, which would
    # otherwise accept "READY WITH NOTES (re-review) — ...".
    if _RE_REVIEW_TERMINAL_RE.match(last):
        return None
    if last == "READY":
        return "READY"
    if last.startswith("READY WITH NOTES"):
        return "READY WITH NOTES"
    return None


ARMING_VERDICT_RE = re.compile(r"^(READY WITH NOTES|NOT READY|READY)\b")
# A run that declines to arm writes this line into a sticky that still reads as passing.
ARM_HELD_MARKER = "<!-- postplan-arm-held -->"


def verdict_allows_arm(verdict: str | None) -> bool:
    """True only for a passing plan-fidelity verdict (READY or READY WITH NOTES).

    None (no review, degraded reviewer), NOT READY and every unknown value hold the PR.
    """
    return verdict in CARRY_FORWARD_VERDICTS


def sticky_arming_verdict(sticky_body: str | None) -> str | None:
    """The verdict on the PR's last posted sticky, for arming without a fresh review.

    Reads the last non-blank line before the LAST STICKY_MARKER line, accepts the plain
    and the `(re-review)` forms, and matches by prefix with READY WITH NOTES tried first.
    Returns READY, READY WITH NOTES, NOT READY, or None for any other shape.
    """
    if not sticky_body:
        return None
    lines = sticky_body.splitlines()
    if any(line.strip() == ARM_HELD_MARKER for line in lines):
        return None
    marker_at = -1
    for i, line in enumerate(lines):
        if STICKY_MARKER in line:
            marker_at = i
    if marker_at < 0:
        return None
    last = next((ln.strip() for ln in reversed(lines[:marker_at]) if ln.strip()), None)
    if last is None:
        return None
    last = last.replace("(re-review)", "").strip()
    m = ARMING_VERDICT_RE.match(last)
    return m.group(1) if m else None


def diff_patch_id(diff: str) -> str:
    """`git patch-id --verbatim` of the diff under review, or "" when none can be computed.

    Keys the carry-forward on the branch's own change. HEAD^{tree} moves on every rebase
    onto a newer master; the patch-id does not, because it drops hunk line numbers and
    `index` lines. --verbatim is mandatory: the default mode strips whitespace, so a
    whitespace-only edit (a Python indentation change) would carry a stale verdict.
    Binary, mode-only, and rename changes all move the id. git patch-id needs no
    repository, so this runs from any cwd. "" always declines carry-forward.
    """
    if not diff or not diff.strip():
        return ""
    try:
        proc = subprocess.run(["git", "patch-id", "--verbatim"], input=diff,
                              capture_output=True, text=True, timeout=30)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    lines = proc.stdout.splitlines()
    if proc.returncode != 0 or len(lines) != 1:
        return ""
    pid = lines[0].split()[0] if lines[0].split() else ""
    return pid if re.fullmatch(r"[0-9a-f]{40}", pid) else ""


def own_change_id(diff_u1: str) -> str:
    """Patch-id of the branch's own changed lines: `diff_patch_id` over a one-context-line
    diff. A master edit 2+ lines from a PR hunk moves `diff_patch_id` (3 context lines are
    hashed) but not this id. The single context line pins each hunk in place, so moving a
    changed line next to different neighbours moves the id. "" for an empty or unreadable
    diff, and "" always declines.
    """
    return diff_patch_id(diff_u1)


def carry_forward_predicate(sticky_body, diff_id: str,
                            plan_hash: str) -> tuple[str | None, str]:
    """Reuse a prior Phase 5.5 verdict, or decline. Returns (verdict, "") to skip the
    reviewer spawn, (None, reason) to run the full review.

    Fail-closed on every arm: a missing sticky, an unreadable field, a changed branch
    diff, a changed plan, a plan-blind run, a NOT READY, a remediated verdict, and a delta review all
    decline. The only path that returns a verdict is an exact three-way match.

    The HEAD tree is deliberately not an arm. The reviewer judges the diff, and a rebase
    onto a moved master changes the tree while leaving the diff's patch-id intact.
    """
    if not sticky_body:
        return None, "no-prior-sticky"
    if not diff_id or not re.fullmatch(r"[0-9a-f]{40}", diff_id):
        return None, "no-diff-id"
    if not plan_hash or not re.fullmatch(r"[0-9a-f]{64}", plan_hash):
        return None, "no-plan-hash"
    m = STICKY_REVIEWED_DIFF_RE.search(sticky_body)
    if not m:
        return None, "no-prior-diff-id"
    if m.group(1) != diff_id:
        return None, "diff-changed"
    h = STICKY_PLAN_HASH_RE.search(sticky_body)
    if not h:
        return None, "no-prior-plan-hash"
    if h.group(1) != plan_hash:
        return None, "plan-changed"
    if STICKY_REVIEW_KIND_DELTA_RE.search(sticky_body):
        return None, "prior-review-delta"
    verdict = _sticky_prior_verdict(sticky_body)
    if verdict not in CARRY_FORWARD_VERDICTS:
        return None, "prior-verdict-not-terminal"
    return verdict, ""


def own_change_carry_diff(sticky_body, own_id: str) -> tuple[str, str]:
    """(prior reviewed diff id, "") when the sticky records this own-change id, else
    ("", reason). Only selects the diff to re-check; the caller must still run
    carry_forward_predicate on the returned id, which keeps every other arm."""
    if not sticky_body:
        return "", "no-prior-sticky"
    if not own_id or not re.fullmatch(r"[0-9a-f]{40}", own_id):
        return "", "no-own-id"
    o = STICKY_OWN_CHANGE_RE.search(sticky_body)
    if not o:
        return "", "no-prior-own-id"
    if o.group(1) != own_id:
        return "", "own-change-changed"
    m = STICKY_REVIEWED_DIFF_RE.search(sticky_body)
    if not m:
        return "", "no-prior-diff-id"
    return m.group(1), ""


# Status lines the runner builds on every clean run. The composer prints only a line that
# deviates from these, so a clean sticky carries no REBASE= or CI: line at all.
_EXPECTED_REBASE_CLEAN = "REBASE=clean (HEAD already contains origin/master)"
# runner.py builds "REBASE=rebased onto <sync target>"; the target is origin/master or a
# stacked parent's origin/<branch> (same ref grammar as premerge._BASE).
_EXPECTED_REBASE_RE = re.compile(r"^REBASE=rebased onto origin/[A-Za-z0-9][A-Za-z0-9._/-]*$")


def _is_expected_rebase(line: str) -> bool:
    return line == _EXPECTED_REBASE_CLEAN or bool(_EXPECTED_REBASE_RE.match(line))


_EXPECTED_CI_RE = re.compile(
    r"^CI: local verification pass; GitHub checks are watched after this comment"
    r"(; remediation commit [0-9a-f]+ is inside that watch)?$")


def _shape_excerpt(excerpt: str) -> tuple[str, list[str]]:
    """Split the reviewer's excerpt into (visible text, REVIEW-COVERAGE: lines).

    Coverage lines are lifted byte-identical so the audit trail can carry them; every one
    is lifted, so a reviewer that emits two never leaks one. The bare verdict word is
    dropped because the banner and the terminal line already carry it. An `## FINDINGS`
    heading with nothing under it becomes `Findings: none.`; a non-empty section is kept
    verbatim, heading included.
    """
    if not excerpt:
        return "", []
    coverage: list[str] = []
    kept: list[str] = []
    for line in excerpt.splitlines():
        stripped = line.strip()
        if stripped.startswith("REVIEW-COVERAGE:"):
            coverage.append(line.rstrip())
            continue
        if VERDICT_RE.match(stripped):
            continue
        kept.append(line)

    shaped: list[str] = []
    i = 0
    while i < len(kept):
        if kept[i].strip() == "## FINDINGS":
            j = i + 1
            while j < len(kept) and not kept[j].startswith("#") and not kept[j].strip():
                j += 1
            if j == len(kept) or kept[j].startswith("#"):
                shaped.extend(["Findings: none.", ""])
                i = j
                continue
        shaped.append(kept[i])
        i += 1

    collapsed: list[str] = []
    for line in shaped:
        if not line.strip() and collapsed and not collapsed[-1].strip():
            continue
        collapsed.append(line)
    return "\n".join(collapsed).strip("\n"), coverage


BACKLOG_ISSUES_URL = "https://github.com/a-jay85/IBL5-backlog/issues/"
PR_URL = "https://github.com/a-jay85/IBL5/pull/"

_BACKLOG_REF = r"(?:a-jay85/)?(?:IBL5-)?backlog#(\d+)(?!\d)"
_REF_RE = re.compile(
    r"(?<![\w/])" + _BACKLOG_REF
    + r"|(?<![\w/&\[#-])#(\d{3,})(?!\d)",
    re.IGNORECASE)
_WHOLE_BACKLOG_RE = re.compile(_BACKLOG_REF, re.IGNORECASE)
# Existing markdown links and code spans are opaque: the leftmost match wins, so a ref
# inside either is never seen by _REF_RE.
_OPAQUE_RE = re.compile(r"\[[^\]\n]*\]\([^)\n]*\)|`[^`\n]*`")


def _backlog_link(text: str, n) -> str:
    return f"[{text}](<{BACKLOG_ISSUES_URL}{n}>)"


def _link_plain(seg: str) -> str:
    def repl(m):
        if m.group(1):
            return _backlog_link(m.group(0), m.group(1))
        return f"[#{m.group(2)}](<{PR_URL}{m.group(2)}>)"
    return _REF_RE.sub(repl, seg)


def linkify_refs(text: str) -> str:
    """Turn backlog and PR refs in digest prose into explicit markdown links.

    Backlog refs never autolink on GitHub and nothing autolinks in the Discord DM, so the
    links are spelled out; the URL sits in `<>` (valid CommonMark, and Discord skips the
    embed, as bin/digest-dm-build does). Backlog forms run in the same leftmost pass as
    bare `#N` (3+ digits, same bar as bin/check-prose), so `backlog#12` is not re-matched.
    Text inside an existing link or a code span is left alone, except a code span whose
    whole content is one backlog ref, which is unwrapped. Idempotent.
    """
    out: list[str] = []
    pos = 0
    for m in _OPAQUE_RE.finditer(text):
        out.append(_link_plain(text[pos:m.start()]))
        tok = m.group(0)
        inner = tok[1:-1] if tok.startswith("`") else None
        wm = _WHOLE_BACKLOG_RE.fullmatch(inner) if inner is not None else None
        out.append(_backlog_link(inner, wm.group(1)) if wm else tok)
        pos = m.end()
    out.append(_link_plain(text[pos:]))
    return "".join(out)


_WATCH_LABEL = "**Watch:**"


def _watch_with_kept(row: str, kept_titles) -> str:
    """`**Watch:**` plus one count clause for the kept changes. A `none` value is replaced outright.

    The PR body's kept-unplanned block lists each change in full. Watch only points there, so
    the Discord merge DM still flags kept changes without repeating every finding.
    """
    value = row[len(_WATCH_LABEL):].strip()
    n = len(tuple(kept_titles))
    noun = "change" if n == 1 else "changes"
    clauses = [f"{n} kept unplanned {noun}, listed under Kept unplanned changes in the PR body"]
    if value and value.rstrip(".").lower() != "none":
        clauses.insert(0, value)
    return f"{_WATCH_LABEL} " + "; ".join(clauses)


def digest_rows_for_display(digest: list, fid: dict, kept_titles=()) -> list:
    """The five digest rows exactly as the sticky prints them, remediation suffix included.

    Shared by compose_sticky and the runner's PR-body write so the two cannot disagree.
    `kept_titles` names the changes Phase 5.5 kept. Watch is the row a human reads to veto.
    """
    rows = list(digest)[:5]
    sha = (fid or {}).get("remediation_sha")
    if sha and len(rows) == 5:
        rows[4] = rows[4] + f" (post-plan remediation: {sha})"
    if kept_titles and len(rows) == 5 and rows[2].startswith(_WATCH_LABEL):
        rows[2] = _watch_with_kept(rows[2], kept_titles)
    return rows


_TERMINAL_WORD_RE = re.compile(r"^(NOT READY|READY WITH NOTES|READY)\b")
# Same literal as runner.BODY_ONLY_SHA; the core module must not import the runner.
_BODY_ONLY_SHA = "body-only"


KEPT_SCOPE_HEADING = "### Kept new scope (you asked for this)"


def owner_scope_terminal(fid: dict) -> str:
    """The terminal line for an owner-quoted kept-scope verdict; "" otherwise."""
    fid = fid or {}
    word = fid.get("posted_verdict")
    if word not in ("READY", "READY WITH NOTES") or not fid.get("kept_owner_scope"):
        return ""
    return (f"{word} — the only blocking findings are new scope you asked for; "
            "each one is listed under Kept new scope")


def sticky_terminal(fid: dict) -> str:
    fid = fid or {}
    return owner_scope_terminal(fid) or terminal_line(
        fid.get("verdict_1"), fid.get("error_kind"), fid.get("remediation_sha"),
        fid.get("verdict_2"), fid.get("reviewed_tree_2"), fid.get("rounds_completed", 0),
        fix_round_sha=_fix_round_sha(fid))


def _kept_scope_line(item: dict) -> str:
    def clean(s):
        return " ".join(str(s or "").replace("`", "'").split())
    return f"- `{clean(item.get('title'))}` (you said: `{clean(item.get('quote'))}`)"


def _terminal_verdict_word(terminal: str) -> str | None:
    """The leading verdict word of the terminal line, the one machine-read verdict."""
    m = _TERMINAL_WORD_RE.match(terminal or "")
    return m.group(1) if m else None


def _code_review_comment(c: dict) -> str:
    text = (f"a /code-review comment was posted at {c.get('created_at')} "
            f"([comment](<{c.get('url')}>))")
    summary = _escape_quoted(" ".join((c.get("summary") or "").split())).rstrip(".")
    return f"{text}: {summary}" if summary else text


def _code_review_line(cr: dict | None) -> str | None:
    """What code review this PR shows, from in-process Phase 4B state and the comments scan.

    None when the run recorded neither source (early-exit and replay dicts).
    """
    if cr is None:
        return None
    ran = bool(cr.get("phase4b_ran"))
    seen = cr.get("seen")
    comment = seen.get("comment") if isinstance(seen, dict) else None
    if ran and comment:
        return ("**Code review:** Phase 4B ran in this run, and "
                f"{_code_review_comment(comment)}.")
    if ran:
        return "**Code review:** Phase 4B ran in this run."
    if comment:
        return (f"**Code review:** {_code_review_comment(comment)}. "
                "Phase 4B did not run in this run.")
    if isinstance(seen, dict):
        return ("**Code review:** none ran. Phase 4B did not run, and the PR had no "
                "/code-review comment when this run read its comments.")
    return ("**Code review:** Phase 4B did not run. This run did not read the PR's "
            "comments, so it cannot say whether a /code-review ran.")


def _fixed_citation(sha: str | None, round_no: int) -> str:
    if sha == _BODY_ONLY_SHA:
        return f"fixed in the PR body, round {round_no}"
    return f"fixed in {(sha or '')[:12]}" if sha else "fixed"


def _gate_hold_lines(fid: dict, final_word: str | None) -> list[str]:
    """Plain-words lines for findings whose fix needs a protected gate file."""
    hold = fid.get("gate_path_hold") or []
    if not hold or final_word != "NOT READY":
        return []
    lines = ["### Needs the owner (protected file)"]
    for h in hold:
        path = h.get("path") or ""
        what = (linkify_refs(h["finding"]) if h.get("finding")
                else "A blocking finding (listed below)")
        lines.append(f"- [ ] {what}: the fix needs an edit to `{path}`. That file is a "
                     "protected gate file the fixer may not change, so its edit was "
                     "reverted. The owner has to make this change.")
    return [*lines, ""]


def _status_sections(fid: dict, final_word: str | None) -> list[str]:
    """Fixed and Still-open sections from the per-review items, or [] without them.

    Fixed lists each blocking item a later round cleared, citing that round's commit. It
    renders only when the final verdict passes: a hold that has not cleared has nothing
    proven fixed. Still open lists what the final review left, with each note's backlog
    link when `filed_notes` records one.
    """
    gate_hold = _gate_hold_lines(fid, final_word)
    items = fid.get("review_items") or []
    if not items or final_word not in ("READY", "READY WITH NOTES", "NOT READY"):
        return gate_hold
    passing = final_word != "NOT READY"
    # The last review that produced a verdict: an indeterminate final re-review has no items.
    final = next((r for r in reversed(items) if r.get("verdict")), items[-1])
    out: list[str] = []

    fixed: list[str] = []
    if passing and len(items) > 1:
        seen_titles: set = set()
        for k in range(len(items) - 1):
            for title in items[k].get("blocking") or []:
                if title in seen_titles:
                    continue
                seen_titles.add(title)
                cite = _fixed_citation(items[k + 1].get("remediation_sha"), k + 1)
                fixed.append(f"- [x] {linkify_refs(title)} ({cite})")
    if fixed:
        out.extend(["### Fixed in this PR", *fixed, ""])

    notes = final.get("notes") or []
    filed = fid.get("filed_notes") or []
    if not passing:
        open_lines = [f"- [ ] {linkify_refs(t)}" for t in final.get("blocking") or []]
        open_lines += [f"- [ ] {linkify_refs(t)} (not filed)" for t in notes]
        heading = "### Still open (blocking)"
    else:
        open_lines = []
        for rec in filed:
            state = rec.get("state")
            if state == "filed" and rec.get("issue") is not None:
                where = _backlog_link(f"backlog#{rec['issue']}", rec["issue"])
            elif state == "already tracked":
                where = "already tracked in the backlog"
            else:
                where = "not filed"
            open_lines.append(f"- [ ] {linkify_refs(rec.get('title') or '')} ({where})")
        bypass = fid.get("bypass_notes") or []
        for b in bypass:
            shown = linkify_refs(b["title"].replace("<!--", "<! --"))
            open_lines.append(f"- [ ] {shown} (not filed: asks for a PR-body marker only the owner adds)")
        if (filed or bypass) and len(notes) > len(filed) + len(bypass):
            open_lines.append(f"- {len(notes) - len(filed) - len(bypass)} more notes were not filed; "
                              "the reviewer verdict below lists them.")
        # Verdict note texts cannot be matched to bypass titles, so listing them beside
        # a bypass line would repeat it with its raw (hidden) HTML comment.
        if not filed and not bypass:
            open_lines += [f"- [ ] {linkify_refs(t)} (not filed)" for t in notes]
        heading = "### Still open (non-blocking)"
    if open_lines:
        out.extend([heading, *open_lines, ""])
    return gate_hold + out


def compose_sticky(rebase_line: str, ci_line: str, fid: dict, decision,
                   digest: list, excerpt: str, terminal: str, *,
                   diff_id: str = "", plan_hash: str = "", own_id: str = "",
                   posted_at: str = "", reused_from: dict | None = None,
                   fix_round_line: str = "", conflict_section: str = "") -> str:
    """The full sticky comment body, marker last.

    Ordering is a contract, not a style: every non-label line sits above `### Merge digest`
    or after the `---` that ends it. The machine-read audit trail sits after `---`, so
    `_digest_labels` never folds it into the fifth label, and the marker is the final line.
    Expected lines are not printed: a clean rebase and a passing CI line
    leave no trace beyond the banner.

    `posted_at` adds a timestamp to the banner and changes nothing else.
    """
    fid = fid or {}

    # `findings_round` names which review the excerpt below was quoted from: 0 for
    # verdict 1, otherwise the 1-based remediation round whose re-review produced it.
    # The runner sets it in the same statement that advances fid["verdict_path"], so
    # the label and the quoted text can never name different reviews. Its verdict word
    # is looked up out of `rounds` rather than re-derived, for the same reason.
    rounds = fid.get("rounds") or []
    findings_round = fid.get("findings_round") or 0
    if findings_round and findings_round <= len(rounds):
        verdict_word = rounds[findings_round - 1].get("verdict") or "missing"
    else:
        verdict_word = fid.get("verdict_1") or "missing"
    # The terminal line is the one machine-read verdict; the banner copies its word so the
    # two can never disagree. The round lookup above stays as the fallback for a terminal
    # line that does not open with a verdict word.
    verdict_word = _terminal_verdict_word(terminal) or verdict_word

    banner = f"**{verdict_word}**"
    if findings_round and findings_round <= len(rounds):
        banner += f" (re-review, round {findings_round})"
    if posted_at:
        banner += f" — {posted_at}"
    if verdict_allows_arm((fid or {}).get("selected")):
        banner += " · auto-merge armed"
    else:
        banner += " · auto-merge held"
    out = [banner, ""]

    status = []
    if rebase_line and not _is_expected_rebase(rebase_line):
        status.append(rebase_line)
    if ci_line and not _EXPECTED_CI_RE.match(ci_line):
        status.append(ci_line)
    if fix_round_line:
        status.append(fix_round_line)
    # These notes are advisory. The plan-fidelity verdict alone decides arming. The bullet
    # text is plain words for people; the machine reason goes to the audit trail.
    holds = list(getattr(decision, "holds", []) or []) if decision is not None else []
    if holds:
        status.append("Advisory review notes (these do not hold the merge):")
        status.extend(f"- ({c.number}) {hold_text.plain_hold(c)}" for c in holds)
    if status:
        out.extend(status)
        out.append("")
    if conflict_section:
        # Display-only block from harness.conflict_report: escaped, so it cannot form the
        # marker, a second digest heading or a verdict line. It changes no hold.
        out.extend([conflict_section, ""])

    visible, coverage = _shape_excerpt(excerpt)
    cr_line = _code_review_line(fid.get("code_review"))
    if cr_line:
        out.extend([cr_line, ""])
    sections = _status_sections(fid, verdict_word)
    out.extend(sections)
    if visible and sections:
        out.extend(["<details><summary>Reviewer verdict</summary>", "", visible, "",
                    "</details>"])
    elif visible:
        out.append(visible)
    elif not excerpt:
        out.append(f"(no verdict file: {fid.get('error_kind')})")
    nums = fid.get("backlog_issue_numbers") or []
    if nums and not fid.get("filed_notes"):
        out.append("**Backlog issues filed:** " + ", ".join(
            _backlog_link(f"a-jay85/IBL5-backlog#{n}", n) for n in nums))

    kept_scope = fid.get("kept_owner_scope") or []
    if kept_scope and fid.get("posted_verdict") in ("READY", "READY WITH NOTES"):
        out.extend(["", KEPT_SCOPE_HEADING])
        out.extend(_kept_scope_line(k) for k in kept_scope)
    out.append("")
    out.append(MERGE_DIGEST_HEADING)
    out.extend(digest_rows_for_display(digest, fid,
                                       kept_titles=(fid or {}).get("kept_unplanned") or ()))

    # The digest block must END here. `_digest_labels` in bin/digest-dm-build folds every
    # later non-label, non-blank line into the LAST label's value until it hits a heading
    # or a horizontal rule, so without this terminator the audit trail, the terminal
    # verdict line and the marker all land inside the Discord DM's
    # `**Machine-authored fixes:**` value. The awk already treats `---` as an end-of-block
    # token for exactly this reason, and /pr-ready emits the same one after its digest.
    out.append("")
    out.append("---")

    # Audit trail: machine-read lines, collapsed for humans. Each stays at column 0 so the
    # line-anchored carry-forward regexes and bin/pr-cycle's Path 2 still match them.
    out.extend(["", "<details><summary>Audit trail</summary>", ""])
    out.extend(coverage)
    out.append(f"**Reviewed tree:** {fid.get('reviewed_tree') or 'unrecorded'}")
    if diff_id:
        out.append(f"**Reviewed diff:** {diff_id}")
        if own_id and re.fullmatch(r"[0-9a-f]{40}", own_id):
            out.append(f"**Own change:** {own_id}")
        record = machine_hold_record(holds, diff_id)
        if record and verdict_allows_arm((fid or {}).get("selected")):
            out.append(record)
    if plan_hash:
        out.append(f"**Plan hash:** {plan_hash}")
    for c in holds:
        # The raw machine reason behind each plain-words bullet above.
        out.append(f"**Hold code:** ({c.number}) {c.name} — {c.reason}")
    by_run: dict = {}
    for arm, run_id in (reused_from or {}).items():
        by_run.setdefault(run_id, []).append(arm)
    for run_id, arms in by_run.items():
        out.append(f"**Reused from:** {run_id} ({', '.join(sorted(arms))})")
    if fid.get("carried_forward"):
        if fid.get("carry_reason") == "conflict-only-delta":
            out.append("**Carried forward:** prior review reused; branch diff changed only in "
                       "conflict-resolved files reviewed this run (conflict-only delta)")
        elif fid.get("carry_reason") == "anchor-per-file-match":
            out.append("**Carried forward:** last full review reused; every changed "
                       "file's patch-id matches the diff it judged")
        else:
            out.append("**Carried forward:** prior review reused; branch diff (patch-id) and "
                       "plan unchanged since the recorded verdict")
    if fid.get("review_kind") == "delta":
        out.append(f"**Review kind:** delta (anchor {fid.get('delta_anchor') or 'unrecorded'}; "
                   f"{len(fid.get('delta_paths') or [])} file(s), "
                   f"{fid.get('delta_lines', 0)}/{fid.get('delta_full_lines', 0)} changed lines "
                   "since the last full review)")
    if fid.get("verdict_2") is not None:
        out.append(f"**Re-reviewed tree:** {fid.get('reviewed_tree_2') or 'unrecorded'} "
                   f"({fid.get('verdict_2')})")
    if len(rounds) > 1:
        out.append("**Remediation rounds:** " + ", ".join(
            f"{i + 1}. {(r.get('remediation_sha') or '')[:12]} "
            f"→ {r.get('verdict') or 'INDETERMINATE'}"
            for i, r in enumerate(rounds)))
    review_items = fid.get("review_items") or []
    if len(review_items) > 1:
        for k, item in enumerate(review_items):
            out.append(f"**Review {k + 1}:** {item.get('verdict') or 'INDETERMINATE'}, "
                       f"{len(item.get('blocking') or [])} blocking, "
                       f"{len(item.get('notes') or [])} notes")
    out.extend(["", "</details>"])

    out.append("")
    out.append(terminal)
    out.append(STICKY_MARKER)
    return "\n".join(out) + "\n"


def _digest_degraded(reason: str = DIGEST_UNAVAILABLE) -> list:
    return [f"{lbl} unavailable — {reason}" for lbl in LABELS]


def _script_source(worktree, master_sha: str, paths) -> str | None:
    """First path in `paths` with a non-empty body: `master_sha`'s copy when a worktree is
    given (the harness runs master's scripts, never the branch's), else the harness's own
    checkout (replay and pytest, where there is no worktree)."""
    for rel in paths:
        if worktree:
            body = _git_show(worktree, f"{master_sha}:{rel}")
        else:
            import pathlib
            cand = pathlib.Path(__file__).resolve().parents[3] / rel
            try:
                body = cand.read_text()
            except OSError:
                body = None
        if body:
            return body
    return None


def _digest_source(worktree, master_sha: str) -> str | None:
    """First either-location path that yields a non-empty script body."""
    return _script_source(worktree, master_sha, DIGEST_SCRIPT_PATHS)


def digest_lines(worktree, master_sha: str, verdict_path: str, out_dir: str,
                 verdict_present: bool) -> list:
    """The five merge-digest lines. Never raises; degrades to five labelled placeholders.

    `verdict_present=False` short-circuits before running anything, so a stale /tmp verdict
    left by an earlier run on another PR is never digested into this comment.
    """
    if not verdict_present:
        return _digest_degraded()
    body = _digest_source(worktree, master_sha)
    if not body:
        return _digest_degraded()
    script = os.path.join(out_dir, "fidelity-digest.sh")
    try:
        with open(script, "w") as fh:
            fh.write(body)
    except OSError:
        return _digest_degraded()
    from .adapters.llm import _run_reaped
    try:
        proc = _run_reaped(["bash", script, verdict_path], None, 60, worktree, os.environ)
    except Exception:
        return _digest_degraded()
    if proc.returncode != 0:
        return _digest_degraded()
    lines = proc.stdout.rstrip("\n").split("\n")
    if len(lines) != 5:
        return _digest_degraded()
    for i, lbl in enumerate(LABELS):
        if not lines[i].startswith(lbl):
            return _digest_degraded()
    # digest.sh's own `<label> unavailable — <reason>` degrades pass this shape test and are
    # used verbatim, exactly as the skill pastes them. The tree-line strip runs AFTER the
    # shape test, so a label reduced to just its label still degrades the same way.
    return [linkify_refs(_REVIEWED_TREE_TAIL_RE.sub("", ln)) for ln in lines]


def _review_owed_result(verdict: str, reason: str, *, fired: bool = False,
                        command: str = "") -> dict:
    return {"verdict": verdict, "reason": reason, "fired": fired, "command": command}


def fire_review_owed(worktree, master_sha: str, pr_number, sticky_body: str,
                     current_tree, out_dir: str, *, live: bool = True,
                     log=_noop_log) -> dict:
    """Run review-owed.sh against the sticky the harness just posted. Never raises.

    Returns {"verdict": "REVIEW-OWED" | "REVIEW-CURRENT" | "unavailable" | "skipped",
             "reason": <token>, "fired": bool, "command": <FIRED/DRY-RUN/FIRE-FAILED line>}.
    `fired` is True only on a literal `FIRED:` line: a FIRE-FAILED run still reports
    REVIEW-OWED so the log says the review is owed and was not launched. `live=False`
    passes --dry-run: the decision runs, nothing launches. "unavailable" means the script
    could not decide; nothing was fired and the caller only logs it. Arming is unchanged
    on every path, the same contract as sticky-post-failed.
    """
    if not pr_number:
        return _review_owed_result("skipped", "no-pr")
    body = _script_source(worktree, master_sha, REVIEW_OWED_SCRIPT_PATHS)
    if not body:
        log("phase6.5 review-owed: script unavailable at master; nothing fired")
        return _review_owed_result("unavailable", "script-unavailable")
    script = os.path.join(out_dir, "review-owed.sh")
    sticky_path = os.path.join(out_dir, "review-owed-sticky.md")
    try:
        with open(script, "w") as fh:
            fh.write(body)
        with open(sticky_path, "w") as fh:
            fh.write(sticky_body or "")
    except OSError as e:
        return _review_owed_result("unavailable", f"write-failed:{e.__class__.__name__}")
    argv = ["bash", script, str(pr_number), "--sticky-file", sticky_path]
    if current_tree and _HEX40_RE.match(str(current_tree)):
        argv += ["--current-tree", str(current_tree)]
    if not live:
        argv.append("--dry-run")
    from .adapters.llm import _run_reaped
    try:
        proc = _run_reaped(argv, None, REVIEW_OWED_TIMEOUT, worktree, os.environ)
    except subprocess.TimeoutExpired:
        log("phase6.5 review-owed: timed out; nothing confirmed fired")
        return _review_owed_result("unavailable", "timeout")
    except Exception as e:
        return _review_owed_result("unavailable", f"exec-failed:{e.__class__.__name__}")
    if proc.returncode == 2:
        return _review_owed_result("unavailable", "usage-error")
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()]
    m = REVIEW_OWED_VERDICT_RE.match(lines[-1]) if lines else None
    if proc.returncode != 0 or not m:
        return _review_owed_result("unavailable", f"no-verdict-line:rc={proc.returncode}")
    command = next((ln for ln in lines
                    if ln.startswith(("FIRED: ", "DRY-RUN: ", "FIRE-FAILED: "))), "")
    log(f"phase6.5 review-owed: {lines[-1]}" + (f" ({command})" if command else ""))
    return _review_owed_result(m.group(1), m.group(2),
                               fired=command.startswith("FIRED: "), command=command)
