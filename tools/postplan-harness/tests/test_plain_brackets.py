"""Copied text must not read as an open box: text in, written body out, gate verdict out."""
import json
import re

import pytest

import runner
from harness import gate_backtest, how_to_revert, merge_danger, owner_intent, savedline
from harness.adapters.probe import FixtureProbe
from harness.adapters.llm import FixtureLlm
from harness.armable import manual_testing_verdict
from harness.classify import (MANUAL_TESTING_SENTINEL, plain_summary, render_after_merge_block,
                              render_close_calls, render_gate_fix, render_manual_confirmation,
                              render_merge_digest, render_residual_phases, render_scope_notes,
                              upsert_after_merge, upsert_close_calls, upsert_gate_fix,
                              upsert_merge_digest, upsert_outcome_line)
from harness.manual_rows import ManualRow, render_rows
from harness.plain_brackets import plain_brackets
from harness.state import UsageLedger

from tests.test_owner_intent import BRANCH, _forge, _turn, home  # noqa: F401
from tests.test_runner_replay import CANNED, _INLINE_FIXTURE, _AUTOMATED_PLAN, _actions, _phase6_body

SECTION = f"## Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n"
BODY = f"## Summary\n\nDoes the thing.\n\n{SECTION}"

# The owner messages quoted in the four review threads on PR #5186.
OWNER_MESSAGES = [
    "Hold any PR that has a [ ] box open.",
    "- [ ] add the column",
    "why did it merge with [ ] boxes open?",
    "- [ ] rename it",
    "Rows with [ ] are not held, fix that",
]


def _owner_body(home, text, body=BODY):  # noqa: F811
    _forge(home, {"version": 1, "branch": BRANCH, "session": "s", "turns": [_turn(text)]})
    return owner_intent.upsert_owner_request(body, owner_intent.pr_section(BRANCH))


# --- The helper --------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    ("a [ ] b", "a ( ) b"),
    ("- [ ] do x", "- ( ) do x"),
    ("> * [x] did x", "> * (x) did x"),
    ("1. [X] did x", "1. (X) did x"),
    ("| [] | [ ] | [x] |", "| () | ( ) | (x) |"),
    ("[]\n[][]", "()\n()()"),
    ("returns [] here, and [].", "returns () here, and ()."),
    ("code `- [ ] x` and `[ ]`", "code `- ( ) x` and `( )`"),
    (r"\[ \] and \[x\]", r"\( \) and \(x\)"),
    ("&#91; &#93; and &lbrack;&nbsp;&rbrack;", "( ) and (&nbsp;)"),
    ("[\u00a0] [\t] [   ]", "(\u00a0) (\t) (   )"),
    ("<br>[] a", "<br>() a"),
    ("glued[ ]box, [ ](url)", "glued( )box, ( )(url)"),
])
def test_boxes_become_round_and_a_second_pass_changes_nothing(text, want):
    assert plain_brackets(text) == want
    assert plain_brackets(want) == want


@pytest.mark.parametrize("text", [
    "int[] $list[] $row[x] foo()[]", "[x](https://example.com) [x][ref]", "[link](u) [REDACTED]",
    "a `[]` literal", "[[wiki]] [1, 2]", "'a' => $b[0][x]", "[\n]", "",
])
def test_other_brackets_stay(text):
    assert plain_brackets(text) == text


# --- Each writer, end to end -------------------------------------------------

@pytest.mark.parametrize("text", OWNER_MESSAGES)
def test_owner_message_with_a_box_clears(home, text):  # noqa: F811
    body = _owner_body(home, text)
    assert manual_testing_verdict(body) == "CLEARED"
    assert "> " + text.replace("[ ]", "( )") in body
    assert "It changed square checkbox brackets to round ones" in body
    assert _owner_body(home, text, body) == body


def test_older_owner_quote_is_cleaned_on_rewrite(home):  # noqa: F811
    text = "- [ ] rename it"
    old = _owner_body(home, text).replace("( )", "[ ]")
    assert manual_testing_verdict(old) == "HELD"
    new = _owner_body(home, text, old)
    assert "[ ]" not in new
    assert new.count("## Owner request") == 1
    assert manual_testing_verdict(new) == "CLEARED"


def test_owner_message_without_a_box_keeps_its_wording(home):  # noqa: F811
    body = _owner_body(home, "Return int[] from it.")
    assert "typed text, byte for byte.\n" in body
    assert "Return int[] from it." in body


@pytest.mark.parametrize("field", [
    "hold on a [ ] box",
    "match `a < b` and `[ ]` in code",   # `<` makes _cc_text escape the backticks
])
def test_close_call_with_a_box_clears(field):
    block = render_close_calls([(field, field, field)])
    body = upsert_close_calls(BODY, block)
    assert manual_testing_verdict(body) == "CLEARED"
    assert "( )" in body and "[ ]" not in body
    assert upsert_close_calls(body, block) == body


def test_older_close_call_is_cleaned_on_rewrite():
    block = render_close_calls([("a [ ] b", "c", "d")])
    old = upsert_close_calls(BODY, block.replace("( )", "[ ]"))
    assert manual_testing_verdict(old) == "HELD"
    new = upsert_close_calls(old, block)
    assert manual_testing_verdict(new) == "CLEARED"
    assert new == upsert_close_calls(BODY, block)


@pytest.mark.parametrize("args", [
    ("A PR with a [ ] box is held.", None, None),
    (None, "`bin/x` prints [ ] once", None),
    (None, None, "**jsb-native commit:** none, [ ] row only"),
], ids=["outcome", "proof", "jsb"])
def test_outcome_span_with_a_box_clears(args):
    body = upsert_outcome_line(BODY, *args)
    assert manual_testing_verdict(body) == "CLEARED"
    assert upsert_outcome_line(body, *args) == body
    assert upsert_outcome_line(body.replace("( )", "[ ]"), *args) == body


_GATE = gate_backtest.GateChange("bin/check-x", "check", "unspecified", None, "reads [ ] rows")
_OTHER_WRITERS = {
    "residual-phases": lambda b: render_residual_phases(["MISSING-PHASE: 2 — tick the [ ] row"]) + "\n\n" + b,
    "scope-reason": lambda b: render_scope_notes(["unplanned a/b.py"], reasons={"a/b.py": "reads [ ] rows"}) + "\n\n" + b,
    "scope-other": lambda b: render_scope_notes(["a note on [ ] rows"]) + "\n\n" + b,
    "merge-digest": lambda b: upsert_merge_digest(b, render_merge_digest(["**Risk:** a [ ] row"])),
    "gate-fix": lambda b: render_gate_fix({"status": "fixed", "retry": "passed", "failed_cmd": "git",
                                           "gate_class": "a ` [ ] row"}) + "\n\n" + b,
    "manual-confirmation": lambda b: render_manual_confirmation("- [ ] look at it") + "\n\n" + b,
    "gate-backtest": lambda b: gate_backtest.render_gate_backtest(
        gate_backtest.Verdict("UNKNOWN", "a [ ] row", {}), [_GATE], None, {}, 5) + "\n\n" + b,
    "after-merge": lambda b: upsert_after_merge(b, render_after_merge_block(
        [ManualRow("3", "[] check the page, [ ] row", "raw", "after deploy", "manual")])),
    "how-to-revert": lambda b: how_to_revert.inject_how_to_revert(
        b, how_to_revert.resolve_how_to_revert("Revert it and tick the [ ] row", how_to_revert.PLAIN + "."))
        .replace(SECTION, "") + "\n\n" + SECTION,
    "merge-danger": lambda b: merge_danger.render_merge_danger(
        merge_danger.MergeDanger("two-way", "localized", "Only the [ ] reader changes here")) + "\n\n" + b,
}


@pytest.mark.parametrize("name", _OTHER_WRITERS)
def test_other_writer_with_a_box_clears(name):
    body = _OTHER_WRITERS[name](BODY)
    assert manual_testing_verdict(body) == "CLEARED"
    assert "( )" in body


def test_golden_change_line_with_a_box_clears(monkeypatch):
    class Gh:
        body = BODY

        def pr_body(self):
            return self.body

        def pr_edit_body(self, pr, body):
            self.body = body

    class Git:
        def branch(self):
            return "b"

    monkeypatch.setattr(runner, "_golden_change_reason", lambda inputs, branch: "[] new [ ] capture")
    gh = Gh()
    assert runner._write_golden_change_line(gh, Git(), None, 1, lambda m: None)
    assert gh.body.endswith("Golden-change: () new ( ) capture\n")
    assert manual_testing_verdict(gh.body) == "CLEARED"


def test_saved_merge_danger_line_from_an_older_run_still_counts_as_ours(tmp_path):
    line = "**Merge danger:** Door: two-way · Blast radius: localized · Why: Only the [ ] reader changes here"
    savedline.save_line(str(tmp_path), "s", line)
    owned, _, _ = runner._door_owner("phase6", line, None, str(tmp_path), "s", lambda m: None)
    assert owned
    assert not savedline.is_human_owned(str(tmp_path), "s")


# --- The model-written summary -----------------------------------------------

def test_summary_table_cell_and_quote_with_a_box_clear():
    summary = ("## Summary\n\n| Input | Verdict |\n|---|---|\n| [] | held |\n| [ ] | held |\n\n"
               "> - [ ] add the column\n\nA mid-line [ ] box.\n\n```\n- [ ] sample\n```\n")
    body = plain_summary(summary) + "\n" + SECTION
    assert manual_testing_verdict(body) == "CLEARED"
    assert "| () | held |\n| ( ) | held |" in body
    assert "```\n- [ ] sample\n```" in body
    assert plain_summary(plain_summary(summary)) == plain_summary(summary)


@pytest.mark.parametrize("row,want", [
    ("- [ ] do x", None), ("[ ] do x", None), ("1. [ ] do x", None),
    ("- [x] ran it, not [ ]", "- [x] ran it, not ( )"),
])
def test_summary_keeps_the_box_that_opens_a_row(row, want):
    assert plain_summary(f"## Summary\n\n{row}\n") == f"## Summary\n\n{want or row}\n"


def _run(tmp_path, summary, **fixture):
    fx = dict(_INLINE_FIXTURE, plan_content=_AUTOMATED_PLAN, **fixture)
    canned = dict(CANNED, **{"pr-copy": dict(CANNED["pr-copy"], summary_md=summary)})
    runner.run(fx, str(tmp_path), FixtureLlm(UsageLedger(), canned), mode="replay",
               headless=True, probe=FixtureProbe(fx))
    return str(tmp_path)


def test_runner_cleans_the_summary_it_opens_the_pr_with(tmp_path):
    out = _run(tmp_path, "## Summary\n\n- Counts a quoted [ ] as text.\n\n- [ ] a real step\n",
               pr_number=None, pr_meta=None)
    created = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert "Counts a quoted ( ) as text." in json.dumps(created)
    assert "- [ ] a real step" in json.dumps(created)


# --- Real boxes still hold ---------------------------------------------------

def test_open_row_in_manual_testing_still_holds():
    rows = render_rows([ManualRow("1", "press the [ ] button", "raw")])
    assert rows == "- [ ] **Row 1** — press the [ ] button"
    assert manual_testing_verdict(f"## Summary\n\nx\n\n## Manual Testing\n\n{rows}\n") == "HELD"


def test_box_under_a_near_miss_heading_still_holds(home):  # noqa: F811
    body = _owner_body(home, OWNER_MESSAGES[0], f"## Summary\n\nx\n\n### Manual Testing\n\n- [ ] open\n\n{SECTION}")
    assert re.search(r"^- \[ \] open$", body, re.M)
    assert manual_testing_verdict(body) == "HELD"


def test_hand_written_box_in_summary_still_holds(home):  # noqa: F811
    body = _owner_body(home, OWNER_MESSAGES[0], f"## Summary\n\n- [ ] do it by hand\n\n{SECTION}")
    assert manual_testing_verdict(body) == "HELD"
