"""Copied text must not read as an open box: text in, written body out, gate verdict out."""
import json
import re

import pytest

import runner
from harness import gate_backtest, how_to_revert, merge_danger, owner_intent, savedline
from harness.adapters.probe import FixtureProbe
from harness.adapters.llm import FixtureLlm
from harness.armable import manual_testing_verdict
from harness.classify import (MANUAL_TESTING_SENTINEL, render_after_merge_block,
                              render_close_calls, render_gate_fix, render_manual_confirmation,
                              render_merge_digest, render_residual_phases, render_scope_notes,
                              upsert_after_merge, upsert_close_calls, upsert_gate_fix,
                              upsert_merge_digest, upsert_outcome_line)
from harness.manual_rows import ManualRow, render_rows
from harness.md_scan import code_ranges
from harness.plain_brackets import plain_brackets, plain_summary
from harness.state import UsageLedger

from tests.test_owner_intent import BRANCH, _forge, _turn, home  # noqa: F401
from tests.test_runner_replay import (CANNED, _INLINE_FIXTURE, _AUTOMATED_PLAN, _actions, _capture_git,
                                      _phase6_body)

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
    ("| [] | [ ] | [x] |\n|---|---|---|\n| a | [] | [x] |",
     "| () | ( ) | [x] |\n|---|---|---|\n| a | () | [x] |"),
    ("[]\n[][]", "()\n()()"),
    ("returns [] here, and [ ].", "returns [] here, and ( )."),
    ("code `- [ ] x` and [ ]", "code `- [ ] x` and ( )"),
    ("[&emsp;] a\n[&#8195;] b\n[&#x2003;] c", "(&emsp;) a\n(&#8195;) b\n(&#x2003;) c"),
    (r"\[ \] and \[x\]", r"\( \) and \[x\]"),
    (r"- \[x\] did x", r"- \(x\) did x"),
    ("&#91; &#93; and\n\n&lbrack;&nbsp;&rbrack; b", "( ) and\n\n(&nbsp;) b"),
    ("[\u00a0] [\t] [   ]", "(\u00a0) (\t) (   )"),
    ("<!-- c -->[](u)", "<!-- c -->()(u)"),   # an HTML block draws no link
    (r"\[ ](u) and &#91; ](u)", r"\( )(u) and ( )(u)"),   # an escaped bracket makes no link
    ("a [&#32;] b [&Tab;]", "a (&#32;) b (&Tab;)"),
    ("foo[][ ]", "foo()( )"),   # `[]( )` would be a link, and the pair would be gone
    ("<br>[] a", "<br>() a"),
    ("glued[ ]box, [ ](two words)", "glued( )box, ( )(two words)"),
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


# Text the gate counts no box in, wherever it sits in the body.
UNCOUNTED = [
    "The method now returns [] instead of null.",  # the reviewer's two inputs
    "$rows = [];",
    "Before: \"[]\". After: ([]), *not* []!", "\"[]\" is what it returns", "-> [] comes back",
    "`rows()` [] and null", "{\"rows\": [], \"next\": null}", "string | [] | null",
    "Array<string>[] and Map<int, T>[]", "says <b>[]</b> in bold", "a pattern of [x] or [X]",
    "| a \\| [] |\n|---|\n| b \\| [] |", "mark it [&emsp;] there", "- it returns [] now",
    "![](https://example.com/a.png)", "[ ](https://example.com) and [](https://example.com)",
]


@pytest.mark.parametrize("text", UNCOUNTED)
def test_text_the_gate_does_not_count_stays(text):
    assert manual_testing_verdict(f"{SECTION}\n## Notes\n\n{text}\n") == "CLEARED"
    assert plain_brackets(text) == text
    assert plain_summary(text) == text


# An empty pair counts after the Manual Testing section, where it opens a line on the page.
COUNTED_EMPTY = [
    "[] a", "- [] a", "1) [] a", "> [] a", "- > [] a", "# [] a", "**[]** a", "~~[]~~ a", "\\[] a",
    "&#91;] a", "&gt; [] a", "\\- [] a", "| a |\n|---|\n| [] |", "[] | b\n---|---\n1 | c",
    "> | a |\n> |---|\n> | [] |", "a <br>[] b", "a<br />**[]** b", "<td\nclass=\"a\">[] b",
    "<div>[] a</div>", "a &#10;[] b", "<!-- c --> [] a", "<b>[]</b> a", "[](two words) a",
    "![shot](https://example.com/a.png) [] a", "[^1]\n\n[^1]: [] a", "text\n[] a second line",
]


@pytest.mark.parametrize("text", COUNTED_EMPTY)
def test_empty_pair_that_opens_a_line_is_rewritten(text):
    def after(t):
        return manual_testing_verdict(f"{SECTION}\n## Notes\n\n{t}\n")
    out = plain_brackets(text)
    assert after(text) == "HELD"
    assert after(out) == "CLEARED"
    assert plain_brackets(out) == out


@pytest.mark.parametrize("text", [
    "- [x] **Row 1** a", "- \\[x] **Row 1** a", "- &#91;x] **Row 1** a", "-\n  [x] **Row 1** a",
    "<ul><li>[x] <strong>Row 1</strong></li></ul>",
])
def test_copied_tick_cannot_clear_a_section_with_no_rows(text):
    def inside(t):
        return manual_testing_verdict(f"## Manual Testing\n\n{t}\n")
    assert inside(text) == "CLEARED"
    assert inside(plain_brackets(text)) == "HELD"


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
    assert gh.body.endswith("Golden-change: [] new ( ) capture\n")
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
               "> The owner asked about [ ] rows.\n\nA mid-line [ ] box.\n\n```\n- [ ] sample\n```\n")
    body = plain_summary(summary) + "\n" + SECTION
    assert manual_testing_verdict(body) == "CLEARED"
    assert "| [] | held |\n| ( ) | held |" in body   # the gate counts no `[]` before the section
    assert "```\n- [ ] sample\n```" in body
    assert plain_summary(plain_summary(summary)) == plain_summary(summary)


def test_commit_and_pr_text_keep_an_empty_array(tmp_path, monkeypatch):
    git = _capture_git(monkeypatch)
    line = "The method now returns [] instead of null."
    out = _run(tmp_path, f"## Summary\n\n{line}\n", pr_number=None, pr_meta=None)
    created = [a for a in _actions(out) if a.get("action") == "pr_create"]
    assert line in json.dumps(created)
    assert line in git[0].commit_messages[0]


@pytest.mark.parametrize("row,want", [
    ("- [ ] do x", None), ("[ ] do x", None), ("1. [ ] do x", None),
    ("- [\t] do x", None),
    ("[ ][ ] do x", None),  # `[ ]( )` would be a link, and the box would be gone
    ("- [x] ran it, not [ ]", "- [x] ran it, not ( )"),
])
def test_summary_keeps_the_box_that_opens_a_row(row, want):
    assert plain_summary(f"## Summary\n\n{row}\n") == f"## Summary\n\n{want or row}\n"


# --- The shared rule: judge a bracket the way the gate does ------------------

def _verdict(text):
    return manual_testing_verdict(f"## Summary\n\n{text}\n\n{SECTION}")


STEP_ROWS = [
    "- [  ] verify prod by hand",        # the reviewer's two inputs
    "- [&nbsp;] verify prod by hand",
    "- [\u00a0] a typed no-break space", "- [ \t ] a mix",
    "- [&#32;&#32;] numeric entities", "- [&#xA0;] a hex entity", "- [&emsp;] an em space",
    "- &#91; ] an entity bracket", "- \\[ ] an escaped bracket",
    "* [  ] a star", "+ [  ] a plus", "1. [  ] a number", "2) [  ] a number and a paren",
    "[  ] no mark", "  [  ] indented", "- a\n\n  - [  ] nested", "- a\n  [  ] a second line",
    "> - [  ] in a quote", "> [  ] in a quote, no mark", "- > [ ] a quote in a list",
    "- **[  ] bold**", "### [ ] a heading", "<br>[ ] after a tag", "- [ ][ ] two boxes",
]


@pytest.mark.parametrize("row", STEP_ROWS)
def test_summary_row_keeps_its_verdict(row):
    assert _verdict(row) == "HELD"
    assert _verdict(plain_summary(row)) == "HELD"


REAL_CODE = "`k = [ ]`"
CODE = [
    "`bin/x | jq '.rows | .[]'` prints rows",   # the reviewer's two inputs
    "~~~~text\nx = []\n~~~~",
    "```\n- [ ] sample\nx = []\n```", "- a\n\n  ```\n  [ ] in a list\n  ```",
    "- ```\n  [ ] on the marker line\n  ```", "> ```\n> [ ] in a quote\n> ```",
    "1. a\n\n    ```\n    [ ] deep\n    ```", "    [ ] indented code",
    "``a ` [ ]`` a longer run", "`a\n[ ]` over two lines", "<code>[ ]</code> as a tag",
    "| a |\n|---|\n| `[ ]` |", "[docs](https://example.com/a) and `[ ]`",
]


@pytest.mark.parametrize("text", CODE)
def test_code_comes_out_byte_for_byte(text):
    assert plain_brackets(text) == text
    assert plain_summary(text) == text
    assert _verdict(text) == "CLEARED"


NOT_CODE = [
    "```\n[ ] never closed", "a ` [ ] b", "a `` [ ] ` b", "\\`[ ] b`", "`a\n\n[ ] b`",
    "- ```\n[ ] left the list\n  ```", "```math\n[ ]\n```", "$`[ ]`$",
    "https://example.com/`[ ]`", "[a](u \"`\") [ ] `", "<a title=\"`\">b</a> [ ] `",
    "| a |\n|---|\n| `b | [ ] ` |", "a\n    [ ] still the paragraph", "<div>\n`[ ]`\n</div>",
    "[a]: b\n```  [ ]` c ``",
]


@pytest.mark.parametrize("text", NOT_CODE)
def test_text_that_only_looks_like_code_is_rewritten(text):
    out = plain_brackets(f"{REAL_CODE}\n\n{text}")
    assert out.startswith(f"{REAL_CODE}\n\n")
    assert "[ ]" not in out.removeprefix(REAL_CODE)
    assert plain_brackets(out) == out
    # last in the body, so an unclosed fence swallows no Manual Testing section
    assert manual_testing_verdict(f"{SECTION}\n## Notes\n\n{out}\n") == "CLEARED"


# Guards the code reader itself, which the old writers did not have.
@pytest.mark.parametrize("text", [
    "`a` [^1]\n\n[^1]: note\n\n    [ ] in the footnote",
    "`a` [b]\n\n[b]: c\n---\n    [ ] still the paragraph",
])
def test_no_code_is_claimed_where_the_reader_cannot_tell(text):
    assert code_ranges(text) == []
    assert _verdict(plain_brackets(text)) == "CLEARED"


def _outcome(text):
    return upsert_outcome_line(BODY, None, text)


def _revert(text):
    return how_to_revert.inject_how_to_revert(BODY, how_to_revert.resolve_how_to_revert(
        text, how_to_revert.PLAIN + "."))


_CODE_WRITERS = {
    "proof": _outcome,
    "outcome": lambda t: upsert_outcome_line(BODY, t),
    "residual-phases": lambda t: render_residual_phases([f"MISSING-PHASE: {t}"]) + "\n\n" + BODY,
    "scope-reason": lambda t: render_scope_notes(["unplanned a/b.py"], reasons={"a/b.py": t}) + "\n\n" + BODY,
    "merge-digest": lambda t: upsert_merge_digest(BODY, render_merge_digest([t])),
    "manual-confirmation": lambda t: render_manual_confirmation(t) + "\n\n" + BODY,
    "close-call": lambda t: upsert_close_calls(BODY, render_close_calls([(t, t, t)])),
    "after-merge": lambda t: upsert_after_merge(BODY, render_after_merge_block(
        [ManualRow("3", t, "raw", "after deploy", "manual")])),
    "how-to-revert": _revert,
    "merge-danger": lambda t: merge_danger.render_merge_danger(
        merge_danger.MergeDanger("two-way", "localized", t)) + "\n\n" + BODY,
}


@pytest.mark.parametrize("name", _CODE_WRITERS)
def test_writer_keeps_code_and_rewrites_the_rest(name):
    body = _CODE_WRITERS[name]("Runs `jq '.[]' a[ ]` on a [ ] row")
    assert "`jq '.[]' a[ ]` on a ( ) row" in body
    assert manual_testing_verdict(body) == "CLEARED"


def test_gate_output_comes_out_as_printed():
    out = render_gate_fix({"status": "fixed", "retry": "passed", "failed_cmd": "git",
                           "gate_class": "c", "gate_excerpt": "x = []\n- [ ] row"})
    assert "~~~~text\nx = []\n- [ ] row\n~~~~" in out
    assert manual_testing_verdict(out + "\n\n" + BODY) == "CLEARED"


def test_owner_message_keeps_its_code(home):  # noqa: F811
    text = "Run this:\n\n```\nx = []\n- [ ] row\n```"
    body = _owner_body(home, text)
    assert "> x = []\n> - [ ] row\n" in body
    assert "typed text, byte for byte.\n" in body
    assert manual_testing_verdict(body) == "CLEARED"


def test_owner_message_is_judged_with_its_quote_marks(home):  # noqa: F811
    # `> ` eats part of the tab, so the line is text on the page and not indented code
    body = _owner_body(home, f"{REAL_CODE}\n\n\t[ ] row")
    assert f"> {REAL_CODE}\n" in body
    assert "> \t( ) row" in body
    assert manual_testing_verdict(body) == "CLEARED"


@pytest.mark.parametrize("write", [
    lambda: _outcome(f"{REAL_CODE} ```\n[ ] a"),   # a label leads the line, so no fence opens
    lambda: upsert_outcome_line(BODY, f"{REAL_CODE} a ` b", "`c [ ] d`"),
    lambda: _revert(f"{REAL_CODE} " + "a " * 130 + "`" + "b" * 10 + " [ ] " + "c" * 30 + "` d"),
    lambda: merge_danger.render_merge_danger(merge_danger.MergeDanger(
        "two-way", "localized", f"{REAL_CODE} " + "a " * 85 + "`b [ ] " + "c" * 30 + "` d"))
    + "\n\n" + BODY,
    lambda: how_to_revert.inject_how_to_revert(
        merge_danger.render_merge_danger(merge_danger.MergeDanger(
            "two-way", "localized", f"{REAL_CODE} and a stray ` in the why")) + "\n\n" + BODY,
        "Run `x [ ] y` then revert it."),
], ids=["fence-after-label", "pair-across-rows", "cut-revert", "cut-danger", "pair-across-lines"])
def test_code_is_judged_on_the_line_as_written(write):
    body = write()
    assert REAL_CODE in body
    assert "[ ]" not in body.replace(REAL_CODE, "")
    assert "( )" in body
    assert manual_testing_verdict(body) == "CLEARED"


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
