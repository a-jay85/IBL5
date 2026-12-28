"""Phase 5.0 — plan→test and plan→file (Critical Files) conformance. Pure port of
the retired post-plan skill Phase 5 text's (ported 2026-10-19) two check loops."""
from __future__ import annotations

import fnmatch
import functools
import os
import re
import subprocess
import sys
import tempfile
from pathlib import PurePosixPath
from typing import Callable

from . import public_cut
from .planfile import NO_DIFF_MIN_REASON, _UNDO_PLACEHOLDER_TOKEN
from .classify import is_shell_path
from .state import PhaseInfo, PlanInfo

_MATRIX_ASSERTIONS_SCRIPT = str(
    PurePosixPath(os.path.abspath(__file__)).parents[3] / "bin" / "lib" / "plan-matrix-assertions")
_HARNESS_REPO_ROOT = str(PurePosixPath(os.path.abspath(__file__)).parents[3])

# Tier 3 of _resolve: a plan-named migration, ADR or undo script whose number shifted
# at implementation time because a parallel branch claimed the same number first
# (backlog#937 for migrations, backlog#1169 for ADRs, backlog#2796 for undo scripts).
# The directory prefix is part of each pattern on purpose: the tolerance is for
# `ibl5/migrations/NNN_<suffix>`, `ibl5/docs/decisions/NNNN-<suffix>` and
# `ibl5/scripts/undo/NNN_<suffix>` only. Any other numbered filename gets none. The three
# prefixes are disjoint, so a token matches at most one pattern.
_MIGRATION_RENUMBER = re.compile(r"^ibl5/migrations/\d+_(?P<suffix>.+)$")
# Exactly four digits: `bin/next-adr` emits `printf "%04d"` and `bin/check-numbering`
# greps `^[0-9]{4}-`. A 3- or 5-digit prefix is not an ADR filename and gets no tolerance.
_ADR_RENUMBER = re.compile(r"^ibl5/docs/decisions/\d{4}-(?P<suffix>.+)$")
# Token side only. The architect contract (.claude/skills/plan/_architect-contract.md
# "Number placeholders") tells a plan to write `ibl5/docs/decisions/NNNN-<slug>.md`
# because the real number is known only at implementation time, so a plan token may
# legitimately carry the literal `NNNN` where a changed file carries `\d{4}`. The
# alternation is the exact uppercase literal: `nnnn`, `NNNNN`, `\w{4}` and `[\dN]{4}`
# are all deliberately NOT accepted, and the changed-file side stays `_ADR_RENUMBER`
# (`\d{4}`) so a committed placeholder file never satisfies a numbered token.
_ADR_TOKEN = re.compile(r"^ibl5/docs/decisions/(?:\d{4}|NNNN)-(?P<suffix>.+)$")
# Token side only, the migration sibling of _ADR_TOKEN. The contract writes
# `ibl5/migrations/NNN_<slug>.sql` (exactly three N; the next number is 3 digits for the
# foreseeable life of this repo), so a plan token may carry the literal `NNN` where the
# changed file carries `\d+`. Exact uppercase literal: `nnn`, `NNNN`, `NNNNN` get no
# tolerance here, and the changed-file side stays _MIGRATION_RENUMBER so a committed
# placeholder file never satisfies a numbered token. Narrower than
# _MIGRATION_PLACEHOLDER_TOKEN (`N{3,4}`, phase-omission side) on purpose: condition (3)
# MISSING-FILE is the arming gate, phase omission is a note, and the gate takes the
# literal the contract prescribes and nothing wider.
_MIGRATION_TOKEN = re.compile(r"^ibl5/migrations/(?:\d+|NNN)_(?P<suffix>.+)$")
# An undo script carries its migration's number, so it shifts with the migration. The
# token side takes `\d+` or the exact literal `NNN`. The changed-file side takes `\d+`
# only, so a committed placeholder file never satisfies a numbered token.
_UNDO_RENUMBER = re.compile(r"^ibl5/scripts/undo/\d+_(?P<suffix>.+)$")
_UNDO_TOKEN = re.compile(r"^ibl5/scripts/undo/(?:\d+|NNN)_(?P<suffix>.+)$")
# Phase-omission only (never _resolve): a plan phase that CREATES a migration or ADR writes
# the contract placeholder (`NNN_`/`NNNN-`), so the deliverable token can never equal the
# numbered file in the diff. These match the token side; the changed-file side reuses
# _MIGRATION_RENUMBER (`\d+_`) and _ADR_RENUMBER (exactly `\d{4}-`). Same literal-N rule as
# _ADR_TOKEN: `nnn`, `N{5}` and any other directory get no tolerance.
_MIGRATION_PLACEHOLDER_TOKEN = re.compile(r"^ibl5/migrations/N{3,4}_(?P<suffix>.+)$")
_ADR_PLACEHOLDER_TOKEN = re.compile(r"^ibl5/docs/decisions/NNNN-(?P<suffix>.+)$")


def _tests_green_met(phase5_status: str | None, changed_files: list[str]) -> bool:
    """True when a `stop_condition: tests-green` plan's Phase 5 evidence counts as green.

    "pass" always counts. "skipped" counts only for a diff that carries a shell
    file: Phase 5 reports shellcheck as "ci" (CI runs it, condition (15) holds on
    red), so a shell-only diff that scored "pass" before keeps a met contract.
    A docs-only "skipped", "fail" and None stay unmet.
    """
    if phase5_status == "pass":
        return True
    return phase5_status == "skipped" and any(is_shell_path(f) for f in changed_files)


def _contract_items(plan: PlanInfo, changed_files: list[str],
                    phase5_status: str | None) -> list[str]:
    """Returns unresolved `UNMET-CONTRACT:` items for a plan's autonomy contract.

    Empty for every plan that declares neither `stop_condition:` nor `evidence:`,
    which is every plan authored before the fields existed.
    """
    if not plan.stop_condition and not plan.evidence and not plan.contract_error:
        return []
    if plan.contract_error:
        # The parsed values are unusable; evaluating the other two rules against
        # them would emit misleading follow-on items.
        return [f"UNMET-CONTRACT: malformed autonomy contract — {plan.contract_error} "
                "(plan was hand-edited after bin/check-plan cleared it)"]
    items: list[str] = []
    # Unmet on "fail", on None and on a "skipped" with no shell file. armable.py
    # condition (4) clears "skipped", so narrowing this to `== "fail"` removes the
    # feature while leaving it looking present. See _tests_green_met.
    if plan.stop_condition == "tests-green" and not _tests_green_met(phase5_status, changed_files):
        items.append("UNMET-CONTRACT: stop_condition tests-green declared but "
                     f"PHASE5_VERIFY_STATUS={phase5_status or 'none'}")
    # Exact match, not the substring test the Critical-Files loop below uses: an
    # evidence token is the machine-checked contract itself, so `bin/x` must not
    # be discharged by a diff that only touched `bin/xylophone`.
    for tok in plan.evidence:
        if not any(f == tok or f.endswith("/" + tok) for f in changed_files):
            items.append(f"UNMET-CONTRACT: evidence {tok} declared but never appeared in the diff")
    return items


def _renumbered_migration(tok: str, changed_files: list[str]) -> str | None:
    """The single changed migration sharing `tok`'s suffix under a different number.

    None unless `tok` is `ibl5/migrations/NNN_<suffix>` (any number of digits, or the
    literal placeholder `NNN`) AND exactly one changed path
    is `ibl5/migrations/MMM_<suffix>` with the identical suffix. Two such paths is
    ambiguous and returns None, so a MISSING-FILE still fires; the caller has already
    established that no exact, suffix, or basename match exists.
    """
    m = _MIGRATION_TOKEN.match(tok)
    if not m:
        return None
    suffix = m.group("suffix")
    hits: list[str] = []
    for f in changed_files:
        n = _MIGRATION_RENUMBER.match(f)
        if n and n.group("suffix") == suffix:
            hits.append(f)
    return hits[0] if len(hits) == 1 else None


def _renumbered_undo(tok: str, changed_files: list[str]) -> str | None:
    """The single changed undo script sharing `tok`'s suffix under a different number.

    Same rule as `_renumbered_migration`, inside `ibl5/scripts/undo/` only. A migration
    with the same suffix never counts. Two hits are ambiguous and return None, so a
    MISSING-FILE still fires.
    """
    m = _UNDO_TOKEN.match(tok)
    if not m:
        return None
    undo_hits = [f for f in changed_files
                 if (n := _UNDO_RENUMBER.match(f)) and n.group("suffix") == m.group("suffix")]
    return undo_hits[0] if len(undo_hits) == 1 else None


def _renumbered_adr(tok: str, changed_files: list[str]) -> str | None:
    """The single changed ADR sharing `tok`'s suffix under a different number.

    None unless `tok` is `ibl5/docs/decisions/NNNN-<suffix>` (four digits, or the
    literal placeholder `NNNN`) AND exactly one changed path is
    `ibl5/docs/decisions/MMMM-<suffix>` (four digits) with the identical suffix. Two such
    paths is ambiguous and returns None, so a MISSING-FILE still fires; the caller
    has already established that no exact, suffix, or basename match exists. Kept
    as a sibling of `_renumbered_migration` rather than a shared helper so the
    migration tier's body stays byte-identical (backlog#1169 scope).
    """
    m = _ADR_TOKEN.match(tok)
    if not m:
        return None
    suffix = m.group("suffix")
    hits: list[str] = []
    for f in changed_files:
        n = _ADR_RENUMBER.match(f)
        if n and n.group("suffix") == suffix:
            hits.append(f)
    return hits[0] if len(hits) == 1 else None


# Trailing `:NNN`, `:NNN-MMM`, or a comma list such as `:41,47` that a plan writes after a
# matrix path to point at lines. Colon-and-digits only: `::test_name` is handled first by
# the pytest node-id split, and a word after the colon is left alone so `bin/foo:bar`
# never resolves to `bin/foo`. planfile._LINE_SUFFIX_RE is the phase-evidence sibling; it
# has no comma-list arm and accepts `#L12`, so the two stay separate on purpose.
_LINE_SUFFIX_LIST_RE = re.compile(r":\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*$")


def _resolve(tok: str, changed_files: list[str]) -> str | None:
    """The single changed path a plan token names, or None when 0 or 2+ candidates.

    Three ordered tiers. Tier 1 is exact-or-path-suffix, which covers a plan that named
    a repo-relative path while the diff carries a longer prefix (`tests/test_foo.py`
    vs `tools/postplan-harness/tests/test_foo.py`). Tier 2 is a basename match whose
    candidate set is the UNION of (a) matching file paths and (b) the DISTINCT ancestor
    DIRECTORY paths whose own basename matches, which covers a directory the diff moved
    under an extra component (`ibl5/tests/BulkImport/` vs `ibl5/tests/Unit/BulkImport/`).

    Counting distinct DIRECTORIES in (b), never the files inside them, is the whole
    point: three files under one matching directory is one candidate, so it resolves;
    one file under each of two same-named directories is two candidates, so it does not.
    The union needs no token-shape test, because a file path and a directory path are
    never the same string, and any total of 2+ is ambiguous either way.

    Between tiers 1 and 2, a token containing `/` that is a full repo-relative directory
    path resolves to itself when any changed path starts with `<token>/`. Short and bare
    directory tokens skip this rule and keep the tier-2 ambiguity semantics.

    Tier 3 runs only when Tiers 1 and 2 found nothing: a token of the form
    `ibl5/migrations/NNN_<suffix>` (digits or the literal placeholder `NNN`) resolves to the one changed path
    `ibl5/migrations/MMM_<suffix>` with the identical suffix, and a token of the
    form `ibl5/docs/decisions/NNNN-<suffix>` resolves to the one changed path
    `ibl5/docs/decisions/MMMM-<suffix>` (the token's number may be four digits or
    the literal placeholder `NNNN`). Both are the shape a plan-authorized
    renumber produces when `bin/next-migration` or `bin/next-adr` prints a
    different number than the plan quoted. A token `ibl5/scripts/undo/NNN_<suffix>`
    resolves the same way inside its own directory, because an undo script carries
    its migration's number. Migration is checked first, then ADR, then undo;
    the prefixes are disjoint so order never changes the result. Zero or 2+
    same-suffix paths still return None.

    Before tier 1 the token drops a pytest `::name` suffix and a trailing `:NNN` /
    `:NNN-MMM` / `:41,47` line suffix. A token carrying `*`, `?`, or `[` is a glob and
    resolves only by `fnmatch` against the changed paths (1+ hits = the first sorted hit;
    `*` crosses `/`, which is fine for a presence check). An exact path match wins before
    suffix matching is tried, so a shorter sibling path elsewhere in the diff cannot make
    it ambiguous.
    """
    tok = tok.strip().strip("/")
    # pytest node-id form `path/to/file.py::test_name` — strip the test-name
    # suffix so the token resolves to the file path the diff actually contains.
    if "::" in tok:
        tok = tok.split("::", 1)[0].strip("/")
    tok = _LINE_SUFFIX_LIST_RE.sub("", tok).strip("/")
    if not tok:
        return None
    if any(ch in tok for ch in "*?["):
        # A glob token resolves by fnmatch alone: one or more changed paths match it, or
        # it is missing. No fall-through to the basename or renumber tiers, because a
        # glob basename names nothing and tier 3 must not gain glob tolerance.
        globbed = sorted(f for f in changed_files if fnmatch.fnmatchcase(f, tok))
        return globbed[0] if globbed else None
    if tok in changed_files:
        # Exact match wins outright. `bin/README.md` beside `ibl5/bin/README.md` was two
        # tier-1 hits and therefore ambiguous (PR #2786); the exact path is the answer.
        return tok
    hits = [f for f in changed_files if f.endswith("/" + tok)]
    if len(hits) == 1:
        return hits[0]
    if hits:
        return None
    if "/" in tok:
        # A full repo-relative DIRECTORY token (`ibl5/classes/TradeSuggestions/`) is
        # satisfied by any changed path beneath it. Root-anchored: `tok` was stripped of
        # its slashes above, so `prefix` is `<tok>/` from the repo root and a short token
        # (`classes/TradeSuggestions/`) or a top-level bare one (`bin/`) never matches here
        # and keeps tier 2's ambiguity rule. The `/` suffix makes `ibl5/classes/Trade`
        # miss `ibl5/classes/TradeSuggestions/x.php`. Reads changed_files only, never the
        # disk, so a directory the branch deleted outright still resolves (PR #3281 held
        # on two such tokens that tier 2 saw as a two-directory tie).
        prefix = tok + "/"
        if any(f.startswith(prefix) for f in changed_files):
            return tok
    base = PurePosixPath(tok).name
    cands: set[str] = set()
    for f in changed_files:
        p = PurePosixPath(f)
        if p.name == base:
            cands.add(str(p))
        for parent in p.parents:
            if parent.name == base:
                cands.add(str(parent))
    if len(cands) == 1:
        return cands.pop()
    if cands:
        return None
    return (_renumbered_migration(tok, changed_files) or _renumbered_adr(tok, changed_files)
            or _renumbered_undo(tok, changed_files))


def _placeholder_deliverable(evidence: list[str],
                             changed_files: list[str]) -> tuple[str, str] | None:
    """(token, changed file) for the first contract placeholder in `evidence` that a changed
    file realises: same directory, any number, byte-identical suffix. None when no
    placeholder is cited or none is realised. Two or more numbered hits still count as
    realised (the diff touched the deliverable; same precision-over-recall stance as
    _touched) and the lexically first is reported."""
    for tok in evidence:
        m = _MIGRATION_PLACEHOLDER_TOKEN.match(tok)
        file_re = _MIGRATION_RENUMBER
        if not m:
            m = _ADR_PLACEHOLDER_TOKEN.match(tok)
            file_re = _ADR_RENUMBER
        if not m:
            m = _UNDO_PLACEHOLDER_TOKEN.match(tok)
            file_re = _UNDO_RENUMBER
        if not m:
            continue
        suffix = m.group("suffix")
        hits = sorted(f for f in changed_files
                      if (r := file_re.match(f)) and r.group("suffix") == suffix)
        if hits:
            return tok, hits[0]
    return None


def _touched(tok: str, changed_files: list[str]) -> bool:
    """True when ANY changed path matches `tok` exactly, by path suffix, or by basename.

    Deliberately looser than _resolve: an ambiguous 2+ candidate set means the diff DID
    touch something the phase named, which is evidence the phase shipped. Precision over
    recall for a hold-only check: a false "shipped" costs nothing new, while a false
    "missing" holds a PR a human then has to clear.
    """
    tok = tok.strip().strip("/")
    if not tok:
        return False
    if any(f == tok or f.endswith("/" + tok) for f in changed_files):
        return True
    base = PurePosixPath(tok).name
    for f in changed_files:
        p = PurePosixPath(f)
        if p.name == base or any(parent.name == base for parent in p.parents):
            return True
    return False


def _rooted_match(tok: str, files: list[str]) -> bool:
    """Exact, path-suffix, or directory-prefix match only. Used for a citation that was
    written with a leading `/`: `/ibl5/modules.php` and `/modules.php` match tracked
    `ibl5/modules.php`; `/post-plan` does NOT match the retired stub `.claude/skills/post-plan/SKILL.md`
    (a parent-dir-name hit is what _touched accepts and what made a slash command look
    like a repo path)."""
    tok = tok.strip().lstrip("/").rstrip("/")
    if not tok:
        return False
    return any(f == tok or f.endswith("/" + tok) or f.startswith(tok + "/") for f in files)


@functools.lru_cache(maxsize=4)
def _tracked_files(repo_root: str = _HARNESS_REPO_ROOT) -> tuple[str, ...] | None:
    """`git ls-files` of repo_root, or None when git is unavailable (fail closed upstream)."""
    try:
        lines = _git_names(["ls-files"], repo_root)  # git-names-ok: _git_names inserts -z
    except Exception:
        return None
    return tuple(lines) or None


def _repo_path_candidates(evidence: list[str], changed_files: list[str],
                          tracked: tuple[str, ...] | list[str] | None,
                          dropped: list[str] | None = None) -> list[str]:
    """Citations that could name a repo path. tracked=None keeps every citation (fail closed)."""
    if tracked is None:
        return list(evidence)
    tracked_list = list(tracked)
    out: list[str] = []
    for p in evidence:
        if p.startswith("~/"):
            if dropped is not None:
                dropped.append(p)
            continue
        if p.startswith("/"):
            if _rooted_match(p, changed_files) or _rooted_match(p, tracked_list):
                out.append(p)
            elif dropped is not None:
                dropped.append(p)
            continue
        if _touched(p, changed_files) or _touched(p, tracked_list):
            out.append(p)
    return out


def _note(notes: list[str] | None, line: str) -> None:
    if notes is not None:
        notes.append(line)


def _heading_named_change(words: list[str], changed_files: list[str],
                          tracked: tuple[str, ...] | list[str] | None) -> tuple[str, str] | None:
    """(word, tracked_path) when a heading word names a file by a basename that is unique in
    `tracked` and that unique path is in the diff; else None. A word qualifies only when it
    carries a `.` or equals a repo-root tracked file name (`Dockerfile`, `Makefile`), so a
    plain word never names a file. tracked=None (git unavailable) never clears."""
    if tracked is None or not words:
        return None
    by_base: dict[str, list[str]] = {}
    for f in tracked:
        by_base.setdefault(PurePosixPath(f).name, []).append(f)
    root_files = {f for f in tracked if "/" not in f}
    changed = set(changed_files)
    for w in words:
        if "." not in w and w not in root_files:
            continue
        paths = by_base.get(w, [])
        if len(paths) == 1 and paths[0] in changed:
            return (w, paths[0])
    return None


# Heading identifier shape for the diff-content clearance in phase_omission_items:
# letter/underscore start, >= 6 chars, and an inner underscore joining two alphanumerics
# (`stage_pytest`, `SHELLCHECK_OPTS`). Plain words, all-caps words without an underscore
# and camelCase brand words (`GitHub`) never qualify.
_IDENTIFIER_SHAPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{5,}$")
_IDENTIFIER_JOIN = re.compile(r"[A-Za-z0-9]_[A-Za-z0-9]")


def _added_lines(diff_text: str) -> list[str]:
    """Content of every added line of a unified diff (leading `+` dropped). File headers
    (`+++ `), removed lines and context lines are excluded."""
    return [ln[1:] for ln in diff_text.splitlines()
            if ln.startswith("+") and not ln.startswith("+++ ")]


def _heading_identifiers(words: list[str]) -> list[str]:
    """Heading words that are code identifiers (see _IDENTIFIER_SHAPE), deduped, in order."""
    out: list[str] = []
    for w in words:
        tok = w[1:] if w.startswith("$") else w
        if tok.endswith("()"):
            tok = tok[:-2]
        if _IDENTIFIER_SHAPE.match(tok) and _IDENTIFIER_JOIN.search(tok) and tok not in out:
            out.append(tok)
    return out


def _content_matched_identifier(words: list[str], added: list[str]) -> str | None:
    """First heading identifier present as a whole token on an added diff line, else None."""
    for ident in _heading_identifiers(words):
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(ident)}(?![A-Za-z0-9_])")
        if any(pat.search(ln) for ln in added):
            return ident
    return None


def phase_omission_items(plan: PlanInfo, changed_files: list[str],
                         tracked_files: list[str] | tuple[str, ...] | None = None,
                         notes: list[str] | None = None,
                         *, diff_text: str | None = None) -> list[str]:
    """`MISSING-PHASE:` items for plan phases with evidence paths none of which the diff touched.

    Exempt, in order: a phase whose heading carries an all-S `[phases: S]` marker
    (bookkeeping), a phase number named in `## Out of Scope` (declared deferred), a phase
    carrying an honoured `**No diff:**` marker, a phase whose heading, body and Files line
    cite no path at all (no evidence = cannot verify = skip), and a phase none of whose citations
    can name a repo path (uncheckable). A citation is a repo-path candidate when `_touched`
    matches it against the diff or against `git ls-files`; a mixed phase is checked on its
    candidates alone. A phase that would hold is cleared when a bare word in its HEADING
    names a tracked file by a basename unique in `git ls-files` and that file is in the
    diff (`HEADING-NAMED-PHASE:` note); the word must carry a `.` or be a repo-root file name. `tracked_files=None` reads `_tracked_files()` and, when that is
    unavailable, keeps every citation a candidate (fail closed, today's behaviour); an
    explicit empty list means nothing is tracked. Empty when the plan was not found or has
    no parsed phases, so a plan-blind run and every pre-existing PlanInfo literal produce
    nothing. Report-only: the items flow into advisory condition (3) via check();
    fidelity.build_work_list excludes them from the fixer loop.

    A phase citing a contract placeholder (`ibl5/migrations/NNN_<slug>.sql` or `.php`,
    `ibl5/docs/decisions/NNNN-<slug>.md`, `ibl5/scripts/undo/NNN_<slug>.sql`) is cleared
    when a changed file in that directory carries the same suffix under any number
    (`_placeholder_deliverable`).

    A phase that would still hold is cleared when `diff_text` is a non-empty string and a
    heading identifier (underscore-joined, 6+ chars, see `_heading_identifiers`) appears as
    a whole token on an added diff line. `None`, an empty diff, or an error while matching
    keeps the hold (fail closed, today's behaviour).

    When the phase carries a `**Files:**` line with at least one repo-path candidate, only
    those paths are checked and the item ends with a `[Files line only]` tag after the closing paren. A Files
    line with no candidate falls back to every cited path and appends a
    `FILES-LINE-FALLBACK:` note.

    `notes` is an out-param like `resolutions` on `check`. Each exemption appends one
    `NO-DIFF-PHASE:` / `UNCHECKABLE-PHASE:` / `NON-REPO-CITATION:` / `PLACEHOLDER-MATCHED-PHASE:`
    / `CONTENT-MATCHED-PHASE:` / `CONTENT-MATCH-ERROR:` line, and a rejected marker appends
    `NO-DIFF-IGNORED:`. Notes are never returned as items, so they never hold a PR.
    """
    if not plan.found or not plan.phases:
        return []
    deferred = set(plan.deferred_phase_numbers)
    added: list[str] | None = None
    items: list[str] = []
    for ph in plan.phases:
        if ph.bookkeeping or ph.number in deferred:
            continue
        if ph.no_diff_rejected and not ph.no_diff_reason:
            _note(notes, f"NO-DIFF-IGNORED: phase {ph.number} — **No diff:** reason under "
                         f"{NO_DIFF_MIN_REASON} chars; phase checked as unmarked")
        if ph.no_diff_reason:
            _note(notes, f"NO-DIFF-PHASE: {ph.number} — {ph.heading[:80]} "
                         f"(exempt: {ph.no_diff_reason[:80]})")
            continue
        if not ph.evidence_paths and not ph.files_line_paths:
            continue
        hit = _placeholder_deliverable(ph.evidence_paths, changed_files)
        if hit:
            _note(notes, f"PLACEHOLDER-MATCHED-PHASE: {ph.number} — {ph.heading[:80]} "
                         f"(placeholder {hit[0]} shipped as {hit[1]})")
            continue
        tracked = tracked_files if tracked_files is not None else _tracked_files()
        dropped: list[str] = []
        cands: list[str] = []
        files_only = False
        if ph.files_line_paths:
            cands = _repo_path_candidates(ph.files_line_paths, changed_files, tracked, dropped)
            files_only = bool(cands)
            if not files_only:
                _note(notes, f"FILES-LINE-FALLBACK: {ph.number} — **Files:** line gave no "
                             f"repo-path candidate; phase checked on every cited path")
                dropped = []
        if not files_only:
            cands = _repo_path_candidates(ph.evidence_paths, changed_files, tracked, dropped)
        for tok in dropped:
            _note(notes, f"NON-REPO-CITATION: {ph.number} — {tok[:80]} "
                         f"(leading / or ~/ and no exact, suffix, or directory match)")
        if not cands:
            sample = ", ".join(ph.evidence_paths[:3])
            more = f" (+{len(ph.evidence_paths) - 3} more)" if len(ph.evidence_paths) > 3 else ""
            _note(notes, f"UNCHECKABLE-PHASE: {ph.number} — {ph.heading[:80]} "
                         f"(no repo-path citation among {sample}{more})")
            continue
        if any(_touched(p, changed_files) for p in cands):
            continue
        named = _heading_named_change(ph.heading_words, changed_files, tracked)
        if named:
            _note(notes, f"HEADING-NAMED-PHASE: {ph.number} — {ph.heading[:80]} "
                         f"(heading names {named[0]}, changed as {named[1]})")
            continue
        content_ident: str | None = None
        if isinstance(diff_text, str) and diff_text:
            try:
                added = _added_lines(diff_text)
                content_ident = _content_matched_identifier(ph.heading_words, added)
            except Exception as exc:  # noqa: BLE001
                content_ident = None  # fail closed: hold as today
                _note(notes, f"CONTENT-MATCH-ERROR: {ph.number} — {type(exc).__name__}; "
                             f"phase checked without diff content")
        if content_ident:
            _note(notes, f"CONTENT-MATCHED-PHASE: {ph.number} — {ph.heading[:80]} "
                         f"(heading identifier {content_ident} on an added diff line)")
            continue
        sample = ", ".join(cands[:3])
        more = f" (+{len(cands) - 3} more)" if len(cands) > 3 else ""
        scope = " [Files line only]" if files_only else ""
        items.append(f"MISSING-PHASE: {ph.number} — {ph.heading[:80]} "
                     f"(phase cites {sample}{more}; none appeared in the diff){scope}")
    return items


def _matrix_assertion_argv(script: str, plan_path: str, diff_path: str,
                           body_path: str) -> list[str]:
    return [script, plan_path, diff_path, body_path]


def _matrix_assertion_items(plan: PlanInfo, diff_body: str, pr_body: str,
                            script: str | None = None) -> list[str]:
    """`UNREALISED-ASSERTION:` items from bin/lib/plan-matrix-assertions.

    Fail-CLOSED on an unrunnable script (OSError, exit >= 2): a gate that reports
    clean when it could not run is the silent pass this check exists to remove.

    An empty `plan.path` means the plan came from `content_override` (replay
    fixtures, hand-built PlanInfo in tests): there is no file for the script to
    read, so the check does not apply. A live plan always carries its disk path.
    """
    if not plan.path:
        return []
    script = script or _MATRIX_ASSERTIONS_SCRIPT
    with tempfile.TemporaryDirectory(prefix="matrix-assert-") as td:
        diff_path = os.path.join(td, "diff.patch")
        body_path = os.path.join(td, "pr-body.md")
        with open(diff_path, "w") as fh:
            fh.write(diff_body)
        with open(body_path, "w") as fh:
            fh.write(pr_body or "")
        try:
            proc = subprocess.run(
                _matrix_assertion_argv(script, plan.path, diff_path, body_path),
                capture_output=True, text=True, check=False)
        except OSError as e:
            return [f"UNREALISED-ASSERTION: matrix-assertion check unavailable ({e.__class__.__name__})"]
    if proc.returncode >= 2 or proc.returncode < 0:
        first = public_cut.cut((proc.stderr.strip().splitlines() or ["no stderr"])[0], 120)
        return [f"UNREALISED-ASSERTION: matrix-assertion check unavailable (exit {proc.returncode}: {first})"]
    return [ln.strip() for ln in proc.stdout.splitlines()
            if ln.strip().startswith("UNREALISED-ASSERTION:")]


def _method_declared(name: str, text: str) -> bool:
    """True when `text` declares `name`: a PHP/Python `function name` / `def name`, or a
    bash-style bare `name() {` anchored at start of line (optional diff `+` and indent)
    so a call site like `$this->name()` never counts (backlog#1133). A Go `func Name(` or
    receiver `func (r *T) Name(` declaration also counts, anchored at line start (optional
    diff `+` or indent); generic `Name[` is accepted (backlog#1934)."""
    return re.search(
        rf"(function|def)\s+{re.escape(name)}\b"
        rf"|^[+\s]*{re.escape(name)}\s*\(\s*\)"
        rf"|^[+\s]*func\s+(\([^)]*\)\s*)?{re.escape(name)}\s*[\[(]",
        text,
        re.MULTILINE,
    ) is not None


def _label_present(name: str, text: str) -> bool:
    """True when the hyphenated test-case label `name` appears whole in `text`.

    A bash test-case label (`step67-skipped-no-plan`) is never a `function`/`def`
    declaration; it shows up as a `case` arm, a `run_case` argument, or a fixture name.
    The match is bounded on both sides by a non-label character so `step67-clean` does
    not satisfy `step67-clean-extended` and a dash-segment prefix never counts."""
    return re.search(
        rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])", text) is not None


def _required_name_present(name: str, text: str) -> bool:
    """Dispatch: a hyphenated label is checked by literal presence, anything else by declaration."""
    return _label_present(name, text) if "-" in name else _method_declared(name, text)


def _method_in_changed_tree(name: str, changed_files: list[str],
                            read_file: Callable[[str], str | None],
                            cache: dict[str, str | None]) -> str | None:
    """The first changed path whose PR-tree text declares `name` (or, for a hyphenated label, whose text contains it whole), else None.

    Reads ONLY paths from `changed_files`: a method that exists untouched elsewhere in
    the repo must still be MISSING-METHOD, or "write new test X" passes when X was never
    written. Any reader error or None is treated as "not here" (fail closed: the item
    stays). `cache` memoises one read per path across the required-method loop.
    """
    for path in changed_files:
        if path not in cache:
            try:
                cache[path] = read_file(path)
            except Exception:
                cache[path] = None
        text = cache[path]
        if text and _required_name_present(name, text):
            return path
    return None


def _run_only_tracked(tok: str, tracked: set[str]) -> bool:
    """True when a `(run-only)` token names a tracked file, or a tracked directory
    (a `-snapshots` dir is a token; `git ls-files` lists only the files inside it).
    Exact repo-relative match on purpose: bin/check-plan gate [RO] already demands the
    base-branch path, so a suffix or basename tolerance here would only widen the
    arming-condition-(3) exemption past what the authoring gate checked."""
    if tok in tracked:
        return True
    prefix = tok.rstrip("/") + "/"
    return any(p.startswith(prefix) for p in tracked)


def check(plan: PlanInfo, changed_files: list[str], diff_body: str = "",
          phase5_status: str | None = None,
          resolutions: dict[str, str] | None = None,
          pr_body: str = "",
          tracked_files: list[str] | tuple[str, ...] | None = None,
          notes: list[str] | None = None,
          read_file: Callable[[str], str | None] | None = None) -> list[str]:
    """Returns unresolved `MISSING:` / `MISSING-FILE:` / `MISSING-METHOD:` /
    `UNMET-CONTRACT:` / `MISSING-PHASE:` / `UNREALISED-ASSERTION:` items (empty = clean).

    A planned token listed in `plan.no_change_test_paths` (every planning row is a
    Visual-regression row marked `(no-change)`) never yields `MISSING:`.

    A planned token listed in `plan.run_only_test_paths` (every planning row marked
    `(run-only)`) is skipped only when it names a tracked file or directory; otherwise
    MISSING is kept and a `RUN-ONLY-REFUSED:` note records why.

    A planned token in `plan.reference_only_test_paths` (the plan's own Critical Files
    reference marker or Out of Scope no-edit line names it, no veto fired) is skipped
    under the same trackedness rule, with a `REFERENCE-ONLY:` note; a vetoed or
    untracked token keeps MISSING and gets a `REFERENCE-ONLY-REFUSED:` note.

    `UNMET-CONTRACT:` items are produced even when the plan has no Verification
    Matrix — a matrix-less doc/tooling plan is exactly what `evidence-present`
    exists for.

    Resolution (authoring the test / making the change / PR-comment noting the
    cut) is a downstream action; this function only detects.

    diff_body defaults to "" (fail-open): a missed caller silently no-ops the
    MISSING-METHOD loop instead of raising TypeError mid-run and aborting a live
    /post-plan. See plan Architectural trade-offs § conformance.check fail-open.

    resolutions, when a dict is passed, is filled with token -> actual path for
    each token that matched by suffix or basename rather than exactly.

    tracked_files and notes are forwarded to phase_omission_items (see there); notes,
    when a list is passed, collects the phase exemption lines (including one
    NON-REPO-CITATION: line per dropped citation).

    read_file, when given, is called with each path in changed_files to fetch that file's
    text from the PR tree; a required method the diff hunks never show but a changed file
    declares is then present (PRs #2708, #2772, #2707). None (the default) disables the
    fallback. Only changed files are read, never the whole repo.

    A required name containing `-` (a bash test-case label from a hyphenated Required Test
    Methods bullet) is satisfied by its whole-token literal presence in the diff or a
    changed file; a `function`/`def` declaration is required for every other name.
    """
    if not plan.found:
        return []
    items: list[str] = _contract_items(plan, changed_files, phase5_status)
    # Runs before the has_matrix gate on purpose: a matrix-less doc/tooling plan still
    # has phases, and a phase that shipped nothing is the same defect either way.
    items.extend(phase_omission_items(plan, changed_files, tracked_files, notes,
                                      diff_text=diff_body))
    if not plan.has_matrix:
        return items
    _tracked: set[str] | None = None  # lazy; only a (run-only) or reference-only miss pays for git ls-files
    for t in plan.planned_test_paths:
        if t in plan.no_change_test_paths:
            # Every row planning this token is a Visual-regression row marked
            # `(no-change)`: the planned outcome IS an untouched baseline, so an
            # absent diff entry is the pass condition, not a missing test
            # (backlog#1222). parse_no_change_test_paths already refused the
            # exemption when any unmarked row shares the token.
            continue
        hit = _resolve(t, changed_files)
        if hit is None:
            if t in plan.run_only_test_paths:
                # Every row planning this token is marked `(run-only)`: the plan
                # runs an existing test and writes nothing, so an absent diff entry
                # is the pass condition. Honored only for a file tracked in the PR
                # tree; git unavailable (tracked None) keeps MISSING (fail closed).
                if _tracked is None:
                    _tr = tracked_files if tracked_files is not None else _tracked_files()
                    _tracked = set(_tr) if _tr is not None else set()
                if _run_only_tracked(t, _tracked):
                    _note(notes, f"RUN-ONLY: {t} — every planning row marked (run-only) and the file is tracked; MISSING skipped")
                    continue
                _note(notes, f"RUN-ONLY-REFUSED: {t} — marked (run-only) but not a tracked file; MISSING kept")
            if t in plan.reference_only_test_paths:
                # The plan itself declares this token reference-only: a Critical Files
                # reference marker and/or an Out of Scope no-edit line on the same path,
                # with no creation cue on any planning row and no edit-verb citation in
                # any phase body (planfile.parse_reference_only_test_paths). PR #3511:
                # `.github/workflows/e2e-tests.yml` named as the CI env of an E2E row
                # held arming condition (3) for a file the plan never edits. Same
                # trackedness rule as (run-only): an untracked path or git unavailable
                # keeps MISSING (fail closed).
                if _tracked is None:
                    _tr = tracked_files if tracked_files is not None else _tracked_files()
                    _tracked = set(_tr) if _tr is not None else set()
                if _run_only_tracked(t, _tracked):
                    _note(notes, f"REFERENCE-ONLY: {t} — {plan.reference_only_test_paths[t]}; tracked file; MISSING skipped")
                    continue
                _note(notes, f"REFERENCE-ONLY-REFUSED: {t} — {plan.reference_only_test_paths[t]} but not a tracked file; MISSING kept")
            elif t in plan.reference_only_refusals:
                _note(notes, f"REFERENCE-ONLY-REFUSED: {t} — {plan.reference_only_refusals[t]}; MISSING kept")
            items.append(f"MISSING: {t} (matrix planned a test the diff never wrote)")
        elif resolutions is not None and hit != t:
            resolutions[t] = hit
    for path, _annotation, exempt in plan.critical_files:
        if exempt:
            continue
        hit = _resolve(path, changed_files)
        if hit is None:
            items.append(f"MISSING-FILE: {path} (plan Critical File never appeared in the diff)")
        elif resolutions is not None and hit != path:
            resolutions[path] = hit
    if diff_body:
        tree_cache: dict[str, str | None] = {}
        for m in plan.required_test_methods:
            if _required_name_present(m, diff_body):
                continue
            if read_file is not None:
                where = _method_in_changed_tree(m, changed_files, read_file, tree_cache)
                if where is not None:
                    _note(notes, f"METHOD-IN-TREE: {m} — declared in {where} "
                                 f"(changed file; the diff hunks omitted the declaration line)")
                    continue
            items.append(f"MISSING-METHOD: {m} (plan required a test method the diff never wrote)")
        items.extend(_matrix_assertion_items(plan, diff_body, pr_body))
    return items


def _git_lines(args: list[str], cwd: str) -> list[str]:
    """Non-empty stdout lines from a read-only git command, [] on any failure.

    Fail-open on purpose: a repo with no `origin/master` ref, or no commits at all,
    must still let the seam report on the ranges that DO resolve rather than abort.
    An empty union degrades to "nothing changed", which surfaces as MISSING items the
    impl agent can see — never as a silent exit 0.
    """
    try:
        proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                              text=True, check=False)
    except OSError:
        return []
    if proc.returncode != 0:
        return []
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def _git_names(args: list[str], cwd: str) -> list[str]:
    """NUL-split path list from a read-only git name listing, [] on any failure.

    Inserts `-z` after the subcommand so a name with a space, quote or non-ASCII
    byte comes back verbatim. Same fail-open contract as `_git_lines`.
    """
    try:
        proc = subprocess.run(["git", args[0], "-z", *args[1:]], cwd=cwd,
                              capture_output=True, text=True, check=False)
    except OSError:
        return []
    if proc.returncode != 0:
        return []
    return [p for p in proc.stdout.split("\0") if p]


def _changed_files(repo_root: str) -> list[str]:
    """Order-preserving three-way union of the paths this branch has touched.

    Committed (merge-base range) + uncommitted tracked + untracked-not-ignored.
    The third arm is why a brand-new test file counts as PRESENT before its first
    commit; `--exclude-standard` honors every gitignore source so build droppings
    never enter the set. `--no-renames` lists a rename as its old path plus its new
    path, matching `LiveGit.conformance_files` so this seam and post-plan Phase 5.0
    agree on a renamed Critical File.
    """
    seen: list[str] = []
    for args in (["diff", "--no-renames", "--name-only", "origin/master...HEAD"],  # git-names-ok: _git_names inserts -z
                 ["diff", "--no-renames", "--name-only", "HEAD"],
                 ["ls-files", "--others", "--exclude-standard"]):
        for path in _git_names(args, repo_root):
            if path not in seen:
                seen.append(path)
    return seen


def early_missing_items(plan: PlanInfo, changed_files: list[str]) -> list[str]:
    """The LLM-free, diff-content-free slice of condition 3.

    Runs `check()` with no diff body and no Phase 5 status, then keeps only
    `MISSING:` and `MISSING-FILE:` items. `MISSING-METHOD:`, `UNMET-CONTRACT`,
    `UNREALISED-ASSERTION` and `MISSING-PHASE` need inputs that exist only
    later in a run, so they are excluded by construction.
    """
    raw = check(plan, changed_files, diff_body="", phase5_status=None)
    return [i for i in raw
            if i.startswith("MISSING:") or i.startswith("MISSING-FILE:")]


def main(argv: list[str] | None = None) -> int:
    """One-shot Phase 5.0 conformance seam for impl-time pre-handoff checking.

    usage: python3 -m harness.conformance <abs-plan-path> [repo-root]

    Reports only `MISSING:` (a matrix-declared test path the diff never wrote) and
    `MISSING-FILE:` (a non-exempt plan Critical File the diff never touched). Those
    are the two items an implementation agent can still act on before it writes its
    handoff. `MISSING-METHOD:` is skipped structurally by passing `diff_body=""`, and
    `UNMET-CONTRACT:` items are filtered out because `phase5_status` is unknowable at
    impl time and contract checking belongs to post-plan Phase 5.0.

    Exit codes:
      0  clean — no MISSING:/MISSING-FILE: items
      1  items found — each printed to stdout, one per line
      2  could not evaluate — bad usage, non-absolute or missing plan path,
         unresolvable repo root, or `plan.found == False`

    `--phases <abs-plan-path> [repo-root]` is a separate mode for bin/lib/prefire-verify.
    It prints the `MISSING-PHASE:` items for the working tree, plus a `HINT:` line naming
    the `**No diff:**` fix. Same 0/1/2 exit contract. The default mode above never
    reports `MISSING-PHASE:`.
    """
    args = argv if argv is not None else sys.argv[1:]
    if args and args[0] == "--phases":
        return _phases_main(args[1:])
    parsed = _parse_seam_args(args, "usage: python3 -m harness.conformance <abs-plan-path> [repo-root]")
    if isinstance(parsed, int):
        return parsed
    plan, repo_root = parsed
    items = early_missing_items(plan, _changed_files(repo_root))
    for item in items:
        print(item)
    return 1 if items else 0


PHASES_USAGE = "usage: python3 -m harness.conformance --phases <abs-plan-path> [repo-root]"
PHASES_HINT = ("HINT: a phase above shows no diff. If its work already landed on master, "
               "add `**No diff:** landed on master in <sha> (#PR)` to that phase body, "
               "or list the phase number under `## Out of Scope`. Otherwise do the "
               "phase's work.")


def _phases_main(args: list[str]) -> int:
    """`--phases` seam for bin/lib/prefire-verify: MISSING-PHASE items on the working tree."""
    parsed = _parse_seam_args(args, PHASES_USAGE)
    if isinstance(parsed, int):
        return parsed
    plan, repo_root = parsed
    notes: list[str] = []
    try:
        tracked = _git_names(["ls-files"], repo_root)  # git-names-ok: _git_names inserts -z
        items = phase_omission_items(plan, _changed_files(repo_root), tracked_files=tracked, notes=notes)
    except Exception as exc:  # noqa: BLE001 - any failure means the seam cannot evaluate
        print(f"conformance --phases: could not evaluate: {exc}", file=sys.stderr)
        return 2  # phases could not evaluate
    for item in items:
        print(item)
    if items:
        print(PHASES_HINT)
    return 1 if items else 0  # phases mode


def _parse_seam_args(args: list[str], usage: str) -> tuple[PlanInfo, str] | int:
    """Validate `<abs-plan-path> [repo-root]`; the exit code on error, else (plan, repo_root)."""
    from .planfile import locate_plan  # local import keeps module-level cycle-free

    if not args or len(args) > 2:
        print(usage, file=sys.stderr)
        return 2
    plan_path = args[0]
    if not os.path.isabs(plan_path):
        print(f"conformance: plan path must be absolute, got {plan_path!r}",
              file=sys.stderr)
        return 2
    if not os.path.isfile(plan_path):
        print(f"conformance: plan path does not exist: {plan_path}", file=sys.stderr)
        return 2
    if len(args) == 2 and args[1]:
        repo_root = args[1]
    else:
        roots = _git_lines(["rev-parse", "--show-toplevel"], os.getcwd())
        if not roots:
            print("conformance: could not resolve repo root from cwd; "
                  "pass it as the second argument", file=sys.stderr)
            return 2
        repo_root = roots[0]
    if not os.path.isdir(repo_root):
        print(f"conformance: repo root is not a directory: {repo_root}",
              file=sys.stderr)
        return 2
    plan = locate_plan(slug=None, plans_dir=None, explicit_path=plan_path)
    if not plan.found:
        # The vacuous-pass guard. check() returns [] for an unfound plan, so
        # falling through here would print nothing and exit 0 on an unreadable
        # plan — a clean verdict nobody earned.
        print(f"conformance: plan not readable as a plan file: {plan_path}",
              file=sys.stderr)
        return 2
    return plan, repo_root


if __name__ == "__main__":
    sys.exit(main())
