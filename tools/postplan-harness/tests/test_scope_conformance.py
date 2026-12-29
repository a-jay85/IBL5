"""scope_conformance.scope_notes: the harness side of bin/lib/plan-scope-conformance.

Every test runs the real helper script. Plans are files under tmp_path, because the
helper reads the plan from disk.
"""
import json
import os
import re
import time
from pathlib import Path

import pytest

from harness import conformance, scope_conformance
from harness.classify import (SCOPE_NOTES_BEGIN, SCOPE_NOTES_END, render_scope_notes,
                              upsert_scope_notes)
from harness.scope_conformance import _added_paths, scope_notes
from harness.state import HarnessError, PlanInfo

FIXTURES = Path(__file__).parent / "fixtures"
SCOPE_1996 = FIXTURES / "scope-1996"


def _plan(tmp_path, critical: list[str], name: str = "plan.md") -> PlanInfo:
    lines = ["# Plan", "", "## Critical Files", ""]
    lines += [f"- `{p}` (modified)" for p in critical]
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n")
    return PlanInfo(found=True, path=str(path))


def _diff(modified: list[str], added: list[str]) -> str:
    out = []
    for p in added:
        out += [f"diff --git a/{p} b/{p}", "new file mode 100644", "index 0000000..1111111",
                "--- /dev/null", f"+++ b/{p}", "@@ -0,0 +1 @@", "+x"]
    for p in modified:
        out += [f"diff --git a/{p} b/{p}", "index 1111111..2222222 100644",
                f"--- a/{p}", f"+++ b/{p}", "@@ -1 +1 @@", "-x", "+y"]
    return "\n".join(out) + "\n"


def _unplanned(notes):
    return [n for n in notes if n.startswith("unplanned ")]


def _gaps(notes):
    return [n for n in notes if n.startswith("gap ")]


def test_scope_notes_flags_unplanned_path(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    notes = scope_notes(plan, ["ibl5/a.php", "ibl5/rogue.php"], "", "")
    unplanned = _unplanned(notes)
    assert len(unplanned) == 1
    assert unplanned[0].startswith("unplanned ibl5/rogue.php (")


@pytest.mark.parametrize("fence", ["~~~", "```"])
def test_scope_notes_fenced_matrix_row_declares_nothing(tmp_path, fence):
    """An example row inside a fence must not widen the declared scope; a visible row must."""
    plan = _plan(tmp_path, ["ibl5/a.php"])
    header = "| # | What to verify | Test type | Timing | Test file / location |"
    row = "| {} | x | PHPUnit | post-impl | `ibl5/tests/{}Test.php` |"
    with open(plan.path, "a") as f:
        f.write("\n".join(["", "## Verification Matrix", "", header, "|---|---|---|---|---|",
                           row.format(1, "Real"), "", fence, header, row.format(2, "Example"),
                           fence, ""]))
    notes = scope_notes(plan, ["ibl5/a.php", "ibl5/tests/RealTest.php",
                               "ibl5/tests/ExampleTest.php"], "", "")
    assert [n.split(" (")[0] for n in _unplanned(notes)] == ["unplanned ibl5/tests/ExampleTest.php"]


@pytest.mark.parametrize("fence", ["~~~", "```"])
def test_scope_notes_fenced_matrix_heading_keeps_the_real_rows(tmp_path, fence):
    """A fenced example that carries its own matrix heading must not hide the real table."""
    plan = _plan(tmp_path, ["ibl5/a.php"])
    header = "| # | What to verify | Test type | Timing | Test file / location |"
    row = "| {} | x | PHPUnit | post-impl | `ibl5/tests/{}Test.php` |"
    heading = "## Verification Matrix"
    with open(plan.path, "a") as f:
        f.write("\n".join(["", "## Notes", "", fence, heading, "", header, row.format(1, "Example"),
                           fence, "", heading, "", header, "|---|---|---|---|---|",
                           row.format(1, "Real"), ""]))
    notes = scope_notes(plan, ["ibl5/a.php", "ibl5/tests/RealTest.php",
                               "ibl5/tests/ExampleTest.php"], "", "")
    assert [n.split(" (")[0] for n in _unplanned(notes)] == ["unplanned ibl5/tests/ExampleTest.php"]


def test_scope_notes_renders_claude_path_as_unplanned(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    notes = scope_notes(plan, ["ibl5/a.php", ".claude/rules/new.md"], "", "")
    assert len(notes) == 1
    assert notes[0].startswith("unplanned .claude/rules/new.md (")


def test_scope_notes_reports_gap(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php", "ibl5/b.php"])
    notes = scope_notes(plan, ["ibl5/a.php"], "", "")
    assert len(_gaps(notes)) == 1
    assert _gaps(notes)[0].startswith("gap ibl5/b.php (")


def test_scope_notes_empty_plan_path_returns_empty(tmp_path):
    plan = PlanInfo(found=True, path="")
    assert scope_notes(plan, ["ibl5/rogue.php"], "", "") == []


def test_scope_notes_unavailable_on_usage_exit(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    script = tmp_path / "usage-exit"
    script.write_text("#!/bin/sh\necho 'Usage: nope' >&2\nexit 2\n")
    os.chmod(script, 0o755)
    notes = scope_notes(plan, ["ibl5/a.php"], "", "", script=str(script))
    assert len(notes) == 1
    assert notes[0].startswith("scope check unavailable (exit 2")


# Same group as the target test, which keeps the literal decorator so the plan mutation
# for row 12 matches exactly once.
_REAL_TIMEOUT = pytest.mark.xdist_group("real_timeout")


def _hang_script(tmp_path, startup_delay=0):
    script = tmp_path / "hang"
    delay = f"sleep {startup_delay}\n" if startup_delay else ""
    pid = f"{tmp_path}/grandchild.pid"
    script.write_text(f"#!/bin/bash\nsleep 300 &\n{delay}echo $! > {pid}.tmp && mv {pid}.tmp {pid}\nsleep 300\n")
    os.chmod(script, 0o755)
    return script


def _scope_hang_attempt(plan, script, monkeypatch):
    def attempt(timeout):
        monkeypatch.setattr(scope_conformance, "SCOPE_CHECK_TIMEOUT", timeout)
        with pytest.raises(HarnessError) as ei:
            scope_notes(plan, ["ibl5/a.php"], "", "", script=str(script))
        assert ei.value.kind == "subprocess-timeout"
        assert "scope-check" in ei.value.detail
    return attempt


@pytest.mark.xdist_group("real_timeout")
def test_scope_notes_timeout_fails_closed_and_reaps(tmp_path, monkeypatch, pid_reap_witness):
    """A hung scope helper is an anomaly: it raises subprocess-timeout (not the advisory
    note) and the process group, grandchild included, is reaped.

    Mutation caught: bare subprocess.run blocks 300s (elapsed assertion); folding the
    timeout into the "scope check unavailable" note makes pytest.raises fail.
    The timeout escalates only while grandchild.pid is missing, and a pid that never
    appears fails the test (backlog#1801).
    """
    plan = _plan(tmp_path, ["ibl5/a.php"])
    script = _hang_script(tmp_path)
    pid_reap_witness(_scope_hang_attempt(plan, script, monkeypatch),
                     tmp_path / "grandchild.pid", "grandchild")


@_REAL_TIMEOUT
def test_scope_notes_timeout_witnesses_reap_when_grandchild_pid_is_late(
        tmp_path, monkeypatch, pid_reap_witness):
    """The grandchild pid lands 1.5s late, so the 1s attempt cannot see it and the witness
    must escalate to 2s or 4s (backlog#1801)."""
    plan = _plan(tmp_path, ["ibl5/a.php"])
    script = _hang_script(tmp_path, startup_delay=1.5)
    witnessed = pid_reap_witness(_scope_hang_attempt(plan, script, monkeypatch),
                                 tmp_path / "grandchild.pid", "grandchild")
    assert witnessed in (2, 4)


def test_scope_notes_unavailable_on_missing_script(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    notes = scope_notes(plan, ["ibl5/a.php"], "", "", script=str(tmp_path / "absent"))
    assert notes == ["scope check unavailable (FileNotFoundError)"]


def test_added_paths_parses_new_file_mode():
    body = _diff(modified=["ibl5/old.php"], added=["ibl5/new.php"])
    assert _added_paths(body) == ["ibl5/new.php"]


def test_scope_notes_exempts_added_test_via_diff_body(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    test_path = "ibl5/tests/X/NewTest.php"
    changed = ["ibl5/a.php", test_path]
    added = scope_notes(plan, changed, _diff(["ibl5/a.php"], [test_path]), "")
    assert _unplanned(added) == []
    modified = scope_notes(plan, changed, _diff(["ibl5/a.php", test_path], []), "")
    assert len(_unplanned(modified)) == 1
    assert test_path in _unplanned(modified)[0]


def test_scope_notes_glob_entry_covers_matching_paths(tmp_path):
    plan = _plan(tmp_path, ["bin/test-automouse-*"])
    notes = scope_notes(plan, ["bin/test-automouse-queue", "bin/test-automouse-disarm",
                               "bin/test-wt-pool"], "", "")
    assert len(_unplanned(notes)) == 1
    assert _unplanned(notes)[0].startswith("unplanned bin/test-wt-pool (")
    assert _gaps(notes) == []


def test_scope_notes_glob_entry_gap_when_nothing_matches(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php", "bin/test-automouse-*"])
    notes = scope_notes(plan, ["ibl5/a.php"], "", "")
    assert len(_gaps(notes)) == 1
    assert _gaps(notes)[0].startswith("gap bin/test-automouse-* (")


def test_scope_notes_glob_never_covers_claude_path(tmp_path):
    plan = _plan(tmp_path, [".claude/rules/*"])
    notes = scope_notes(plan, [".claude/rules/new.md"], "", "")
    assert len(notes) == 1
    assert notes[0].startswith("unplanned .claude/rules/new.md (")


def test_scope_notes_plan_without_critical_files_skips_notes(tmp_path):
    path = tmp_path / "hold.md"
    path.write_text("---\nauto_merge: false\n---\n\n# Hold plan\n\n## Automouse Hold Justification\n\nx\n")
    plan = PlanInfo(found=True, path=str(path))
    assert scope_notes(plan, ["ibl5/docs/a.md", "ibl5/classes/X/README.md"], "", "") == []
    claude = scope_notes(plan, [".claude/rules/new.md"], "", "")
    assert len(claude) == 1
    assert claude[0].startswith("unplanned .claude/rules/new.md (")


def test_check_emits_no_scope_items(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    assert plan.has_matrix is False
    items = conformance.check(plan, ["ibl5/a.php", "ibl5/rogue.php"], diff_body="", pr_body="")
    assert not any(i.startswith(("UNPLANNED-FILE:", "SCOPE-NOTE")) for i in items)


def _replay_inputs():
    changed = [p for p in (SCOPE_1996 / "changed.txt").read_text().splitlines() if p.strip()]
    added = [p for p in (SCOPE_1996 / "added.txt").read_text().splitlines() if p.strip()]
    modified = [p for p in changed if p not in set(added)]
    plan = PlanInfo(found=True, path=str(SCOPE_1996 / "plan.md"))
    return plan, changed, _diff(modified, added)


def test_replay_1996_flags_schedule_updater():
    plan, changed, diff_body = _replay_inputs()
    unplanned = _unplanned(scope_notes(plan, changed, diff_body, ""))
    assert any(u.startswith("unplanned ibl5/classes/Updater/ScheduleUpdater.php (")
               for u in unplanned)


def test_replay_1996_declared_body_clears():
    plan, changed, diff_body = _replay_inputs()
    body = (SCOPE_1996 / "body-declared.md").read_text()
    items = scope_notes(plan, changed, diff_body, body)
    assert _unplanned(items) == []
    assert _gaps(items) == []


_SPAN = re.compile(r"<!-- files-changed:begin -->(.*?)<!-- files-changed:end -->", re.S)
_ROW = re.compile(r"^- `[A-Z][0-9]*` (?P<rest>.+)$", re.M)


def test_corpus_generated_block_never_declares(tmp_path):
    corpus = json.loads((FIXTURES / "pr-bodies-corpus.json").read_text())
    assert len(corpus) == 50
    heading = re.compile(r"^##[ \t]+Declared scope[ \t]*$", re.M)
    assert sum(1 for e in corpus if heading.search(e["body"] or "")) == 0
    # One unrelated entry: a plan naming no file at all skips every note.
    plan = _plan(tmp_path, ["ibl5/unrelated-anchor.php"])
    checked = 0
    for entry in corpus:
        body = entry["body"] or ""
        span = _SPAN.search(body)
        if span is None:
            continue
        # A rename row carries `old → new` in one code span; both sides are changed paths.
        paths = sorted({p.strip() for m in _ROW.finditer(span.group(1))
                        for tok in re.findall(r"`([^`]+)`", m.group("rest"))
                        for p in tok.split(" → ")})
        if not paths:
            continue
        flagged = {u.split(" ", 2)[1] for u in _unplanned(scope_notes(plan, paths, "", body))}
        assert flagged == set(paths), f"PR #{entry['number']}: {set(paths) - flagged}"
        checked += 1
    assert checked > 0


def test_render_scope_notes_empty_and_nonempty():
    assert render_scope_notes([]) == ""
    out = render_scope_notes(["unplanned ibl5/a.php (changed path)", "gap ibl5/b.php (absent)"])
    assert out.startswith(SCOPE_NOTES_BEGIN)
    assert out.endswith(SCOPE_NOTES_END)
    assert "## Unplanned changes" in out
    assert "Auto-merge is not held on them." in out
    assert "- `ibl5/a.php` +?/-?: (no reason given)" in out
    assert "- gap `ibl5/b.php` (absent)" in out


def test_upsert_scope_notes_insert_replace_remove():
    body = "## Summary\n- x"
    v1 = render_scope_notes(["unplanned ibl5/a.php (...)"])
    v2 = render_scope_notes(["gap ibl5/b.php (...)"])
    appended = upsert_scope_notes(body, v1)
    assert body in appended
    assert SCOPE_NOTES_BEGIN in appended
    replaced = upsert_scope_notes(appended, v2)
    assert body in replaced
    assert "ibl5/b.php" in replaced
    assert "ibl5/a.php" not in replaced
    removed = upsert_scope_notes(replaced, "")
    assert removed.strip() == body.strip()
    assert upsert_scope_notes(body, "") == body


_ADR_NEW = "ibl5/docs/decisions/0999-x.md"
_ADR_README = "ibl5/docs/decisions/README.md"


def _flagged(notes):
    return {n.split(" ")[1] for n in _unplanned(notes)}


# Number tolerance. These pass an empty diff body on purpose: with no added paths,
# the harness-side new-ADR carve-out cannot hide what the helper script reports.


def _numbered_notes(tmp_path, token: str, changed: list[str]):
    notes = scope_notes(_plan(tmp_path, [token]), changed, "", "")
    return {n.split(" ")[1] for n in _gaps(notes)}, _flagged(notes)


@pytest.mark.parametrize("number", ["NNNN", "0295"])
def test_scope_notes_adr_number_resolves_to_changed_adr(tmp_path, number):
    gaps, unplanned = _numbered_notes(
        tmp_path, f"ibl5/docs/decisions/{number}-stacked-parent-tip-record.md",
        ["ibl5/docs/decisions/0296-stacked-parent-tip-record.md"])
    assert gaps == set()
    assert unplanned == set()


@pytest.mark.parametrize("number", ["NNN", "230"])
def test_scope_notes_migration_number_resolves_to_changed_migration(tmp_path, number):
    gaps, unplanned = _numbered_notes(
        tmp_path, f"ibl5/migrations/{number}_demo_table.sql",
        ["ibl5/migrations/231_demo_table.sql"])
    assert gaps == set()
    assert unplanned == set()


@pytest.mark.parametrize("number", ["NNN", "250"])
def test_scope_notes_undo_number_resolves_to_changed_undo(tmp_path, number):
    changed = ["ibl5/migrations/251_x.sql", "ibl5/scripts/undo/251_x.sql"]
    notes = scope_notes(_plan(tmp_path, [f"ibl5/migrations/{number}_x.sql",
                                         f"ibl5/scripts/undo/{number}_x.sql"]), changed, "", "")
    assert _gaps(notes) == []
    assert _unplanned(notes) == []


@pytest.mark.parametrize("token, changed", [
    ("ibl5/docs/decisions/NNNN-x.md",
     ["ibl5/docs/decisions/0296-x.md", "ibl5/docs/decisions/0297-x.md"]),
    ("ibl5/migrations/NNN_x.sql", ["ibl5/migrations/231_x.sql", "ibl5/migrations/232_x.sql"]),
    ("ibl5/scripts/undo/NNN_x.sql",
     ["ibl5/scripts/undo/231_x.sql", "ibl5/scripts/undo/232_x.sql"]),
], ids=["adr", "migration", "undo"])
def test_scope_notes_two_numbered_candidates_still_report(tmp_path, token, changed):
    gaps, unplanned = _numbered_notes(tmp_path, token, changed)
    assert gaps == {token}
    assert unplanned == set(changed)


@pytest.mark.parametrize("token, changed", [
    ("ibl5/docs/decisions/NNNN-x.md", "ibl5/docs/decisions/0296-y.md"),
    ("ibl5/docs/decisions/NNNN-x.md", "ibl5/docs/decisions/0296-x.txt"),
    ("ibl5/migrations/NNN_x.sql", "ibl5/migrations/231_x.php"),
], ids=["adr-slug", "adr-extension", "migration-extension"])
def test_scope_notes_numbered_wrong_suffix_still_reports(tmp_path, token, changed):
    gaps, unplanned = _numbered_notes(tmp_path, token, [changed])
    assert gaps == {token}
    assert unplanned == {changed}


@pytest.mark.parametrize("token, changed", [
    ("ibl5/docs/NNNN-x.md", "ibl5/docs/0296-x.md"),
    ("ibl5/docs/decisions/NNNN-x.md", "ibl5/docs/decisions/archive/0296-x.md"),
    ("ibl5/other/NNN_x.sql", "ibl5/other/231_x.sql"),
    (".claude/rules/NNNN-x.md", ".claude/rules/0296-x.md"),
    ("ibl5/scripts/undo/NNN_x.sql", "ibl5/migrations/231_x.sql"),
    ("ibl5/migrations/NNN_x.sql", "ibl5/scripts/undo/231_x.sql"),
], ids=["docs", "adr-subdir", "other-sql", "claude", "undo-to-migration", "migration-to-undo"])
def test_scope_notes_numbered_wrong_directory_gets_no_tolerance(tmp_path, token, changed):
    gaps, unplanned = _numbered_notes(tmp_path, token, [changed])
    assert gaps == {token}
    assert unplanned == {changed}


@pytest.mark.parametrize("token, changed", [
    ("ibl5/docs/decisions/0295-x.md", "ibl5/docs/decisions/NNNN-x.md"),
    ("ibl5/migrations/230_x.sql", "ibl5/migrations/NNN_x.sql"),
    ("ibl5/docs/decisions/nnnn-x.md", "ibl5/docs/decisions/0296-x.md"),
    ("ibl5/migrations/NNNN_x.sql", "ibl5/migrations/231_x.sql"),
], ids=["adr-placeholder-file", "migration-placeholder-file", "lowercase", "four-n-migration"])
def test_scope_notes_numbered_placeholder_rules_are_exact(tmp_path, token, changed):
    gaps, unplanned = _numbered_notes(tmp_path, token, [changed])
    assert gaps == {token}
    assert unplanned == {changed}


def test_scope_notes_new_adr_and_index_are_expected(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    diff = _diff(modified=[_ADR_README, "ibl5/a.php"], added=[_ADR_NEW])
    notes = scope_notes(plan, [_ADR_NEW, _ADR_README, "ibl5/a.php"], diff, "")
    assert _unplanned(notes) == []


def test_scope_notes_adr_index_alone_still_flagged(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    diff = _diff(modified=[_ADR_README, "ibl5/a.php"], added=[])
    notes = scope_notes(plan, [_ADR_README, "ibl5/a.php"], diff, "")
    assert _flagged(notes) == {_ADR_README}


def test_scope_notes_adr_near_miss_paths_still_flagged(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    txt = "ibl5/docs/decisions/0999-x.txt"
    arch = "ibl5/docs/decisions/archive/0999-x.md"
    diff = _diff(modified=[_ADR_README, "ibl5/a.php"], added=[txt, arch])
    notes = scope_notes(plan, [txt, arch, _ADR_README, "ibl5/a.php"], diff, "")
    assert {txt, arch, _ADR_README} <= _flagged(notes)


def test_scope_notes_modified_adr_still_flagged(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    adr = "ibl5/docs/decisions/0244-plan-checks-ci-from-pr-body.md"
    diff = _diff(modified=[adr, "ibl5/a.php"], added=[])
    notes = scope_notes(plan, [adr, "ibl5/a.php"], diff, "")
    assert _flagged(notes) == {adr}


def test_scope_notes_adr_carve_out_keeps_test_and_claude_flags(tmp_path):
    plan = _plan(tmp_path, ["ibl5/a.php"])
    test_p, claude_p = "ibl5/tests/FooTest.php", ".claude/rules/x.md"
    diff = _diff(modified=[test_p, claude_p, _ADR_README, "ibl5/a.php"], added=[_ADR_NEW])
    notes = scope_notes(plan, [_ADR_NEW, test_p, claude_p, _ADR_README, "ibl5/a.php"], diff, "")
    flagged = _flagged(notes)
    assert {test_p, claude_p} <= flagged
    assert _ADR_NEW not in flagged and _ADR_README not in flagged
