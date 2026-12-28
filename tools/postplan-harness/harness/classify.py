"""Phase 3 — diff classification. Deterministic port of
the retired post-plan skill Phase 3 text (ported 2026-10-19; the bash the model used to run turn-by-turn).

Pure functions: file list + unified diff text in, Classification out.
"""
from __future__ import annotations

import dataclasses
import functools
import html
import os
import re
import subprocess
from collections.abc import Iterator

from .plain_brackets import plain_brackets
from .sql_comments import migration_sections
from .state import Classification

FILES_CHANGED_BEGIN = "<!-- files-changed:begin -->"
FILES_CHANGED_END = "<!-- files-changed:end -->"
MERGE_DIGEST_BEGIN = "<!-- merge-digest:begin -->"
MERGE_DIGEST_END = "<!-- merge-digest:end -->"
TESTS_CHANGED_BEGIN = "<!-- tests-changed:begin -->"
TESTS_CHANGED_END = "<!-- tests-changed:end -->"
RESIDUAL_PHASES_BEGIN = "<!-- residual-phases:begin -->"
RESIDUAL_PHASES_END = "<!-- residual-phases:end -->"
SCOPE_NOTES_BEGIN = "<!-- scope-notes:begin -->"
SCOPE_NOTES_END = "<!-- scope-notes:end -->"
MANUAL_CONFIRMATION_BEGIN = "<!-- manual-confirmation:begin -->"
MANUAL_CONFIRMATION_END = "<!-- manual-confirmation:end -->"
REVIEWER_VERIFICATION_BEGIN = "<!-- reviewer-verification:begin -->"
REVIEWER_VERIFICATION_END = "<!-- reviewer-verification:end -->"
GATE_FIX_BEGIN = "<!-- gate-fix:begin -->"
GATE_FIX_END = "<!-- gate-fix:end -->"
PLAN_CHECKS_BEGIN = "<!-- plan-checks:begin -->"
PLAN_CHECKS_END = "<!-- plan-checks:end -->"
OUTCOME_LINE_BEGIN = "<!-- outcome-line -->"
OUTCOME_LINE_END = "<!-- /outcome-line -->"
OUTCOME_LINE_MARKERS = (OUTCOME_LINE_BEGIN, OUTCOME_LINE_END)

_RUNNER_BLOCKS = (
    (FILES_CHANGED_BEGIN, FILES_CHANGED_END),  # runner-owned
    (MERGE_DIGEST_BEGIN, MERGE_DIGEST_END),  # runner-owned
)


def strip_runner_blocks(text: str | None) -> str:
    """Remove the runner-owned files-changed and merge-digest blocks from a PR body.

    The runner writes both blocks itself, so neither holds a hand-written claim a
    reviewer should judge. A pair is cut only when both markers are present and the
    end marker follows the begin marker; an unbalanced pair is left intact. Every
    other block, the kept-unplanned block included, is returned unchanged.
    Outer whitespace is kept; callers that compare bodies strip it themselves.
    """
    remaining = text or ""
    for begin_marker, end_marker in _RUNNER_BLOCKS:
        start = remaining.find(begin_marker)
        stop = remaining.find(end_marker)
        if start != -1 and stop != -1 and stop > start:
            remaining = remaining[:start] + remaining[stop + len(end_marker):]
    return remaining

STRIP_RE = re.compile(r"(migrations/|composer\.lock|package-lock\.json|bun\.lock|__snapshots__/|\.snap$)")
_PHP = re.compile(r"\.php$")
_CSS = re.compile(r"\.css$|^ibl5/design/")
_MD = re.compile(r"\.md$")
_MIGRATION = re.compile(r"^ibl5/migrations/.*\.sql$")
_TEST = re.compile(r"^ibl5/tests/|\.test\.(ts|js|php)$|\.spec\.(ts|js)$")
# Test files outside ibl5/ that _TEST does not cover: Go engine tests,
# the harness's own pytest files, and bin/ shell test harnesses.
_TEST_EXTRA = re.compile(r"_test\.go$|(^|/)test_[^/]*\.py$|^bin/test-")


def is_test_path(p: str) -> bool:
    """True when ``p`` is a test file for the tests-changed PR-body block."""
    return bool(_TEST.search(p)) or bool(_TEST_EXTRA.search(p))


_E2E = re.compile(r"^ibl5/tests/e2e/.*\.ts$")
_LOCK = re.compile(r"(composer|package|bun)\.lock$")
_SNAP = re.compile(r"__snapshots__/|\.snap$")
_GO = re.compile(r"^engine/.*\.go$")
_IBL5 = re.compile(r"^ibl5/")
_ENGINE = re.compile(r"^engine/")
GOLDEN_PATH = "engine/internal/sim/testdata/golden.json"
GOLDEN_PATHS = (GOLDEN_PATH, "engine/internal/sim/testdata/golden_seeds.sha256")
JSB_CAPTURE_PREFIX = "engine/testdata/jsb-captures/"
_COMMENT_ADDED = re.compile(r"^\+\s*(//|#|/\*|\*)")
_MODULE_REF = re.compile(r"(modules\.php\?name=[A-Za-z][A-Za-z0-9_]*|modules/[A-Za-z][A-Za-z0-9_]*/)")
_RETRO_ROW_RE = re.compile(r"^\|\s*\d{4}-\d{2}-\d{2}\b.*class:.*routed to:")

# Agent E surface (mirrors the retired post-plan skill Phase 3 text (ported 2026-10-19) exactly)
_SHELL_INC = re.compile(r"(^|/)bin/|\.sh$")
_SHELL_EXC = re.compile(r"\.(php|md|json|py|ts|tsx|css|sql|ya?ml|lock|txt|neon)$")
_WORKFLOW = re.compile(r"^\.github/workflows/.*\.ya?ml$")
_SKILL_PROSE = re.compile(r"^\.claude/.*\.md$")
# Paths a league GM can never see change: dev tooling, docs, tests, build config.
# FAIL-SAFE DENYLIST: a path that matches nothing here counts as GM-visible, so an
# unknown new directory keeps whatever type the model chose (never retyped).
_NON_RUNTIME = re.compile(
    r"^(bin|tools|\.claude|\.github)/"        # repo-level tooling roots
    r"|^[^/]+$"                               # root-level files: README.md, CLAUDE.md, .gitignore
    r"|^ibl5/(tests|docs|bin|node_modules|vendor|worktrees)/"
    r"|^ibl5/(phpstan|phpunit|playwright|vitest|coverage|infection|test-results|tmp)"  # stem match: files and dirs
    r"|^ibl5/(eslint\.config\.js|package\.json|composer\.(json|lock)|bun\.lock|[^/]*\.neon)$"
    r"|\.md$"                                 # markdown anywhere (the app renders PHP, never markdown)
    r"|_test\.go$"                            # Go engine tests
)


def is_gm_visible_path(p: str) -> bool:
    """True when ``p`` is a runtime file whose change a league GM could notice.

    Not GM-visible: `bin/`, `tools/`, `.claude/`, `.github/`, root-level files, markdown
    anywhere, `ibl5/tests/`, `ibl5/docs/`, `ibl5/bin/`, ibl5 build/lint/test config, and
    Go `_test.go` files. Everything else under `ibl5/` and `engine/` (and any unknown root)
    is GM-visible.
    """
    p = p.strip()
    return bool(p) and not _NON_RUNTIME.search(p)

def is_shell_path(p: str) -> bool:
    return bool(_SHELL_INC.search(p)) and not _SHELL_EXC.search(p)

def is_agent_e_path(p: str) -> bool:
    return is_shell_path(p) or bool(_WORKFLOW.match(p)) or bool(_SKILL_PROSE.match(p))


def files_from_diff(diff_text: str) -> list[str]:
    """Changed-file list from unified diff headers (b-side path)."""
    files: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            if m:
                path = m.group(2)
                if path not in files:
                    files.append(path)
    return files


def rename_sources_from_diff(diff_text: str) -> list[str]:
    """OLD paths of every rename in a unified diff, diff order, de-duplicated.

    Keys on the `rename from ` extended header, which git emits only for a detected
    rename, so a copy (`copy from `) or a plain add/delete pair contributes nothing.
    Companion of `files_from_diff` (b-side paths): the union of the two is the set the
    conformance check reads (`ReplayGit.conformance_files`), while `files_from_diff`
    alone stays the set classify() and scope conformance read.
    """
    out: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("rename from "):
            src = line[len("rename from "):]
            if src and src not in out:
                out.append(src)
    return out


def modified_files_from_diff(diff_text: str) -> list[str]:
    """Files modified (not added, not deleted) — replay analogue of
    `git diff --diff-filter=M --name-only`."""
    out: list[str] = []
    cur: str | None = None
    is_new = is_del = False
    def flush():
        if cur and not is_new and not is_del and cur not in out:
            out.append(cur)
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            flush()
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            cur = m.group(2) if m else None
            is_new = is_del = False
        elif line.startswith("new file mode"):
            is_new = True
        elif line.startswith("deleted file mode"):
            is_del = True
    flush()
    return out


def name_status_from_diff(diff_text: str) -> list[tuple[str, str]]:
    """Name-status pairs from unified diff, diff order, de-duplicated by path.

    Pure port of `git diff --name-status origin/master...HEAD` parsed from the
    unified diff text.  Status letters: A=added, D=deleted, R=renamed, M=modified.
    Rename paths are rendered as ``<from> → <to>`` (U+2192).
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    cur_a: str | None = None
    cur_b: str | None = None
    is_new = is_del = is_rename = False
    rename_from: str | None = None
    rename_to: str | None = None

    def flush() -> None:
        if cur_b is None and cur_a is None:
            return
        if is_rename and rename_from and rename_to:
            path = f"{rename_from} → {rename_to}"
            if path not in seen:
                out.append(("R", path))
                seen.add(path)
        elif is_new and cur_b:
            if cur_b not in seen:
                out.append(("A", cur_b))
                seen.add(cur_b)
        elif is_del and cur_a:
            if cur_a not in seen:
                out.append(("D", cur_a))
                seen.add(cur_a)
        elif cur_b:
            if cur_b not in seen:
                out.append(("M", cur_b))
                seen.add(cur_b)

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            flush()
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            if m:
                cur_a, cur_b = m.group(1), m.group(2)
            else:
                cur_a = cur_b = None
            is_new = is_del = is_rename = False
            rename_from = rename_to = None
        elif line.startswith("new file mode"):
            is_new = True
        elif line.startswith("deleted file mode"):
            is_del = True
        elif line.startswith("rename from "):
            is_rename = True
            rename_from = line[len("rename from "):]
        elif line.startswith("rename to "):
            rename_to = line[len("rename to "):]
    flush()
    return out


def name_status_text(diff_text: str) -> str:
    """Tab-separated status/path rows from unified diff, compatible with git --name-status."""
    pairs = name_status_from_diff(diff_text)
    if not pairs:
        return ""
    return "\n".join(f"{status}\t{path}" for status, path in pairs)


def numstat_text(diff_text: str) -> str:
    """Tab-separated added/deleted/path rows from unified diff, compatible with git --numstat.

    Binary files emit '-\t-\tpath'.
    """
    lines = diff_text.splitlines()
    result: list[str] = []
    current_path: str | None = None
    added = deleted = 0
    is_binary = False
    in_hunk = False  # '---'/'+++' are file headers only before the first '@@'

    def flush() -> None:
        if current_path is None:
            return
        if is_binary:
            result.append(f"-\t-\t{current_path}")
        else:
            result.append(f"{added}\t{deleted}\t{current_path}")

    for line in lines:
        if line.startswith("diff --git "):
            flush()
            # Extract b-side path: "diff --git a/X b/Y" → Y
            parts = line.split(" b/", 1)
            current_path = parts[1] if len(parts) > 1 else line.split()[-1]
            added = deleted = 0
            is_binary = False
            in_hunk = False
        elif not in_hunk and line.startswith("@@"):
            in_hunk = True
        elif line.startswith("Binary files") and "differ" in line:
            is_binary = True
        elif in_hunk and line.startswith("+"):
            added += 1
        elif in_hunk and line.startswith("-"):
            deleted += 1

    flush()
    return "\n".join(result)


def strip_change_blocks(body: str) -> str:
    """Remove the retired files-changed and tests-changed blocks from a PR body.

    Exists to clean bodies written before the harness stopped generating those blocks.
    For each marker pair, when BEGIN and END are both present with BEGIN first, the span
    BEGIN..END inclusive is removed and the whitespace left behind collapses so no run of
    three or more newlines remains there. A body that ended with a block ends with a single
    newline. An orphan or out-of-order marker leaves that pair untouched (never surgery on
    a half-corrupt body). None or empty input returns "".
    """
    body = body or ""
    for begin, end in ((FILES_CHANGED_BEGIN, FILES_CHANGED_END),
                       (TESTS_CHANGED_BEGIN, TESTS_CHANGED_END)):
        b = body.find(begin)
        e = body.find(end)
        if b == -1 or e == -1 or b > e:
            continue
        head = body[:b]
        tail = body[e + len(end):]
        if not tail.strip():
            body = head.rstrip("\n") + "\n" if head.strip() else ""
            continue
        head = head.rstrip("\n")
        tail = tail.lstrip("\n")
        body = head + "\n\n" + tail if head.strip() else tail
    return body


def render_merge_digest(rows: list[str]) -> str:
    """Marker-bounded `## Merge digest` block for the top of a PR body.

    One paragraph per row (blank line between rows) so GitHub renders each bold label
    on its own line. The rows are the exact ones the sticky comment prints.
    """
    return "\n".join([MERGE_DIGEST_BEGIN, "## Merge digest", "",
                      plain_brackets("\n\n".join(rows)), MERGE_DIGEST_END])


def upsert_merge_digest(body: str, block: str) -> str:
    """Insert or replace the merge-digest block in a PR body.

    A marker counts only as a whole line outside a code fence (`_marker_block_span`).
    Both markers present, BEGIN before END:
        Replace everything from BEGIN through END inclusive with ``block``;
        surrounding text is left byte-identical.
    Neither marker present:
        PREPEND ``block + "\\n\\n" + body.lstrip("\\n")`` (the digest sits at the TOP of
        the body, unlike the appended blocks).
    Exactly one marker, or END before BEGIN:
        Do not attempt surgery on the body.  Prepend a fresh block exactly as in
        the neither-present case, leaving the orphan marker untouched.
    Empty/None body:
        Return ``block + "\\n"``.
    """
    body = body or ""
    if not body.strip():
        return block + "\n"

    found = _marker_block_span(body, MERGE_DIGEST_BEGIN, MERGE_DIGEST_END)
    if found:
        return body[:found[0]] + block + body[found[1]:]

    return block + "\n\n" + body.lstrip("\n")


def remove_merge_digest(body: str | None) -> str:
    """Cut the merge-digest block from a PR body. The inverse of `upsert_merge_digest`.

    A marker counts only as a whole line outside a code fence, so quoted markers are
    body text. A missing marker, or END before BEGIN, returns the body unchanged.
    """
    body = body or ""
    found = _marker_block_span(body, MERGE_DIGEST_BEGIN, MERGE_DIGEST_END)
    if found:
        begin_idx, end_idx = found[0], found[1] - len(MERGE_DIGEST_END)
    else:
        begin_idx, end_idx = body.find(MERGE_DIGEST_BEGIN), -1
    if begin_idx == -1 or end_idx == -1 or end_idx < begin_idx:
        return body
    head = body[:begin_idx].rstrip("\n")
    tail = body[end_idx + len(MERGE_DIGEST_END):].lstrip("\n")
    if head and tail:
        return head + "\n\n" + tail
    return head + "\n" if head else tail


def render_residual_phases(items: list[str]) -> str:
    """The `## Residual Phases` block for a PR body, or "" when there are no items.

    `items` are conformance `MISSING-PHASE: N — heading (...)` strings. The block tells
    the reader which plan phases the diff shows no evidence of. It is information only:
    arming reads the slim review verdict, so the list does not hold the merge (ADR-0328).
    """
    if not items:
        return ""
    parts = [RESIDUAL_PHASES_BEGIN, "## Residual Phases",
             "The diff carries no evidence for these plan phases. This list is "
             "information only and does not hold the merge."]
    for it in items:
        parts.append(f"- {plain_brackets(it.removeprefix('MISSING-PHASE: ').strip())}")
    parts.append(RESIDUAL_PHASES_END)
    return "\n".join(parts)


def upsert_residual_phases(body: str, block: str) -> str:
    """Insert, replace, or remove the residual-phases block in a PR body.

    For a non-empty block: replace a well-formed pair in place, else append. An EMPTY block removes an
    existing well-formed marker pair (plus one surrounding blank line) so a re-run after the
    phases ship clears the notice; with no markers and an empty block the body is returned
    unchanged. An orphan or reversed marker pair is left untouched and a non-empty block is
    appended after it.
    """
    body = body or ""
    begin_idx = body.find(RESIDUAL_PHASES_BEGIN)
    end_idx = body.find(RESIDUAL_PHASES_END)
    well_formed = begin_idx != -1 and end_idx != -1 and begin_idx < end_idx
    if well_formed:
        after_end = end_idx + len(RESIDUAL_PHASES_END)
        if not block:
            head = body[:begin_idx].rstrip("\n")
            tail = body[after_end:].lstrip("\n")
            return head + ("\n\n" + tail if tail else "\n") if head else tail
        return body[:begin_idx] + block + body[after_end:]
    if not block:
        return body
    if not body.strip():
        return block
    return body.rstrip() + "\n\n" + block + "\n"


SCOPE_RULE = ("The plan did not name these changed paths. A path counts as named when a "
              "plan Critical File, a Verification Matrix test path or a `## Declared scope` "
              "bullet covers it. Auto-merge is not held on them. Riskiest first.")
SCOPE_GAP_RULE = "The plan names these files, but the diff does not change them:"
SCOPE_REASON_PLACEHOLDER = "(no reason given)"
SCOPE_REASONS_HEADING = "## Unplanned change reasons"
SCOPE_REASON_MAX_CHARS = 200
_SCOPE_REASON_BULLET = re.compile(r"^\s*[-*]\s+`(?P<path>[^`\s]+)`\s*(?::|—|-)\s*(?P<reason>\S.*)$")
SMALL_EDIT_MAX_LINES = 4
LARGE_NEW_CODE_MIN_ADDED = 100
MISMATCH_MIN_UNPLANNED = 5
_SCOPE_TEST_PATH = re.compile(r"^(ibl5/tests/|tools/[^/]+/tests/|bin/test-[^/]+$)")
_SCOPE_NOTE = re.compile(r"^(unplanned|gap) (\S+)(.*)$")


def numstat_counts(diff_text: str) -> dict[str, tuple[int | None, int | None]]:
    """{path: (added, deleted)} from numstat_text; a binary path maps to (None, None)."""
    out: dict[str, tuple[int | None, int | None]] = {}
    for row in numstat_text(diff_text).splitlines():
        parts = row.split("\t")
        if len(parts) != 3:
            continue
        a, d, path = parts
        out[path] = (int(a), int(d)) if a.isdigit() and d.isdigit() else (None, None)
    return out


def _scope_risk(path: str, counts) -> tuple[int, int, str]:
    """Sort key: .claude/ paths, then test files with net deletions, then large new code, then the rest."""
    added, deleted = counts if counts else (None, None)
    total = (added or 0) + (deleted or 0)
    is_test = bool(_SCOPE_TEST_PATH.match(path))
    if path.startswith(".claude/"):
        tier = 0
    elif is_test and deleted is not None and deleted > (added or 0):
        tier = 1
    elif not is_test and (added or 0) >= LARGE_NEW_CODE_MIN_ADDED:
        tier = 2
    else:
        tier = 3
    return (tier, -total, path)


def _is_small_edit(path: str, counts) -> bool:
    if path.startswith(".claude/") or not counts or counts[0] is None:
        return False
    return counts[0] + counts[1] <= SMALL_EDIT_MAX_LINES


def _count_label(counts) -> str:
    if not counts:
        return "+?/-?"
    if counts[0] is None:
        return "binary"
    return f"+{counts[0]}/-{counts[1]}"


def render_scope_notes(notes: list[str], numstat: dict | None = None,
                       reasons: dict[str, str] | None = None, changed_count: int = 0) -> str:
    """The `## Unplanned changes` block for a PR body, or "" when there are no notes.

    `notes` come from scope_conformance.scope_notes. The rule is stated once in the
    header; each unplanned bullet carries `+added/-deleted` from `numstat` and its reason
    from `reasons` (SCOPE_REASON_PLACEHOLDER when absent). Unplanned paths sort riskiest
    first; edits of SMALL_EDIT_MAX_LINES or fewer fold into a <details> box; gap notes
    and unmatched notes stay visible. When unplanned paths number at least
    MISMATCH_MIN_UNPLANNED and are strictly more than half of `changed_count`, the list
    collapses behind a matches-only lead line; `changed_count` 0 means unknown and never
    collapses. The block is advisory: it never holds auto-merge.
    """
    if not notes:
        return ""
    numstat = numstat or {}
    reasons = reasons or {}
    unplanned: list[str] = []
    gaps: list[str] = []
    other: list[str] = []
    for n in notes:
        m = _SCOPE_NOTE.match(n)
        if m and m.group(1) == "unplanned":
            unplanned.append(m.group(2))
        elif m:
            gaps.append(f"- gap `{m.group(2)}`{plain_brackets(m.group(3))}")
        else:
            other.append(f"- {plain_brackets(n.strip())}")
    unplanned.sort(key=lambda p: _scope_risk(p, numstat.get(p)))

    def bullet(p: str) -> str:
        return (f"- `{p}` {_count_label(numstat.get(p))}: "
                f"{plain_brackets(reasons.get(p) or SCOPE_REASON_PLACEHOLDER)}")

    parts = [SCOPE_NOTES_BEGIN, "## Unplanned changes"]
    if unplanned:
        parts.append(SCOPE_RULE)
        mismatch = (len(unplanned) >= MISMATCH_MIN_UNPLANNED
                    and 2 * len(unplanned) > changed_count > 0)
        if mismatch:
            matched = max(changed_count - len(unplanned), 0)
            parts.append(f"The plan's file list matches only {matched} of {changed_count} "
                         "changed files. Check the plan.")
            parts += ["", f"<details><summary>All {len(unplanned)} unplanned paths</summary>", ""]
            parts += [bullet(p) for p in unplanned] + ["", "</details>"]
        else:
            big = [p for p in unplanned if not _is_small_edit(p, numstat.get(p))]
            small = [p for p in unplanned if _is_small_edit(p, numstat.get(p))]
            parts += [bullet(p) for p in big]
            if small:
                parts += ["", f"<details><summary>{len(small)} small edits "
                          f"({SMALL_EDIT_MAX_LINES} lines or fewer)</summary>", ""]
                parts += [bullet(p) for p in small] + ["", "</details>"]
    if gaps:
        parts += ["", SCOPE_GAP_RULE] + gaps
    parts += other
    parts.append(SCOPE_NOTES_END)
    return "\n".join(parts)


def extract_scope_reasons(body: str) -> tuple[dict[str, str], str]:
    """({path: reason}, body without the section) from a `## Unplanned change reasons` section.

    The section runs from a line that is exactly SCOPE_REASONS_HEADING to the next `## `
    heading. Only a bullet with a backticked path counts; the first reason for a path wins.
    Comment markers are removed from each reason so it can never close the scope-notes
    marker pair. A body with no such section comes back unchanged with {}. The reasons are
    display text only: bin/lib/plan-scope-conformance reads `## Declared scope`, so this
    section never clears a note.
    """
    body = body or ""
    lines = body.split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip() == SCOPE_REASONS_HEADING), None)
    if start is None:
        return {}, body
    end = next((j for j in range(start + 1, len(lines)) if lines[j].startswith("## ")), len(lines))
    reasons: dict[str, str] = {}
    for ln in lines[start + 1:end]:
        m = _SCOPE_REASON_BULLET.match(ln)
        if m and m.group("path") not in reasons:
            reason = m.group("reason").replace("<!--", "").replace("-->", "").strip()
            reasons[m.group("path")] = reason[:SCOPE_REASON_MAX_CHARS]
    head = "\n".join(lines[:start]).rstrip("\n")
    tail = "\n".join(lines[end:]).lstrip("\n")
    rest = head + ("\n\n" + tail if tail else "\n") if head else tail
    return reasons, rest


def upsert_scope_notes(body: str, block: str) -> str:
    """Insert, replace, or remove the scope-notes block in a PR body.

    For a non-empty block: replace a well-formed pair in place, else append. An EMPTY block removes an
    existing well-formed marker pair (plus one surrounding blank line) so a re-run after the
    notes clear removes the notice; with no markers and an empty block the body is returned
    unchanged. An orphan or reversed marker pair is left untouched and a non-empty block is
    appended after it.
    """
    body = body or ""
    begin_idx = body.find(SCOPE_NOTES_BEGIN)
    end_idx = body.find(SCOPE_NOTES_END)
    well_formed = begin_idx != -1 and end_idx != -1 and begin_idx < end_idx
    if well_formed:
        after_end = end_idx + len(SCOPE_NOTES_END)
        if not block:
            head = body[:begin_idx].rstrip("\n")
            tail = body[after_end:].lstrip("\n")
            return head + ("\n\n" + tail if tail else "\n") if head else tail
        return body[:begin_idx] + block + body[after_end:]
    if not block:
        return body
    if not body.strip():
        return block
    return body.rstrip() + "\n\n" + block + "\n"


def render_gate_fix(rec: dict) -> str:
    """The `## Local gate auto-fix` block for a PR body, or "" unless a fix shipped.

    Rendered only for a `fixed` outcome whose retry passed. Any other record stays in
    result.json and audit.log.
    """
    if not rec or rec.get("status") != "fixed" or rec.get("retry") != "passed":
        return ""
    cost = rec.get("cost_usd")
    shown = "unknown" if cost is None else f"${cost:.2f}"
    files = ", ".join(f"`{f}`" for f in rec.get("files") or [])
    excerpt = (rec.get("gate_excerpt") or "").replace("~~~~", "~ ~ ~ ~")
    return plain_brackets("\n".join([
        GATE_FIX_BEGIN,
        "## Local gate auto-fix",
        "",
        f"A local `{rec.get('failed_cmd', '')}` gate denied this branch. The harness ran "
        "one headless fixer and the retry passed.",
        "",
        f"- Model: `{rec.get('model_id', '')}`, cost: {shown}",
        f"- Gate class: `{rec.get('gate_class', '')}`",
        f"- Files touched: {files}",
        "",
        "<details><summary>Gate output</summary>",
        "",
        "~~~~text",
        excerpt,
        "~~~~",
        "</details>",
        GATE_FIX_END,
    ]))


def upsert_gate_fix(body: str, block: str) -> str:
    """Insert, replace, or remove the gate-fix block in a PR body.

    Same contract as upsert_scope_notes with the GATE_FIX markers.
    """
    body = body or ""
    begin_idx = body.find(GATE_FIX_BEGIN)
    end_idx = body.find(GATE_FIX_END)
    well_formed = begin_idx != -1 and end_idx != -1 and begin_idx < end_idx
    if well_formed:
        after_end = end_idx + len(GATE_FIX_END)
        if not block:
            head = body[:begin_idx].rstrip("\n")
            tail = body[after_end:].lstrip("\n")
            return head + ("\n\n" + tail if tail else "\n") if head else tail
        return body[:begin_idx] + block + body[after_end:]
    if not block:
        return body
    if not body.strip():
        return block
    return body.rstrip() + "\n\n" + block + "\n"


def extract_plan_checks(body: str) -> str | None:
    """Return the plan-checks block (markers inclusive), or None when absent or malformed."""
    body = body or ""
    if body.count(PLAN_CHECKS_BEGIN) != 1:
        return None
    begin_idx = body.find(PLAN_CHECKS_BEGIN)
    end_idx = body.find(PLAN_CHECKS_END)
    if end_idx == -1 or end_idx < begin_idx:
        return None
    return body[begin_idx:end_idx + len(PLAN_CHECKS_END)]


def upsert_plan_checks(body: str, block: str) -> str:
    """Replace or append the plan-checks block; a malformed body is repaired to one valid block."""
    body = body or ""
    block = block.strip()
    existing = extract_plan_checks(body)
    if existing is not None:
        begin_idx = body.find(PLAN_CHECKS_BEGIN)
        return body[:begin_idx] + block + body[begin_idx + len(existing):]
    if PLAN_CHECKS_BEGIN not in body and PLAN_CHECKS_END not in body:
        return body.rstrip() + "\n\n" + block + "\n" if body.strip() else block + "\n"
    # Malformed: cut every begin-to-end span, then any stray marker line.
    span = re.compile(re.escape(PLAN_CHECKS_BEGIN) + r".*?" + re.escape(PLAN_CHECKS_END), re.S)
    cleaned = span.sub("", body)
    cleaned = "\n".join(ln for ln in cleaned.split("\n")
                        if PLAN_CHECKS_BEGIN not in ln and PLAN_CHECKS_END not in ln)
    cleaned = cleaned.rstrip()
    return cleaned + "\n\n" + block + "\n" if cleaned else block + "\n"


def _neutralize_headings(text: str) -> list[str]:
    """Blockquote every line so no line of plan prose can present as a heading.

    ARMING-GATE DEFENSE, not formatting. armable.manual_testing_clearance()
    enters on `^## Manual Testing` and breaks at the next `^## ` line; a plan's
    hold justification that quotes either shape would otherwise open a
    counterfeit clearance window in the PR body (a `- [x]` inside quoted prose
    would read as the sentinel). `> ` prefixing makes every emitted line fail
    both `^#`-anchored scans. Same reason classify.strip_manual_testing_section
    (`^#{1,6}(?:\\s|$)`) cannot be tricked into excising the wrong span.
    """
    return [("> " + l) if l.strip() else ">" for l in plain_brackets(text).splitlines()]


def render_manual_confirmation(justification: str) -> str:
    """Marker-delimited `## Manual confirmation needed` block, or "" when absent.

    Empty/whitespace-only input returns "" — never an empty heading. Every line
    of the justification is emitted as a blockquote so no line of plan prose can
    present as a markdown heading in the PR body (see _neutralize_headings).
    The block carries one heading and no bold header line.
    """
    text = (justification or "").strip()
    if not text:
        return ""
    parts = [MANUAL_CONFIRMATION_BEGIN, "## Manual confirmation needed", ""]
    parts.extend(_neutralize_headings(text))
    parts.append(MANUAL_CONFIRMATION_END)
    return "\n".join(parts)


def outcome_line_span(body: str) -> tuple[int, int] | None:
    """(start, end) of the outcome-line span, markers included, or None."""
    b = (body or "").find(OUTCOME_LINE_BEGIN)
    if b == -1:
        return None
    e = body.find(OUTCOME_LINE_END, b)
    if e == -1:
        return None
    return b, e + len(OUTCOME_LINE_END)


def upsert_outcome_line(body: str, line: str | None, proof: str | None = None,
                        jsb_commit: str | None = None) -> str:
    """Carry the plan's Outcome, Proof and jsb-native commit lines into the PR body. Idempotent.

    All lines sit inside one span, so the body guards cover them (ADR-0351). A
    present span is replaced; else the span goes in after the first paragraph of the
    body. With all three None nothing is added or removed. Each None row is left out,
    so a None proof renders the Outcome line alone. `jsb_commit` is the plan's
    `**jsb-native commit:**` line(s), copied so the jsb-native check reads
    the same lines without the plan. The Proof and jsb-native lines are written even
    when the plan has no Outcome line: the check reads both, and dropping them would
    turn a held PR into `none`."""
    jsb_row = f"{plain_brackets(jsb_commit.strip())}\n" if jsb_commit and jsb_commit.strip() else ""
    if line is None and proof is None and not jsb_row:
        return body
    outcome_row = f"**Outcome to prove:** {plain_brackets(_cc_unglue_urls(line.strip()))}\n" if line is not None else ""
    proof_row = f"**Proof:** {plain_brackets(_cc_unglue_urls(proof.strip()))}\n" if proof is not None else ""
    block = f"{OUTCOME_LINE_BEGIN}\n{outcome_row}{proof_row}{jsb_row}{OUTCOME_LINE_END}"
    body = body or ""
    span = outcome_line_span(body)
    if span is not None:
        return body[:span[0]] + block + body[span[1]:]
    if not body.strip():
        return block
    start = 0
    # The merge digest sits at the top of the body and is replaced whole on every
    # upsert_merge_digest; a span placed inside it would be erased. Start after it.
    lead = len(body) - len(body.lstrip("\n"))
    if body.startswith(MERGE_DIGEST_BEGIN, lead):
        d_end = body.find(MERGE_DIGEST_END, lead)
        if d_end != -1:
            start = d_end + len(MERGE_DIGEST_END)
            while body.startswith("\n", start):
                start += 1
            if start >= len(body):
                return body.rstrip("\n") + "\n\n" + block + "\n"
    if body.startswith("#", start):
        start = body.find("\n", start) + 1 or len(body)
    while body.startswith("\n", start):
        start += 1
    cut = body.find("\n\n", start)
    if cut == -1:
        return body.rstrip("\n") + "\n\n" + block + "\n"
    return body[:cut] + "\n\n" + block + body[cut:]


CLOSE_CALLS_BEGIN = "<!-- close-calls-begin -->"
CLOSE_CALLS_END = "<!-- close-calls-end -->"
_CLOSE_CALLS_BLOCK_RE = re.compile(
    # the lookahead stops an orphan BEGIN from pairing with a later block's END
    re.escape(CLOSE_CALLS_BEGIN)
    + rf"(?!(?:(?!{re.escape(CLOSE_CALLS_END)}).)*?{re.escape(CLOSE_CALLS_BEGIN)})"
    + r".*?" + re.escape(CLOSE_CALLS_END), re.S)
_CC_CLOSING_KW_RE = re.compile(
    r"\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b"
    r"(?=\s*:?\s*(?:(?:[\w.-]+/[\w.-]+)?#|GH-)\d|\s*:?\s*https?://|\s*:?\s*\[)", re.I)
_CC_MAX_CHARS = 300
# GitHub turns a bare URL into a link before it pairs backticks, and the link runs to the
# next whitespace or `<`. A code span glued to a URL loses its opening backtick to the link.
_CC_GLUED_URL_RE = re.compile(
    r"(`[^`]*`)|((?:https?://|ftp://|www\.)[^\s<`]*)(?<!\\)(?=`)", re.I)


def _cc_unglue_urls(text: str) -> str:
    """Put one space between a bare URL and the code span glued to it.

    A backslash before the backtick already escapes it, so that pair is left alone.
    """
    return _CC_GLUED_URL_RE.sub(lambda m: m[1] or m[2] + " ", text)


# In a field that keeps no code spans, a URL also runs through an escaped backtick or a
# `&lt;`. So every backtick or `<` right after a URL gets the space, paired or not.
_CC_URL_BEFORE_ESCAPE_RE = re.compile(
    r"((?:https?://|ftp://|www\.)[^\s<`]+)(?=<|(?<!\\)`)", re.I)


# The start of an @name, #12 or GH-12 that GitHub would link. A URL, a Markdown link or an
# HTML entity matches first, so no zero-width space lands inside one. After a letter or a
# digit, as in `checkout@v4`, an `@` or `GH-` links nothing. GitHub makes no link from an
# `ftp://` URL, so a ref inside one is live and `ftp` is not skipped here.
_CC_LIVE_REF_RE = re.compile(
    r"https?://[^\s`]+|(?<![^\s*_~(])www\.[^\s`]+"
    r"|(?<!\\)\[(?:\\.|[^\\\[\]])*\]\([^\s()\\]*(?:\s+\"[^\"\\]*\")?\)"
    r"|&#?\w+;"
    r"|(?P<ref>(?<![A-Za-z0-9])@(?=\w)|#(?=\d)|(?<![A-Za-z0-9])GH-(?=\d))", re.I)


def _cc_break_ref(m: re.Match[str]) -> str:
    # GitHub decodes `&#64;who` to `@who` before it looks for names to link
    live = m["ref"] or html.unescape(m[0]) in ("@", "#")
    return m[0] + "\u200b" if live else m[0]


def _cc_text(text: str) -> str:
    """One plan-copied field, made safe for the PR body.

    Collapsed to one line, so copied text can never start a heading. `<!--` is broken
    everywhere, so no marker that CI reads from the body can form. Every other `<` is
    escaped too, even in a code span, so no raw HTML tag can swallow the body below. A
    URL, a link title or a neighbor field can take a backtick, so this function cannot
    tell which spans GitHub will keep. A field with a `<`, or whose own backticks do not
    pair up, has its backticks escaped and shows them as plain characters. Text from a
    code span is then live, so `@name`, `#12` and `GH-12` get a zero-width space and link
    nothing.
    A closing keyword before an issue ref gets ` ref` inserted, so GitHub closes nothing.
    A checkbox-looking `[ ]` gets round brackets, so the Manual Testing gate counts no step.
    """
    out = " ".join(text.split())[:_CC_MAX_CHARS]  # one line; cut before escaping
    out = out.replace("<!--", "<! --")  # no CI-read marker can form, even in a code span
    # before the escaping: a URL would also swallow an escaped backtick and the `&lt;` after it
    out = _cc_unglue_urls(out)
    # `&lt;` shows as written inside a code span, so a field with `<` keeps no spans
    escape_spans = "<" in out or "``" in out or "\\`" in out or out.count("`") % 2 == 1
    if escape_spans:
        out = _CC_URL_BEFORE_ESCAPE_RE.sub(r"\1 ", out)
        # an odd run of backslashes already escapes its backtick: leave it
        out = re.sub(r"(\\*)`", lambda m: m[0] if len(m[1]) % 2 else m[1] + "\\`", out)
        # a lone backslash would escape the `&` of `&lt;` and show the entity as text
        out = re.sub(r"(\\+)<", r"\1\1<", out)
    out = out.replace("<", "&lt;")
    out = _CC_CLOSING_KW_RE.sub(r"\1 ref", out)  # closes #12 -> closes ref #12
    if escape_spans:  # after the keyword pass, which needs the plain `#12`
        out = _CC_LIVE_REF_RE.sub(_cc_break_ref, out)
    return plain_brackets(out)


def render_close_calls(items: list[tuple[str, str, str]]) -> str:
    """`## Close calls` block, one line per (choice, other, reason); "" when empty.

    Each line is a blockquote: `Other option` names work nobody did, and the after-merge
    prose gate (bin/check-post-merge-recipe) skips `>` lines.
    """
    if not items:  # empty: omit the section entirely
        return ""
    lines = [CLOSE_CALLS_BEGIN, "## Close calls", ""]
    for choice, other, reason in items:
        lines.append(
            f"> - **Chose:** {_cc_text(choice)}"
            f" **Other option:** {_cc_text(other)}"
            f" **Reason:** {_cc_text(reason)}")
    lines.append(CLOSE_CALLS_END)
    return "\n".join(lines)


_CC_LEADING_BLANK_RE = re.compile(r"\A(?:[ \t]*(?:\r\n|\r|\n))+")


def _cc_join(*parts: str) -> str:
    """Join the non-blank parts with one blank line between them.

    Only blank lines go from the top of a part. Its first text line keeps its indent,
    because four columns of indent decide whether a fence run is code text or an open fence.
    """
    kept = [_CC_LEADING_BLANK_RE.sub("", p).rstrip() for p in parts if p.strip()]
    return "\n\n".join(kept) + "\n" if kept else ""


def upsert_close_calls(body: str, block: str) -> str:
    """Idempotent upsert that lands ahead of `## Manual Testing`.

    Removes every complete BEGIN..END block, then inserts `block` immediately before the
    first Manual Testing heading outside a fence or HTML block. Appends it when there is
    none, or when `_manual_testing_span` cannot tell. Remove-then-insert
    (unlike upsert_manual_confirmation's replace-in-place) also repairs a block that a
    fixer rewrite left below Manual Testing, where it would cut the
    manual_testing_clearance scan window. Empty `block` removes the section. A body with
    no complete block and an empty `block` is returned byte-for-byte. An orphan marker
    (BEGIN without END) is left alone, as the other upserts do.
    """
    body = body or ""
    parts = _CLOSE_CALLS_BLOCK_RE.split(body)
    if len(parts) > 1:
        body = _cc_join(*parts)
    if not block:
        return body
    span = _manual_testing_span(body)
    if span:
        return _cc_join(body[:span[0]], block, body[span[0]:])
    return _cc_join(body, block)


def _scan_unfenced(body: str) -> tuple[list[tuple[int, str]], int]:
    """(lines, append_at): the (offset, text) of each line of `body` outside a fenced
    code block and outside an HTML block that hides text, and where to append.

    Follows the CommonMark block rules (match the open containers, then open new blocks),
    because a guess at any one of them turns body text into a fence or a fence into text.
    `append_at` is len(body), or the start of a top-level fence or HTML block that never
    closes: text put after that line would be hidden, on GitHub and from the next run.
    """
    lines: list[tuple[int, str]] = []
    open_: list[int] = []  # open containers, outermost first: item content width, 0 a quote
    bare = False  # the innermost item is still empty: a blank line ends it
    para = False  # the line above is paragraph text
    closes = None  # tells whether a line ends the open fence or HTML block
    tag_block = False  # in an HTML block that a blank line ends; it hides nothing
    block_at = pos = 0
    for line in _MD_LINE_RE.findall(body):
        raw = line.rstrip("\r\n")
        rest = raw.expandtabs(4)
        start, pos = pos, pos + len(line)
        blank = not rest.strip()
        kept = 0
        for width in open_:
            if width == 0:
                quote = _QUOTE_RE.match(rest)
                if not quote:
                    break
                rest = rest[quote.end():]
            elif rest[:width].strip() or (blank and bare and kept == len(open_) - 1):
                break
            else:
                rest = rest[width:]
            kept += 1
        same = kept == len(open_)
        blank = not rest.strip()
        if closes and same:
            if closes(rest):
                closes = None
            continue
        closes = None
        tag_block = tag_block and same and not blank
        if tag_block:
            lines.append((start, raw))
            continue

        new: list[int] = []
        in_para = para and same
        leaf = False  # the line is a whole block that no paragraph text follows
        bare = bare and same and blank
        while not blank and not rest.startswith("    "):
            if quote := _QUOTE_RE.match(rest):
                new.append(0)
                rest = rest[quote.end():]
            elif opener := _FENCE_OPEN_RE.match(rest):
                closes, leaf = functools.partial(_closes_fence, opener.group(1)), True
            elif end := next((e for o, e in _HTML_TO_END if o.match(rest)), None):
                closes, leaf = None if end.search(rest) else end.search, True
            elif _HTML_TAG_BLOCK_RE.match(rest) or (
                    not in_para and _HTML_LONE_TAG_RE.match(rest)):
                tag_block = leaf = True
            elif (_ATX_HEADING_RE.match(rest) or (in_para and _SETEXT_RE.match(rest))
                  or _THEMATIC_BREAK_RE.match(rest)):
                leaf = True
            elif ((marker := _LIST_MARKER_RE.match(rest))
                  # an empty item, or a number other than 1, cannot interrupt a paragraph
                  and not (in_para and not (marker.group(2)
                                            and int(marker.group(1) or 1) == 1))):
                gap = len(marker.group(2) or "")
                # 5+ spaces after the marker: indented code, one column in
                new.append(marker.end() + (gap if 1 <= gap < 5 else 1))
                rest = rest[new[-1]:]
                bare = not gap
            else:
                break
            in_para = False
            if leaf:
                break
            blank = not rest.strip()
        if not (para and not same and not new and not leaf and not blank):
            open_[kept:] = new  # else a lazy line: it continues the paragraph above
            code = rest.startswith("    ") and not in_para
            para = not (leaf or blank or code)
        if closes:
            block_at = start
        else:
            lines.append((start, raw))
    return lines, block_at if closes and not open_ else len(body)


def _closes_fence(run: str, text: str) -> bool:
    closer = _FENCE_CLOSE_RE.match(text)
    return bool(closer) and closer.group(1).startswith(run)


def _append_unfenced(body: str, block: str) -> str:
    """`block` as the last paragraph, or above a fence or HTML block that never closes."""
    at = _scan_unfenced(body)[1]
    head, tail = body[:at].rstrip(), body[at:]
    return (head + "\n\n" if head else "") + block + ("\n\n" + tail if tail else "\n")


def _marker_block_span(body: str, begin: str, end: str) -> tuple[int, int] | None:
    """`(start, end)` of the first BEGIN..END block whose markers are whole unfenced lines.

    A marker quoted in an inline code span or a fenced block is body text: matching
    it would let an upsert delete everything between two quotes. END pairs with the
    nearest BEGIN above it, so an orphan BEGIN never takes the text below it along.
    """
    start = None
    for pos, text in _scan_unfenced(body)[0]:
        marker = text.rstrip(" \t").lstrip(" ")
        if marker not in (begin, end) or len(text) - len(text.lstrip(" ")) > 3:
            continue
        at = pos + text.index(marker)
        if marker == begin:
            start = at
        elif start is not None:
            return start, at + len(end)
    return None


def upsert_manual_confirmation(body: str, block: str) -> str:
    """Idempotent upsert, positioned ahead of `## Manual Testing`.

    A marker counts only as a whole line outside a code fence, and so does the
    heading.
    Both markers present, BEGIN before END: replace BEGIN..END inclusive (empty
    `block` therefore REMOVES the block — a plan whose hold section was deleted
    must not leave a stale one behind). Neither present: insert immediately
    before the first `^#{2,6}\\s*Manual\\s+Testing\\b` heading outside a fence or HTML
    block when one exists. Append (_append_unfenced) when there is none, or when
    `_manual_testing_span` cannot tell what is fenced. Exactly one marker, or END before BEGIN: insert a
    fresh block by the same rule and leave the orphan (mirrors
    the other upserts: never silently rewrite a half-corrupt body).
    Empty body: return `block`.
    """
    body = body or ""
    if not body.strip():
        return block

    found = _marker_block_span(body, MANUAL_CONFIRMATION_BEGIN, MANUAL_CONFIRMATION_END)
    if found:
        return body[:found[0]] + block + body[found[1]:]

    # Neither both present and in order — insert before ## Manual Testing or append.
    if not block:
        return body

    span = _manual_testing_span(body)
    if span:
        return body[:span[0]] + block + "\n\n" + body[span[0]:]
    return _append_unfenced(body, block)


# A line that opens with a box, with or without a list mark. A quote mark rules it out.
_STEP_ROW_RE = re.compile(r"[ \t]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*\[[ \txX]\]")


def plain_summary(summary: str) -> str:
    """The model-written summary with quoted and mid-line boxes in round brackets.

    A box that opens a row is a step somebody has to do, so it stays and holds the PR.
    Fenced code stays too: the gate does not read it.
    """
    out, done = [], 0
    for start, text in _scan_unfenced(summary)[0]:
        out.append(summary[done:start])
        row = _STEP_ROW_RE.match(text)
        box = row.end() if row else 0
        out.append(text[:box] + plain_brackets(text[box:]))
        done = start + len(text)
    return "".join(out) + summary[done:]


def upsert_reviewer_verification(body: str, block: str) -> str:
    """Idempotent upsert, positioned after `## Manual Testing`.

    A marker counts only as a whole line outside a code fence, and so do the
    headings.
    Both markers present, BEGIN before END: replace BEGIN..END inclusive (empty
    `block` therefore REMOVES the block). Neither present: insert immediately
    before the first `^#{2,6}\\s*\\S` heading strictly after `## Manual Testing`
    when one exists, else append (_append_unfenced). Exactly one marker, or END before
    BEGIN: insert a fresh block by the same rule and leave the orphan.
    Headings inside a fence or HTML block are ignored. Empty body: return `block`.
    """
    body = body or ""
    if not body.strip():
        return block

    found = _marker_block_span(body, REVIEWER_VERIFICATION_BEGIN, REVIEWER_VERIFICATION_END)
    if found:
        return body[:found[0]] + block + body[found[1]:]

    # Neither both present and in order — insert after ## Manual Testing, or append.
    if not block:
        return body

    span = _manual_testing_span(body, _NEXT_SUBHEADING_RE)
    if span and span[1] < len(body):
        return body[:span[1]] + block + "\n\n" + body[span[1]:]
    return _append_unfenced(body, block)


# ## After merge: Truly-manual rows tagged `post-merge:` (bin/check-plan gate [PM]).
# The heading is the begin anchor, so it ends the Phase 6.5 condition (1) window
# and upsert_reviewer_verification (insert before the next heading) lands above it.
AFTER_MERGE_HEADING = "## After merge"
AFTER_MERGE_END = "<!-- after-merge:end -->"
_AFTER_MERGE_RE = re.compile(r"^## After merge[ \t]*$", re.M)


_AUTO_TAG_RE = re.compile(r"^(?P<kind>auto:(?:mac|ci)) (?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)$")
_AUTO_MAC_SENTENCE = (
    "Rows tagged auto:mac run once on the owner's Mac through bin/post-merge-run, "
    "which sends a Discord message only when one fails.")


def _is_tracked_step(steps_dir, name):
    """Same test as bin/post-merge-run resolve_step: regular, non-symlink, git-tracked."""
    p = os.path.join(steps_dir, name)
    if os.path.islink(p) or not os.path.isfile(p):
        return False
    try:
        r = subprocess.run(["git", "-C", steps_dir, "ls-files", "--error-unmatch", "--", name],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def _fail_closed_tag(row, steps_dir):
    """Keep a tag only when it is `manual` or an auto:mac step the Mac executor will accept."""
    tag = getattr(row, "tag", "")
    if not tag or tag == "manual":
        return row
    m = _AUTO_TAG_RE.match(tag)
    if m and m["kind"] == "auto:mac" and steps_dir and _is_tracked_step(steps_dir, m["name"]):
        return row
    return dataclasses.replace(row, tag="manual")


def render_after_merge_block(rows: list, steps_dir: str | None = None) -> str:
    """The `## After merge` block for post-merge rows, or "" when there are none."""
    if not rows:
        return ""
    from .manual_rows import render_after_merge  # local import keeps module-level cycle-free
    rows = [_fail_closed_tag(r, steps_dir) for r in rows]
    mac_note = f" {_AUTO_MAC_SENTENCE}" if any(
        getattr(r, "tag", "").startswith("auto:mac ") for r in rows) else ""
    return (
        f"{AFTER_MERGE_HEADING}\n\n"
        "These rows run only after the PR merges. The merge workflow posts them as a "
        f"checklist comment on this PR.{mac_note}\n\n"
        f"{render_after_merge(rows)}\n{AFTER_MERGE_END}"
    )


def upsert_after_merge(body: str, block: str) -> str:
    """Idempotent upsert of the `## After merge` block, placed after the gate window.

    Heading plus a following AFTER_MERGE_END: replace heading-line-start..END
    inclusive (empty `block` removes the section and one surrounding blank line).
    Otherwise a non-empty block goes at `_manual_testing_span(body)[1]`, or at
    EOF when that span is None (no visible `## Manual Testing`, or the reader cannot
    tell). Empty body: return `block`.
    """
    body = body or ""
    if not body.strip():
        return block
    m = _AFTER_MERGE_RE.search(body)
    if m:
        end_idx = body.find(AFTER_MERGE_END, m.end())
        if end_idx != -1:
            head = body[:m.start()]
            tail = body[end_idx + len(AFTER_MERGE_END):]
            if block:
                return head + block + tail
            if head.endswith("\n\n"):
                head = head[:-1]
            if tail.startswith("\n"):
                tail = tail[1:]
            return head + tail
    if not block:
        return body
    span = _manual_testing_span(body)
    if span is None:
        return body.rstrip() + "\n\n" + block + "\n"
    head = body[:span[1]].rstrip("\n") + "\n\n"
    rest = body[span[1]:]
    return head + block + ("\n\n" + rest if rest else "\n")


def filter_diff(diff_text: str) -> str:
    """awk port: drop whole file-sections for migrations/lockfiles/snapshots."""
    out: list[str] = []
    skip = False
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git"):
            skip = bool(STRIP_RE.search(line))
        if not skip:
            out.append(line)
    return "".join(out)


def _count(files: list[str], rx: re.Pattern) -> int:
    return sum(1 for f in files if rx.search(f))


def retro_registry_row_from_diff(diff_text: str) -> str:
    """First `## Class registry` row ADDED by this diff, or "".

    Phase 9 routing rows live in ibl5/docs/retrospective-class-registry.md and
    have the shape `| <YYYY-MM-DD> | #<PR> | class: ... | routed to: Rung <n> - ... | prior: ... |`.
    An added row means this branch materializes a retrospective routing, which
    obliges the PR body to explain the class (see /post-plan Phase 2).
    """
    in_backlog = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            in_backlog = bool(m and m.group(2) == "ibl5/docs/retrospective-class-registry.md")
        elif in_backlog and line.startswith("+") and not line.startswith("+++"):
            candidate = line[1:].strip()
            if _RETRO_ROW_RE.match(candidate):
                return candidate
    return ""


def classify(files: list[str], diff_text: str, modified_files: list[str] | None = None) -> Classification:
    """Port of the Phase 3 bash block. `modified_files` defaults to derivation
    from the diff headers (live mode passes `git diff --diff-filter=M` output)."""
    c = Classification(files=list(files))
    c.count_total = len([f for f in files if f.strip()])
    c.count_php = _count(files, _PHP)
    c.count_css = _count(files, _CSS)
    c.count_md = _count(files, _MD)
    c.count_migration = _count(files, _MIGRATION)
    c.count_test = _count(files, _TEST)
    c.count_e2e_specs = _count(files, _E2E)
    c.count_lock = _count(files, _LOCK)
    c.count_snapshot = _count(files, _SNAP)
    c.count_non_code = c.count_md + c.count_lock + c.count_snapshot
    c.count_go = _count(files, _GO)
    c.count_ibl5 = _count(files, _IBL5)
    c.go_touched_count = _count(files, _ENGINE)
    c.count_shell = sum(1 for f in files if is_shell_path(f))
    c.count_workflow = _count(files, _WORKFLOW)

    c.has_php = c.count_php > 0
    c.has_css = c.count_css > 0
    c.has_migration = c.count_migration > 0
    c.has_test = c.count_test > 0
    c.has_e2e_specs = c.count_e2e_specs > 0
    c.has_go = c.count_go > 0
    c.go_touched = c.go_touched_count > 0
    c.engine_only = c.go_touched and c.count_php == 0 and c.count_ibl5 == 0
    c.golden_changed = any(f in GOLDEN_PATHS for f in files)
    c.jsb_capture_changed = any(f.startswith(JSB_CAPTURE_PREFIX) for f in files)
    c.has_shell = c.count_shell > 0
    c.has_workflow = c.count_workflow > 0
    c.has_skill_prose = any(_SKILL_PROSE.match(f) for f in files)
    c.has_gm_visible = any(is_gm_visible_path(f) for f in files)

    t = c.count_total
    c.docs_only = t > 0 and c.count_md == t
    c.css_only = t > 0 and c.count_css == t
    c.migration_only = t > 0 and c.count_migration == t
    c.test_only = t > 0 and c.count_test == t
    c.non_code_only = t > 0 and c.count_non_code == t

    if modified_files is None:
        modified_files = modified_files_from_diff(diff_text)
    c.has_modified = len(modified_files) > 0

    c.filtered_diff = filter_diff(diff_text)
    c.migration_diff = migration_sections(diff_text, _MIGRATION)
    c.retro_registry_row = retro_registry_row_from_diff(diff_text)

    c.has_comments_in_diff = any(
        _COMMENT_ADDED.match(l) for l in c.filtered_diff.splitlines()
    )
    # LINES_PHP_CHANGED: added lines in .php file sections (`^\+[^+]`)
    php_added = 0
    in_php = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git"):
            in_php = bool(re.search(r"\.php\b", line))
        elif in_php and line.startswith("+") and not line.startswith("++"):
            php_added += 1
    c.lines_php_changed = php_added

    shell_added = 0
    keep = False
    for line in c.filtered_diff.splitlines():
        if line.startswith("diff --git"):
            keep = is_shell_path(line.split()[-1][2:])
        elif keep and line.startswith("+") and not line.startswith("++"):
            shell_added += 1
    c.lines_shell_changed = shell_added

    # E2E spec module extraction + prod overlap
    if c.count_e2e_specs > 0:
        mods: set[str] = set()
        in_spec = False
        for line in diff_text.splitlines():
            if line.startswith("diff --git"):
                in_spec = bool(re.search(r"ibl5/tests/e2e/.*\.ts\b", line))
            elif in_spec and line.startswith("+"):
                for m in _MODULE_REF.finditer(line):
                    token = m.group(1)
                    token = token.replace("modules.php?name=", "").replace("modules/", "").rstrip("/")
                    mods.add(token)
        c.e2e_spec_modules = sorted(mods)
        for mod in c.e2e_spec_modules:
            if any(re.match(rf"^ibl5/modules/{re.escape(mod)}/", f) for f in files):
                c.has_e2e_prod_overlap = True
                break
    return c


_MANUAL_HEADING_RE = re.compile(r"^#{2,6}\s*Manual\s+Testing\b", re.I | re.M)
_NEXT_HEADING_RE = re.compile(r"^#{1,6}(?:\s|$)", re.M)
# Section span for the body edits, never for the arming gate, which reads GitHub's
# rendered HTML (harness/manual_html.py). Its users are the restore below, the
# upserts that place a block by it, the tick sentinel and
# strip_manual_testing_section. It ends the `## Manual Testing` window at the next
# `^## ` line only; a `###` line is inside the window (backlog#1188), so its end
# regex is this one, never _NEXT_HEADING_RE, which only the strip passes. Every
# restored body that is posted goes through
# manual_html.guard_section, which compares the rendered section before and
# after and keeps the posted body when the span missed part of it.
_NEXT_SECTION_RE = re.compile(r"^## ", re.M)
# End of the section for upsert_reviewer_verification: any heading of level 2 to 6.
_NEXT_SUBHEADING_RE = re.compile(r"^#{2,6}\s*\S", re.M)


def strip_manual_testing_section(body: str) -> tuple[str, bool]:
    """Remove the first visible Manual Testing section from a PR body.

    Finds the section with `_manual_testing_span` and drops it from its heading
    up to (not including) the next heading of any level, or EOF.
    Returns `(new_body, stripped)`. A heading inside a fence or an HTML comment
    neither starts nor ends the section, so a fenced example stays whole
    (backlog#2738). Past the point where `_top_level_lines` cannot tell what is fenced,
    any heading counts: a section left in a PR body can clear the manual-testing hold.
    """
    span = _manual_testing_span(body, _NEXT_HEADING_RE)
    if span is None:
        m = first_unhidden(_MANUAL_HEADING_RE, body)
        if not m:
            return body, False
        n = first_unhidden(_NEXT_HEADING_RE, body, m.end())
        span = m.start(), n.start() if n else len(body)
    return body[:span[0]] + body[span[1]:], True


def indent_example_manual_headings(body: str) -> str:
    """Put one space before each Manual Testing heading that is inside a fence or HTML block.

    `strip_manual_testing_section` keeps such an example. The later readers of the PR body
    (owner_intent, body_edits, vr-manual-rows.ts, vr-pr-body.ts) go line by line and would
    take it for the real section. They all want the `#` in column 0.
    """
    hidden = hidden_line_starts(body)
    return _MANUAL_HEADING_RE.sub(
        lambda m: (" " if m.start() in hidden else "") + m[0], body)


_TRUNC_WORD_RE = re.compile(r"\btruncat", re.I)
_DIFF_WORD_RE = re.compile(r"\bdiff\b", re.I)
# A sentence may end inside up to three closers (`.**`, `.)`, `` .` ``). Lookbehinds
# are fixed-width, so each closer count gets its own.
_SENTENCE_SPLIT_RE = re.compile(
    r"(?:(?<=[.!?])|(?<=[.!?][*_)`])|(?<=[.!?][*_)`]{2})|(?<=[.!?][*_)`]{3}))\s+")
_LINE_PREFIX_RE = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])(?:\s+\[[ xX]\])?(?:\s+|$))?")
# A sentence splits again after each `;`, so a real claim joined to a hedge by `;`
# survives when the hedge clause is dropped.
_CLAUSE_SPLIT_RE = re.compile(r"(?<=;)\s+")
# Wording that says the copy itself saw only part of the diff. Each cue must open
# its clause, after at most a `Note:` or a lead-in clause about the truncation
# ("Because the diff was truncated, "). A cue later in a clause ("Ensures the
# summary covers only ...") is a change description and stays.
_HEDGE_LEAD = r"^(?:note:\s*)?(?:[^,;]*\btruncat[^,;]*,\s*(?:so\s+)?)?"
_HEDGE_SUBJECT = r"(?:this|the) (?:summary|description)"
_HEDGE_CUE_RE = re.compile(
    _HEDGE_LEAD + _HEDGE_SUBJECT + r" "
    r"(?:(?:covers?|reflects?|describes?) only|only (?:covers?|reflects?|describes?))\b"
    r"|" + _HEDGE_LEAD + r"this (?:summary|description)\b.*"
    r"\b(?:files? shown|shown files?|visible (?:part|portion))\b"
    r"|" + _HEDGE_LEAD + _HEDGE_SUBJECT + r" is based on\b"
    # a clause that only announces the truncation, or draws a "so this ..." from it
    r"|^(?:note:\s*)?the diff (?:was|is) truncated"
    r"(?=[.!?;]?\s*$|[,;]\s*so (?:this|the (?:summary|description))\b)",
    re.I)


def _is_truncation_hedge(clause: str, sentence: str) -> bool:
    return (bool(_HEDGE_CUE_RE.search(clause))
            and all(r.search(sentence) for r in (_TRUNC_WORD_RE, _DIFF_WORD_RE)))


def _strip_sentence(sentence: str) -> tuple[str, int]:
    clauses = _CLAUSE_SPLIT_RE.split(sentence)
    kept = [c for c in clauses if not _is_truncation_hedge(c, sentence)]
    if len(kept) == len(clauses):
        return sentence, 0
    text = " ".join(kept)
    if kept and kept[-1] is not clauses[-1] and text.endswith(";"):
        text = text[:-1] + "."
    return text, len(clauses) - len(kept)


def strip_truncation_hedge(body: str) -> tuple[str, int]:
    """Drop PR-copy clauses that hedge about a truncated diff.

    The Phase 2 writer sees a DIFF TRUNCATED note when the branch diff passes
    PR_COPY_DIFF_CAP and sometimes repeats it ("the summary covers only the files
    shown because the diff was truncated"). The PR body has no truncation, so
    every such clause is a false body claim. A clause (a sentence, split again
    after `;`) counts when it opens with a `_HEDGE_CUE_RE` phrase and its sentence
    holds a `truncat*` word and the word `diff`. The cues name the copy itself
    ("this summary ... the files shown") or only announce the truncation, so a
    real change description about diff truncation survives. A line left with
    only a bullet marker is removed. The runner calls this only when the prompt's
    diff was truncated. Returns `(new_body, clauses_dropped)`.
    """
    out: list[str] = []
    dropped = 0
    for line in body.split("\n"):
        # Split off the indent and list marker so dropping the first sentence keeps them.
        prefix = _LINE_PREFIX_RE.match(line).group()
        parts = _SENTENCE_SPLIT_RE.split(line[len(prefix):])
        kept: list[str] = []
        line_dropped = 0
        for part in parts:
            text, n = _strip_sentence(part)
            line_dropped += n
            if text:
                kept.append(text)
        if not line_dropped:
            out.append(line)
            continue
        dropped += line_dropped
        text = " ".join(kept)
        if not text.strip():
            continue
        out.append(prefix + text)
    return "\n".join(out), dropped


# The runner's CLEARED sentinel. "covered by", never "verified by": the fidelity
# reviewer's check 4c reads "verified by" as an unevidenced claim that a test run
# happened, and its remediator then rewrote the line and dropped the sentinel (#2489).
MANUAL_TESTING_SENTINEL = (
    "No manual testing needed — all changes are covered by automated tests.")

# Written instead of MANUAL_TESTING_SENTINEL when the located plan's Verification
# Matrix has zero executable rows (.claude/rules/pr-body-test-claim.md mandates this
# text). Same `No manual testing needed` prefix, so armable.SENTINEL_RE and the shell
# twins (bin/lib/pr-armable.sh, bin/check-pr-manual-testing) read it as CLEARED; the
# tail carries no e2e/unit/integration keyword, so the diff-coverage scan stays quiet.
# Never "verified by" (#2489).
MANUAL_TESTING_SENTINEL_STATIC = (
    "No manual testing needed — verification is static; "
    "the plan's Verification Matrix has no executable rows.")

# Written by manual_testing.run() after Phase 6.7 confirms every `- [ ]` row in the
# gate window is ticked. Same `No manual testing needed` prefix, so armable.SENTINEL_RE,
# bin/lib/pr-armable.sh and bin/check-pr-manual-testing all read it as CLEARED; the
# tail names no e2e/playwright/unit/phpunit/integration class, so armable.TAIL_TYPE_RULES
# demands no matching changed file. "covered by", never "verified by" (#2489).
MANUAL_TESTING_SENTINEL_TICKED = (
    "No manual testing needed — every row below was ticked by the harness in "
    "Phase 6.7; each is covered by an automated check that passed.")


# A backtick run whose info string holds a backtick is inline code, not a fence.
_FENCE_OPEN_RE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
_FENCE_CLOSE_RE = re.compile(r" {0,3}(`{3,}|~{3,}) *$")
_LIST_MARKER_RE = re.compile(r" {0,3}(?:[-*+]|(\d{1,9})[.)])(?=( +)[^ ]| *$)")
_THEMATIC_BREAK_RE = re.compile(r" {0,3}([-*_])(?: *\1){2,} *$")
_ATX_HEADING_RE = re.compile(r" {0,3}#{1,6}(?: |$)")
# HTML blocks that run to their own end text, through blank lines: (opener, end).
_HTML_TO_END = tuple((re.compile(" {0,3}" + o, re.I), re.compile(e, re.I)) for o, e in (
    (r"<!--", r"-->"), (r"<\?", r"\?>"), (r"<!\[(?-i:CDATA)\[", r"\]\]>"),
    (r"<!(?-i:[A-Z])", r">"),
    (r"<(?:script|pre|style|textarea)(?=[ >]|$)", r"</(?:script|pre|style|textarea)>")))
# HTML blocks that end at a blank line: a block-level tag, or any whole tag on its own line.
_HTML_TAG_BLOCK_RE = re.compile(
    r" {0,3}</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    r"colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|"
    r"frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|menuitem|nav|"
    r"noframes|ol|optgroup|option|p|param|section|source|summary|table|tbody|td|tfoot|th|"
    r"thead|title|tr|track|ul)(?=[ >]|/>|$)", re.I)
_HTML_LONE_TAG_RE = re.compile(
    r""" {0,3}<(?:[a-z][a-z0-9-]*(?: +[a-z_:][a-z0-9_.:-]*"""
    r"""(?: *= *(?:[^ "'=<>`]+|'[^']*'|"[^"]*"))?)* */?|/[a-z][a-z0-9-]* *)> *$""", re.I)
_SETEXT_RE = re.compile(r" {0,3}(?:=+|-+) *$")
_QUOTE_RE = re.compile(r" {0,3}> ?")
_HTML_LIKE_RE = re.compile(r" {0,3}<[A-Za-z/]")
# Raw HTML inside list, quote and footnote markers, and complete comments and tags.
_NESTED_HTML_RE = re.compile(r"(?:[ >]|[-*+] |\d{1,9}[.)] |\[\^[^\]]*\]:)*<[A-Za-z/!?]")
_HTML_START_RE = re.compile(r"<[A-Za-z/!?]")
_CLOSED_HTML_RE = re.compile(
    r"""<!--(?:-?>|.*?-->)|<(?!!--)[A-Za-z/!?](?:"[^"]*"|'[^']*'|[^'">])*>""", re.S)
# Lines as GitHub splits them. str.splitlines also breaks on form feeds and U+2028.
_MD_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")


def _html_left_open(raw: str) -> str:
    """`raw` from its first comment or tag that does not end, or "". GitHub passes raw HTML
    on as written, so an open one swallows what follows, even past the end of its block."""
    pos = 0
    while start := _HTML_START_RE.search(raw, pos):
        closed = _CLOSED_HTML_RE.match(raw, start.start())
        if not closed:
            return raw[start.start():]
        pos = closed.end()
    return ""


def _top_level_lines(body: str) -> Iterator[tuple[str, bool | None]]:
    """Each line of `body`, with whether a column-0 heading there renders as one:
    True, False (inside a fence or HTML block), or None (this reader cannot tell).
    It stops after the first None.

    A column-0 heading closes every list item, so only a TOP-LEVEL fence or HTML block
    can hide it. A fence run indented 0-1 columns is always top level, and one indented
    4+ never is. One indented 2-3 is either top level or inside a list item, so the
    reader tracks the outermost item only while it is certain about it.
    """
    fence = ""  # the open top-level fence's run
    html_end = None  # the open HTML block's end pattern
    maybe_html = False  # a tag line: may be an HTML block, which ends at a blank line
    item: int | None = 0  # open top-level item's content column; 0 no item; None unknown
    empty_item = False  # the line above is a bare list marker
    raw_html = False  # a line since the last blank one may hold raw HTML
    raw = ""  # what that HTML has left open so far
    para: bool | None = False  # the line above is paragraph text; None unknown
    for line in _MD_LINE_RE.findall(body):
        text = line.rstrip("\r\n").expandtabs(4)
        indent = len(text) - len(text.lstrip(" "))
        if fence:
            closer = _FENCE_CLOSE_RE.match(text)
            if closer and closer.group(1).startswith(fence):
                fence = ""
            yield line, False
            continue
        if html_end:
            raw += text + "\n"
            if html_end.search(text):
                html_end = None
                if _html_left_open(raw):
                    yield line, None
                    return
                raw_html, raw = False, ""
            yield line, False
            continue
        if indent == len(text) or text.startswith(("#", "`", "~")):
            if raw:
                yield line, None
                return
            if indent == len(text) or not maybe_html:  # code in an HTML block is raw HTML
                raw_html = False
        if indent == len(text):  # blank
            if empty_item:  # a blank line right under a bare marker ends its item
                item = None
            para = maybe_html = empty_item = False
            yield line, True
            continue
        empty_item = False
        if raw_html or _NESTED_HTML_RE.match(text):
            raw_html, raw = True, _html_left_open(raw + text + "\n")
        # A nested block's comment or quoted value must end on its line: the `-->` or quote
        # on a later line may be plain text. A tag this long is not worth following.
        cut_off = ("<!--" in raw or raw.count('"') % 2 or raw.count("'") % 2
                   or len(raw) > 2000)
        if item and indent >= item:  # inside the item, so never top level
            if cut_off:
                yield line, None
                return
            para = None
            yield line, True
            continue

        opener = _FENCE_OPEN_RE.match(text)
        html = next((end for start, end in _HTML_TO_END if start.match(text)), None)
        if maybe_html and html and html.search(text):
            html = None  # a one-line comment under a tag line: the tag line's rules hold
        if (opener or html) and item is None and indent >= 2:
            yield line, None
            return
        if maybe_html and (opener or html or text.startswith("#")):
            yield line, None
            return
        if opener:
            fence, item, para = opener.group(1), 0, False
            yield line, False
            continue
        if html:
            if not html.search(text):
                html_end = html
            elif raw:
                yield line, None
                return
            item, para = 0, False
            yield line, False
            continue
        yield line, None if cut_off else True
        if cut_off:
            return

        closes_item = item is not None or indent < 2
        if maybe_html:  # a marker here may be raw HTML
            item = 0 if item == 0 and not _LIST_MARKER_RE.match(text) else None
            para = None
        elif _THEMATIC_BREAK_RE.match(text) or _ATX_HEADING_RE.match(text):
            item, para = 0 if closes_item else None, False
        elif marker := _LIST_MARKER_RE.match(text):
            number, gap = marker.group(1), len(marker.group(2) or "")
            # An empty item, or a number other than 1, cannot interrupt a paragraph.
            # Under an open item the paragraph is the item's, so a sibling always starts.
            interrupts = gap and int(number or 1) == 1
            if closes_item and (item or para is False or interrupts):
                # 5+ spaces after the marker: indented code, one column in
                item = marker.end() + (gap if 1 <= gap < 5 else 1)
                empty_item = not gap
                para = True if gap < 5 and text[item:item + 1].isalpha() else None
            else:
                item = para = None
        elif re.match(r" {0,3}>", text):
            item, para = 0 if closes_item else None, None
        else:  # text: under a paragraph it may continue the item, else it ends the item
            maybe_html = bool(_HTML_LIKE_RE.match(text))
            if item and para and text[:1].isalpha():
                continue
            if item != 0:
                item = 0 if para is False and closes_item else None
            para = None


def hidden_line_starts(body: str) -> set[int]:
    """Start offsets of the lines `_top_level_lines` is sure are in a fence or HTML block."""
    hidden: set[int] = set()
    pos = 0
    for line, visible in _top_level_lines(body):
        if visible is False:
            hidden.add(pos)
        pos += len(line)
    return hidden


def first_unhidden(pattern: re.Pattern[str], body: str, pos: int = 0) -> re.Match[str] | None:
    """The first match of a `^`-anchored heading pattern at or after `pos` that does not
    start on a line known to be inside a fence or HTML block. A line the scanner cannot
    judge counts, so a real heading is never missed.
    """
    hidden = hidden_line_starts(body)
    return next((m for m in pattern.finditer(body, pos) if m.start() not in hidden), None)


def _manual_testing_span(
        body: str, end_re: re.Pattern[str] = _NEXT_SECTION_RE) -> tuple[int, int] | None:
    """`(start, end)` of the section's edit window: the first `_MANUAL_HEADING_RE` line
    outside a fence or HTML block, to the next such `end_re` line (`^## ` by default) or
    EOF. upsert_reviewer_verification passes its own `end_re`;
    strip_manual_testing_section passes `_NEXT_HEADING_RE`.

    A fenced `## rerun` line does not end the span, so the rows after it stay protected
    from fixer edits. None when there is no such heading, and also when
    `_top_level_lines` cannot tell what is fenced: callers then append at the end or
    leave the body alone, so no edit splits a code block. The strip is the exception: it
    falls back to `first_unhidden`. An append after a fence that never closes still lands
    inside that fence.
    """
    start = None
    pos = 0
    for line, visible in _top_level_lines(body):
        if visible is None:
            return None
        if visible and start is None and _MANUAL_HEADING_RE.match(line):
            start = pos
        elif visible and start is not None and end_re.match(line):
            return start, pos
        pos += len(line)
    return None if start is None else (start, len(body))


_GATE_HEADING_RE = re.compile(r"^## Manual Testing")


def _drop_gate_heading_sections(rest: str, snapshot_rest: str) -> str:
    """Drop `## Manual Testing` sections a fixer added after the protected span.

    tests/md_window._manual_section does not end its window at a second
    `^## Manual Testing` line, so a duplicate heading plus a sentinel line would
    read as clearance. When the snapshot's own remainder carries no such
    heading, every one in `rest` is counterfeit and its section (heading down to
    the next other `^## ` line) is removed.
    """
    lines = rest.splitlines(keepends=True)
    if not any(_GATE_HEADING_RE.match(l) for l in lines):
        return rest
    if any(_GATE_HEADING_RE.match(l) for l in snapshot_rest.splitlines()):
        return rest
    kept: list[str] = []
    dropping = False
    for l in lines:
        if _GATE_HEADING_RE.match(l):
            dropping = True
            continue
        if dropping and l.startswith("## "):
            dropping = False
        if not dropping:
            kept.append(l)
    return "".join(kept)


def restore_manual_testing_section(after: str, before: str) -> tuple[str, bool]:
    """Put back the runner-owned `## Manual Testing` section an LLM fixer rewrote.

    `before` is the body snapshot taken just ahead of the fixer; `after` is the live
    body it left. The section is the arming gate's input, so no model edit to it
    survives: the gate window of the returned body equals the snapshot's byte for
    byte. A section the fixer deleted is re-appended.

    When the section was the LAST section of the snapshot, bytes the fixer added
    after it (a 4c evidence line, a `Closes` trailer) sit inside the live window.
    They are moved ABOVE the heading, the same placement upsert_manual_confirmation
    uses, so they survive without becoming gate input. A tail that carries any
    heading-shaped line is dropped instead: relocated, a `##Manual Testing`
    counterfeit would be the first span match on the next round, and a `###` line
    plus sentinel would read as clearance. Any other edit inside the window, and
    any edit-plus-append, is reverted whole. Returns `(body, restored)`.
    """
    b = _manual_testing_span(before)
    if b is None:
        return after, False
    section = before[b[0]:b[1]]
    a = _manual_testing_span(after)
    if a is None:
        return after.rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n", True
    live = after[a[0]:a[1]]
    rest = after[a[1]:]
    clean_rest = _drop_gate_heading_sections(rest, before[b[1]:])
    if live == section and clean_rest == rest:
        return after, False
    rest = clean_rest
    if rest and not section.endswith("\n"):
        # A snapshot that ended without a newline must not glue the next
        # `## ` heading onto the sentinel line (the gate would miss the break).
        rest = "\n" + rest
    if b[1] == len(before) and live.startswith(section):
        tail = live[len(section):]
        if tail.strip() and not (_MANUAL_HEADING_RE.search(tail)
                                 or _NEXT_HEADING_RE.search(tail)):
            head = after[:a[0]].rstrip("\n")
            moved = tail.strip("\n")
            lead = (head + "\n\n" if head else "") + moved + "\n\n"
            return lead + section + rest, True
    return after[:a[0]] + section + rest, True


BACKLOG_REPO = "a-jay85/IBL5-backlog"

# "backlog issue #160", "backlog items #12 and #13", "Backlog #7, #8",
# "backlog: #160", "(backlog) #5", "backlog - #7". A bare `#N`
# autolinks to IBL5's own PR/issue N, so backlog refs must carry the repo prefix.
_BACKLOG_REF_RE = re.compile(
    r"(\bbacklog(?:\s+(?:issues?|items?|entry|entries))?(?:\s*[:)\-\u2013\u2014]\s*|\s+))"
    r"(#\d+(?:(?:\s*,\s*|\s*/\s*|,?\s+(?:and|or)\s+)#\d+)*)",
    re.I,
)


def qualify_backlog_refs(body: str) -> tuple[str, int]:
    """Rewrite bare `#N` refs that follow the word "backlog" to
    `a-jay85/IBL5-backlog#N`. Returns `(new_body, refs_rewritten)`.
    Already-qualified refs (`IBL5-backlog#N`) never match."""
    count = 0

    def _sub(m: re.Match) -> str:
        nonlocal count
        refs, n = re.subn(r"#(\d+)", rf"{BACKLOG_REPO}#\1", m.group(2))
        count += n
        return m.group(1) + refs

    return _BACKLOG_REF_RE.sub(_sub, body or ""), count


# GitHub closing keywords (docs: "Linking a pull request to an issue").
_CLOSE_KW = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"
BACKLOG_CLOSES_START = "<!-- backlog-closes:start -->"
BACKLOG_CLOSES_END = "<!-- backlog-closes:end -->"
_BACKLOG_CLOSES_BLOCK_RE = re.compile(
    re.escape(BACKLOG_CLOSES_START) + r".*?" + re.escape(BACKLOG_CLOSES_END) + r"\n?",
    re.S)


def _closing_ref_re(n: int) -> re.Pattern:
    """Matches a closing keyword + the qualified ref for backlog issue n.
    `(?!\\d)` keeps #1 from matching inside #12."""
    return re.compile(
        rf"\b{_CLOSE_KW}\s*:?\s+({re.escape(BACKLOG_REPO)}#{n})(?!\d)", re.I)


def normalize_backlog_closes(body: str, closes_issues: list[int],
                             refs_issues: list[int]) -> str:
    """Make the PR body close the backlog issues in `closes_issues`: the plan's
    closes-kind bullets plus any `bin/post-plan-now --closes` numbers.

    Both lists empty (no `--closes`, and no plan or no `## Backlog issues`) =>
    body returned unchanged. Otherwise: rebuild the marker block with a
    `Closes a-jay85/IBL5-backlog#N` line for each closes-kind issue the body
    does not already close, and strip any closing keyword in front of a
    refs-kind issue. Idempotent; never writes a bare `#N`.
    """
    body = body or ""
    if not closes_issues and not refs_issues:
        return body
    closes = list(dict.fromkeys(closes_issues))
    closes_set = set(closes)
    refs = [n for n in dict.fromkeys(refs_issues) if n not in closes_set]
    out = _BACKLOG_CLOSES_BLOCK_RE.sub("", body).rstrip("\n")
    for n in refs:
        out = _closing_ref_re(n).sub(r"\1", out)
    missing = [n for n in closes if not _closing_ref_re(n).search(out)]
    if missing:
        lines = "\n".join(f"Closes {BACKLOG_REPO}#{n}" for n in missing)
        out = f"{out}\n\n{BACKLOG_CLOSES_START}\n{lines}\n{BACKLOG_CLOSES_END}"
    return out + "\n"


def backlog_closes_mismatch(expected: list[int], base: str,
                            refs: list[tuple[str, int]]) -> str:
    """One log line comparing the expected closes (plan and `--closes`) with GitHub's
    closingIssuesReferences. GitHub links closing keywords only for PRs whose
    base is the default branch; a stacked PR is linked when GitHub retargets
    it to master after its parent merges, so a non-master base is a SKIP."""
    if base != "master":
        return (f"phase2: backlog-closes self-check SKIP (base={base}; "
                "GitHub links closing keywords after retarget to master)")
    got = {n for repo, n in refs if repo.lower() == BACKLOG_REPO.lower()}
    missing = sorted(set(expected) - got)
    if missing:
        return (f"phase2: WARN backlog-closes MISMATCH: GitHub will not close "
                f"{', '.join(f'{BACKLOG_REPO}#{n}' for n in missing)}")
    return f"phase2: backlog-closes self-check OK ({len(expected)} issue(s) linked)"


def slice_spec_diffs(filtered_diff: str, e2e_spec_modules: list[str]) -> tuple[str, str]:
    """Agent D pre-slice: (spec portion, production portion) of the diff."""
    spec_lines: list[str] = []
    prod_lines: list[str] = []
    keep_spec = keep_prod = False
    mod_re = None
    if e2e_spec_modules:
        mod_re = re.compile(r"ibl5/modules/(" + "|".join(re.escape(m) for m in e2e_spec_modules) + r")/")
    for line in filtered_diff.splitlines(keepends=True):
        if line.startswith("diff --git"):
            keep_spec = bool(re.search(r"ibl5/tests/e2e/.*\.ts", line))
            keep_prod = bool(mod_re and mod_re.search(line))
        if keep_spec:
            spec_lines.append(line)
        if keep_prod:
            prod_lines.append(line)
    return "".join(spec_lines), "".join(prod_lines)


def slice_agent_e_diff(filtered_diff: str) -> str:
    """Agent E pre-slice: shell + workflow + .claude prose sections only."""
    out: list[str] = []
    keep = False
    for line in filtered_diff.splitlines(keepends=True):
        if line.startswith("diff --git"):
            keep = is_agent_e_path(line.split()[-1][2:])
        if keep:
            out.append(line)
    return "".join(out)
