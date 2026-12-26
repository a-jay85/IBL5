"""Phase 1 — plan location + parsing (frontmatter, matrix, critical files, backlog issues).

Deterministic port of post-plan SKILL.md Phase 1, the line-1
frontmatter keys, and the retired post-plan skill Phase 5 text's (ported 2026-10-19) matrix/Critical-Files parsing.
Single source of truth for Critical Files exemption: bin/lib/critical-files.sh
(Python cannot source shell; this module mirrors it and is pinned by test_planfile.py).
"""
from __future__ import annotations

import os
import re
import sys
from typing import Optional

from . import manual_rows
from .classify import BACKLOG_REPO
from .state import PhaseInfo, PlanInfo

# Paren-scoped canonical exempt marker. MUST stay behaviorally identical to
# CF_EXEMPT_PATTERN in bin/lib/critical-files.sh — that shell lib is the single
# source of truth; Python cannot source it, so this is a mirror pinned by
# tests/test_planfile.py::test_lib_sync (behavioral agreement over a shared
# fixture) and ::test_lib_pattern_sync (byte-level). Differences in dialect are
# fine ((?:…) vs (…), \( vs [(]); differences in CLASSIFICATION are the bug.
#
# Exempt iff the annotation contains a PARENTHESIZED group whose contents
# include a canonical token as a WHOLE WORD and — for `conditional` — as the
# opening token only. Two scoping rules (measured on the 259-plan corpus):
#   1. WHOLE WORD: `[^0-9A-Za-z]` boundaries prevent substring matches like
#      `references` (noun) or `referenced` (adjective) from exempting a declared
#      change target. Literal-range boundaries keep this string byte-identical to
#      the shell mirror; POSIX `[[:alnum:]]` is absent from Python `re` and
#      `\b` is not portable across BSD/GNU grep.
#   2. `conditional` MUST BE THE MARKER, not a word in prose. It exempts only
#      when it opens the parenthesized group and is immediately followed by `)`
#      or a separator (—/-/:,;). `(conditional — Phase 4 only)` → EXEMPT;
#      `(conditional Phase 4 only)` → MUST_APPEAR.
# Canonical tokens: reference, read-only, read-only reference, verify,
# verification, template, no-edit, no-change, unchanged, context, conditional.
EXEMPT_RE = re.compile(
    r"\((?:(?:[^)]*[^0-9A-Za-z])?(?:reference|read-?only|verif(?:y|ication)|template|"
    r"no[- ]edit|no[- ]change|unchanged|context)(?:[^0-9A-Za-z][^)]*)?|conditional(?:[ ]*[-–—:;,][^)]*)?[ ]*)\)",
    re.IGNORECASE,
)
_MATRIX_HEADER = re.compile(r"^\s*\|.*Test type", re.IGNORECASE)
_SECURITY_H = re.compile(r"^#+ *Security", re.IGNORECASE)
_REUSE = re.compile(r"Reuse", re.IGNORECASE)
_LEGAL_STOP_CONDITIONS = ("tests-green", "evidence-present")
_EVIDENCE_TOKEN = re.compile(r"^[A-Za-z0-9._/-]+$")


def frontmatter_auto_merge_value(content: str) -> Optional[str]:
    """Raw `auto_merge:` value from the line-1 YAML frontmatter; None when the
    file has no frontmatter or the key is absent. Line-1 frontmatter only (a body
    documenting the syntax can't self-select). Whitespace-stripped, never lowercased,
    so `False` stays `False`. Arming does not read it (ADR-0364).
    """
    lines = content.splitlines()
    if not lines or not re.match(r"^---\s*$", lines[0]):
        return None
    for line in lines[1:]:
        if re.match(r"^---\s*$", line):
            return None
        m = re.match(r"^auto_merge:\s*(.+?)\s*$", line)
        if m:
            return m.group(1).strip()
    return None


def frontmatter_auto_merge_false(content: str) -> bool:
    """Kept for existing callers and tests: True only for the exact value `false`."""
    return frontmatter_auto_merge_value(content) == "false"


def frontmatter_hold_triggers(content: str) -> tuple[str, ...]:
    """Tokens from the `hold_trigger:` key of the line-1 YAML frontmatter.

    Line-1 frontmatter only (a body documenting the syntax can't self-select).
    Absent key returns (). Each token is stripped and lower-cased; an unknown
    token stays as written. Arming does not read them (ADR-0364).
    """
    lines = content.splitlines()
    if not lines or not re.match(r"^---\s*$", lines[0]):
        return ()
    for line in lines[1:]:
        if re.match(r"^---\s*$", line):
            return ()
        m = re.match(r"^hold_trigger:\s*(.+?)\s*$", line)
        if m:
            tokens = (t.strip().lower() for t in m.group(1).split(","))
            return tuple(t for t in tokens if t)
    return ()


def frontmatter_golden_change(content: str) -> str:
    """The line-1 frontmatter `golden_change:` reason, or "" when absent or empty.

    Whitespace-stripped, with one matching pair of surrounding quotes removed. A body
    line never counts. Post-plan copies the reason into the PR body's `Golden-change:` line.
    """
    lines = content.splitlines()
    if not lines or not re.match(r"^---\s*$", lines[0]):
        return ""
    for line in lines[1:]:
        if re.match(r"^---\s*$", line):
            return ""
        m = re.match(r"^golden_change:\s*(.+?)\s*$", line)
        if m:
            val = m.group(1).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1].strip()
            return val
    return ""


# The Meta checks Golden-change guard (`pr_golden_reason_hold` in bin/lib/pr-armable.sh)
# rejects a shorter reason. Bash cannot import this, so
# tests/test_findings_and_golden_line.py runs the guard at both sides of the limit.
GOLDEN_REASON_MIN_CHARS = 10
_YAML_BLOCK_MARKER_RE = re.compile(r"[|>][-+0-9]*(?:\s+#.*)?")


def golden_reason_usable(reason: str) -> bool:
    """True when `reason` can stand as the PR body's `Golden-change:` reason.

    False for a value under GOLDEN_REASON_MIN_CHARS, and for a bare YAML block marker
    (`>`, `|-`): this reader takes one line, so the block's text below it is never read.
    """
    text = (reason or "").strip()
    return len(text) >= GOLDEN_REASON_MIN_CHARS and not _YAML_BLOCK_MARKER_RE.fullmatch(text)


# Older and queued plans declare a golden change through a `hold_trigger:` token. New plans
# use `golden_change:`. This reader feeds the PR body's `Golden-change:` line only.
LEGACY_GOLDEN_TOKENS = ("golden-snapshot", "golden-new", "trace-pinned")


def legacy_golden_token(content: str) -> str:
    """The first LEGACY_GOLDEN_TOKENS entry named by line-1 `hold_trigger:`, else ""."""
    lines = content.splitlines()
    if not lines or not re.match(r"^---\s*$", lines[0]):
        return ""
    for line in lines[1:]:
        if re.match(r"^---\s*$", line):
            return ""
        m = re.match(r"^hold_trigger:\s*(.+?)\s*$", line)
        if m:
            tokens = {t.strip().lower() for t in m.group(1).split(",")}
            for token in LEGACY_GOLDEN_TOKENS:
                if token in tokens:
                    return token
            return ""
    return ""


def frontmatter_autonomy_contract(content: str) -> tuple[str, list[str], str]:
    """(stop_condition, evidence_tokens, error) from line-1 YAML frontmatter only
    (a body documenting the syntax can't self-select).

    error == "" means well-formed OR entirely absent. Mirror of the shell single
    source of truth, bin/lib/plan-autonomy-contract, including its bash
    IFS=',' splitting (one trailing comma tolerated, any other empty token
    rejected) and its `..`-anywhere rejection. Accept/reject parity is pinned by
    tests/test_planfile.py::test_contract_lib_sync and
    test_contract_token_grammar_sweep. Semantic parity of the UNMET-CONTRACT
    lines against the post-plan Phase 5.0d block is pinned by the "Phase 5.0d
    TWO-WAY AGREEMENT" section of bin/test-postplan-arm-conditions. Change the
    shell lib first, then this mirror, and run both.
    """
    lines = content.splitlines()
    if not lines or not re.match(r"^---\s*$", lines[0]):
        return ("", [], "")
    sc_raw = None   # None = absent, "" = present-but-empty, other = value
    ev_raw = None   # None = absent, "" = present-but-empty, other = value
    for line in lines[1:]:
        if re.match(r"^---\s*$", line):
            break
        m = re.match(r"^stop_condition:\s*(.*?)\s*$", line)
        if m and sc_raw is None:
            sc_raw = m.group(1)
        m = re.match(r"^evidence:\s*(.*?)\s*$", line)
        if m and ev_raw is None:
            ev_raw = m.group(1)
    # both absent → well-formed absence
    if sc_raw is None and ev_raw is None:
        return ("", [], "")
    # exactly one present (including present-but-empty) → unit error
    if (sc_raw is None) != (ev_raw is None):
        return ("", [], "stop_condition:/evidence: — the two fields are a unit")
    # normalise: remove all whitespace
    sc_norm = re.sub(r"\s", "", sc_raw)
    ev_norm = re.sub(r"\s", "", ev_raw)
    # validate stop_condition enum
    if sc_norm not in _LEGAL_STOP_CONDITIONS:
        return ("", [], f"stop_condition: '{sc_norm}' is not a legal value")
    # split evidence on comma the way bash IFS=',' does: one trailing empty
    # field is dropped ("a," is fine); any other empty field is rejected
    if not ev_norm:
        return ("", [], "evidence: is empty")
    tokens = ev_norm.split(",")
    if tokens[-1] == "":
        tokens.pop()
    if not tokens or any(t == "" for t in tokens):
        return ("", [], "evidence: is empty")
    # validate each token
    for t in tokens:
        if t.startswith("/") or t.startswith("-"):
            return ("", [], f"evidence: token '{t}' is not a repo-relative path")
        if ".." in t:
            return ("", [], f"evidence: token '{t}' is not a repo-relative path")
        if not _EVIDENCE_TOKEN.match(t):
            return ("", [], f"evidence: token '{t}' is not a repo-relative path")
    return (sc_norm, tokens, "")


def _section(content: str, heading_re: str) -> str:
    m = re.search(rf"(^#+ *{heading_re}.*?$)(.*?)(?=^#+ |\Z)", content, re.M | re.S | re.I)
    return (m.group(2).strip() if m else "")


def _is_test_path(tok: str) -> bool:
    """True when `tok` looks like a file path rather than a shell command token.

    Observed phantom shapes this rejects:
      - `npm test && npm run build` (shell metacharacter &)
      - `pytest -q tools/... ; echo ok` (shell metacharacter ; and leading flag -)
      - `$TEST_CMD tests/foo` (shell variable $)
      - `@playwright/test` (scoped npm package name; no repo path starts with @)
      - `https://evil.test/x` (URL)
    """
    if not tok or tok != tok.strip() or re.search(r"\s", tok):
        return False
    if re.search(r"[&|;><$\\]", tok) or "://" in tok:
        return False
    if tok[0] in ("-", "'", '"', "$", "@"):
        return False
    if "/" not in tok:
        return False
    return True


_NO_CHANGE_MARKER = r"\(no-change\)"
_RUN_ONLY_MARKER = r"\(run-only\)"


# A WHOLE cell that is a planning Test-type label. Measured on the 1144-file
# ~/claude-plans corpus on 2026-10-01: every real Test-type cell is the bare label
# or the label followed by one of `(…)`, `+ / , & — –`, `-analogue`, or
# ` DB-integration`; prose cells that merely start with the word (`E2E failures …`)
# and CLI rows whose command or description contains `e2e` / `phpunit` do not match.
# Header-independent on purpose: a `| Type |` header and a cell shifted by `\|\|`
# both still carry the label as a whole cell (see tests/test_planfile_type_cell.py).
_TEST_TYPE_LABEL = re.compile(
    r"^(?:PHPUnit|API.?test|E2E|Visual.?regression)"
    r"(?:$|\s*\(|\s*[+/,&—–]|-analogue|\s+DB-integration)",
    re.IGNORECASE)


def _norm_cell(cell: str) -> str:
    """Cell text with surrounding whitespace, bold/code/underscore markup stripped."""
    return cell.strip().strip("*`_").strip()


def _has_planning_type_cell(cells: list[str]) -> bool:
    """True when some WHOLE cell is a PHPUnit / API-test / E2E / Visual-regression label."""
    return any(_TEST_TYPE_LABEL.match(_norm_cell(c)) for c in cells)


_TRULY_MANUAL_CELL = re.compile(r"truly.?manual", re.IGNORECASE)
# Header cells that open a table whose rows may declare a Test type. "what to
# verify" is the house matrix (bin/check-plan's GATEP_MATRIX); "test type" keeps
# the legacy `| Behavior | Test type | Test |` matrices the harness still reads.
_MANUAL_TABLE_HEADERS = frozenset({"what to verify", "test type"})  # fence-aware: parse_matrix reads the _strip_fenced output

# A backticked token that names a test file or test method. Matched per CELL, so
# a description cell's bare method name (`testFoo`) or command never hides the
# location cell's path.
_TEST_TOKEN_RE = re.compile(r"`([^`]*(?:test|spec|Test)[^`]*)`")


def _first_test_path(cell: str) -> str | None:
    """The first backticked test-ish token in `cell` that passes `_is_test_path`.

    Every token in the cell is tried, so `testFoo` followed by
    `tests/Foo/BarTest.php` in one cell yields the path.
    """
    for m in _TEST_TOKEN_RE.finditer(cell):
        if _is_test_path(m.group(1)):
            return m.group(1)
    return None


def _has_truly_manual_cell(cells: list[str]) -> bool:
    """True when some WHOLE cell is a Truly-manual label (bin/check-plan gate [Q]'s
    MC_TYPE rule). A cell that merely mentions the words never counts."""
    return any(_TRULY_MANUAL_CELL.fullmatch(_norm_cell(c)) for c in cells)


def _planned_token(cells: list[str]) -> str | None:
    """The row's planned test token, or None when the row plans nothing.

    Single source of truth for "this matrix row plans a test": parse_matrix,
    parse_no_change_test_paths and parse_run_only_test_paths must agree on it, or
    a token could be exempted by one parser and planned by another.

    The Test type is read from a WHOLE cell (`_has_planning_type_cell`), never
    from the joined row. The old whole-row `\\bE2E\\b` search planned
    `/tmp/bug-pipeline-test-env.sh` from a CLI-executable row whose command ended
    in `bin/test-bug-pipeline-e2e` (bug-pipeline-e2e-guard-tests row 10), and the
    phantom path blocked arming via Phase 5.0 condition (3).

    The path is read cell by cell, rightmost first, so the location cell wins
    over a description cell. In each cell every backticked test-ish token is
    tried. The row plans a test when ANY cell holds a token passing
    `_is_test_path`. Gating on the joined row's FIRST token planned nothing for
    a row whose description cited `testFoo` (no `/`) or a command ahead of the
    location cell's `tests/Foo/BarTest.php`, so a test the diff never wrote
    raised no MISSING (backlog#1501).
    """
    if not _has_planning_type_cell(cells):
        return None
    for cell in reversed(cells):
        tok = _first_test_path(cell)
        if tok is not None:
            return tok
    return None


def _is_visual_regression_row(cells: list[str]) -> bool:
    """True only when a WHOLE cell reads Visual-regression (bold allowed).

    A PHPUnit row whose description mentions "visual regression" has no such cell,
    so the `(no-change)` marker is ignored there; conformance then holds as before.
    """
    return any(re.fullmatch(r"visual.?regression", c.strip().strip("*").strip(), re.I)
               for c in cells)


def parse_no_change_test_paths(content: str) -> list[str]:
    """Planned tokens whose EVERY unfenced planning row is a Visual-regression row
    carrying `(no-change)` immediately after the token's closing backtick.

    A token also planned by any unmarked row (any type) is NOT returned: the
    unannotated row wins, so a plan cannot dodge a real MISSING by relabelling one
    of two rows. Fenced rows are stripped before matching (same _strip_fenced walk
    as parse_matrix), so an illustrative marker in a fixture block exempts nothing.
    """
    marked: list[str] = []
    unmarked: set[str] = set()
    for line in _strip_fenced(content):
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        row = " | ".join(cells)
        p = _planned_token(cells)
        if p is None:
            continue
        has_marker = re.search(r"`" + re.escape(p) + r"`\s*" + _NO_CHANGE_MARKER, row, re.I)
        if has_marker and _is_visual_regression_row(cells):
            if p not in marked:
                marked.append(p)
        else:
            unmarked.add(p)
    return [p for p in marked if p not in unmarked]


def parse_run_only_test_paths(content: str) -> list[str]:
    """Planned tokens whose EVERY unfenced planning row carries `(run-only)`
    immediately after the token's closing backtick (any planning row type).

    A `(run-only)` row plans to RUN an existing test file, never to write it, so
    an absent diff entry is the pass condition. The marker exempts only the
    `MISSING:` item for that token; MISSING-FILE and MISSING-METHOD are untouched.
    A token also planned by any unmarked row is NOT returned: the unannotated row
    wins. A Visual-regression row marked `(no-change)` on the same token is
    neutral, so a token whose rows mix the two markers is still exempt. Fenced
    rows are stripped (same _strip_fenced walk as parse_matrix).
    """
    marked: list[str] = []
    unmarked: set[str] = set()
    for line in _strip_fenced(content):
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        row = " | ".join(cells)
        p = _planned_token(cells)
        if p is None:
            continue
        tok = r"`" + re.escape(p) + r"`\s*"
        if re.search(tok + _RUN_ONLY_MARKER, row, re.I):
            if p not in marked:
                marked.append(p)
        elif re.search(tok + _NO_CHANGE_MARKER, row, re.I) and _is_visual_regression_row(cells):
            continue  # neutral: the (no-change) parser owns this row
        else:
            unmarked.add(p)
    return [p for p in marked if p not in unmarked]


# Reference-only markers: EXEMPT_RE minus `conditional`. A conditional Critical
# File may be edited, so it can exempt MISSING-FILE but never a planned test token.
_REF_ONLY_CF_RE = re.compile(
    r"\((?:[^)]*[^0-9A-Za-z])?(?:reference|read-?only|verif(?:y|ication)|template|"
    r"no[- ]edit|no[- ]change|unchanged|context)(?:[^0-9A-Za-z][^)]*)?\)",
    re.IGNORECASE,
)
# "This file is not edited" phrases an `## Out of Scope` line may use.
_REF_NO_EDIT_RE = re.compile(
    r"gets?\s+no\s+edits?|\bno\s+edits?\b|\b(?:not|never)\s+(?:be\s+)?(?:edited|modified|touched|changed)\b"
    r"|\bun-?edited\b|\bunchanged\b|\buntouched\b|\bbyte-identical\b|\bstays?\s+(?:as\s+is|the\s+same)\b"
    r"|\bno\s+changes?\b",
    re.IGNORECASE,
)
# Edit verbs that veto an exemption when they share a line with the cited path,
# checked AFTER the no-edit phrases are cut from the line (the bin/check-plan gate
# [RO] check 7a subtraction trick, so "unchanged" cannot trip "chang").
_REF_EDIT_VERB_RE = re.compile(
    r"\b(?:add(?:s|ed|ing)?|edit(?:s|ed|ing)?|modif(?:y|ies|ied|ying)|chang(?:e|es|ed|ing)"
    r"|creat(?:e|es|ed|ing)|writ(?:e|es|ing)|written|rewrit(?:e|es|ten|ing)|updat(?:e|es|ed|ing)"
    r"|remov(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|renam(?:e|es|ed|ing)|mov(?:e|es|ed|ing)"
    r"|extend(?:s|ed|ing)?|introduc(?:e|es|ed|ing)|touch(?:es|ed|ing)?|bump(?:s|ed|ing)?"
    r"|append(?:s|ed|ing)?|insert(?:s|ed|ing)?|replac(?:e|es|ed|ing)|regenerat(?:e|es|ed|ing)"
    r"|fix(?:es|ed|ing)?)\b",
    re.IGNORECASE,
)
# Creation cues on a matrix row (the staleness-guard cue set, case-sensitive on purpose:
# prose "the new testMatch entry" is not a cue, `— NEW` / `Create` / `Write` are).
_REF_CREATION_CUE_RE = re.compile(r"\bNEW\b|\bCreate[sd]?\b|\bWrites?\b|\bnew file\b|\bmoved from\b|→")


def parse_reference_only_test_paths(content: str) -> tuple[dict[str, str], dict[str, str]]:
    """(exempt, refused): planned tokens the plan itself declares reference-only.

    exempt maps token -> reason; refused maps token -> reason for a token that had a
    signal but failed a veto. A token with no signal appears in neither. Signals:
      S1  a `## Critical Files` bullet for the SAME path whose annotation matches
          _REF_ONLY_CF_RE (already trusted by conformance for MISSING-FILE).
      S2  an unfenced `## Out of Scope` line citing the path in backticks that matches
          _REF_NO_EDIT_RE (an edit verb left on a citing line is V4).
    Vetoes, each recorded in `refused`:
      V1  any `## Critical Files` entry for the same path with exempt == False.
      V2  any `## Phase N` / `## Step N` body line citing the path (a `:L` suffix is
          stripped) that carries an edit verb after the no-edit phrases are cut.
      V3  any planning row for the token whose cells carry a creation cue.
      V4  an `## Out of Scope` line citing the path with an edit verb.
    Rows marked `(run-only)` after the token, or Visual-regression rows marked
    `(no-change)`, are neutral: their parsers own them. Fenced content never counts.
    An `env (N):` cell prefix is NOT a signal on its own.
    """
    exempt: dict[str, str] = {}
    refused: dict[str, str] = {}
    lines = _strip_fenced(content)

    candidates: list[str] = []
    cued: set[str] = set()
    for line in lines:
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        row = " | ".join(cells)
        p = _planned_token(cells)
        if p is None:
            continue
        tok = r"`" + re.escape(p) + r"`\s*"
        if re.search(tok + _RUN_ONLY_MARKER, row, re.I):
            continue  # neutral: the (run-only) parser owns this row
        if re.search(tok + _NO_CHANGE_MARKER, row, re.I) and _is_visual_regression_row(cells):
            continue  # neutral: the (no-change) parser owns this row
        if p not in candidates:
            candidates.append(p)
        if any(_REF_CREATION_CUE_RE.search(c) for c in cells):
            cued.add(p)

    cf_by_path: dict[str, list[tuple[str, bool]]] = {}
    for path, annotation, is_exempt in parse_critical_files(content):
        cf_by_path.setdefault(path, []).append((annotation, is_exempt))

    oos_lines: list[str] = []
    in_oos = False
    for line in lines:
        if re.match(r"^#+ *Out of Scope", line, re.I):
            in_oos = True
            continue
        if re.match(r"^#+ ", line):
            in_oos = False
            continue
        if in_oos:
            oos_lines.append(line)
    phase_lines: list[str] = []
    in_phase = False
    for line in lines:
        if _PHASE_HEADING_RE.match(line):
            in_phase = True
            continue
        if re.match(r"^## ", line):
            in_phase = False
            continue
        if in_phase:
            phase_lines.append(line)

    def _cites(line: str, p: str) -> bool:
        return bool(re.search(r"`" + re.escape(p) + r"(?::L?\d+(?:-L?\d+)?)?`", line))

    def _edit_verb_after_cut(line: str) -> bool:
        return bool(_REF_EDIT_VERB_RE.search(_REF_NO_EDIT_RE.sub(" ", line)))

    for p in candidates:
        entries = cf_by_path.get(p, [])
        s1 = any(_REF_ONLY_CF_RE.search(a) for a, _ in entries)
        v1 = any(not ex for _, ex in entries)
        # S2 fires on the no-edit phrase alone; an edit verb left on the same line (or
        # another Out of Scope line) is V4, so a deferral is recorded as refused.
        s2 = any(_cites(l, p) and _REF_NO_EDIT_RE.search(l) for l in oos_lines)
        v4 = any(_cites(l, p) and _edit_verb_after_cut(l) for l in oos_lines)
        if not (s1 or s2):
            continue
        if p in cued:
            refused[p] = "a planning row carries a creation cue"
            continue
        if v1:
            refused[p] = "a Critical Files entry for this path has no reference marker"
            continue
        v2_line = next((l for l in phase_lines if _cites(l, p) and _edit_verb_after_cut(l)), None)
        if v2_line is not None:
            refused[p] = f"a phase body line cites it with an edit verb: {v2_line.strip()[:80]}"
            continue
        if v4:
            refused[p] = "an Out of Scope line cites it with an edit verb"
            continue
        exempt[p] = (
            "Critical Files reference marker" if s1 and not s2
            else "Out of Scope no-edit line" if s2 and not s1
            else "Critical Files reference marker and Out of Scope no-edit line"
        )
    return exempt, refused


def parse_matrix(
    content: str,
) -> tuple[list[str], list[manual_rows.ManualRow], list[manual_rows.ManualRow]]:
    """Returns (planned_test_paths, truly_manual_rows, post_merge_rows) from the matrix.

    A Truly-manual row whose cells carry `post-merge: <reason>` goes to
    post_merge_rows instead of truly_manual_rows (bin/check-plan gate [PM]).

    Planned tests: rows whose Test type is PHPUnit / API-test / E2E / Visual-regression;
    path taken from the row's backticked file token.
    The type is matched as a whole cell (see _planned_token), so a CLI-executable row
    that merely mentions e2e or phpunit plans nothing.
    Truly-manual rows are returned as ManualRow objects (typed, with noise columns
    stripped) rather than raw pipe-delimited strings.

    Fenced code blocks are skipped (_strip_fenced, defined below — same width-aware
    machine parse_critical_files uses). A plan that *documents* the matrix format —
    a `| 1 | thing works | PHPUnit | post-impl | `tests/X.php` |` scaffold inside a
    ```bash fixture block — otherwise reads as a real declaration, and the phantom
    path then blocks arming forever via condition (3) since no diff can ever contain
    it. Measured on the 260-plan corpus: 3 plans lose a planned path and 2 lose
    truly-manual rows, every one of them fenced illustrative content (`do X`,
    `tests/X.php`, a backslash-escaped heredoc row); no real matrix row is dropped.
    Known fail-open, inherited from parse_critical_files (and accepted there — see
    bin/lib/critical-files.sh's note at cf_fence_unbalanced): an UNCLOSED fence
    swallows the rest of the file, so planned==[] and conformance holds nothing.
    bin/check-plan gate [F] rejects that, but at PLAN-AUTHORING time only ("only
    ever sees newly-authored plans"), so a legacy plan predating the gate can still
    reach Phase 5.0 and silently skip its own conformance check. Live exposure today
    is zero: 1 of 260 corpus plans is unbalanced (sonnet-recipe-completeness-lint)
    and it already shipped. Making the harness report unbalanced-fence as
    INDETERMINATE rather than empty changes a Phase 5.0 contract, so it is filed as
    backlog, not fixed here.

    A manual row needs a WHOLE Truly-manual cell inside a typed table (a
    What-to-verify or `Test type` header), backlog#1490. The old whole-row
    search read 28 of 128 corpus rows as manual: 17 sat in prose tables and
    11 were CLI-executable matrix rows that only mentioned the words.
    """
    planned: list[str] = []
    manual: list[manual_rows.ManualRow] = []
    post_merge: list[manual_rows.ManualRow] = []
    in_matrix = False  # inside a `What to verify` table, as bin/check-plan's GATEP_MATRIX
    in_typed_table = False  # What-to-verify OR a whole `Test type` header cell
    for line in _strip_fenced(content):
        if not line.strip().startswith("|"):
            in_matrix = False
            in_typed_table = False
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if any(_norm_cell(c).lower() == "what to verify" for c in cells):  # fence-aware: parse_matrix reads the _strip_fenced output
            in_matrix = True
        if any(_norm_cell(c).lower() in _MANUAL_TABLE_HEADERS for c in cells):
            in_typed_table = True
        if in_typed_table and _has_truly_manual_cell(cells):
            mrow = manual_rows.row_from_cells(
                cells, len(manual) + len(post_merge) + 1, in_matrix=in_matrix)
            (post_merge if mrow.post_merge_reason else manual).append(mrow)
        p = _planned_token(cells)
        if p is not None and p not in planned:
            planned.append(p)
    return planned, manual, post_merge


_AM_HEAD_RE = re.compile(r"^## After merge")
_AM_ROW_RE = re.compile(
    r"^- (?:\[ \] )?\*\*Row (?P<num>[0-9]+)\*\*\s*(?:\[(?P<tag>[^\]]*)\](?!\())?\s*(?:—\s*)?(?P<text>.*)$")


# The bash row filter, `^- (\[ \] )?\*\*Row` in pmr_rows. Canonical rows match _AM_ROW_RE first.
_AM_LOOSE_ROW_RE = re.compile(r"^- (?:\[ \] )?")
_AM_LOOSE_ROW_HEAD = re.compile(r"^- (?:\[ \] )?\*\*Row")
_AM_FENCE_RE =re.compile(r"^\s*(```|~~~)")
_AM_END_ANCHOR = "<!-- after-merge:end -->"


def _strip_fenced_after_merge(content: str) -> list[str]:
    """Lines outside fenced blocks, by the same walk as pmr_strip_fences in
    bin/lib/post-merge-rows.sh, so this parser and the bash one agree on what is a row.
    A fence opens on a backtick or tilde run of 3+; it closes only on a run of the same
    character, at least as long, with nothing after it. `>` lines get no special case.
    The shared _strip_fenced stays as it is: it mirrors cf_section() for other parsers."""
    out: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for line in content.splitlines():
        if _AM_FENCE_RE.match(line):
            s = line.lstrip()
            c = s[0]
            n = len(s) - len(s.lstrip(c))
            if not in_fence:
                in_fence, fence_char, fence_len = True, c, n
            elif c == fence_char and n >= fence_len and not s[n:].strip():
                in_fence = False
            continue
        if not in_fence:
            out.append(line)
    return out


def parse_after_merge_section(content: str) -> list[manual_rows.ManualRow]:
    """Rows of the plan's own `## After merge` section (ADR-0198 grammar). Fenced blocks are
    skipped by _strip_fenced_after_merge; the section ends at the next `## ` heading or at
    `<!-- after-merge:end -->`, as pmr_rows does. A leading `[text](url)` link is text.

    Section bounds copy pmr_rows' `sed -n '/^## After merge/,/^## /p'` then its awk cut:
    the `## ` line that closes a section never opens a new one (sed checks the next start
    from the line after), and the first end anchor inside a section ends the whole scan."""
    rows: list[manual_rows.ManualRow] = []
    inside = False
    for line in _strip_fenced_after_merge(content):
        if line.startswith("## "):
            was_inside = inside
            inside = not was_inside and bool(_AM_HEAD_RE.match(line))
            if (was_inside or inside) and _AM_END_ANCHOR in line:
                break
            continue
        if inside and _AM_END_ANCHOR in line:
            break
        m = _AM_ROW_RE.match(line.rstrip()) if inside else None
        if m:
            rows.append(manual_rows.ManualRow(
                number=m["num"], text=m["text"].strip(), raw=line.rstrip(),
                post_merge_reason="plan After merge section", tag=(m["tag"] or "").strip()))
        elif inside and _AM_LOOSE_ROW_HEAD.match(line):
            # pmr_rows takes any `- **Row...` line and pmr_parse_row reads a non-canonical
            # one as a manual row with the whole line as text. Keep it so the PR body lists it.
            rows.append(manual_rows.ManualRow(
                number="?", text=_AM_LOOSE_ROW_RE.sub("", line.rstrip(), count=1).strip(),
                raw=line.rstrip(), post_merge_reason="plan After merge section", tag=""))
    return rows


_EXECUTABLE_TYPE = re.compile(
    r"\b(PHPUnit|API.?test|E2E|Visual.?regression|CLI.?executable)\b", re.IGNORECASE)
_TABLE_SEP = re.compile(r"^\s*\|[\s:|-]+\|?\s*$")


def count_executable_matrix_rows(content: str) -> int | None:
    """Count Verification Matrix rows that name an executable test type.

    Scoped to the table rows that follow a `_MATRIX_HEADER` line, outside fenced
    blocks (`_strip_fenced`), so a Critical Files table naming PHPUnit or a fenced
    illustrative matrix never counts; parse_matrix's whole-plan scan cannot tell
    these apart. Within a matrix row the match is WHOLE-ROW, never the Test type
    cell alone: the 2026-09-29 corpus has matrices with shifted columns (the type
    in the What cell) and non-taxonomy types (`Automated` on a PHPUnit-suite row),
    and a cell-scoped match would write the static claim over real executable rows.
    Whole-row errs toward counting, which keeps the covered-by sentinel.
    Visual-regression counts as executable so the static wording is never written
    over a screenshot-diff row. Returns None when no unfenced matrix header exists,
    so a caller cannot mistake "no matrix" for "zero rows".
    """
    count = 0
    seen_header = False
    in_matrix = False
    for line in _strip_fenced(content):
        if not line.strip().startswith("|"):
            in_matrix = False
            continue
        if _MATRIX_HEADER.match(line):
            seen_header = in_matrix = True
            continue
        if not in_matrix or _TABLE_SEP.match(line):
            continue
        if _EXECUTABLE_TYPE.search(line):
            count += 1
    return count if seen_header else None


def _strip_fenced(content: str) -> list[str]:
    """Lines outside fenced code blocks — literal port of cf_section()'s awk state
    machine in bin/lib/critical-files.sh. Width-aware: per CommonMark a closing fence
    must be at least as long as the opening one, so this repo's 4-backtick outer block
    wrapping 3-backtick inner ones does not toggle parity once and silently swallow the
    whole section.

    Fences inside a `>` blockquote get a SEPARATE, confined state: quote markers are
    stripped before the backtick run is counted, and any line that does not continue
    the quote (a blank line ends it in CommonMark) drops that state, so an unclosed
    quoted fence cannot swallow the rest of the file. Sharing state with in_fence
    would fail open. Inert at every current consumer — parse_matrix, parse_critical_files
    and parse_required_test_methods all match `^`-anchored shapes a `>`-prefixed line
    can never satisfy — so this is class consistency with the shell mirror, not a fix
    for a live miscount.
    """
    out: list[str] = []
    in_fence = False
    fence_len = 0
    bq_fence = False
    bq_fence_len = 0
    for line in content.splitlines():
        stripped = line.lstrip()
        is_bq = stripped.startswith(">")
        if not is_bq:
            bq_fence = False
            bq_fence_len = 0
        if is_bq and not in_fence:
            body = re.sub(r"^(\s*>)+\s*", "", stripped)
            n = 0
            while n < len(body) and body[n] == "`":
                n += 1
            if n >= 3:
                if not bq_fence:
                    bq_fence = True
                    bq_fence_len = n
                    continue
                if n >= bq_fence_len:
                    bq_fence = False
                    bq_fence_len = 0
                    continue
            if bq_fence:
                continue
        else:
            n = 0
            while n < len(stripped) and stripped[n] == "`":
                n += 1
            if n >= 3:
                if not in_fence:
                    in_fence = True
                    fence_len = n
                    continue
                if n >= fence_len:
                    in_fence = False
                    continue
        if in_fence:
            continue
        out.append(line)
    return out


# Regex that strips a leading absolute prefix up to the repo or worktree root.
# Matches /<anything>/IBL5/ or /<anything>/IBL5-worktrees/<slug>/ and removes
# everything up to and including that root. Case-sensitive: IBL5 is always caps.
# Used in parse_critical_files to normalise absolute paths from in-flight plans.
_ABS_PREFIX_RE = re.compile(r"^.*/IBL5(?:-worktrees/[^/]+)?/")


def _normalise_cf_path(path: str) -> str:
    """Strip an absolute /…/IBL5/… or /…/IBL5-worktrees/<slug>/… prefix.

    Plans already in flight may carry absolute paths authored before
    bin/check-plan gate [F] enforced repo-relative form. Normalise them so
    Phase 5.0 conformance matching still works. Relative paths are returned
    unchanged.
    """
    if not path.startswith("/"):
        return path
    m = _ABS_PREFIX_RE.match(path)
    if m:
        return path[m.end():]
    return path


def parse_critical_files(content: str, keep_code=None) -> list[tuple]:
    """[(path, annotation, exempt)] from `## Critical Files` — the Phase 5.0 awk port:
    primary backticked path per bullet; exempt iff the annotation (backticks stripped)
    contains a parenthesized group holding a canonical marker. Fenced code blocks are
    skipped (width-aware fence state machine, see _strip_fenced). Single source of
    truth for the exemption rule: bin/lib/critical-files.sh.

    Absolute paths of the form /…/IBL5/… or /…/IBL5-worktrees/<slug>/… are
    normalised to repo-relative form so in-flight plans authored before gate [F]
    enforced relative paths still match `git diff --name-only` output.

    `keep_code` is a compiled pattern. A backticked span after the path that it matches
    keeps its text in the annotation, without the backticks. `exempt` never reads it."""
    lines = _strip_fenced(content)
    in_section = False
    out: list[tuple] = []
    for line in lines:
        if re.match(r"^##\s*Critical Files", line):
            in_section = True
            continue
        if re.match(r"^## ", line):
            in_section = False
            continue
        if not in_section:
            continue
        if not re.match(r"^\s*-\s*`", line):
            continue
        pm = re.search(r"`([^`]+)`", line)
        if not pm:
            continue
        path = _normalise_cf_path(pm.group(1))
        rest = re.sub(r"`[^`]*`", "", line)
        exempt = bool(EXEMPT_RE.search(rest))
        if keep_code:
            rest = re.sub(r"`([^`]*)`",
                          lambda m: m.group(1) if keep_code.search(m.group(1)) else "",
                          line[:pm.start()] + line[pm.end():])
        out.append((path, rest.strip(" -—"), exempt))
    return out


_BACKLOG_LINE_RE = re.compile(
    rf"^\s*[-*]\s+(closes|refs)\s+{re.escape(BACKLOG_REPO)}#(\d+)\b", re.I)


_NO_ADR_RE = re.compile(r"^[ \t]*<!--\s*no-adr:.*?-->", re.DOTALL | re.M)


def parse_backlog_issues(content: str) -> list[tuple]:
    """[(kind, number)] from backlog bullets anywhere in the plan. kind is "closes" or "refs".

    Scans the whole plan, not only `## Backlog issues`, so a closes bullet in a
    bookkeeping-only phase body still reaches the PR body. Only lines matching
    _BACKLOG_LINE_RE count: a bullet naming the full a-jay85/IBL5-backlog path.
    Fenced blocks are stripped first so a grammar example inside a fence never
    yields a phantom close. Bullets that do not match the grammar are skipped
    silently; bin/check-plan rejects them at plan time. Deduped by number in
    first-seen order; when one number appears as both kinds, "closes" wins.
    """
    kinds: dict[int, str] = {}
    for line in _strip_fenced(content):
        m = _BACKLOG_LINE_RE.match(line)
        if not m:
            continue
        kind, num = m.group(1).lower(), int(m.group(2))
        if kinds.get(num) != "closes":
            kinds[num] = kind
    return [(k, n) for n, k in kinds.items()]


_PHASE_HEADING_RE = re.compile(r"^##\s+(?:Phase|Step)\s*(\d+)(?!\.\d)\b\s*[:.\-—–]?\s*(.*)$")
# All-S tier marker = bookkeeping-only phase (close a backlog issue, bump a doc date).
_BOOKKEEPING_MARKER_RE = re.compile(r"\[phases:\s*S(\s*/\s*S)*\s*\]")
_EXAMPLE_SUFFIX_RE = re.compile(r"^\s*\(example\)")
# The two placeholder shapes the architect contract mandates for a not-yet-numbered
# file (`.claude/skills/plan/_architect-contract.md` "Number placeholders"). They carry
# ` (example)` for the staleness guard, yet they ARE the phase's deliverable, so they
# alone survive the (example) skip below. Token side is the exact uppercase literal
# (`NNN`/`NNNN` for a migration, `NNNN` for an ADR); `nnn`, `N{5}` and any other
# directory are not placeholders and stay skipped like every other (example) token.
# A migration placeholder may end `.sql` or `.php` (a PHP migration driver, as in
# `ibl5/migrations/171_restore_2004_suns_heat_boxscore.php`); every other suffix stays skipped.
_PLACEHOLDER_TOKEN_RE = re.compile(
    r"^(?:ibl5/migrations/N{3,4}_[^/\s]+\.(?:sql|php)|ibl5/docs/decisions/NNNN-[^/\s]+\.md)$")
_LINE_SUFFIX_RE = re.compile(r"(?::|#)L?\d+(?:-L?\d+)?$")
NO_DIFF_MIN_REASON = 15
_NO_DIFF_MARKER_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*No diff:\*\*[ \t]*(.*?)\s*$")


def _phase_evidence_paths(body: str) -> list[str]:
    """Backticked tokens in a phase body that look like repo paths, deduped, first-seen order.

    A token followed by ` (example)` is an intentionally-absent path (staleness-guard idiom)
    and is skipped, except a contract number placeholder (`_PLACEHOLDER_TOKEN_RE`), which
    names the phase's deliverable and is kept. A `path::test_fn` pytest node id contributes
    its file part only. A trailing line suffix (`:120`, `:438-457`, `#L12-L20`) is stripped
    so the token matches the changed file. Glob tokens are skipped because _resolve cannot
    match them.
    """
    out: list[str] = []
    for m in re.finditer(r"`([^`\n]+)`", body):
        tok = m.group(1).split("::", 1)[0].strip()
        if (_EXAMPLE_SUFFIX_RE.match(body[m.end():m.end() + 12])
                and not _PLACEHOLDER_TOKEN_RE.match(tok)):
            continue
        tok = _LINE_SUFFIX_RE.sub("", tok)
        if not _is_test_path(tok) or re.search(r"[*?\[\]]", tok):
            continue
        if tok not in out:
            out.append(tok)
    return out


_FILES_LABEL_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*Files:\*\*[ \t]*(.*)$")
_FILES_BULLET_RE = re.compile(r"^\s*[-*]\s+(.*)$")
_FILES_TICK_RE = re.compile(r"`([^`\n]+)`")
_FILES_BARE_RE = re.compile(r"[^\s`,;&+()]+")
_FILES_PAREN_RE = re.compile(r"\s*\(([^)\n]*)\)")
_FILES_SEP_RE = re.compile(r"\s*(?:,\s*and\b|,|;|&|\+|and\b)", re.I)
_FILES_BARE_PATH_RE = re.compile(r"^(?:[\w.~-]+/[\w./-]*[\w-]|[\w-]+\.[A-Za-z0-9]{1,8})$")


def _leading_path_list(text: str) -> tuple[str, bool]:
    """The list of path tokens that opens `text`, re-emitted as backticked text for
    _phase_evidence_paths, and True when `text` ends on a separator (the list wraps).

    A token is a backticked span or a bare path (a `/` or a file extension). Tokens are
    joined by `,` `;` `&` `+` or `and`. A parenthesised group right after a token is
    skipped, except `(example)`, which is kept so _phase_evidence_paths drops the token.
    The list stops at the first thing that is neither a token nor a separator, and at a
    bare token ending in `.` (sentence end), so trailing prose never contributes a path.
    """
    parts: list[str] = []
    pos, want_token = 0, True
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return " ".join(parts), want_token and bool(parts)
        if want_token:
            tick = _FILES_TICK_RE.match(text, pos)
            bare = _FILES_BARE_RE.match(text, pos)
            end_sentence = False
            if tick:
                tok, pos = tick.group(1), tick.end()
            elif bare:
                raw = bare.group(0)
                tok, end_sentence = raw.rstrip(".:"), raw.endswith(".")
                # Drop a pytest node id and a line suffix, as _phase_evidence_paths does.
                tok = _LINE_SUFFIX_RE.sub("", tok.split("::", 1)[0])
                if not _FILES_BARE_PATH_RE.match(tok):
                    return " ".join(parts), False  # prose ends the list
                pos = bare.end()
            else:
                return " ".join(parts), False
            suffix = ""
            paren = _FILES_PAREN_RE.match(text, pos)
            if paren:
                pos = paren.end()
                if paren.group(1).strip().lower() == "example":
                    suffix = " (example)"
            parts.append(f"`{tok}`{suffix}")
            if end_sentence:
                return " ".join(parts), False
            want_token = False
        else:
            sep = _FILES_SEP_RE.match(text, pos)
            if not sep:
                return " ".join(parts), False  # prose ends the list
            pos, want_token = sep.end(), True


def _files_line_paths(lines: list[str]) -> list[str]:
    """Paths a phase lists on its `**Files:**` line(s), deduped, first-seen order.

    Only the exact label `**Files:**` at line start (optionally as a bullet) counts.
    Inline form: the leading list after the label; when that list ends on a separator,
    the next non-blank, non-bullet line continues it. Bullet form (label alone): each
    following `- ` bullet contributes its leading list, until the first non-bullet line.
    Several `**Files:**` lines in one phase are unioned. Empty = no Files line, or one
    whose leading list holds no repo path; conformance then keeps the mention scan.
    """
    spans: list[str] = []
    i = 0
    while i < len(lines):
        m = _FILES_LABEL_RE.match(lines[i])
        i += 1
        if not m:
            continue
        rest = m.group(1).strip()
        if not rest:
            while i < len(lines):
                bm = _FILES_BULLET_RE.match(lines[i])
                if not bm:
                    break
                spans.append(_leading_path_list(bm.group(1))[0])
                i += 1
            continue
        span, ended_on_sep = _leading_path_list(rest)
        spans.append(span)
        while ended_on_sep and i < len(lines) and lines[i].strip() \
                and not _FILES_BULLET_RE.match(lines[i]):
            span, ended_on_sep = _leading_path_list(lines[i])
            spans.append(span)
            i += 1
    return _phase_evidence_paths("\n".join(spans))


_HEADING_PREFIX_RE = re.compile(r"^(?:Phase|Step)\s*\d+\s*:?\s*", re.I)
_HEADING_WORD_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def _heading_words(heading: str) -> list[str]:
    """Bare tokens of a phase heading, deduped, first-seen order. Backticks and edge
    punctuation are stripped; a token with `/` is evidence territory, never a word."""
    out: list[str] = []
    for raw in _HEADING_PREFIX_RE.sub("", heading).split():
        w = raw.strip("`").strip("()[]{}<>,:;.!?\"'*")
        if w and "/" not in w and _HEADING_WORD_RE.match(w) and w not in out:
            out.append(w)
    return out


def parse_phases(content: str) -> list[PhaseInfo]:
    """One PhaseInfo per `## Phase N:` / `## Step N:` h2 heading, in document order.

    Backticked paths in the heading itself count as evidence, ahead of body paths: a
    heading like `## Phase 3: Tests in `tests/test_x.py`` names the phase's target file
    even when the body only cites fixture strings. The body runs to the next h2 (`## `), so `### Delegate` packets inside a phase are part
    of that phase and their Scope/Recipe paths count as evidence. Fenced blocks are
    stripped first. Sub-numbered headings (`## Phase 5.5:`) and h3 headings never open a
    phase. A repeated phase number merges into the first occurrence (evidence unioned) so
    a plan with a duplicated heading yields one entry per number. A body line
    `**No diff:** <reason>` of NO_DIFF_MIN_REASON or more characters sets `no_diff_reason`;
    a shorter reason sets `no_diff_rejected` instead. Bare heading tokens land in
    `heading_words` (see state.PhaseInfo); they are never evidence. A `**Files:**` line's
    leading paths land in `files_line_paths` (see `_files_line_paths`).
    """
    lines = _strip_fenced(content)
    phases: list[PhaseInfo] = []
    by_number: dict[int, PhaseInfo] = {}
    current: PhaseInfo | None = None
    buf: list[str] = []

    def _flush() -> None:
        if current is not None:
            for p in _phase_evidence_paths("\n".join(buf)):
                if p not in current.evidence_paths:
                    current.evidence_paths.append(p)
            for p in _files_line_paths(buf):
                if p not in current.files_line_paths:
                    current.files_line_paths.append(p)

    for line in lines:
        if re.match(r"^##\s", line):
            _flush()
            buf = []
            hm = _PHASE_HEADING_RE.match(line)
            if not hm:
                current = None
                continue
            num = int(hm.group(1))
            heading = line[3:].strip()
            if num in by_number:
                current = by_number[num]
                for w in _heading_words(heading):
                    if w not in current.heading_words:
                        current.heading_words.append(w)
            else:
                current = PhaseInfo(number=num, heading=heading,
                                    bookkeeping=bool(_BOOKKEEPING_MARKER_RE.search(heading)),
                                    heading_words=_heading_words(heading))
                by_number[num] = current
                phases.append(current)
            buf = [heading]
            continue
        if current is not None:
            buf.append(line)
            nd = _NO_DIFF_MARKER_RE.match(line)
            if nd and not current.no_diff_reason:
                reason = nd.group(1).strip()
                if len(reason) >= NO_DIFF_MIN_REASON:
                    current.no_diff_reason = reason
                    current.no_diff_rejected = False
                else:
                    current.no_diff_rejected = True
    _flush()
    return phases


def parse_deferred_phase_numbers(content: str) -> list[int]:
    """Sorted, deduped phase numbers the `## Out of Scope` section names as `Phase N`.

    Only an explicit `Phase N` / `Step N` mention counts; a range (`Phases 5-7`) or prose
    (`the last phase`) does not. Precision over recall: an unparsed deferral at worst
    produces a hold a human clears, while a false exemption hides a real omission.
    Absent section -> [].
    """
    section = _section("\n".join(_strip_fenced(content)), r"Out of Scope")
    nums = {int(n) for n in re.findall(r"\b(?:Phase|Step)\s*(\d+)\b", section, re.I)}
    return sorted(nums)


_HYPHEN_LABEL_RE = re.compile(r"^[*\-]\s+`([A-Za-z_][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)+)`")
_LIST_ITEM = r"`(?:(?:[A-Za-z_][A-Za-z0-9_]*)?::)?([A-Za-z_][A-Za-z0-9_]*)(?:\(\))?`"
_ITEM_NOTE = r"(?:\s*\(([^()]*)\))?"
_LABELLED_LIST_RE = re.compile(
    rf"^({_LIST_ITEM}{_ITEM_NOTE}(?:\s*,\s*{_LIST_ITEM}{_ITEM_NOTE})*)"
    r"(?:\s*[.;]?\s*$|(?P<prose>[.;]\s+\S.*$))")
_BARE_LABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\(\))?$")
_ITEM_WITH_NOTE_RE = re.compile(_LIST_ITEM + _ITEM_NOTE)
_REMOVED_NOTE_RE = re.compile(
    r"(?:^|[,;]\s*)(?:removed|deleted|dropped)\b(?:\s+(?:in|by|at|after|during|before)\b)?", re.I)
_PATH_LABEL_RE = re.compile(r"^`[^`]*/[^`]*`\s+(`.*)$")
_BULLET_RE = re.compile(r"^[*\-]\s+")


def _labelled_list_methods(stripped: str) -> list[str] | None:
    """Method names from a labelled list line, or None when the line is not one.

    Shapes (the label is dropped; the backticked names are the methods):
      - '- New: `testA`, `testB`'
      - '- Row 9: `FooTest::testA`, `::testB`'  (class-qualified; '::m' reuses the class)
      - '- `tests/test_x.py`: `test_a`, `test_b`'  (path label)
      - '**`test_x.py` (Phase 1):** `test_a`, `test_b`'  (bold label, no bullet)
      - '- `tests/test_x.py` `test_a` (new, Phase 1)'  (path label, no colon)
    Each item may carry a ' (...)' note. An item whose note says removed, deleted or
    dropped is skipped, since the plan says the final diff will not hold it ('`testA`
    (Phase 1, removed in Phase 4)'). The list may end the line, or be followed by '.'
    or ';' plus prose, unless the label is a single bare identifier (then it is the method
    and the prose keeps it). A bare word after the list ('- x: `a` is checked')
    rejects the line, so prose that only mentions a name never becomes a method. The
    first colon outside backticks ends the label, so '::' inside a name never splits it.
    """
    if _BULLET_RE.match(stripped):
        s = _BULLET_RE.sub("", stripped, count=1)
    elif stripped.startswith("**"):
        s = stripped
    else:
        return None
    rest = None
    label = None
    in_tick = False
    for i, ch in enumerate(s):
        if ch == "`":
            in_tick = not in_tick
        elif ch == ":" and not in_tick:
            rest = s[i + 1:].lstrip(" *")
            label = s[:i].strip()
            break
    if rest is None or not rest.startswith("`"):
        pm = _PATH_LABEL_RE.match(s)
        rest = pm.group(1) if pm else None
    if rest is None:
        return None
    lm = _LABELLED_LIST_RE.match(rest)
    if not lm:
        return None
    if lm.group("prose") and label and _BARE_LABEL_RE.match(label):
        # '- testFoo: `bar`. Clamps it.' : the label is itself a method name and the
        # tail is prose, so the label stays (Pass 2) and `bar` is not taken.
        return None
    return [m.group(1) for m in _ITEM_WITH_NOTE_RE.finditer(lm.group(1))
            if not (m.group(2) and _REMOVED_NOTE_RE.search(m.group(2)))]


def parse_required_test_methods(content: str) -> list[str]:
    """List of bare method names from `## Required Test Methods` (fenced blocks stripped).

    Mirrors the bash idiom in the retired post-plan skill Phase 5 text (ported 2026-10-19): `cf_section_named` +
    sed bullet extraction. Absent section → []. Fenced examples are stripped by
    _strip_fenced before the section is extracted, so illustrative bullets inside a
    fence never yield phantom entries (the failure `critical-files-parser-unification`
    hit on the old naive parse).

    Two false-positive classes are excluded (backlog#1133):

    (a) Path/class bullets — a backtick-wrapped token whose content is a path
        (e.g. '- `ibl5/tests/SearchViewTest.php`') or a class reference
        (e.g. '- `CheckDocsCliTest::testFoo()`') used to yield a prefix
        ('ibl5', 'CheckDocsCliTest') because the old regex stopped at '/' or
        '::'.  Pass 1 uses a negative lookahead '(?![/: ])' after the
        identifier so that any of those follow-on characters disqualify the
        match.  The lookahead also rejects backtick-wrapped prose phrases
        where a space follows the first word ('- `short ASG ballot...`').
        Real method declarations like '`testFoo()`', '`testFoo(): void`', and
        '`testFoo(string $x, ...)`' are accepted because the first char after
        the identifier is '(' not '/', ':', or ' '.

    (b) Label phrases — a prose label like '- Static guards in ...' or
        '- Ported from ...' used to yield the first word ('Static', 'Ported')
        because any bullet was accepted.  Pass 2 now requires the identifier
        to be followed only by optional '()', then end-of-line, a colon ':',
        or a dash separator ' — ' / ' – ' (U+2014 / U+2013 em/en-dash).
        Plain prose words after a space are still rejected.

    (c) Hyphenated labels — a backticked bash test-case label such as
        '- `step67-skipped-no-plan`' used to yield 'step67'. The whole token is kept
        when its closing backtick follows directly; conformance checks it by literal
        presence in the diff (it is never a `function`/`def` declaration).

    (d) Inline lists — '- New: `testA`, `testB`' used to yield 'New'. When the text
        after the colon is a pure comma-separated list of backticked identifiers
        (optional trailing '()' per item, optional trailing '.' or ';'), the items are
        the methods and the label is dropped. Any prose after the colon keeps the
        label (today's behaviour), so '- testFoo: covers `bar`' still yields 'testFoo'.
        The label may also be 'Row N', a backticked path or a bold line, and items may be
        class-qualified ('Class::m', '::m'). See _labelled_list_methods.
    """
    section = _section("\n".join(_strip_fenced(content)), "Required Test Methods")
    methods = []
    for line in section.splitlines():
        stripped = line.strip()
        # Pass 1: backtick-wrapped identifier.  Extract the longest identifier
        # greedily, then check the character immediately after it:
        #   '/'  → path bullet     (e.g. `ibl5/tests/...`)          → reject
        #   ':'  → class::method   (e.g. `CheckDocsCliTest::testFoo`)→ reject
        #   ' '  → prose-in-ticks  (e.g. `short ASG ballot...`)     → reject
        # Any other char (opening paren, closing backtick, etc.) means the
        # identifier IS the method name.  A negative lookahead cannot be used
        # here because Python's re engine backtracks greedy quantifiers to
        # satisfy lookaheads (e.g. `ibl5/` would backtrack to `ibl`, then `5`
        # passes `(?![/: ])` — a false pass).  The explicit position check
        # after a plain greedy match avoids that trap entirely.
        _bt = re.match(r"^[*\-]\s+`([A-Za-z_][A-Za-z0-9_]*)", stripped)
        if _bt:
            _after = stripped[_bt.end()] if _bt.end() < len(stripped) else ""
            if _after == "-":
                # M1: a hyphenated bash test-case label. Take the WHOLE token when its
                # closing backtick follows it directly; anything else is rejected
                # outright so a prefix never masquerades as a method name.
                _hy = _HYPHEN_LABEL_RE.match(stripped)
                if _hy:
                    methods.append(_hy.group(1))
                continue
            m = _bt if _after not in ('/', ':', ' ') else None
        else:
            m = None
        if not m:
            # M2: `Label: `a`, `b`` — the backticked names ARE the required methods.
            # Only a pure comma-separated list of backticked identifiers qualifies;
            # `testFoo: covers `bar`` falls through to Pass 2 unchanged.
            _listed = _labelled_list_methods(stripped)
            if _listed is not None:
                methods.extend(_listed)
                continue
            # Pass 2: bare identifier (no opening backtick).  Accept if followed
            # by optional '()' then end-of-line, ':', or a dash separator
            # (U+2014 em-dash or U+2013 en-dash).  Rejects label phrases where
            # a plain prose word follows the identifier after whitespace
            # (e.g. '- Static guards in ...' or '- Ported from ...').
            m = re.match(
                r"^[*\-]\s+([A-Za-z_][A-Za-z0-9_]*)(?:\(\))?"
                r"(?:\s*(?::|[—–])|\s*$)",
                stripped,
            )
        if m:
            methods.append(m.group(1))
    return methods


_OUTCOME_HEAD_RE = re.compile(r"^##[ \t]+Outcome[ \t]*$")
_OUTCOME_LINE_PREFIX = "**Outcome:** "


def parse_outcome_line(plan_text: str) -> Optional[str]:
    """Text after the first `**Outcome:** ` line under `## Outcome`, or None (ADR-0336).

    Fenced blocks are stripped first, so a plan that shows the format inside a fence
    yields no phantom outcome line."""
    in_section = False
    for line in _strip_fenced(plan_text or ""):
        if _OUTCOME_HEAD_RE.match(line):
            in_section = True
            continue
        if in_section and re.match(r"^#{1,2}[ \t]", line):
            break
        if in_section and line.startswith(_OUTCOME_LINE_PREFIX):
            text = line[len(_OUTCOME_LINE_PREFIX):].strip()
            return text or None
    return None


_PROOF_LINE_PREFIX = "**Proof:** "


def parse_proof_line(plan_text: str) -> Optional[str]:
    """Text after the first `**Proof:** ` line under `## Outcome`, or None (ADR-0351).

    Fenced blocks are stripped first, so a plan that shows the format inside a fence
    yields no phantom proof line."""
    in_section = False
    for line in _strip_fenced(plan_text or ""):
        if _OUTCOME_HEAD_RE.match(line):
            in_section = True
            continue
        if in_section and re.match(r"^#{1,2}[ \t]", line):
            break
        if in_section and line.startswith(_PROOF_LINE_PREFIX):
            text = line[len(_PROOF_LINE_PREFIX):].strip()
            return text or None
    return None


def parse_hold_justification(content: str) -> str:
    """Prose body of `## Automouse Hold Justification`, or "" when absent.

    Fenced blocks are stripped before extraction (same reason as
    parse_required_test_methods): a plan that *documents* the section format
    inside a fence must not yield a phantom hold justification in the PR body.
    Format is a level-2 heading over a prose paragraph — no per-entry bullet
    structure — so the whole section body is returned verbatim.
    """
    return _section("\n".join(_strip_fenced(content)),
                    r"Automouse Hold Justification")[:4000]


CLOSE_CALL_RE = re.compile(
    r"^- \*\*Close call:\*\* (?P<choice>\S.*?)"
    r" \*\*Other option:\*\* (?P<other>\S.*?)"
    r" \*\*Reason:\*\* (?P<reason>\S.*?)\s*$")
CLOSE_CALL_MAX = 12


def parse_close_calls(content: str) -> list[tuple[str, str, str]]:
    """(choice, other, reason) for every exact-shape close-call line, in plan order.

    Matches only `- **Close call:** <choice> **Other option:** <other> **Reason:** <reason>`
    at column 0, outside fenced blocks (same reason as parse_hold_justification: a plan
    that documents the shape inside a fence must not leak it into the PR body). Free-form
    `self-resolved` tags and near-miss shapes never match, so a bare tag stays silent.
    Duplicates collapse and at most CLOSE_CALL_MAX entries return. Text comes back raw;
    classify.render_close_calls sanitizes it for the PR body.
    """
    out: list[tuple[str, str, str]] = []
    for line in _strip_fenced(content):  # close calls: fenced examples never count
        m = CLOSE_CALL_RE.match(line)
        if m:
            item = (m.group("choice"), m.group("other"), m.group("reason"))
            if item not in out:
                out.append(item)
    return out[:CLOSE_CALL_MAX]


def parse_no_adr_markers(content: str) -> list[str]:
    """Every `<!-- no-adr: ... -->` HTML comment in the plan, verbatim, in order.

    Fenced blocks are stripped first (same reason as parse_hold_justification):
    a plan that *documents* the marker syntax inside a fence must not yield a
    phantom marker that post-plan then carries into the PR body. The whole
    document is scanned, not just one section, because the marker may sit
    anywhere in the plan.
    """
    return _NO_ADR_RE.findall("\n".join(_strip_fenced(content)))


_DECISION_RE = re.compile(r"^ *\*\*Decision:\*\*")


def split_hold_justification(text: str) -> tuple[str, list[str]]:
    """Return (decision_block, candidate_lines) from a hold justification body.

    decision_block: all lines from each `**Decision:**` line through its
                    following blank line, joined as a string.  Mirrors
                    hold_check_section's (d) rule exactly: the anchor is
                    leading-SPACES only (not tabs), and `in_decision` re-arms
                    on every `**Decision:**` line, not just the first.
    candidate_lines: every other non-blank body line, in order.  These are
                     the sentences the classifier may discharge.

    Python mirror of bin/lib/hold-check.sh::hold_check_section — the
    **Decision:** exemption ends at the next blank line (same as the shell),
    not at end-of-section.  Fenced blocks are stripped first via _strip_fenced
    so illustrative fences are excluded, matching parse_hold_justification's
    dialect.
    """
    lines = _strip_fenced(text)
    decision_parts: list[str] = []
    candidate_lines: list[str] = []
    in_decision = False
    for line in lines:
        if _DECISION_RE.match(line):
            in_decision = True
            decision_parts.append(line)
            continue
        if in_decision:
            if line == "":
                in_decision = False
                decision_parts.append(line)
            else:
                decision_parts.append(line)
            continue
        if line.strip():
            candidate_lines.append(line)
    decision_block = "\n".join(decision_parts)
    return decision_block, candidate_lines


def _variant_re(slug: str) -> "re.Pattern[str]":
    """`{slug}-N.md`: digits and nothing else before `.md`."""
    return re.compile(rf"^{re.escape(slug)}-(\d+)\.md$")


def _drift_re(slug: str) -> "re.Pattern[str]":
    """`<prefix>-{slug}.md`."""
    return re.compile(rf"^.+-{re.escape(slug)}\.md$", re.DOTALL)


def _resolve_drift(slug: str, base_dir: str, entries: list[str], bare: str,
                   info: PlanInfo) -> str:
    """Prefix-drift fallback: `<prefix>-{slug}.md` when no `{slug}.md` exists.

    Observed shape: `/plan` named the file `plan-autonomy-contract-frontmatter.md`
    while `bin/wt-new` named the branch `autonomy-contract-frontmatter`, so the
    exact-name derivation missed and the run went plan-blind — which silently
    drops every plan-derived input (matrix, Critical Files, golden_change), which can
    only be read off a plan that was found. The `-{slug}.md` suffix anchor keeps `{slug}-shared-context.md`
    shaped names out; a non-numeric suffix is never a variant.

    Exact match always wins. Two or more candidates is ambiguous and stays blind.
    An adopted match sets `info.slug_drift`, which HOLDS auto-merge via condition
    (11) — adoption is a guess, and a wrong guess can release a hold.
    """
    if os.path.isfile(bare):
        return bare
    pattern = _drift_re(slug)
    cands = sorted(n for n in entries
                   if pattern.match(n) and os.path.isfile(os.path.join(base_dir, n)))
    if len(cands) != 1:
        if cands:
            print(f"post-plan: WARNING — {len(cands)} slug-drift candidates for branch "
                  f"'{slug}': {', '.join(cands)}\n"
                  f"  none adopted (ambiguous); running plan-blind\n"
                  f"  override:   bin/post-plan-now --plan <abs-path>",
                  file=sys.stderr)
        return bare
    selected = cands[0]
    print(f"post-plan: WARNING — no plan at {slug}.md; adopted '{selected}' by slug drift\n"
          f"  branch name and plan filename disagree\n"
          f"  auto-merge is HELD for this run (condition 13)\n"
          f"  override:   bin/post-plan-now --plan <abs-path>",
          file=sys.stderr)
    info.slug_drift = selected
    return os.path.join(base_dir, selected)


def _resolve_variant(slug: str, base_dir: str, info: PlanInfo) -> str:
    """Highest-numbered plan variant for `slug` in `base_dir`.

    Variant shape is exactly `{slug}-N.md`: one or more digits and nothing else
    before `.md`. The bare `slug.md` is variant 0 (lowest). No variant found ->
    the bare path, byte-identical to pre-variant behaviour (no stderr, no fields).
    """
    bare = os.path.join(base_dir, f"{slug}.md")
    pattern = _variant_re(slug)
    try:
        entries = os.listdir(base_dir)
    except OSError:
        return bare
    variants = [(int(m.group(1)), os.path.join(base_dir, m.string))
                for m in (pattern.match(n) for n in entries) if m
                and os.path.isfile(os.path.join(base_dir, m.string))]
    if not variants:
        return _resolve_drift(slug, base_dir, entries, bare, info)
    candidates = ([(0, bare)] if os.path.isfile(bare) else []) + variants
    candidates.sort(key=lambda c: c[0])
    _, selected = candidates[-1]
    names = [os.path.basename(p) for _, p in candidates]
    print(
        f"post-plan: WARNING — {len(candidates)} plan variants for slug '{slug}':\n"
        f"  candidates: {', '.join(names)}\n"
        f"  SELECTED:   {os.path.basename(selected)} (highest numbered)\n"
        f"  override:   bin/post-plan-now --plan <abs-path>",
        file=sys.stderr)
    info.variant_selection = "highest"
    info.rejected = [os.path.basename(p) for _, p in candidates if p != selected]
    return selected


def _plans_base(plans_dir: str | None = None) -> str:
    """The plans dir `locate_plan` and `blind_is_clean` search."""
    return (plans_dir or os.environ.get("PLANS_DIR")
            or os.path.expanduser("~/claude-plans"))


def plan_candidates(slug: str, plans_dir: str | None = None) -> tuple[list[str], list[str]]:
    """Every path `locate_plan` could pick for `slug`: (own names, prefix-drift names).
    Own names always include the bare path, present or not. A missing plans dir has no
    other names; any other listing error propagates."""
    base = _plans_base(plans_dir)
    try:
        entries = sorted(os.listdir(base))
    except FileNotFoundError:
        entries = []
    bare, variant, drift = f"{slug}.md", _variant_re(slug), _drift_re(slug)
    own = [bare] + [e for e in entries if variant.match(e)]
    drifted = [e for e in entries if e not in own and drift.match(e)]
    return [os.path.join(base, e) for e in own], [os.path.join(base, e) for e in drifted]


def blind_is_clean(slug: str, plans_dir: str | None = None,
                   explicit_path: str | None = None) -> bool:
    """True only when no plan file could belong to `slug`: the plans dir is readable and
    holds no `{slug}.md`, no `{slug}-N.md` variant and no `<prefix>-{slug}.md` drift
    candidate, and no explicit plan path was handed in. Anything else is False (fail
    closed): an owner amendment then needs the plan file."""
    if not slug or explicit_path:
        return False
    base = _plans_base(plans_dir)
    try:
        entries = os.listdir(base)
    except OSError:
        return False
    variant, drift = _variant_re(slug), _drift_re(slug)
    return not any(e == f"{slug}.md" or variant.match(e) or drift.match(e) for e in entries)


def locate_plan(slug: str, plans_dir: str | None = None, explicit_path: str | None = None,
                content_override: str | None = None) -> PlanInfo:
    """Authoritative explicit path (operator --plan override) first, else variant-aware slug derivation."""
    info = PlanInfo()
    content = content_override
    if content is None:
        if explicit_path:
            path = explicit_path
        else:
            base_dir = _plans_base(plans_dir)
            path = _resolve_variant(slug, base_dir, info)
        if not os.path.isfile(path):
            return info
        info.path = path
        # Record HOW the file was chosen, so a cleared condition (13) is distinguishable from
        # one that never fired. `--plan` is the only producer of explicit_path (runner.py's
        # `args.plan`, fed by `bin/post-plan-now --plan`), so an explicit path is always an
        # operator override — never an automouse handoff. See PlanInfo.plan_source for the
        # value contract and for why "override-mismatch" is a string comparison, not a claim
        # about which hold the override displaced.
        if explicit_path:
            info.plan_source = ("override" if os.path.basename(path) == f"{slug}.md"
                                else "override-mismatch")
        elif info.slug_drift:
            info.plan_source = "drift"
        elif info.variant_selection:
            info.plan_source = "variant"
        with open(path) as fh:
            content = fh.read()
    info.found = True
    info.auto_merge_false = frontmatter_auto_merge_false(content)
    info.auto_merge_value = frontmatter_auto_merge_value(content)
    info.hold_triggers = frontmatter_hold_triggers(content)
    info.golden_change = frontmatter_golden_change(content)
    info.legacy_golden_token = legacy_golden_token(content)
    info.stop_condition, info.evidence, info.contract_error = frontmatter_autonomy_contract(content)
    info.has_matrix = any(_MATRIX_HEADER.match(l) for l in content.splitlines())
    info.has_security = any(_SECURITY_H.match(l) for l in content.splitlines())
    info.has_reuse = bool(_REUSE.search(content))
    if info.has_matrix:
        (
            info.planned_test_paths, info.truly_manual_rows, info.post_merge_rows,
        ) = parse_matrix(content)
        info.executable_row_count = count_executable_matrix_rows(content)
        info.no_change_test_paths = parse_no_change_test_paths(content)
        info.run_only_test_paths = parse_run_only_test_paths(content)
        info.reference_only_test_paths, info.reference_only_refusals = parse_reference_only_test_paths(content)
    info.post_merge_rows = list(info.post_merge_rows) + parse_after_merge_section(content)
    info.critical_files = parse_critical_files(content)
    info.required_test_methods = parse_required_test_methods(content)
    info.backlog_issues = parse_backlog_issues(content)
    info.phases = parse_phases(content)
    info.deferred_phase_numbers = parse_deferred_phase_numbers(content)
    try:
        from .outofscope import extract_deferral_hits  # local import: outofscope imports planfile
        info.deferral_hits = [(h.text, h.line_no, h.key)
                              for h in extract_deferral_hits(content, slug)]
    except Exception:  # additive sweep: a parser bug must never stop plan location
        info.deferral_hits = []
    if info.has_security:
        info.security_section = _section(content, "Security")[:4000]
    if info.has_reuse:
        info.reuse_section = _section(content, r"Reuse[^#\n]*")[:2000]
    info.hold_justification = parse_hold_justification(content)
    info.outcome_line = parse_outcome_line(content)
    info.proof_line = parse_proof_line(content)
    info.no_adr_markers = parse_no_adr_markers(content)
    try:
        info.close_calls = parse_close_calls(content)
    except Exception:  # advisory PR-body text: a parser bug must never stop plan location
        info.close_calls = []
    return info
