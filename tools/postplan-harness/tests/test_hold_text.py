"""Plain-words hold lines in the sticky verdict (harness/hold_text.py)."""
from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

from harness import fidelity, hold_text
from harness import merge_danger as md
from harness.armable import ArmInputs, evaluate, ui_hold
from harness.state import Classification, ConditionResult, Finding

REPO = pathlib.Path(__file__).resolve().parents[3]
TREE = "c" * 40


def _all_blocked():
    """One evaluate() call where every one of the live conditions holds."""
    body = "## Summary\nx\n\nDepends-on: #12, #13\n"
    return evaluate(ArmInputs(
        pr_body=body, pr_title="feat: x", pr_labels=["pipeline-authored"],
        classification=Classification(golden_changed=True),
        unresolved_conformance=["MISSING: tests/example", "MISSING-FILE: bin/x",
                                "UNREALISED-ASSERTION: row 4"],
        phase5_status="fail", headless=True,
        dep_state_lookup=lambda n: "OPEN" if n == 12 else "UNKNOWN",
        exec_mutations_holding=None, review_terminal="NOT READY",
        plan_slug_drift="other-slug", unresolved_findings=["unresolved-finding:85"],
        current_tree=TREE, conflict_resolved=True, conflict_verdict=None,
        failed_checks=["PHPUnit"], meta_checks_status="HELD",
        gate_backtest_status="HELD", gate_backtest_reason="flagged 2 clean PRs",
        merge_danger_state="ONE-WAY"))


def _held_sticky(decision):
    return fidelity.compose_sticky("", "", {"verdict_1": "READY", "reviewed_tree": TREE},
                                   decision, [], "", "READY")


def test_every_condition_has_a_plain_line_with_no_condition_name():
    decision = _all_blocked()
    assert sorted(c.number for c in decision.holds) == [n for n in range(1, 20) if n not in (2, 7, 9, 12)]
    body = _held_sticky(decision)
    lines = body.splitlines()
    start = lines.index("Advisory review notes (these do not hold the merge):")
    n_holds = len(decision.holds)
    bullets = lines[start + 1:start + 1 + n_holds]
    assert [b.split(")")[0] for b in bullets] == [f"- ({c.number}" for c in decision.holds]
    for c, bullet in zip(decision.holds, bullets):
        text = bullet.split(") ", 1)[1]
        assert c.name not in text
        assert "state=" not in text and "fail-closed" not in text
        assert "\n" not in hold_text.plain_hold(c)
    assert lines[start + 1 + n_holds] == ""


def test_plain_lines_keep_the_detail_a_person_needs():
    by = {c.number: hold_text.plain_hold(c) for c in _all_blocked().holds}
    assert by[3] == ("The plan asks for things this PR does not have yet: tests/example; "
                     "file bin/x; the test for matrix row 4")
    assert by[6] == ("This PR has to merge after other PRs that have not merged yet: "
                     "#12 (open), #13")
    assert by[15] == "These CI checks failed: PHPUnit."
    assert by[18] == "This change is hard to undo, so a person should merge it."


def test_raw_reasons_move_to_the_audit_trail():
    decision = _all_blocked()
    body = _held_sticky(decision)
    trail = body[body.index("<summary>Audit trail</summary>"):]
    for c in decision.holds:
        assert f"**Hold code:** ({c.number}) {c.name} — {c.reason}" in trail


@pytest.mark.parametrize("cond, want", [
    (ConditionResult(1, "manual-testing-clearance", True, "state=UNKNOWN"),
     "The PR body has no Manual Testing section, so nobody has signed off on manual tests."),
    (ConditionResult(4, "phase5-verify", True,
                     "Phase 5 status never recorded (indeterminate, not clean)"),
     "The local test step never finished, so nobody knows if the tests pass."),
    (ConditionResult(11, "unresolved-review-threads", True,
                     "cannot verify review-thread state (GitHub API error) — fail-closed"),
     "GitHub would not return the PR's review comments, so it waits to be safe."),
    (ConditionResult(11, "unresolved-review-threads", True,
                     "3 unresolved review thread(s) (1 scored, 2 unscored): a b c"),
     "3 review comment threads on the PR are still open."),
    (ConditionResult(12, "plan-fidelity-verdict", True,
                     "fidelity verdict=None (source: verdict-1); need READY or READY WITH NOTES"),
     "The check that compares the PR to its plan never gave a verdict."),
    (ConditionResult(18, "merge-danger", True, "state=MISSING after 1 retry"),
     "The PR body has no Merge danger line saying whether this is easy to undo."),
    (ConditionResult(19, "exec-mutations", True, "executable-mutation step did not run"),
     "The step that plants bugs on purpose, to prove the tests catch them, did not run."),
    (ConditionResult(20, "removed-guards", True, "state=UNCOMPUTED"),
     "The harness could not check whether this PR removes a safety check."),
    # Real reasons, copied from past result.json files.
    (ConditionResult(2, "review-finding>=80", True,
                     "ibl5/a.php:7 score=90; ibl5/a.php:7 score=85; bin/x:3 score=80"),
     "Code review found likely bugs that are not fixed yet: ibl5/a.php:7, bin/x:3"),
    (ConditionResult(3, "unresolved-MISSING-items", True,
                     "MISSING-PHASE: 1 — Phase 1: Add the thing (phase cites bin/x); "
                     "MISSING: tests/t.py (matrix planned a test the diff never wrote); "
                     "MISSING: bin/y (plan Critical File never appeared in the diff)"),
     "The plan asks for things this PR does not have yet: Phase 1: Add the thing; "
     "tests/t.py; bin/y"),
    (ConditionResult(19, "exec-mutations", True,
                     "tree not verified clean after mutation; row 2 NOT-APPLIED — match "
                     "occurs 0 times in bin/x (need exactly 1); row 3 BASELINE-FAILED — "
                     "bin/test-x exited 1 before mutation; row 4 HELD — passed"),
     "Some planned bug-planting checks did not work: the code may not be back to normal "
     "after the planted bugs; row 2 (the bug could not be planted); row 3 (the test "
     "failed before any bug was planted); row 4 (the test still passed with the bug "
     "planted). The PR body's mutation section has the detail."),
    (ConditionResult(20, "removed-guards", True,
                     "removed-guards:UNJUSTIFIED:catch@ibl5/classes/A.php#b2eb25e1; "
                     "removed-guards:UNJUSTIFIED:catch@ibl5/classes/A.php#0df54b62; "
                     "removed-guards:UNLISTED:command-guard@bin/fleet-status#58bc4462"),
     "This PR removes safety checks, and the PR body explains these too briefly: an error "
     "catch in ibl5/classes/A.php; and the PR body does not explain a command-exists "
     "check in bin/fleet-status."),
    (ConditionResult(20, "removed-guards", True, "removed-guards:MALFORMED"),
     "The PR body's list of removed safety checks could not be read."),
])
def test_variant_reasons(cond, want):
    assert hold_text.plain_hold(cond) == want


@pytest.mark.parametrize("reason,needle,absent", [
    ("golden snapshot changed in headless mode", "golden.json", "JSB capture"),
    ("JSB capture changed in headless mode", "engine/testdata/jsb-captures/", "golden.json"),
    ("golden snapshot and JSB capture changed in headless mode", "both need your OK", None),
    ("golden snapshot or JSB capture changed in headless mode", "golden.json) or a raw", None),
])
def test_condition_5_names_what_changed(reason, needle, absent):
    text = hold_text.plain_hold(ConditionResult(5, "golden-snapshot-headless", True, reason))
    assert needle in text
    if absent:
        assert absent not in text


def test_files_line_missing_phase_piece_strips_marker():
    item = "MISSING-PHASE: 1 — Phase 1: Add the thing (Files line only"
    assert hold_text._missing_item(item) == "Phase 1: Add the thing"
    old = "MISSING-PHASE: 1 — Phase 1: Add the thing (phase cites bin/x"
    assert hold_text._missing_item(old) == "Phase 1: Add the thing"


def test_condition_19_plan_checks_wording():
    cond = ConditionResult(19, "exec-mutations", True,
                           "Plan checks CI job concluded FAILURE; "
                           "could not add the plan-checks label")
    assert hold_text.plain_hold(cond) == (
        "The Plan checks CI job has not passed, or post-plan could not confirm its block: "
        "Plan checks CI job concluded FAILURE; could not add the plan-checks label.")


def test_removed_guards_unfilled_wording():
    c = ConditionResult(20, "removed-guards", True,
                        "removed-guards:UNFILLED:catch@ibl5/classes/A.php#b2eb25e1")
    text = hold_text.plain_hold(c)
    assert text == ("This PR removes safety checks, and the PR body has no reason filled in "
                    "for these: an error catch in ibl5/classes/A.php.")
    assert "too briefly" not in text


def test_removed_guards_unjustified_wording_kept():
    c = ConditionResult(20, "removed-guards", True,
                        "removed-guards:UNJUSTIFIED:catch@ibl5/classes/A.php#b2eb25e1")
    text = hold_text.plain_hold(c)
    assert text == ("This PR removes safety checks, and the PR body explains these too "
                    "briefly: an error catch in ibl5/classes/A.php.")
    assert "no reason filled in" not in text


def test_removed_guards_all_three_tokens_render_in_order():
    c = ConditionResult(20, "removed-guards", True,
                        "removed-guards:UNLISTED:command-guard@bin/fleet-status#58bc4462; "
                        "removed-guards:UNJUSTIFIED:catch@ibl5/classes/A.php#b2eb25e1; "
                        "removed-guards:UNFILLED:try@ibl5/classes/B.php#0df54b62")
    text = hold_text.plain_hold(c)
    i_unfilled = text.index("no reason filled in")
    i_short = text.index("too briefly")
    i_unlisted = text.index("does not explain")
    assert i_unfilled < i_short < i_unlisted


def test_self_governing_merge_danger_has_its_own_words():
    c = ConditionResult(18, "merge-danger", True, "state=SELF-GOVERNING")
    assert hold_text.plain_hold(c) == (
        "This PR changes the auto-merge machinery itself, so a person should merge it.")


def test_every_held_merge_danger_state_has_distinct_words():
    """Each held state classify_body can return gets its own line. A new state with no
    words falls through to the MALFORMED line, and this test goes red."""
    import inspect
    from harness import merge_danger
    doc = inspect.getdoc(merge_danger.classify_body) or ""
    states = re.findall(r'"([A-Z-]+)"', doc.split("\n", 1)[0])
    held = [s for s in states if s != "TWO-WAY"]
    assert {"ONE-WAY", "SELF-GOVERNING", "MISSING", "MALFORMED", "UNREADABLE"} <= set(held)
    words = {s: hold_text.plain_hold(ConditionResult(18, "merge-danger", True, f"state={s}"))
             for s in held}
    fallback = words["MALFORMED"]
    for s in held:
        if s not in ("MALFORMED", "UNREADABLE"):
            assert words[s] != fallback, f"{s} has no plain words of its own"


def test_unknown_condition_falls_back_to_name_and_reason():
    c = ConditionResult(99, "new-thing", True, "state=X")
    assert hold_text.plain_hold(c) == "new-thing — state=X"


def test_self_governing_hold_text_is_not_unreadable():
    fix = pathlib.Path(__file__).parent / "fixtures" / "merge_danger"
    for name in ("pr3829-merge-danger-line.txt", "pr3832-merge-danger-line.txt"):
        state = md.classify_body((fix / name).read_text(encoding="utf-8").rstrip("\n"))
        words = hold_text.plain_hold(ConditionResult(18, "merge-danger", True, f"state={state}"))
        assert "auto-merge machinery itself" in words
        assert "could not be read" not in words


UI_PREFIX = "UI-touching PR awaiting human-signoff"
UI_ASK = "Add the `human-approved` label after you check it."
UI_VIEW = "ibl5/classes/Player/PlayerRegularSeasonView.php"
UI_RENDERER = "ibl5/classes/Player/PlayerRegularSeasonRenderer.php"


def test_ui_review_floor_names_matched_files():
    c = ConditionResult(8, "ui-review-floor", True,
                        f"{UI_PREFIX}: {UI_VIEW}, ibl5/modules/Player/index.php")
    assert hold_text.plain_hold(c) == (
        "This PR changes files that build pages league GMs see "
        f"({UI_VIEW}, ibl5/modules/Player/index.php), so it needs your OK. " + UI_ASK)


def test_ui_review_floor_caps_file_list():
    files = [f"ibl5/classes/M{i}/M{i}View.php" for i in range(7)]
    c = ConditionResult(8, "ui-review-floor", True, f"{UI_PREFIX}: " + ", ".join(files))
    assert hold_text.plain_hold(c) == (
        "This PR changes files that build pages league GMs see ("
        + ", ".join(files[:5]) + " and 2 more), so it needs your OK. " + UI_ASK)


UI_TOOL = "bin/vr-build-gallery"


def test_ui_review_floor_tooling_only():
    c = ConditionResult(8, "ui-review-floor", True,
                        f"{UI_PREFIX}: {UI_TOOL}, .github/workflows/e2e-tests.yml")
    assert hold_text.plain_hold(c) == (
        "This PR changes the screenshot-review tooling "
        f"({UI_TOOL}, .github/workflows/e2e-tests.yml), which could hide a screen change, "
        "so it needs your OK. " + UI_ASK)


@pytest.mark.parametrize("path", [
    "ibl5/package.json", "ibl5/bun.lock", "ibl5/bun.lockb", "ibl5/bunfig.toml",
    "ibl5/.npmrc", "ibl5/composer.json", "ibl5/composer.lock"])
def test_ui_review_floor_dependency_files(path):
    c = ConditionResult(8, "ui-review-floor", True, f"{UI_PREFIX}: {path}")
    assert hold_text.plain_hold(c) == (
        f"This PR changes dependency files the live site builds from ({path}), "
        "which could change how pages look, so it needs your OK. " + UI_ASK)


def test_ui_review_floor_mixed_list_caps_each_group():
    app = [f"ibl5/classes/M{i}/M{i}View.php" for i in range(7)]
    tool = [f"ibl5/tests/e2e/helpers/h{i}.ts" for i in range(6)]
    mixed = [f for pair in zip(app, tool) for f in pair] + app[6:]
    c = ConditionResult(8, "ui-review-floor", True, f"{UI_PREFIX}: " + ", ".join(mixed))
    assert hold_text.plain_hold(c) == (
        "This PR changes files that build pages league GMs see ("
        + ", ".join(app[:5]) + " and 2 more), and the screenshot-review tooling ("
        + ", ".join(tool[:5]) + " and 1 more), which could hide a screen change, "
        "so it needs your OK. " + UI_ASK)


# UI_PATH_RE alternatives that are screenshot-review tooling: the hold note names
# them as tooling because hold_text matches them with neither of its two regexes.
_TOOLING_ALTERNATIVES = (
    r"^\.github/workflows/e2e-tests\.yml$",
    r"^\.github/actions/setup-docker-e2e/",
    r"^bin/vr-build-gallery$",
    r"^bin/vr-review-comment$",
    r"^bin/vr-changed-coverage$",
    r"^bin/playwright-image-tag$",
    r"^ibl5/bin/run-migrations-ci$",
    r"^ibl5/tests/e2e/vr-[^/]*\.ts$",
    r"^ibl5/playwright[^/]*\.config\.ts$",
    r"^ibl5/tests/e2e/visual/",
    r"^ibl5/tests/e2e/.*visual-regression\.spec\.ts$",
    r"^ibl5/tests/e2e/.*manual-rows\.spec\.ts$",
    r"^ibl5/tests/e2e/(fixtures|helpers)/",
    r"^ibl5/tests/e2e/.*\.setup\.ts$",
    r"^ibl5/tests/e2e/vr-recorder/",
    r"^ibl5/tsconfig\.json$",
    r"^docker-compose\.ci\.yml$",
    r"^Dockerfile$",
    r"^docker/",
)


def _top_level_alternatives(regex):
    """Split a regex on the `|` outside every group and bracket expression."""
    parts, current, depth = [], "", 0
    for token in re.findall(r"\\.|\[\^?\]?[^\]]*\]|.", regex):
        depth += {"(": 1, ")": -1}.get(token, 0)
        if token == "|" and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += token
    return parts + [current]


def test_ui_app_path_list_matches_classifier():
    """Every UI_PATH_RE alternative is page-building, dependency, or listed tooling."""
    # bash evaluates every UI_PATH_RE= and UI_PATH_RE+= line, comments in between included.
    regex = subprocess.run(
        ["bash", "-c", 'source "$1" && printf %s "$UI_PATH_RE"', "bash",
         str(REPO / "bin/lib/ui-change-classifier.sh")],
        check=True, capture_output=True, text=True).stdout
    classifier = set(_top_level_alternatives(regex))
    groups = [*_top_level_alternatives(hold_text._UI_APP_PATH_RE),
              *_top_level_alternatives(hold_text._UI_DEPENDENCY_PATH_RE),
              *_TOOLING_ALTERNATIVES]
    assert sorted(classifier - set(groups)) == [], (
        "New UI_PATH_RE alternative. Add it to hold_text._UI_APP_PATH_RE (builds pages), "
        "hold_text._UI_DEPENDENCY_PATH_RE (dependency file), or _TOOLING_ALTERNATIVES "
        "in this test (screenshot-review tooling).")
    assert sorted(set(groups) - classifier) == [], (
        "UI_PATH_RE no longer holds these. Remove them from hold_text._UI_APP_PATH_RE, "
        "hold_text._UI_DEPENDENCY_PATH_RE, or _TOOLING_ALTERNATIVES.")
    assert sorted(g for g in set(groups) if groups.count(g) > 1) == [], (
        "These alternatives sit in more than one group.")
    for path in ("ibl5/design/input.css", "ibl5/classes/UI/Table.php", UI_VIEW, UI_RENDERER,
                 "ibl5/classes/Player/PlayerFormatter.php", "ibl5/index.php",
                 "ibl5/favicon.ico"):
        text = hold_text.plain_hold(
            ConditionResult(8, "ui-review-floor", True, f"{UI_PREFIX}: {path}"))
        assert "pages league GMs see" in text and "tooling" not in text, path


def test_ui_review_floor_screenshot_baseline_builds_no_page():
    png = "ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots/a.png"
    c = ConditionResult(8, "ui-review-floor", True, f"{UI_PREFIX}: {png}")
    assert hold_text.plain_hold(c) == (
        f"This PR changes screenshot baselines ({png}), which could hide a screen change, "
        "so it needs your OK. " + UI_ASK)


@pytest.mark.parametrize("reason", ["ui classifier error", "ui classifier unavailable"])
def test_ui_review_floor_classifier_error_wording(reason):
    c = ConditionResult(8, "ui-review-floor", True, reason)
    assert hold_text.plain_hold(c) == (
        "Post-plan could not run the check that finds files behind pages league GMs see, "
        "so this PR waits for your OK. " + UI_ASK)


def test_ui_review_floor_bare_reason_keeps_generic_wording():
    c = ConditionResult(8, "ui-review-floor", True, UI_PREFIX)
    text = hold_text.plain_hold(c)
    assert text == ("This PR changes files that build pages league GMs see, so it needs "
                    "your OK. " + UI_ASK)
    assert "will notice" not in text


def test_ui_hold_reason_carries_classifier_hits():
    assert ui_hold([UI_VIEW, "README.md"], []) == f"{UI_PREFIX}: {UI_VIEW}"


def test_ui_hold_view_only_still_holds_at_arming():
    assert ui_hold([UI_VIEW, UI_RENDERER], []) == f"{UI_PREFIX}: {UI_VIEW}, {UI_RENDERER}"


def test_ui_hold_approved_label_clears():
    assert ui_hold([UI_VIEW, UI_RENDERER], ["human-approved"]) == ""
