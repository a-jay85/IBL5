"""The script that picks a change's proof level (bin/lib/proof-levels.tsv + live detectors)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import outcome_verdict as ov  # noqa: E402
from harness import proof_receipt as pr  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DIFFS = Path(__file__).resolve().parent / "fixtures/proof/diffs"
WRAPPER = REPO / "bin/outcome-verdict"
HEAD = "a" * 40

SURVEY = {
    "4642": ("live", "ABC"), "4733": ("live", "B"), "4734": ("live", "ABD"),
    "4755": ("live", "AD"), "4670": ("live", "B"), "4671": ("live", "B"),
    "4697": ("live", "B"), "4698": ("live", "ABCD"), "4741": ("live", "D"),
    **dict.fromkeys(("4778", "4737", "4745", "4717", "4715", "4736", "4746"), ("test", "")),
}


def _fired(report):
    return "".join(sorted({d for f in report.per_file.values() for d in f.detectors}))


def _diff(path, *lines):
    n = len(lines)
    return (f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100644\n"
            f"--- a/{path}\n+++ b/{path}\n@@ -1,{n} +1,{n} @@\n" + "\n".join(lines) + "\n")


def test_survey_table_levels():
    misses, false_flags = [], []
    for num, (want, detectors) in SURVEY.items():
        report = ov.classify_diff((DIFFS / f"{num}.diff").read_text())
        is_live = "live" in report.levels
        if want == "live" and not is_live:
            misses.append(num)
        if want == "test" and report.levels != ("test",):
            false_flags.append(num)
        assert _fired(report) == detectors, num
    assert (misses, false_flags) == ([], [])


def test_4642_shape_is_live(tmp_path):
    fixture = DIFFS / "shape-4642.diff"
    report = ov.classify_diff(fixture.read_text())
    assert report.levels == ("live",)
    assert _fired(report) == "ABC"
    assert report.controls == ("ibl5/classes/Offseason/OffseasonRepository.php",
                               "ibl5/migrations/999_offseason_phase.sql",
                               "ibl5/modules/OffseasonAdmin/index.php")
    comments = tmp_path / "c.json"
    comments.write_text("[]")
    args = [WRAPPER, "state", "--pr", "1", "--head", HEAD, "--gate",
            "--comments-file", comments, "--diff-file", fixture]
    out = subprocess.run(args, capture_output=True, text=True,
                         env={**os.environ, "IBL5_PROOF_ENFORCE": "1"})
    assert out.returncode == 4
    assert out.stdout.startswith("Not tested yet")


def test_migration_near_miss():
    path = "ibl5/migrations/900_x.sql"
    for line in ("+CREATE OR REPLACE VIEW v AS SELECT 1;", "+-- UPDATE the view later"):
        report = ov.classify_diff(_diff(path, "+SELECT 1;", line))
        assert report.levels == ("test",), line
    report = ov.classify_diff(_diff(path, "+ALTER TABLE ibl_plr ADD COLUMN x INT;"))
    assert (report.levels, _fired(report)) == (("live",), "C")


@pytest.mark.parametrize("path,label", [
    ("ibl5/docs/guide.md", "exempt"),
    ("README.md", "exempt"),
    (".claude/rules/some-rule.md", "wording"),
    ("ibl5/tests/Trade/TradeServiceTest.php", "exempt"),
    ("tools/postplan-harness/tests/test_x.py", "exempt"),
    ("bin/test-check-plan", "exempt"),
])
def test_exempt_and_wording_paths(path, label):
    report = ov.classify_diff(_diff(path, "-old words", "+new words"))
    assert (report.levels, report.label) == ((), label)
    state, reason, _ = pr.read_state([], "", report, None)
    assert state == label and state in pr.OK_STATES
    from harness import armable
    blocked = (state not in armable.OK_STATES) if hasattr(armable, "OK_STATES") else False
    assert not blocked and not reason


@pytest.mark.parametrize("path,level", [
    ("bin/check-plan", "tool"),
    (".github/workflows/tests.yml", "tool"),
    ("tools/postplan-harness/runner.py", "tool"),
    ("bin/college-lookup-tick", "live"),
    ("bin/db-sync-prod", "live"),
    ("ibl5/scripts/updateAllTheThings.php", "live"),
    ("brand-new-dir/thing.rb", "live"),
    ("ibl5/classes/Standings/StandingsView.php", "test"),
])
def test_tool_and_unknown_paths(path, level):
    assert ov.classify_diff(_diff(path, "+do_a_thing 1")).levels == (level,)
    assert ov.classify_paths([path]).levels == (level,)


def test_multi_level_pr_lists_each_level():
    diff = (_diff("bin/check-plan", "+x=1")
            + _diff("ibl5/classes/Standings/StandingsView.php", "+$a = 1;")
            + _diff("ibl5/modules/Trade/index.php", "+$b = $_POST['b'];")
            + _diff("README.md", "+words"))
    assert ov.classify_diff(diff).levels == ("tool", "test", "live")


def test_comment_only_edit_is_exempt():
    cases = {
        "ibl5/classes/A/B.php": ("-// old", "+// new", "+/**", "+ * doc line", "+ */", "+"),
        "bin/lib/x.sh": ("-# old", "+# new"),
        "bin/some-tool": ("-# old", "+# new"),
        "ibl5/migrations/901_y.sql": ("--- old", "+-- new"),
    }
    for path, lines in cases.items():
        assert ov.classify_diff(_diff(path, *lines)).label == "exempt", path
    assert ov.classify_diff(_diff("bin/some-tool", "-#!/bin/sh", "+#!/usr/bin/env bash")).label == "tool"
    assert ov.classify_diff(_diff("ibl5/classes/A/B.php", "+/* x */ evil();")).label == "test"
    assert ov.classify_diff(_diff("ibl5/classes/A/B.php", "+// a", "+$x = 1;")).label == "test"


@pytest.mark.parametrize("diff", [None, "", "gh: HTTP 406\n"])
def test_unreadable_diff_is_live(diff):
    assert ov.classify_diff(diff).levels == ("live",)


def test_binary_app_file_and_rename_source():
    binary = ("diff --git a/ibl5/data/x.bin b/ibl5/data/x.bin\nindex 1..2 100644\n"
              "Binary files a/ibl5/data/x.bin and b/ibl5/data/x.bin differ\n")
    assert ov.classify_diff(binary).levels == ("live",)
    moved = ("diff --git a/ibl5/classes/A/B.php b/ibl5/docs/B.php\nsimilarity index 100%\n"
             "rename from ibl5/classes/A/B.php\nrename to ibl5/docs/B.php\n")
    assert ov.classify_diff(moved).levels == ("test",)


def test_level_cli_paths_and_json():
    out = subprocess.run([WRAPPER, "level", "--json", "--paths", "bin/x", "ibl5/classes/A/B.php"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out)["levels"] == ["tool", "test"]


def test_plan_text_detectors_read_code_blocks_only():
    path = ["ibl5/modules/Trade/index.php"]
    assert ov.classify_paths(path, "Reads `$_POST` in prose.").levels == ("test",)
    assert ov.classify_paths(path, "```php\n$x = $_POST['a'];\n```\n").levels == ("live",)
