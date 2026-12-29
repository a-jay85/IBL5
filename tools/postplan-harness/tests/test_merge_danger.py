"""Unit tests for harness/merge_danger.py — the PR body's Merge danger field."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import merge_danger as md
from harness import migration_revert_proof as md_proof
from harness.gate_backtest import GateChange, changes_from_unified_diff
from harness.merge_danger import MalformedMergeDanger, MergeDanger


def _none(_path):
    return None


def _derive(changed, diff="", gates=(), read=_none):
    return md.derive_merge_danger(changed, diff, list(gates), read)


def _migration_diff(path, *added):
    lines = [f"diff --git a/{path} b/{path}", "new file mode 100644", "--- /dev/null", f"+++ b/{path}",
             "@@ -0,0 +1 @@"]
    lines += [f"+{a}" for a in added]
    return "\n".join(lines) + "\n"


MIG = "ibl5/migrations/200_drop_col.sql"


# --- derivation: one-way triggers -------------------------------------------------------------

def test_destructive_migration_forces_one_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "ALTER TABLE ibl_plr DROP COLUMN foo;"))
    assert d.door == "one-way"
    assert d.blast == "site-wide"
    assert f"destructive-migration:{MIG}" in d.triggers


# --- derivation: DELETE and .php migrations (backlog#1826) ---

SQL_DEL = "ibl5/migrations/900_delete_rows.sql"
PHP_MIG = "ibl5/migrations/901_fix_rows.php"


def _door_for(path, *lines):
    return _derive([("A", path)], _migration_diff(path, *lines))


def _assert_one_way(path, *lines):
    d = _door_for(path, *lines)
    assert d.door == "one-way"
    assert f"destructive-migration:{path}" in d.triggers


def _assert_two_way(path, *lines):
    d = _door_for(path, *lines)
    assert d.door == "two-way"
    assert not [t for t in d.triggers if t.startswith("destructive-migration:")]


def test_sql_delete_of_unregistered_table_forces_one_way():
    _assert_one_way(SQL_DEL, "DELETE FROM ibl_plr WHERE pid = 1;")


def test_sql_delete_of_rebuildable_table_stays_two_way():
    _assert_two_way(SQL_DEL, "DELETE FROM ibl_hist WHERE year = 2026;")


def test_sql_delete_mixed_rebuildable_and_unregistered_forces_one_way():
    _assert_one_way(SQL_DEL, "DELETE FROM ibl_hist WHERE year = 2026;",
                    "DELETE FROM ibl_plr WHERE pid = 1;")


def test_sql_multi_table_delete_fails_closed():
    _assert_one_way(SQL_DEL, "DELETE h FROM ibl_hist h JOIN ibl_plr p ON p.pid = h.pid;")


def test_sql_delete_using_list_with_unregistered_second_target_fails_closed():
    _assert_one_way(SQL_DEL, "DELETE FROM ibl_hist, ibl_plr USING ibl_hist JOIN ibl_plr ON ibl_plr.pid = ibl_hist.pid;")


def test_sql_modified_delete_using_list_fails_closed():
    _assert_one_way(SQL_DEL, "DELETE LOW_PRIORITY FROM ibl_hist, ibl_plr USING ibl_hist "
                    "JOIN ibl_plr ON ibl_plr.pid = ibl_hist.pid;")


def test_on_delete_cascade_is_not_a_delete():
    _assert_two_way(SQL_DEL, "ALTER TABLE ibl_x ADD CONSTRAINT fk_x FOREIGN KEY (pid) "
                    "REFERENCES ibl_plr (pid) ON DELETE CASCADE;")


def test_trigger_after_delete_is_not_a_delete():
    _assert_two_way(SQL_DEL, "CREATE TRIGGER trg_x AFTER DELETE ON ibl_plr FOR EACH ROW SET @x = 1;")


def test_commented_sql_delete_stays_two_way():
    _assert_two_way(SQL_DEL, "-- DELETE FROM ibl_plr WHERE pid = 1;")


def test_delete_split_across_lines_detected():
    _assert_one_way(SQL_DEL, "DELETE", "FROM ibl_plr WHERE pid = 1;")


def test_php_migration_delete_forces_one_way():
    _assert_one_way(PHP_MIG, '$db->query("DELETE FROM ibl_box_scores WHERE game_id = 1");')


def test_php_migration_drop_table_forces_one_way():
    _assert_one_way(PHP_MIG, '$db->query("DROP TABLE ibl_tmp_rows");')


def test_php_migration_dynamic_table_delete_fails_closed():
    _assert_one_way(PHP_MIG, '$db->query("DELETE FROM ibl_hist{$suffix} WHERE 1");')


def test_php_migration_comment_delete_matched_raw():
    _assert_one_way(PHP_MIG, "# DELETE FROM ibl_plr WHERE pid = 1;")


def test_php_migration_rebuildable_delete_stays_two_way():
    _assert_two_way(PHP_MIG, '$db->query("DELETE FROM ibl_team_season_records WHERE season_year = 2026");')


def test_php_migration_without_destructive_text_stays_two_way():
    _assert_two_way(PHP_MIG, '$db->query("INSERT INTO ibl_box_scores_teams (game_id) VALUES (1)");')


# --- derivation: a proven-revertible destructive migration ------------------------------------

UP = "ibl5/migrations/900_demo_truncate.sql"
DOWN = "ibl5/migrations/900_demo_truncate.down.sql"
UP_SQL = ("CREATE TABLE ibl_demo_backup_900 AS SELECT * FROM ibl_demo;",
          "TRUNCATE TABLE ibl_demo;",
          "INSERT INTO ibl_demo (id, name) VALUES (1, 'a');")
DOWN_SQL = ("-- restores: ibl_demo",
            "DELETE FROM ibl_demo;",
            "INSERT INTO ibl_demo SELECT * FROM ibl_demo_backup_900;")
ROUNDTRIP_TEXT = "function testEveryPairedMigrationRoundTrips() { glob('/migrations/*.down.sql'); '/^--\\s*restores:/'; }"


def _read_test(path):
    return ROUNDTRIP_TEXT if path == md_proof.ROUNDTRIP_TEST else None


def _proven_pair_diff():
    return _migration_diff(UP, *UP_SQL) + _migration_diff(DOWN, *DOWN_SQL)


def _destructive_triggers(d):
    return [t for t in d.triggers if t.startswith("destructive-migration:")]


@pytest.fixture
def demo_is_static(monkeypatch):
    """Treat ibl_demo as a table no site code writes, so the pair below proves."""
    monkeypatch.setattr(md_proof, "SITE_STATIC_TABLES", frozenset({"ibl_demo"}))


def test_proven_truncate_migration_is_two_way(demo_is_static):
    d = _derive([("A", UP), ("A", DOWN)], _proven_pair_diff(), read=_read_test)
    assert d.door == "two-way"
    assert _destructive_triggers(d) == []


def test_truncate_without_down_file_stays_one_way():
    d = _derive([("A", UP)], _migration_diff(UP, *UP_SQL), read=_read_test)
    assert d.door == "one-way"
    assert f"destructive-migration:{UP}" in d.triggers


def test_truncate_down_without_backup_stays_one_way():
    diff = _migration_diff(UP, "TRUNCATE TABLE ibl_demo;", UP_SQL[2]) + _migration_diff(DOWN, *DOWN_SQL)
    d = _derive([("A", UP), ("A", DOWN)], diff, read=_read_test)
    assert d.door == "one-way"
    assert f"destructive-migration:{UP}" in d.triggers
    assert f"destructive-migration:{DOWN}" in d.triggers


def test_one_unproven_migration_keeps_every_trigger(demo_is_static):
    drop = "ibl5/migrations/901_drop.sql"
    diff = _proven_pair_diff() + _migration_diff(drop, "ALTER TABLE ibl_x DROP COLUMN y;")
    d = _derive([("A", UP), ("A", DOWN), ("A", drop)], diff, read=_read_test)
    assert d.door == "one-way"
    assert sorted(_destructive_triggers(d)) == sorted(f"destructive-migration:{p}" for p in (UP, DOWN, drop))


def test_orphan_down_file_keeps_trigger(demo_is_static):
    orphan = "ibl5/migrations/899_old.down.sql"
    diff = _proven_pair_diff() + _migration_diff(orphan, "-- restores: ibl_demo", "DELETE FROM ibl_demo;")
    d = _derive([("A", UP), ("A", DOWN), ("A", orphan)], diff, read=_read_test)
    assert d.door == "one-way"
    assert sorted(_destructive_triggers(d)) == sorted(f"destructive-migration:{p}" for p in (UP, DOWN, orphan))


def test_backup_and_restore_on_site_table_stays_one_way():
    """The proven shape on a live table: reverting would wipe rows written since merge."""
    def swap(rows):
        return [r.replace("ibl_demo", "ibl_plr") for r in rows]
    diff = _migration_diff(UP, *swap(UP_SQL)) + _migration_diff(DOWN, *swap(DOWN_SQL))
    d = _derive([("A", UP), ("A", DOWN)], diff, read=_read_test)
    assert d.door == "one-way"
    assert sorted(_destructive_triggers(d)) == sorted(f"destructive-migration:{p}" for p in (UP, DOWN))


def test_revert_proof_edit_is_self_governing():
    path = "tools/postplan-harness/harness/migration_revert_proof.py"
    d = _derive([("M", path)])
    assert d.self_governing is True
    assert f"arming-path:{path}" in d.triggers
    # _REPLAY_GUARD_PATHS keeps the trigger even when the replay would clear it. The
    # _ARMING_PATHS listing alone lets a clean replay drop it.
    r = md.derive_merge_danger([("M", path)], "", [], _none, replay=_clear)
    assert r.self_governing is True
    assert f"arming-path:{path}" in r.triggers
    assert r.replay_note == "replay not run (migration_revert_proof.py outside its reach)"


def test_destructive_bypass_marker_does_not_lower_door():
    diff = _migration_diff(MIG, "-- destructive-migration[trigger]: reason text here", "ALTER TABLE t DROP COLUMN c;")
    assert _derive([("A", MIG)], diff).door == "one-way"


def test_additive_migration_is_two_way_site_wide():
    d = _derive([("A", MIG)], _migration_diff(MIG, "ALTER TABLE t ADD COLUMN c INT;"))
    assert (d.door, d.blast) == ("two-way", "site-wide")


def test_destructive_text_outside_a_migration_is_ignored():
    diff = (_migration_diff(MIG, "ALTER TABLE t ADD COLUMN c INT;")
            + _migration_diff("docs/x.md", "DROP TABLE example in prose"))
    assert _derive([("A", MIG), ("A", "docs/x.md")], diff).door == "two-way"


@pytest.mark.parametrize("stmt", [
    "ALTER TABLE t DROP COLUMN c;",
    "DROP TABLE t;",
    "TRUNCATE t;",
    "ALTER TABLE t RENAME COLUMN a TO b;",
    "ALTER TABLE t RENAME TO u;",
])
def test_each_destructive_statement_still_forces_one_way(stmt):
    d = _derive([("A", MIG)], _migration_diff(MIG, stmt))
    assert d.door == "one-way"
    assert f"destructive-migration:{MIG}" in d.triggers


def test_comment_only_destructive_text_in_migration_is_two_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "-- Rollback: ALTER TABLE t DROP COLUMN c;",
                                              "ALTER TABLE t ADD COLUMN c INT;"))
    assert d.door == "two-way"
    assert d.triggers == ()


def test_hash_comment_destructive_text_is_two_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "# TRUNCATE t before rerun",
                                              "ALTER TABLE t ADD COLUMN c INT;"))
    assert d.door == "two-way"


def test_block_comment_destructive_text_in_migration_is_two_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "/*", "DROP TABLE t", "*/",
                                              "ALTER TABLE t ADD COLUMN c INT;"))
    assert d.door == "two-way"


def test_destructive_statement_with_trailing_comment_is_one_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "ALTER TABLE t DROP COLUMN c; -- bye"))
    assert d.door == "one-way"
    assert f"destructive-migration:{MIG}" in d.triggers


def test_destructive_after_closed_block_is_one_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "/* note */ ALTER TABLE t DROP COLUMN c;"))
    assert d.door == "one-way"


def test_destructive_inside_unterminated_block_is_one_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "/* start", "ALTER TABLE t DROP COLUMN c;"))
    assert d.door == "one-way"


def test_dash_dash_inside_string_does_not_hide_statement():
    d = _derive([("A", MIG)], _migration_diff(
        MIG, "INSERT INTO t VALUES ('x -- y'); ALTER TABLE t DROP COLUMN c;"))
    assert d.door == "one-way"


def test_executable_comment_drop_is_one_way():
    d = _derive([("A", MIG)], _migration_diff(MIG, "/*!40000 DROP TABLE t */"))
    assert d.door == "one-way"


def test_db_sync_prod_is_external_one_way():
    d = _derive([("M", "bin/db-sync-prod")])
    assert (d.door, d.blast) == ("one-way", "external")
    assert "external-path:bin/db-sync-prod" in d.triggers


KEEP_LIST = "bin/db-sync-preserve-tables.txt"


def test_db_sync_preserve_list_alone_is_two_way_localized():
    d = _derive([("M", KEEP_LIST)])
    assert (d.door, d.blast) == ("two-way", "localized")
    assert not any(t.startswith("external-path:") for t in d.triggers)


def test_db_sync_preserve_list_with_argv_test_is_two_way_localized():
    d = _derive([("M", KEEP_LIST), ("M", "bin/test-db-sync-prod-argv")])
    assert (d.door, d.blast) == ("two-way", "localized")


def test_db_sync_preserve_list_with_db_sync_prod_is_external_one_way():
    d = _derive([("M", KEEP_LIST), ("M", "bin/db-sync-prod")])
    assert (d.door, d.blast) == ("one-way", "external")
    assert "external-path:bin/db-sync-prod" in d.triggers


def test_db_sync_preserve_list_with_three_bin_files_is_module():
    d = _derive([("M", KEEP_LIST), ("M", "bin/test-db-sync-prod-argv"),
                 ("M", "bin/test-phase-snapshot-detect"), ("M", "bin/orphan-css-routes.txt")])
    assert (d.door, d.blast) == ("two-way", "module")


def test_notify_workflow_text_is_two_way():
    # Workflow alerts reach only the owner's #dev, #merged and #reviews channels.
    wf = ".github/workflows/nightly.yml"
    d = _derive([("M", wf)], read=lambda p: "env:\n  DISCORD_WEBHOOK: x\n" if p == wf else None)
    assert (d.door, d.blast) == ("two-way", "site-wide")
    assert not any(t.startswith("notify-workflow") for t in d.triggers)


def test_rename_into_workflows_with_notify_text_is_two_way():
    wf = ".github/workflows/nightly.yml"
    diff = (f"diff --git a/scripts/nightly.yml b/{wf}\nsimilarity index 100%\n"
            f"rename from scripts/nightly.yml\nrename to {wf}\n")
    d = _derive([("R", wf)], diff=diff, read=lambda p: "env:\n  DISCORD_WEBHOOK: x\n" if p == wf else None)
    assert (d.door, d.blast) == ("two-way", "site-wide")
    assert not any(t.startswith("notify-workflow") for t in d.triggers)


def test_unreadable_modified_workflow_is_two_way():
    # The floor no longer reads a workflow's text, so an unreadable one changes nothing.
    wf = ".github/workflows/nightly.yml"
    d = _derive([("M", wf)], read=lambda p: None)
    assert (d.door, d.blast) == ("two-way", "site-wide")
    assert not any(t.startswith("notify-workflow") for t in d.triggers)


def test_workflow_without_notify_text_is_two_way_site_wide():
    wf = ".github/workflows/ci.yml"
    gates = [GateChange(wf, "ci-workflow", "not-replayable", None, "CI workflow")]
    d = _derive([("M", wf)], gates=gates, read=lambda p: "jobs:\n  test: {}\n")
    assert (d.door, d.blast) == ("two-way", "site-wide")


def test_notify_action_and_mail_class_are_external():
    for path in (".github/actions/notify-discord/action.yml", "ibl5/classes/Mail/Mailer.php", "bin/discord-dm"):
        d = _derive([("M", path)])
        assert (d.door, d.blast) == ("one-way", "external"), path


_RENAME_AWAY = [(p, p + "-v2") for p in md._EXTERNAL_PATHS] + \
    [(pre + "Moved.php", pre + "sub/Moved.php") for pre in md._EXTERNAL_PREFIXES] + \
    [(pre + "Moved.php", "elsewhere/Moved.php") for pre in md._EXTERNAL_PREFIXES]


@pytest.mark.parametrize("old,new", _RENAME_AWAY)
def test_rename_away_from_external_path_is_one_way(old, new):
    d = _derive([("R", f"{old} → {new}")])
    assert d.door == "one-way"
    assert f"external-path:{old} → {new}" in d.triggers


@pytest.mark.parametrize("old,new", _RENAME_AWAY)
def test_rename_away_from_external_path_in_real_diff_is_one_way(old, new):
    # changes_from_unified_diff carries only the new path; the old one comes from `rename from`.
    diff = (f"diff --git a/{old} b/{new}\nsimilarity index 100%\n"
            f"rename from {old}\nrename to {new}\n")
    changed = changes_from_unified_diff(diff)
    assert changed == [("R", new)]
    d = _derive(changed, diff=diff)
    assert d.door == "one-way"
    assert any(t.startswith("external-path:") for t in d.triggers)


def test_rename_between_non_external_paths_is_two_way():
    d = _derive([("R", "bin/check-a → bin/check-b")])
    assert not any(t.startswith("external-path:") for t in d.triggers)


def test_arming_path_is_two_way_self_governing():
    d = _derive([("M", "bin/lib/pr-armable.sh")])
    assert d.door == "two-way"
    assert d.self_governing is True
    assert d.blast == "site-wide"
    assert "arming-path:bin/lib/pr-armable.sh" in d.triggers


@pytest.mark.parametrize("module", ["slim_review", "slim_reuse"])
def test_seat_module_edit_is_self_governing(module):
    path = f"tools/postplan-harness/harness/{module}.py"
    d = _derive([("M", path)])
    assert d.self_governing is True
    assert f"arming-path:{path}" in d.triggers


RUNNER = "tools/postplan-harness/runner.py"


def _runner_diff(*changed):
    lines = [f"diff --git a/{RUNNER} b/{RUNNER}", "index 1..2 100644", f"--- a/{RUNNER}",
             f"+++ b/{RUNNER}", "@@ -1,2 +1,2 @@", " context slim_review untouched"]
    return "\n".join(lines + list(changed)) + "\n"


@pytest.mark.parametrize("line", [
    '+        if _slim_hold(gh, pr, res, log):',
    '-    res.slim_review = slim_review.run(llm, worktree, plan, diff, pr, log)',
    '-            fingerprint = slim_reuse.fingerprint(git.branch(), harness_checks)',
])
def test_runner_seat_feed_edit_is_self_governing(line):
    d = _derive([("M", RUNNER)], diff=_runner_diff(line))
    assert d.self_governing is True
    assert f"arming-path:{RUNNER}" in d.triggers


def test_runner_edit_away_from_seat_feed_is_not_self_governing():
    d = _derive([("M", RUNNER)], diff=_runner_diff("-    log('old')", "+    log('new')"))
    assert d.self_governing is False
    assert f"arming-path:{RUNNER}" not in d.triggers


def test_runner_without_diff_section_fails_closed():
    d = _derive([("M", RUNNER)], diff="")
    assert d.self_governing is True
    assert f"arming-path:{RUNNER}" in d.triggers


def test_gate_removed_is_two_way_self_governing():
    gates = [GateChange("bin/check-foo", "check-script", "removed", None, "gate deleted")]
    d = _derive([("D", "bin/check-foo")], gates=gates)
    assert d.door == "two-way"
    assert d.self_governing is True
    assert "gate-removed:bin/check-foo" in d.triggers


def test_edited_check_script_is_two_way_site_wide():
    gates = [GateChange("bin/check-foo", "check-script", "replayable", None, "")]
    d = _derive([("M", "bin/check-foo")], gates=gates)
    assert (d.door, d.blast) == ("two-way", "site-wide")
    assert d.triggers == ()


# --- derivation: blast radius -----------------------------------------------------------------

def test_empty_diff_is_two_way_localized():
    d = _derive([])
    assert (d.door, d.blast) == ("two-way", "localized")
    assert d.why == "mechanical: no one-way trigger in the realized diff"


def test_three_files_one_dir_localized():
    paths = [("M", f"ibl5/classes/Trade/{n}.php") for n in ("A", "B", "C")]
    assert _derive(paths).blast == "localized"


def test_four_files_one_module_is_module():
    paths = [("M", f"ibl5/classes/Trade/{n}.php") for n in ("A", "B", "C")]
    paths.append(("M", "ibl5/classes/Trade/Sub/D.php"))
    assert _derive(paths).blast == "module"
    same_dir = [("M", f"ibl5/classes/Trade/{n}.php") for n in ("A", "B", "C", "D")]
    assert _derive(same_dir).blast == "module"


def test_two_modules_is_site_wide():
    d = _derive([("M", "ibl5/classes/Trade/A.php"), ("M", "ibl5/classes/Draft/B.php")])
    assert (d.door, d.blast) == ("two-way", "site-wide")


def test_tools_subdir_is_one_module():
    paths = [("M", "tools/postplan-harness/a.py"), ("M", "tools/postplan-harness/x/b.py"),
             ("M", "tools/postplan-harness/y/c.py"), ("M", "tools/postplan-harness/z/d.py")]
    assert _derive(paths).blast == "module"


# --- merge_verdicts ---------------------------------------------------------------------------

ONE = MergeDanger("one-way", "site-wide", "mechanical: arming-path:bin/lib/pr-armable.sh",
                  ("arming-path:bin/lib/pr-armable.sh",))
TWO = MergeDanger("two-way", "module", "mechanical: no one-way trigger in the realized diff")


def test_llm_two_way_cannot_lower_mechanical_one_way():
    out = md.merge_verdicts(ONE, "two-way", "localized", "only a small doc change, nothing risky")
    assert out.door == "one-way"
    assert out.blast == "site-wide"


def test_llm_cannot_narrow_blast():
    assert md.merge_verdicts(TWO, "two-way", "localized", None).blast == "module"


def test_llm_may_raise_door_and_blast():
    out = md.merge_verdicts(TWO, "one-way", "external", "sends a DM that cannot be recalled later")
    assert (out.door, out.blast) == ("one-way", "external")
    assert out.why == "sends a DM that cannot be recalled later"


def test_llm_unknown_enum_is_ignored():
    out = md.merge_verdicts(TWO, "three-way", "galactic", None)
    assert (out.door, out.blast) == ("two-way", "module")


def test_short_llm_why_falls_back_to_mechanical():
    assert md.merge_verdicts(TWO, None, None, "too short").why == TWO.why
    assert md.merge_verdicts(TWO, None, None, "").why == TWO.why


def test_one_way_why_keeps_trigger_list():
    out = md.merge_verdicts(ONE, None, None, "edits the arming predicate library itself")
    assert out.why.startswith(ONE.why + ". ")
    assert "arming-path:bin/lib/pr-armable.sh" in md.render_merge_danger(out)
    assert out.triggers == ONE.triggers


def test_llm_why_is_sanitized_and_clamped():
    out = md.merge_verdicts(TWO, None, None, "line one | pipe\nline two " + "x" * 400)
    assert "\n" not in out.why and "|" not in out.why
    assert len(out.why) <= md.WHY_MAX


def test_reapplying_merge_verdicts_does_not_duplicate_the_prefix():
    first = md.merge_verdicts(ONE, "one-way", ONE.blast, "drops the trade_mode column data for every team")
    second = md.merge_verdicts(ONE, first.door, first.blast, first.why)
    third = md.merge_verdicts(ONE, second.door, second.blast, second.why)
    assert second.why == first.why == third.why
    assert first.why.count("mechanical:") == 1
    assert first.why.endswith("for every team")


def test_reapplication_is_a_fixed_point_after_truncation():
    llm = "this sentence is exactly forty chars ok " + "y" * 300
    first = md.merge_verdicts(ONE, "one-way", ONE.blast, llm)
    second = md.merge_verdicts(ONE, first.door, first.blast, first.why)
    assert len(first.why) <= md.WHY_MAX
    assert second.why == first.why
    assert second.why.count("mechanical:") == 1


def test_reapplication_is_a_fixed_point_with_a_long_prefix():
    long_mech = md.MergeDanger("one-way", ONE.blast, "m" * 185)
    first = md.merge_verdicts(long_mech, "one-way", ONE.blast, "z" * 300)
    second = md.merge_verdicts(long_mech, first.door, first.blast, first.why)
    assert first.why == long_mech.why
    assert second.why == first.why


def test_reapplication_is_a_fixed_point_when_the_cut_lands_after_a_space():
    pad = md.WHY_MAX - len(ONE.why) - 2
    llm = "a" * (pad - 1) + " tail words past the cut"
    first = md.merge_verdicts(ONE, "one-way", ONE.blast, llm)
    second = md.merge_verdicts(ONE, first.door, first.blast, first.why)
    assert not first.why.endswith(" ")
    assert second.why == first.why


def test_two_way_reapplication_is_a_fixed_point_when_the_cut_lands_after_a_space():
    llm = "b" * (md.WHY_MAX - 1) + " tail words past the cut"
    first = md.merge_verdicts(TWO, None, None, llm)
    second = md.merge_verdicts(TWO, first.door, first.blast, first.why)
    assert not first.why.endswith(" ")
    assert second.why == first.why


def test_long_prefix_reapplication_is_a_fixed_point_when_the_cut_lands_after_a_space():
    long_mech = md.MergeDanger("one-way", ONE.blast, "mechanical: " + "m" * 158)
    llm = "c" * (md.WHY_MAX - len(long_mech.why) - 3) + " " + "d" * 50
    first = md.merge_verdicts(long_mech, "one-way", ONE.blast, llm)
    second = md.merge_verdicts(long_mech, first.door, first.blast, first.why)
    third = md.merge_verdicts(long_mech, second.door, second.blast, second.why)
    assert first.why != long_mech.why
    assert not first.why.endswith(" ")
    assert first.why == second.why == third.why


def test_doubled_prefix_from_an_older_harness_collapses_to_one():
    doubled = f"{ONE.why}. {ONE.why}. Harness code, tests and skill docs only"
    assert md._llm_core(doubled) == "Harness code, tests and skill docs only"
    out = md.merge_verdicts(ONE, "one-way", ONE.blast, doubled)
    assert out.why.count("mechanical:") == 1


def test_prefixed_prior_with_short_core_falls_back_to_mechanical():
    assert md.merge_verdicts(ONE, "one-way", ONE.blast, f"{ONE.why}. tiny").why == ONE.why


def test_stale_prefix_is_dropped_when_floor_is_two_way():
    out = md.merge_verdicts(TWO, None, None,
                            "mechanical: arming-path:x/y.py. edits the arming predicate library itself")
    assert out.why == "edits the arming predicate library itself"


def test_llm_core_strips_only_the_leading_prefix():
    assert md._llm_core("mechanical: a:b/c.sql. keep this. and this") == "keep this. and this"
    assert md._llm_core("mechanical: no one-way trigger in the realized diff") == ""
    assert md._llm_core("plain words only here") == "plain words only here"


@pytest.mark.parametrize("why", [
    "drops the trade_mode column data for every team",
    "dropping the legacy column data for every team",
])
def test_llm_one_way_naming_an_irreversible_effect_still_raises_under_the_bar(why):
    out = md.merge_verdicts(TWO, "one-way", "site-wide", why, llm_raise_bar=True)
    assert out.door == "one-way"
    assert out.why.endswith("for every team")


def test_row22_whys_need_the_drop_stem():
    # Plan row 22: the row-22 Whys go red if `drop(s|ped)?` (now `drop(s|ped|ping)?`) is
    # removed from _IRREVERSIBLE_RE. Prove that against a mutant regex with the stem cut.
    stem = "drop(s|ped|ping)?|"
    assert stem in md._IRREVERSIBLE_RE.pattern
    mutant = re.compile(md._IRREVERSIBLE_RE.pattern.replace(stem, ""), re.IGNORECASE)
    for why in ("drops the trade_mode column data for every team",
                "dropping the trade_mode column data for every team"):
        assert md._IRREVERSIBLE_RE.search(why)
        assert not mutant.search(why)


def test_llm_one_way_without_a_concrete_effect_is_kept_at_the_floor():
    why = "the migration widens an ENUM and adds a table for the pipeline"
    out = md.merge_verdicts(TWO, "one-way", "site-wide", why, llm_raise_bar=True)
    assert out.door == "two-way"
    assert out.blast == "site-wide"
    assert out.why == why


def test_pr3472_style_why_is_kept_at_the_floor():
    why = "widens the bug status ENUM, adds the operator context table and backfills rows"
    assert md.merge_verdicts(TWO, "one-way", "site-wide", why, llm_raise_bar=True).door == "two-way"


def test_bar_never_lowers_a_mechanical_one_way():
    out = md.merge_verdicts(ONE, "two-way", "localized", "nothing risky here at all really", llm_raise_bar=True)
    assert out.door == "one-way"


def test_bar_is_off_by_default_so_a_human_raise_survives():
    out = md.merge_verdicts(TWO, "one-way", "localized", "a human marked this as needing careful review")
    assert out.door == "one-way"


def test_bar_does_not_touch_blast_radius():
    out = md.merge_verdicts(TWO, "one-way", "external", "a vague worry about this change overall",
                            llm_raise_bar=True)
    assert out.blast == "external"
    assert out.door == "two-way"


@pytest.mark.parametrize("text, expected", [
    ("sends a Discord DM that cannot be recalled", True),
    ("truncates ibl_hist before the rerun", True),
    ("overwrites prod rows in place", True),
    ("renames a column other code reads", True),
    ("data loss for every team on revert", True),
    ("dropping the trade_mode column", True),
    ("deleting old rows from ibl_hist", True),
    ("truncating the snapshot table", True),
    ("renaming a column other code reads", True),
    ("overwriting the stored value", True),
    ("wiping the cache table", True),
    ("purging old records", True),
    ("destroying the backup", True),
    ("notifying every GM by DM", True),
    ("emailing the commissioner", True),
    ("recalling the DM is impossible", True),
    ("losing the old snapshot rows", True),
    ("prod syncing the league tables", True),
    ("production synced over the schedule", True),
    ("adds a table and widens an ENUM", False),
    ("edits docs and tests under the harness", False),
    ("a lossless additive change", False),
])
def test_irreversible_lexicon(text, expected):
    assert bool(md._IRREVERSIBLE_RE.search(text)) == expected


# --- render / parse / classify / validate / inject --------------------------------------------

def test_render_parse_roundtrip():
    line = md.render_merge_danger(ONE)
    assert md.FIELD_RE.match(line)
    parsed = md.parse_merge_danger(f"## Summary\n\ntext\n\n{line}\n")
    assert (parsed.door, parsed.blast, parsed.why) == (ONE.door, ONE.blast, ONE.why)


def test_parse_missing_returns_none():
    assert md.parse_merge_danger("## Summary\n\nMerge danger is discussed here.\n") is None
    assert md.parse_merge_danger("") is None


def test_parse_two_lines_is_malformed():
    line = md.render_merge_danger(TWO)
    with pytest.raises(MalformedMergeDanger):
        md.parse_merge_danger(f"{line}\n\n{line}\n")


def test_parse_bad_enum_is_malformed():
    with pytest.raises(MalformedMergeDanger):
        md.parse_merge_danger("**Merge danger:** Door: maybe · Blast radius: module · Why: twenty chars of reason here")
    with pytest.raises(MalformedMergeDanger):
        md.parse_merge_danger("**Merge danger:** Door: two-way · Blast radius: galaxy · Why: twenty chars of reason here")
    with pytest.raises(MalformedMergeDanger):
        md.parse_merge_danger("**Merge danger:** Door: two-way · Blast radius: module · Why: short")
    with pytest.raises(MalformedMergeDanger):
        md.parse_merge_danger("**Merge danger:** two-way, fine")


def test_classify_body_none_is_unreadable():
    assert md.classify_body(None) == "UNREADABLE"
    assert md.classify_body("") == "MISSING"
    assert md.classify_body(md.render_merge_danger(ONE)) == "ONE-WAY"
    assert md.classify_body(md.render_merge_danger(TWO)) == "TWO-WAY"
    assert md.classify_body("**Merge danger:** nope") == "MALFORMED"


def test_validate_reports_missing_and_malformed():
    assert md.validate_merge_danger_field(md.render_merge_danger(TWO)) == []
    missing = md.validate_merge_danger_field("## Summary\n")
    assert len(missing) == 1 and missing[0].startswith("merge-danger: MISSING:")
    bad = md.validate_merge_danger_field("**Merge danger:** nope")
    assert len(bad) == 1 and bad[0].startswith("merge-danger: MALFORMED:")


def test_inject_replaces_in_place_and_is_idempotent():
    body = "## Summary\n\n**Merge danger:** garbage\n\n## Test plan\n\n**Merge danger:** extra\n"
    once = md.inject_merge_danger(body, ONE)
    assert once.count("**Merge danger:**") == 1
    assert once.index("**Merge danger:**") < once.index("## Test plan")
    assert md.inject_merge_danger(once, ONE) == once
    appended = md.inject_merge_danger("## Summary\n\nbody\n", TWO)
    assert appended.endswith("\n\n" + md.render_merge_danger(TWO))
    assert md.inject_merge_danger(appended, TWO) == appended


# --- self-governing segment (narrowed Door) ----------------------------------------------------

_ARM = [("M", "bin/lib/pr-armable.sh")]
_GATE_RM = [GateChange("bin/check-foo", "check-script", "removed", None, "gate deleted")]
_DROP_DIFF = _migration_diff(MIG, "ALTER TABLE ibl_plr DROP COLUMN foo;")
_LLM_WHY = "a tidy refactor of the helper with no behavior change at all"


def _body(line):
    return "## Summary\nx\n\n" + line


def test_derive_arming_path_only_two_way_self_governing():
    d = _derive(_ARM)
    assert d.door == "two-way"
    assert d.self_governing is True
    assert "arming-path:bin/lib/pr-armable.sh" in d.triggers


def test_arming_python_path_is_self_governing_without_replay():
    d = _derive([("M", "tools/postplan-harness/harness/armable.py")])
    assert d.self_governing is True
    assert "arming-path:tools/postplan-harness/harness/armable.py" in d.triggers
    assert d.why == "mechanical: arming-path:tools/postplan-harness/harness/armable.py"


def test_derive_gate_removed_only_two_way_self_governing():
    d = _derive([("D", "bin/check-foo")], gates=_GATE_RM)
    assert d.door == "two-way"
    assert d.self_governing is True


def test_derive_true_one_way_kinds_unchanged():
    cases = [
        _derive([("A", MIG)], _DROP_DIFF),
        _derive([("M", "bin/db-sync-prod")]),
        _derive([("M", "bin/discord-dm")]),
    ]
    for d in cases:
        assert d.door == "one-way", d
        assert d.self_governing is False, d


def test_derive_combined_one_way_and_self_governing():
    d = _derive(_ARM + [("A", MIG)], _DROP_DIFF)
    assert d.door == "one-way"
    assert d.self_governing is True


def test_render_parse_round_trip_self_governing():
    d = _derive(_ARM)
    line = md.render_merge_danger(d)
    assert " · Blast radius: site-wide · Self-governing: yes · Why: " in line
    parsed = md.parse_merge_danger(_body(line))
    assert parsed.self_governing is True
    assert parsed.door == "two-way"
    plain = md.render_merge_danger(_derive([("M", "docs/a.md")]))
    assert "Self-governing" not in plain
    assert md.parse_merge_danger(_body(plain)).self_governing is False


def test_classify_body_self_governing_state():
    two = md.render_merge_danger(_derive(_ARM))
    one = md.render_merge_danger(_derive(_ARM + [("A", MIG)], _DROP_DIFF))
    assert md.classify_body(_body(two)) == "SELF-GOVERNING"
    assert md.classify_body(_body(one)) == "ONE-WAY"


def test_merge_verdicts_never_drops_floor_self_governing():
    floor = _derive(_ARM)
    for bar in (True, False):
        out = md.merge_verdicts(floor, "two-way", "localized", _LLM_WHY, llm_raise_bar=bar)
        assert out.self_governing is True, bar
        assert out.door == "two-way"
        assert "arming-path:bin/lib/pr-armable.sh" in out.why


def test_phase2_llm_marker_dropped_at_floor():
    floor = _derive([("M", "docs/a.md")])
    out = md.merge_verdicts(floor, "two-way", "localized", _LLM_WHY,
                            llm_raise_bar=True, llm_self_governing=True)
    assert out.self_governing is False


def test_later_phase_human_marker_kept():
    floor = _derive([("M", "docs/a.md")])
    out = md.merge_verdicts(floor, "two-way", "localized", _LLM_WHY,
                            llm_raise_bar=False, llm_self_governing=True)
    assert out.self_governing is True


def test_merge_verdicts_never_lowers_true_one_way():
    floor = _derive([("A", MIG)], _DROP_DIFF)
    for bar in (True, False):
        out = md.merge_verdicts(floor, "two-way", "localized", _LLM_WHY, llm_raise_bar=bar)
        assert out.door == "one-way", bar
        assert out.self_governing is False


_TWO_WAY_BODY = _body("**Merge danger:** Door: two-way · Blast radius: site-wide · Why: "
                      "a tidy refactor of the helper with no behavior change")


def test_classify_with_floor_stripped_marker_holds():
    assert md.classify_body(_TWO_WAY_BODY) == "TWO-WAY"
    assert md.classify_with_floor(_TWO_WAY_BODY, _derive(_ARM)) == "SELF-GOVERNING"
    assert md.classify_with_floor(_TWO_WAY_BODY, _derive([("M", "docs/a.md")])) == "TWO-WAY"


def test_classify_with_floor_lowered_door_holds():
    one_floor = _derive([("A", MIG)], _DROP_DIFF)
    assert md.classify_with_floor(_TWO_WAY_BODY, one_floor) == "ONE-WAY"
    assert md.classify_with_floor(_body("no line"), one_floor) == "MISSING"
    two = _body(md.render_merge_danger(_derive([("M", "docs/a.md")])) + "\n" +
                md.render_merge_danger(_derive([("M", "docs/a.md")])))
    assert md.classify_with_floor(two, one_floor) == "MALFORMED"
    assert md.classify_with_floor(None, one_floor) == "UNREADABLE"


# Raise-bar exemptions: rebuildable-table rows and owner-only alerts (backlog#1825).
from pathlib import Path

_FIXROUND_LINE = (Path(__file__).parent / "fixtures" / "merge_danger" / "pr3840_fixround_line.txt").read_text()
_TWO_FLOOR = MergeDanger("two-way", "site-wide", "mechanical: no one-way trigger in the realized diff")


def _bar(why, *, bar=True):
    return md.merge_verdicts(_TWO_FLOOR, "one-way", "site-wide", why, llm_raise_bar=bar).door


def test_bar_refuses_rebuildable_row_loss_why():
    line = md.parse_merge_danger(_FIXROUND_LINE)
    assert line.door == "one-way"
    assert md._IRREVERSIBLE_RE.search(line.why)  # the old bar accepted it
    assert _bar(line.why) == "two-way"


def test_bar_keeps_rebuildable_table_with_column_drop():
    assert _bar("Drops column wins from ibl_team_season_records; revert cannot restore the data") == "one-way"


def test_bar_keeps_unregistered_backup_table_token():
    why = ("Deletes every ibl_team_season_records row and copies them to "
           "ibl_team_season_records_backup first; a revert does not restore them")
    assert _bar(why) == "one-way"


def test_bar_refuses_owner_channel_alert_why():
    why = "Edits the alert job that posts to DISCORD_DEV_WEBHOOK_URL (#dev); a sent message cannot be recalled"
    assert _bar(why) == "two-way"


def test_bar_keeps_discord_dm_why():
    why = ("Posts to #dev and sends a DM to every GM through bin/discord-dm; "
           "a sent message cannot be recalled")
    assert md._OWNER_CHANNEL_RE.search(why)  # the exemption path is reached
    assert _bar(why) == "one-way"


def test_owner_channel_hash_dev_near_miss():
    assert md._bar_exempt("posts to #develop and deletes rows") is False
    # Only the channel name differs from the exempt line below, so a bare #dev match flips it.
    assert md._bar_exempt("posts to #develop and sends a message") is False
    assert md._bar_exempt("posts to #dev and sends a message") is True
    assert md._bar_exempt("posts to #dev and deletes rows") is False


def test_bar_keeps_owner_channel_mention_with_other_loss():
    why = "Deletes the production uploads directory in .github/workflows/deploy.yml"
    assert _bar(why) == "one-way"


def test_bar_off_keeps_rebuildable_one_way():
    line = md.parse_merge_danger(_FIXROUND_LINE)
    assert _bar(line.why, bar=False) == "one-way"


def test_bar_keeps_registered_table_with_overwrite():
    why = "Deletes ibl_hist rows and overwrites every player's contract"
    assert _bar(why) == "one-way"
    assert md._bar_exempt("Deletes ibl_hist rows") is True


# --- arming replay wiring ----------------------------------------------------------------------

from harness.arming_replay import ReplayVerdict  # noqa: E402

_PY_ARM = "tools/postplan-harness/harness/armable.py"
_CLEAR_NOTE = ("replay cleared arming-path (48 inputs: 0 loosened (0 held->armed), "
               "0 tightened (0 armed->held))")
_KEEP_NOTE = ("replay kept arming-path (48 inputs: 1 loosened (1 held->armed), "
              "0 tightened (0 armed->held))")


def _clear(_paths):
    return ReplayVerdict(True, _CLEAR_NOTE, "clean")


def _loosened(_paths):
    return ReplayVerdict(False, _KEEP_NOTE, _KEEP_NOTE[len("replay kept arming-path ("):-1])


def _raising(_paths):
    raise RuntimeError("fixture replay crash")


def _never(_paths):
    raise AssertionError("replay must not be called for this path")


def _derive_r(changed, replay, diff="", gates=()):
    return md.derive_merge_danger(changed, diff, list(gates), _none, replay=replay)


def test_replay_cleared_drops_arming_path():
    d = _derive_r([("M", _PY_ARM)], _clear)
    assert d.self_governing is False
    assert d.door == "two-way"
    assert not any(t.startswith("arming-path:") for t in d.triggers)
    assert d.replay_note == _CLEAR_NOTE


def test_replay_loosened_keeps_arming_path():
    d = _derive_r([("M", _PY_ARM)], _loosened)
    assert d.self_governing is True
    assert f"arming-path:{_PY_ARM}" in d.triggers
    assert d.replay_note == _KEEP_NOTE


def test_replay_raising_keeps_arming_path():
    d = _derive_r([("M", _PY_ARM)], _raising)
    assert d.self_governing is True
    assert f"arming-path:{_PY_ARM}" in d.triggers
    assert d.replay_note == "replay kept arming-path (error)"


@pytest.mark.parametrize("changed", [
    [("M", "bin/lib/pr-armable.sh")],
    [("M", ".claude/agents/pr-slim-reviewer.md")],
    [("M", "bin/lib/ui-change-classifier.sh")],
    [("M", _PY_ARM), ("M", "bin/lib/pr-armable.sh")],
])
def test_replay_not_called_for_path_outside_reach(changed):
    d = _derive_r(changed, _never)
    assert d.self_governing is True
    assert d.replay_note.startswith("replay not run (")
    assert d.replay_note.endswith(" outside its reach)")


@pytest.mark.parametrize("path", md._REPLAY_GUARD_PATHS)
def test_replay_guard_path_is_self_governing_and_never_cleared(path):
    assert _derive([("M", path)]).self_governing is True
    d = _derive_r([("M", path)], _never)
    assert d.self_governing is True
    assert f"arming-path:{path}" in d.triggers
    assert d.replay_note == f"replay not run ({path.rsplit('/', 1)[-1]} outside its reach)"
    mixed = _derive_r([("M", _PY_ARM), ("M", path)], _never)
    assert mixed.self_governing is True


def test_replay_cleared_leaves_gate_removed_and_one_way():
    changed = [("M", _PY_ARM), ("D", "bin/check-foo"), ("A", MIG)]
    d = _derive_r(changed, _clear, diff=_DROP_DIFF, gates=_GATE_RM)
    assert d.door == "one-way"
    assert "gate-removed:bin/check-foo" in d.triggers
    assert f"destructive-migration:{MIG}" in d.triggers
    assert not any(t.startswith("arming-path:") for t in d.triggers)
    assert d.self_governing is True


def test_replay_note_leads_why_and_survives_merge_verdicts():
    d = _derive_r([("M", _PY_ARM)], _clear)
    assert d.why.startswith("mechanical: replay cleared arming-path (")
    assert len(d.why) <= md.WHY_MAX
    assert ". " not in d.why
    merged = md.merge_verdicts(d, "two-way", "localized", _LLM_WHY)
    assert _CLEAR_NOTE in merged.why
    assert merged.replay_note == _CLEAR_NOTE
    again = md.merge_verdicts(d, merged.door, merged.blast, merged.why)
    assert again.why == merged.why
    assert md.parse_merge_danger(_body(md.render_merge_danger(merged))) is not None
