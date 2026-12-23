"""Shared remediation-gate constants and sticky composition.

The plan-fidelity review is gone (ADR-0328). This module keeps what the fixers and the
runner still need: the gate-edit deny checks the fixers share, the diff and own-change
ids, and `compose_sticky`, which writes the sticky verdict comment from the slim review
seat.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess

from .state import HarnessError
from . import body_edits, llm_calls, public_cut
from . import review_done
from . import slim_review
from . import schemas
from . import hold_text

# Anchored and multiline: a verdict word must own its whole line. Longest alternative
# first so "READY WITH NOTES" is never truncated to "READY".
VERDICT_RE = re.compile(r"^(READY WITH NOTES|NOT READY|READY)[ \t]*$", re.M)
DIGEST_CUT = "## DIGEST"
# Output contract item 2a (.claude/agents/pr-ready-phase6.md) puts every real finding
# under this exact heading; per-check disposition lines sit above it. Case-sensitive on
# purpose: the Sept 17-18 legacy shape used "## Findings" and must stay on the
# all-bullets path.
FINDINGS_HEADING = "## FINDINGS"


# The reviewer's tool budget. `Bash` is deliberately absent from the allowlist: every
# input is already on disk in the packet, so it needs no command execution and cannot
# trip `--permission-prompts none`.
REVIEW_ALLOWED_TOOLS = ("Read", "Grep", "Glob")
# The `pr-ready-phase6` def itself grants Bash and Write, and --allowedTools removes
# nothing, so the deny list is what actually takes them away.
REVIEW_DENIED_TOOLS = ("Bash", "Write", "Edit", "NotebookEdit", "Agent")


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


# Arming-condition numbers whose machine-fixable work the Phase 5.5 fixer is fed, in
# the order they are rendered into the packet. (12) is the fidelity verdict itself;
# (3) plan-named files the conformance pass could not find; (16) failing meta-checks;
# (2) review findings at or above the same score floor armable uses.
HOLD_SOURCES = ("12", "3", "16", "2")
HIGH_SCORE_FLOOR = 80                  # same floor as armable condition (2)
_FINDING_BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+\S")
# Output contract item 2a (.claude/agents/pr-ready-phase6.md): exactly `[BLOCKING]` or
# `[NOTE]`, upper case, right after the bullet prefix. Anything else is unmarked, and an
# unmarked bullet is blocking (fail-closed).
_FINDING_MARKER_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+\[(BLOCKING|NOTE)\](?=\s|$)")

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


def _norm_title(t: str) -> str:
    """Lowercase, strip non-alphanumeric-or-space, collapse spaces, first 60 chars."""
    t = t.lower()
    t = re.sub(r"[^a-z0-9 ]", "", t)
    t = re.sub(r" +", " ", t).strip()
    return t[:60]


def denied_gate_edits(paths) -> list[str]:
    """The subset of `paths` that lies under a gate-owning prefix."""
    return [p for p in (paths or [])
            if any(str(p).startswith(prefix) for prefix in GATE_OWNING_PREFIXES)]


# Local-gate fixer (harness/gatefix.py) deny list. A superset of GATE_OWNING_PREFIXES:
# the fixer runs at a pre-commit/pre-push denial, so the hook bodies, their installer,
# their config, the Phase 6.5 arming files, and the whole harness are gate paths too.
LOCAL_GATE_PATH_PREFIXES = GATE_OWNING_PREFIXES + (
    ".githooks/",                        # absent today; listed defensively
    ".claude/hooks/",                    # project-scoped hooks, absent today
    ".claude/settings",                  # settings.json, settings.local.json
    ".claude/skills/post-plan/",         # post-plan skill prose
    ".claude/agents/pr-slim-reviewer.md",  # the seat; slim_review.py sits under tools/postplan-harness/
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
    # is human work. The item is still recorded under advisory condition (3).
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


def _git_show(worktree: str, ref_path: str) -> str | None:
    proc = subprocess.run(["git", "show", ref_path], cwd=worktree,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    return proc.stdout


# --- Body-only recheck eligibility: is every finding a PR-body (check 4) finding? ---
# Derived here from what the reviewer already emits (numbered checks, the `Passed:`
# line, the item-2a severity marker); the reviewer prompt carries no body/code tag.
# Every unrecognised layout answers None, which routes to the full Opus re-review.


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


# --- Bounded body-only recheck: the Sonnet stand-in for re_review on a body-only round.
# It can only remove an Opus spawn. Every decline writes nothing, and the caller falls
# through to the unchanged re_review, so it never produces NOT READY or a hold.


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


# --- Phase 5: sticky verdict comment composers -------------------------------

# Byte-for-byte from .claude/review-shared/scripts/digest.sh. bin/digest-dm-build
# reads these four labels out of the posted comment, so a drift here silently empties
# the merge DM.
LABELS = (
    "**What changed:**",
    "**Why:**",
    "**Watch:**",
    "**Machine-authored fixes:**",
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
STICKY_REVIEW_KIND_DELTA_RE = re.compile(r"^\*\*Review kind:\*\* delta\b", re.M)
CARRY_FORWARD_VERDICTS = ("READY", "READY WITH NOTES")

_MERGE_DIGEST_HEADING_RE = re.compile(r"^#{1,6}[ \t]+Merge digest")


def _escape_quoted(line: str) -> str:
    """One quoted line made safe for the sticky: no second marker, no second digest heading."""
    if _MERGE_DIGEST_HEADING_RE.match(line):
        line = "\\" + line
    return line.replace(STICKY_MARKER, "<!-- pr-ready-verdict (quoted) -->")


# --- Shadow-mode arming record (procedure 6f). Logged beside conditions (3) and (18) in
# result.json. Arming reads it only through reviewer_arming_holds, which can add condition (21) and never clears a hold.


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
        text = public_cut.cut(text, EXCERPT_LIMIT) + "… (truncated)"
    return text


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
# A wait or a failed arm call is no hold: the banner reads "not armed yet" with a
# reason line, and a later arm restores the armed banner (ADR-0351).
ARM_PENDING_BANNER = "· auto-merge held (not armed yet)"
ARM_PENDING_PREFIX = "Auto-merge not armed: "
# Written under the banner only by a real arm; bin/lib/held-prs.sh reads it.
ARM_DONE_MARKER = "<!-- postplan-armed -->"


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


def digest_rows_for_display(digest: list, fid: dict) -> list:
    """The four digest rows exactly as the sticky prints them, remediation suffix included.

    Shared by compose_sticky and the runner's PR-body write so the two cannot disagree.
    """
    rows = list(digest)[:4]
    sha = (fid or {}).get("remediation_sha")
    if sha and len(rows) == 4:
        rows[3] = rows[3] + f" (post-plan remediation: {sha})"
    return rows


_TERMINAL_WORD_RE = re.compile(r"^(NOT READY|READY WITH NOTES|READY)\b")
# Same literal as runner.BODY_ONLY_SHA; the core module must not import the runner.
_BODY_ONLY_SHA = "body-only"


def sticky_terminal(fid: dict) -> str:
    fid = fid or {}
    return terminal_line(
        fid.get("verdict_1"), fid.get("error_kind"), fid.get("remediation_sha"),
        fid.get("verdict_2"), fid.get("reviewed_tree_2"), fid.get("rounds_completed", 0),
        fix_round_sha=_fix_round_sha(fid))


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


def _slim_item(text: str) -> str:
    """One finding as one escaped line: no marker, no HTML comment, no digest heading."""
    line = _escape_quoted(" ".join(str(text).split()))
    return line.replace("<!--", "&lt;!--")


def _slim_block(slim: dict) -> list:
    """The slim review's findings: important ones in the open, nits collapsed."""
    important = list(slim.get("important") or ())
    nits = list(slim.get("nits") or ())
    if slim.get("degraded"):
        out = [f"**Important findings:** review did not complete "
               f"({_slim_item(slim['degraded'])})"]
    elif important:
        out = [f"**Important findings ({len(important)}):**"]
        out.extend(f"- {_slim_item(i)}" for i in important)
    else:
        out = ["**Important findings:** none"]
    if nits:
        out.extend(["", f"<details><summary>Nits ({len(nits)})</summary>", ""])
        out.extend(f"- {_slim_item(n)}" for n in nits)
        out.extend(["", "</details>"])
    out.append("")
    return out


def compose_sticky(rebase_line: str, ci_line: str, fid: dict, decision,
                   digest: list, excerpt: str, terminal: str, *,
                   diff_id: str = "", plan_hash: str = "", own_id: str = "",
                   posted_at: str = "", reused_from: dict | None = None,
                   fix_round_line: str = "", conflict_section: str = "",
                   slim: dict | None = None,
                   review_key: tuple[str, str] | None = None) -> str:
    """The full sticky comment body, marker last.

    `review_key` is the (head tree, PR diff fingerprint) the review read. It adds one
    `sticky-fp` line (harness.review_done.sticky_fp_line) after the audit trail, which
    `review_done.py settle` reads to tell a held sticky from one newer code superseded.

    `slim` is the slim reviewer's record (harness.slim_review.parse). When given, it sets
    the banner verdict and hold word, adds the findings block above the merge digest, drops
    the reviewer-verdict excerpt, and adds the slim hold line to the audit trail. Without it
    the output is unchanged.

    Ordering is a contract, not a style: every non-label line sits above `### Merge digest`
    or after the `---` that ends it. The machine-read audit trail sits after `---`, so
    `_digest_labels` never folds it into the fourth label, and the marker is the final line.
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
    slim_holds = slim is not None and bool(slim.get("important") or slim.get("degraded"))
    if slim_holds:
        verdict_word = "NOT READY"
    # With the slim seat's record, arming needs only no slim hold (ADR-0328). Without it,
    # a passing verdict word on the record is still required.
    arm_passes = not slim_holds and (slim is not None
                                     or verdict_allows_arm((fid or {}).get("selected")))

    banner = f"**{verdict_word}**"
    if findings_round and findings_round <= len(rounds):
        banner += f" (re-review, round {findings_round})"
    if posted_at:
        banner += f" — {posted_at}"
    banner += " · auto-merge armed" if arm_passes else " · auto-merge held"
    out = [banner, ""]

    status = []
    if rebase_line and not _is_expected_rebase(rebase_line):
        status.append(rebase_line)
    if ci_line and not _EXPECTED_CI_RE.match(ci_line):
        status.append(ci_line)
    if fix_round_line:
        status.append(fix_round_line)
    # Holds are advisory: the merge is armed regardless. The bullet text is plain words for
    # people; the machine reason goes to the audit trail.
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
    if slim is not None:
        out.extend(_slim_block(slim))

    visible, coverage = _shape_excerpt(excerpt)
    if slim is not None:
        visible = ""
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
    elif not excerpt and slim is None:
        out.append(f"(no verdict file: {fid.get('error_kind')})")
    nums = fid.get("backlog_issue_numbers") or []
    if nums and not fid.get("filed_notes"):
        out.append("**Backlog issues filed:** " + ", ".join(
            _backlog_link(f"a-jay85/IBL5-backlog#{n}", n) for n in nums))

    if digest:
        # Rows come from slim_digest_rows: three seat-written, one mechanical.
        out.append("")
        out.append(MERGE_DIGEST_HEADING)
        out.extend(digest_rows_for_display(digest, fid))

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
        if record and arm_passes:
            out.append(record)
    if slim is not None:
        out.append(slim_review.hold_line(slim))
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
    if review_key:
        out.append(review_done.sticky_fp_line(*review_key))

    out.append("")
    out.append(terminal)
    out.append(STICKY_MARKER)
    return "\n".join(out) + "\n"


def _digest_degraded(reason: str = DIGEST_UNAVAILABLE) -> list:
    return [f"{lbl} unavailable — {reason}" for lbl in LABELS]


def slim_digest_rows(slim, gate_fix, conformance_fix) -> list:
    """The four merge-digest rows for a slim-review sticky, in LABELS order.

    Rows 1-3 come from the seat (harness.slim_review.split_digest); row 4 is
    mechanical. Returns [] when there is no slim record, so the sticky prints no heading.
    """
    if not slim:
        return []
    dg = slim.get("digest")
    if not isinstance(dg, dict):
        why = slim.get("degraded") or "the slim review returned no digest"
        seat = [f"{lbl} unavailable — {why}" for lbl in LABELS[:3]]
    elif dg.get("degraded") or len(dg.get("rows") or ()) != 3:
        why = dg.get("degraded") or "the digest had the wrong row count"
        seat = [f"{lbl} unavailable — {why}" for lbl in LABELS[:3]]
    else:
        seat = [linkify_refs(r) for r in dg["rows"]]
    parts = []
    if gate_fix and gate_fix.get("status") == "fixed" and gate_fix.get("retry") == "passed":
        # Same bar as classify.render_gate_fix: only a fix that shipped counts.
        parts.append("local-gate fixer (fixed, retry passed)")
    sha = (conformance_fix or {}).get("sha")
    if sha:
        parts.append(f"Phase 5.0 conformance fixer, commit {str(sha)[:12]}")
    fixes = f"{LABELS[3]} " + ("; ".join(parts) if parts else
                               "none from the local-gate fixer or the Phase 5.0 conformance fixer")
    return seat + [fixes]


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
