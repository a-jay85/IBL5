"""Opt-in corpus diff for the ADR (backlog#1169) and undo (backlog#2796) renumber tiers.

Runs only with POSTPLAN_CORPUS_DIFF=1. CI never sets it and has no plan corpus, so
the test skips there. With the flag set the run asked for the diff, so a missing
corpus is a hard failure, never a skip.

BEFORE = _resolve with _renumbered_adr stubbed to None (byte-identical to the
pre-#1169 code path). AFTER = the real _resolve. Every token whose resolution
differs must be an ADR path that matches _ADR_TOKEN; every other token must
resolve identically. The flip set is printed, never pinned: the corpus grows.
"""
import glob
import os
import re
import subprocess
from pathlib import PurePosixPath

import pytest

from harness import conformance, planfile
from harness.planfile import locate_plan

_REPO_ROOT = str(PurePosixPath(os.path.abspath(__file__)).parents[3])
_ADR_PREFIX = "ibl5/docs/decisions/"


def _corpus_tokens(plans_dir: str) -> tuple[int, set[str]]:
    paths = [p for p in sorted(glob.glob(os.path.join(plans_dir, "*.md")))
             if not p.endswith("-shared-context.md")]
    toks: set[str] = set()
    for p in paths:
        info = locate_plan("corpus", explicit_path=p)
        if not info.found:
            continue
        toks.update(path for path, _ann, exempt in info.critical_files if not exempt)
        toks.update(info.planned_test_paths)
    return len(paths), toks


def _tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=_REPO_ROOT,
                         capture_output=True, text=True, check=True).stdout
    return [f for f in out.split("\n") if f]


def _is_adr_tier_token(tok: str) -> bool:
    """True when `tok` is one the ADR renumber tier may resolve (numbered or `NNNN`)."""
    return conformance._ADR_TOKEN.match(tok.strip().strip("/")) is not None


def test_adr_tier_flips_only_adr_tokens(monkeypatch):
    if os.environ.get("POSTPLAN_CORPUS_DIFF") != "1":
        pytest.skip("SKIP: set POSTPLAN_CORPUS_DIFF=1 to diff the local plan corpus")
    plans_dir = os.environ.get("PLANS_DIR") or os.path.expanduser("~/claude-plans")
    # Explicit opt-in: a missing corpus is a failed run, never a silent skip.
    assert os.path.isdir(plans_dir), f"POSTPLAN_CORPUS_DIFF=1 but no plan corpus at {plans_dir}"

    scanned, toks = _corpus_tokens(plans_dir)
    assert scanned > 0, f"no *.md plans under {plans_dir}"
    files = _tracked_files()

    real_adr = conformance._renumbered_adr
    monkeypatch.setattr(conformance, "_renumbered_adr", lambda *a, **k: None)
    before = {t: conformance._resolve(t, files) for t in toks}
    monkeypatch.setattr(conformance, "_renumbered_adr", real_adr)
    after = {t: conformance._resolve(t, files) for t in toks}

    flips = sorted(t for t in toks if before[t] != after[t])
    print(f"scanned={scanned} tokens={len(toks)} flips={len(flips)}")
    for t in flips:
        print(f"  {t} -> {after[t]}")

    non_adr = [t for t in flips if not _is_adr_tier_token(t)]
    assert non_adr == [], f"non-ADR tokens changed resolution: {non_adr}"
    for t in flips:
        assert before[t] is None, f"{t} resolved before the ADR tier and changed: {before[t]} -> {after[t]}"
        assert after[t] is not None and after[t].startswith(_ADR_PREFIX)
    same = [t for t in toks if t not in flips]
    assert all(before[t] == after[t] for t in same)


def test_untouched_phase_item_carries_missing_phase_prefix():
    """Mutation caught: the `MISSING-PHASE:` item prefix renamed in phase_omission_items.

    Runs without the corpus flag: explicit tracked_files keeps it off git.
    """
    from harness.planfile import parse_phases
    from harness.state import PlanInfo

    plan = PlanInfo(found=True, has_matrix=True,
                    phases=parse_phases("## Phase 1: Mask the stack\n\nEdit `bin/wt-up`.\n"))
    items = conformance.phase_omission_items(plan, ["bin/other"], tracked_files=["bin/wt-up"])
    assert len(items) == 1
    assert items[0].startswith("MISSING-PHASE: 1 ")


def test_adr_flip_filter_accepts_placeholder_and_rejects_other_dirs():
    """Mutation caught: `_ADR_RENUMBER` in `_is_adr_tier_token` (red on every NNNN flip)."""
    assert _is_adr_tier_token("ibl5/docs/decisions/NNNN-add-thing.md")
    assert _is_adr_tier_token("ibl5/docs/decisions/0203-add-thing.md")
    assert not _is_adr_tier_token("ibl5/docs/decisions/README.md")
    assert not _is_adr_tier_token("ibl5/migrations/NNN_add_thing.sql")


def test_undo_tier_flips_only_undo_tokens(monkeypatch):
    if os.environ.get("POSTPLAN_CORPUS_DIFF") != "1":
        pytest.skip("SKIP: set POSTPLAN_CORPUS_DIFF=1 to diff the local plan corpus")
    plans_dir = os.environ.get("PLANS_DIR") or os.path.expanduser("~/claude-plans")
    assert os.path.isdir(plans_dir), f"POSTPLAN_CORPUS_DIFF=1 but no plan corpus at {plans_dir}"

    scanned, toks = _corpus_tokens(plans_dir)
    assert scanned > 0, f"no *.md plans under {plans_dir}"
    files = _tracked_files()

    real_undo = conformance._renumbered_undo
    # Every token the tier can touch: any that names the directory, plus any the tier
    # answers for regardless of its directory (catches a widened _UNDO_TOKEN).
    cands = {t for t in toks
             if "scripts/undo" in t or real_undo(t.strip().strip("/"), files) is not None}
    monkeypatch.setattr(conformance, "_renumbered_undo", lambda *a, **k: None)
    before = {t: conformance._resolve(t, files) for t in cands}
    monkeypatch.setattr(conformance, "_renumbered_undo", real_undo)
    after = {t: conformance._resolve(t, files) for t in cands}

    flips = sorted(t for t in cands if before[t] != after[t])
    print(f"undo tier: scanned={scanned} tokens={len(toks)} candidates={len(cands)} flips={len(flips)}")
    for t in flips:
        print(f"  {t} -> {after[t]}")
    for t in flips:
        assert before[t] is None, f"{t} resolved before the undo tier: {before[t]} -> {after[t]}"
        assert conformance._UNDO_TOKEN.match(t.strip().strip("/")), f"non-undo token flipped: {t}"
        assert after[t] is not None and after[t].startswith("ibl5/scripts/undo/")


def test_undo_parser_change_adds_only_undo_placeholders(monkeypatch):
    if os.environ.get("POSTPLAN_CORPUS_DIFF") != "1":
        pytest.skip("SKIP: set POSTPLAN_CORPUS_DIFF=1 to diff the local plan corpus")
    plans_dir = os.environ.get("PLANS_DIR") or os.path.expanduser("~/claude-plans")
    paths = [p for p in sorted(glob.glob(os.path.join(plans_dir, "*.md")))
             if not p.endswith("-shared-context.md")]
    assert paths, f"POSTPLAN_CORPUS_DIFF=1 but no *.md plans under {plans_dir}"

    real = planfile._UNDO_PLACEHOLDER_TOKEN
    added_total = []
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        monkeypatch.setattr(planfile, "_UNDO_PLACEHOLDER_TOKEN", re.compile(r"(?!)"))
        before = [ph.evidence_paths for ph in planfile.parse_phases(text)]
        monkeypatch.setattr(planfile, "_UNDO_PLACEHOLDER_TOKEN", real)
        after = [ph.evidence_paths for ph in planfile.parse_phases(text)]
        assert len(before) == len(after), p
        for b, a in zip(before, after):
            assert set(b) <= set(a), f"{p}: evidence lost {set(b) - set(a)}"
            added_total += [(p, t) for t in set(a) - set(b)]

    print(f"undo parser: scanned={len(paths)} added={len(added_total)}")
    for p, t in added_total:
        print(f"  {os.path.basename(p)}: {t}")
    for p, t in added_total:
        assert real.match(t), f"{p}: non-undo token added: {t}"
