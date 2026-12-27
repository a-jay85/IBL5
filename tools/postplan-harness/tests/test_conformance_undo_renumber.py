"""Renumber tolerance for `ibl5/scripts/undo/NNN_<slug>.sql` (backlog#2796).

`test_guard_*` hold before and after the change. Each docstring names the mutation it kills.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.conformance import _resolve, check, phase_omission_items
from harness.planfile import parse_phases
from harness.state import PlanInfo

_UNDO = "ibl5/scripts/undo/"
_MIG = "ibl5/migrations/"


def _plan_with_critical(*paths: str) -> PlanInfo:
    return PlanInfo(found=True, has_matrix=True,
                    critical_files=[(p, "", False) for p in paths])


def _missing(items, needle):
    return any("MISSING-FILE" in i and needle in i for i in items)


def test_guard_undo_different_suffix_stays_missing():
    """Mutation caught: drop the suffix comparison in `_renumbered_undo`."""
    items = check(_plan_with_critical(_UNDO + "NNN_add_thing.sql"), [_UNDO + "250_other_thing.sql"])
    assert _missing(items, "NNN_add_thing.sql")


def test_guard_undo_two_same_suffix_hits_stays_missing():
    """Mutation caught: `undo_hits[0] if undo_hits else None`."""
    items = check(_plan_with_critical(_UNDO + "NNN_add_thing.sql"),
                  [_UNDO + "250_add_thing.sql", _UNDO + "251_add_thing.sql"])
    assert _missing(items, "NNN_add_thing.sql")


def test_guard_undo_token_ignores_same_suffix_migration():
    """Mutation caught: `_UNDO_RENUMBER` widened to the migrations directory."""
    for tok in ("NNN_add_thing.sql", "249_add_thing.sql"):
        items = check(_plan_with_critical(_UNDO + tok), [_MIG + "250_add_thing.sql"])
        assert _missing(items, tok)


def test_guard_migration_token_ignores_same_suffix_undo():
    """Mutation caught: `_UNDO_TOKEN` widened to the migrations directory."""
    for tok in ("NNN_add_thing.sql", "249_add_thing.sql"):
        items = check(_plan_with_critical(_MIG + tok), [_UNDO + "250_add_thing.sql"])
        assert _missing(items, tok)


def test_guard_other_scripts_directory_gets_no_tolerance():
    """Mutation caught: `_UNDO_TOKEN` prefix widened to `ibl5/scripts/[^/]+/`."""
    tok = "ibl5/scripts/redo/249_add_thing.sql"
    assert _resolve(tok, ["ibl5/scripts/redo/250_add_thing.sql"]) is None
    assert _resolve(tok, [_UNDO + "250_add_thing.sql"]) is None
    assert _resolve("ibl5/scripts/249_add_thing.sql", ["ibl5/scripts/250_add_thing.sql"]) is None


def test_guard_undo_only_exact_nnn_literal():
    """Mutation caught: `[Nn]{3,4}` in `_UNDO_TOKEN`."""
    for tok in ("nnn_add_thing.sql", "NNNN_add_thing.sql", "NNNNN_add_thing.sql"):
        items = check(_plan_with_critical(_UNDO + tok), [_UNDO + "250_add_thing.sql"])
        assert _missing(items, tok)


def test_guard_undo_committed_placeholder_file_stays_missing():
    """Mutation caught: `_UNDO_RENUMBER` accepting the literal `NNN`."""
    items = check(_plan_with_critical(_UNDO + "249_add_thing.sql"), [_UNDO + "NNN_add_thing.sql"])
    assert _missing(items, "249_add_thing.sql")


def test_guard_undo_dash_separator_near_miss_stays_missing():
    """Mutation caught: separator `[_-]` in `_UNDO_TOKEN`."""
    items = check(_plan_with_critical(_UNDO + "249-add_thing.sql"), [_UNDO + "250_add_thing.sql"])
    assert _missing(items, "249-add_thing.sql")


def test_guard_same_basename_migration_still_satisfies_undo_token():
    """Characterization of an existing false clean, outside backlog#2796.

    The basename tier accepts a migration for an undo token when both share the full
    name. The follow-up issue that tightens the tier flips this assertion.
    """
    assert _resolve(_UNDO + "250_add_thing.sql", [_MIG + "250_add_thing.sql"]) == _MIG + "250_add_thing.sql"


def test_undo_nnn_placeholder_resolves_to_numbered_file():
    """Mutation caught: drop `_renumbered_undo` from the last line of `_resolve`."""
    f = _UNDO + "250_add_thing.sql"
    assert _resolve(_UNDO + "NNN_add_thing.sql", [f]) == f


def test_undo_numbered_token_resolves_after_renumber():
    """Mutation caught: `_UNDO_TOKEN` accepting only the literal `NNN`."""
    f = _UNDO + "250_add_thing.sql"
    assert _resolve(_UNDO + "249_add_thing.sql", [f]) == f


def test_undo_and_migration_pair_each_resolve_in_their_own_directory():
    """The issue's shape: one PR ships a migration and its undo script, both renumbered."""
    files = [_MIG + "250_add_thing.sql", _UNDO + "250_add_thing.sql"]
    assert _resolve(_MIG + "NNN_add_thing.sql", files) == files[0]
    assert _resolve(_UNDO + "NNN_add_thing.sql", files) == files[1]
    items = check(_plan_with_critical(_MIG + "NNN_add_thing.sql", _UNDO + "NNN_add_thing.sql"), files)
    assert not [i for i in items if i.startswith("MISSING-FILE")]


_TEMPLATE = _UNDO + "249_awards_unique_per_pid.sql"
_PHASE = ("## Phase 1: Write the rollback\n\n"
          f"Create `{_UNDO}NNN_add_thing.sql` (example). Copy the header of `{_TEMPLATE}`.\n")


def _omissions(changed):
    plan = PlanInfo(found=True, has_matrix=True, phases=parse_phases(_PHASE))
    notes: list[str] = []
    return phase_omission_items(plan, changed, tracked_files=[_TEMPLATE], notes=notes), notes


def test_parse_phases_keeps_undo_placeholder():
    """Mutation caught: drop the `_UNDO_PLACEHOLDER_TOKEN` clause in planfile.py."""
    assert _UNDO + "NNN_add_thing.sql" in parse_phases(_PHASE)[0].evidence_paths


def test_phase_cleared_by_realised_undo_placeholder():
    """Mutation caught: drop the undo fallback in `_placeholder_deliverable`."""
    items, notes = _omissions([_UNDO + "250_add_thing.sql"])
    assert items == []
    assert any(n.startswith("PLACEHOLDER-MATCHED-PHASE: 1 ") for n in notes)


def test_phase_held_when_only_the_migration_shipped():
    """Mutation caught: pair the undo placeholder with `_MIGRATION_RENUMBER`."""
    items, _ = _omissions([_MIG + "250_add_thing.sql"])
    assert len(items) == 1 and items[0].startswith("MISSING-PHASE: 1 ")


def test_parse_phases_skips_undo_placeholder_near_misses():
    """Mutation caught: drop the `.sql` ending from `_UNDO_PLACEHOLDER_TOKEN`."""
    text = (f"## Phase 1: Notes\n\nSee `{_UNDO}NNN_notes.md` (example), `{_UNDO}nnn_add_thing.sql` (example) "
            f"and `{_UNDO}NNN_<slug>.sql` (example).\n")
    evidence = parse_phases(text)[0].evidence_paths
    assert not [t for t in evidence if t == _UNDO + "NNN_notes.md" or "<slug>" in t]
