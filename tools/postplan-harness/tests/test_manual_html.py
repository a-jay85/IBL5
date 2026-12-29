"""harness/manual_html.py: the Manual Testing reader over GitHub's rendered HTML.

Bodies render from recorded fixtures (tests/fixtures/manual_html/bundle.json.gz, keyed by
sha256 and set by conftest.py). Re-record with `python3 tools/postplan-harness/record_manual_html_fixtures.py`.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import armable, manual_html  # noqa: E402
from harness.manual_html import guard_section, inputs_for, verdict  # noqa: E402

HARNESS = Path(__file__).resolve().parents[1]
REPO_ROOT = HARNESS.parents[1]
HELPER = HARNESS / "harness" / "manual_html.py"
PR_ARMABLE = REPO_ROOT / "bin" / "lib" / "pr-armable.sh"
FIXTURES = Path(__file__).parent / "fixtures" / "manual_html"
CORPUS = Path(__file__).parent / "fixtures" / "manual_testing_gate_corpus.json"


def v(body, files=None):
    return verdict(inputs_for(body), files)


# --- window shape -----------------------------------------------------------------

_DETAILS_HEADING = ("## Manual Testing\n\n- [x] **R1** a\n\n<details>\n<summary>more</summary>\n\n"
                    "## inner\n\nSome detail.\n\n</details>\n\n- [ ] **R2** look\n")
_OPEN_AFTER_DETAILS = ("## Manual Testing\n\n- [x] **R1** a\n\n<details>\n<summary>log</summary>\n\n"
                       "## rerun\n\n</details>\n\n- [ ] **R2** look\n")
_OPEN_INSIDE_DETAILS = ("## Manual Testing\n\n- [x] **R1** a\n\n<details>\n<summary>more</summary>\n\n"
                        "- [ ] look inside\n\n</details>\n")
_BARE_BRACKET = "## Manual Testing\n\n- [x] **R1** a\n- [ ]\n"
_TICKED_PLAIN = "## Manual Testing\n\n- [x] _Row 1_ italic\n"
_H3_MANUAL = "### Manual Testing\n\n- [ ] look\n"
_QUOTED_MANUAL = "> ## Manual Testing\n>\n> No manual testing needed - covered by automated tests.\n"
_NESTED_TICKED = [
    pytest.param("## Manual Testing\n\n> - [x] **Row 1** a\n", id="quote"),
    pytest.param("## Manual Testing\n\n1. [x] **Row 1** a\n", id="ordered"),
    pytest.param("## Manual Testing\n\n- item\n  - [x] **Row 1** a\n", id="nested"),
    pytest.param("## Manual Testing\n\n<details>\n<summary>s</summary>\n\n- [x] **Row 1** a\n\n</details>\n",
                 id="details"),
]
_SENTINEL_AFTER_PROSE = ("## Manual Testing\n\nSome prose\n"
                         "No manual testing needed - covered by automated tests.\n")
_NOTES_HEADING = "## Manual Testing notes\n\n- [ ] look\n"
_SECOND_WINDOW = ("## Manual Testing\n\n- [x] **Row 1** a\n\n## Notes\n\nx\n\n"
                  "## Manual Testing\n\n- [ ] **Row 2** look\n")


def test_details_heading_does_not_close_window():
    inp = inputs_for(_DETAILS_HEADING)
    assert inp.render_ok and inp.section_found
    assert "inner" in inp.section_text
    assert verdict(inp) == ("HELD", "unchecked")


def test_open_box_after_details_holds():
    assert v(_OPEN_AFTER_DETAILS) == ("HELD", "unchecked")


def test_open_box_inside_details_counts():
    assert v(_OPEN_INSIDE_DETAILS) == ("HELD", "unchecked")


def test_heading_wrapper_div_is_transparent():
    html = ('<div class="markdown-heading"><h2>Manual Testing</h2></div><ul><li class="task-list-item">'
            '<input type="checkbox" class="task-list-item-checkbox" disabled=""> x</li></ul>'
            '<div class="markdown-heading"><h2>After merge</h2></div><ul><li>'
            '<input type="checkbox" disabled=""> y</li></ul>')
    inp = inputs_for("## Manual Testing\n\n- [ ] x\n\n## After merge\n\n- [ ] y\n", html=html)
    assert inp.render_ok and inp.section_found
    assert inp.open_boxes == 1


def test_bare_bracket_li_counts_open():
    assert v(_BARE_BRACKET) == ("HELD", "unchecked")


def test_ticked_plain_bullet_not_harness_row():
    assert v(_TICKED_PLAIN) == ("HELD", "no-rows")


def test_h3_manual_testing_is_not_a_window():
    assert v(_H3_MANUAL) == ("UNKNOWN", "")


def test_quoted_manual_testing_is_not_a_window():
    assert v(_QUOTED_MANUAL) == ("UNKNOWN", "")


def test_h3_manual_testing_github_hides_is_not_a_window():
    # GitHub drops a `<?...?>` block, so no "Manual Testing" text reaches the HTML. Only an
    # h1/h2 raw line means a lost heading; a hidden h3 is no section.
    assert v("Hello\n\n<?x\n### Manual Testing\n- [ ] **R** x\n?>\n") == ("UNKNOWN", "")


@pytest.mark.parametrize("body", _NESTED_TICKED)
def test_nested_ticked_row_not_counted(body):
    assert v(body) == ("HELD", "no-rows")


def test_sentinel_after_prose_line_in_same_paragraph():
    assert v(_SENTINEL_AFTER_PROSE) == ("CLEARED", "")


def test_manual_testing_notes_heading_opens_window():
    assert v(_NOTES_HEADING) == ("HELD", "unchecked")


def test_second_manual_testing_window_counts():
    assert v(_SECOND_WINDOW) == ("HELD", "unchecked")


_PROSE_STEP = "## Manual Testing\n\nVerify the trade page by hand.\n"
_TICKED = "## Manual Testing\n\n- [x] **R1** done\n"
_SENTINEL = "## Manual Testing\n\nNo manual testing needed — all changes are covered by automated tests.\n"


@pytest.mark.parametrize("first,second,expected", [
    (_PROSE_STEP, _SENTINEL, ("HELD", "no-rows")),
    (_PROSE_STEP, _TICKED, ("HELD", "no-rows")),
    (_TICKED, _PROSE_STEP, ("HELD", "no-rows")),
    (_SENTINEL, _PROSE_STEP, ("HELD", "no-rows")),
    (_TICKED, _SENTINEL, ("CLEARED", "")),
    (_SENTINEL, _TICKED, ("CLEARED", "")),
], ids=["prose-then-sentinel", "prose-then-ticked", "ticked-then-prose", "sentinel-then-prose",
        "ticked-then-sentinel", "sentinel-then-ticked"])
def test_second_manual_testing_window_counts_each_section_alone(first, second, expected):
    body = f"{first}\n## Notes\n\nx\n\n{second}"
    assert v(body) == expected
    assert armable.all_rows_ticked(body) is (first == second == _TICKED)


# --- accepted gate weakening -------------------------------------------------------

# HELD under the Markdown reader, CLEARED now. Each renders as a ticked item of a
# top-level bullet list that leads with <strong>, which is the harness row shape in
# HTML. Telling them apart would need the Markdown parser this PR deletes.
_ACCEPTED_FLIPS = [
    pytest.param("## Manual Testing\n\n* [x] **Row 1** — run bin/test-foo\n", id="star-marker"),
    pytest.param("## Manual Testing\n\n+ [x] **Row 1** — run bin/test-foo\n", id="plus-marker"),
    pytest.param("## Manual Testing\n\n- [X] **Row 1** — run bin/test-foo\n", id="upper-X"),
    pytest.param("## Manual Testing\n\n- [x] __Row 1__ — run bin/test-foo\n", id="underscore-bold"),
    pytest.param("## Manual Testing\n\n  - [x] **Row 1** — run bin/test-foo\n", id="indented"),
    pytest.param("## Manual Testing\n\n-  [x]  **Row 1** — run bin/test-foo\n", id="extra-spacing"),
]


@pytest.mark.parametrize("body", _ACCEPTED_FLIPS)
def test_accepted_flips_clear(body):
    assert armable.manual_testing_verdict(body) == "CLEARED"
    assert armable.all_rows_ticked(body) is True


# --- fail closed --------------------------------------------------------------------

def _stub(tmp_path, script: str) -> str:
    stub = tmp_path / "gh-stub"
    stub.write_text("#!/bin/sh\n" + script + "\n")
    stub.chmod(0o755)
    return str(stub)


@pytest.mark.parametrize("mode", ["gh-exit-1", "gh-empty", "missing-fixture"])
def test_render_failure_holds(mode, tmp_path, monkeypatch):
    monkeypatch.delenv("IBL5_MANUAL_HTML_FIXTURES", raising=False)
    monkeypatch.delenv("IBL5_MANUAL_HTML_RECORD", raising=False)
    if mode == "gh-exit-1":
        monkeypatch.setenv("GH_CMD", _stub(tmp_path, "exit 1"))
    elif mode == "gh-empty":
        monkeypatch.setenv("GH_CMD", _stub(tmp_path, "cat >/dev/null; exit 0"))
    else:
        monkeypatch.setenv("IBL5_MANUAL_HTML_FIXTURES", str(tmp_path / "empty"))
    body = "## Manual Testing\n\nNo manual testing needed - unique render failure body.\n"
    assert v(body) == ("HELD", "render-failed")
    assert armable.manual_testing_clearance(body) == "HELD"
    assert armable.manual_testing_verdict(body) == "HELD"


def test_raw_heading_without_html_section_holds():
    assert verdict(inputs_for("## Manual Testing\n\nx\n", html="<p>x</p>")) == ("HELD", "render-failed")


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_fixture_env_unset_and_empty_use_live_render(value, tmp_path, monkeypatch):
    monkeypatch.delenv("IBL5_MANUAL_HTML_FIXTURES", raising=False)
    monkeypatch.delenv("IBL5_MANUAL_HTML_RECORD", raising=False)
    if value is not None:
        monkeypatch.setenv("IBL5_MANUAL_HTML_FIXTURES", value)
    marker = tmp_path / "called"
    monkeypatch.setenv("GH_CMD", _stub(tmp_path, f'touch "{marker}"; exit 1'))
    body = "## Manual Testing\n\n- [x] **Row 1** — live render body\n"
    assert armable.manual_testing_verdict(body) == "HELD"
    assert marker.exists()


def test_cli_unknown_flag_exits_2(tmp_path):
    body = tmp_path / "x"
    body.write_text("## Manual Testing\n")
    proc = subprocess.run([sys.executable, str(HELPER), "classify", "--body-file", str(body), "--bogus"],
                          capture_output=True, text=True)
    assert proc.returncode == 2
    assert "usage" in proc.stderr


def test_cli_fields_line(tmp_path):
    body = tmp_path / "x"
    body.write_text(_SECOND_WINDOW)
    proc = subprocess.run([sys.executable, str(HELPER), "classify", "--body-file", str(body), "--fields"],
                          capture_output=True, text=True, check=True)
    lines = proc.stdout.split("\n")
    assert lines[0] == "1 1 1 1 0 HELD unchecked 2"


def test_shell_classify_render_failure_held(tmp_path):
    env = {k: val for k, val in os.environ.items() if not k.startswith("IBL5_MANUAL_HTML_")}
    env["GH_CMD"] = _stub(tmp_path, "exit 1")
    out = subprocess.run(
        ["bash", "-c", 'source "$0"; _pr_mt_classify "$1" ""', str(PR_ARMABLE),
         "## Manual Testing\n\n- [x] **Row 1** — shell render failure body\n"],
        capture_output=True, text=True, env=env, check=True)
    assert out.stdout.strip() == "HELD render-failed"
    # The helper itself crashing or printing an unknown verdict must reach the
    # fallback arm and still hold. A python3 stub on PATH stands in for both.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, script in (("crash", "exit 1"), ("garbage", "echo BOGUS")):
        py = bindir / "python3"
        py.write_text("#!/bin/sh\n" + script + "\n")
        py.chmod(0o755)
        env2 = dict(env, PATH=f"{bindir}{os.pathsep}{env.get('PATH', '')}")
        out = subprocess.run(
            ["bash", "-c", 'source "$0"; _pr_mt_classify "$1" ""', str(PR_ARMABLE),
             "## Manual Testing\n\n- [x] **Row 1** — shell helper " + name + "\n"],
            capture_output=True, text=True, env=env2, check=True)
        assert out.stdout.strip() == "HELD render-failed", name


# --- guard_section --------------------------------------------------------------------

_GUARD_CURRENT = ("## Summary\n\nOld summary.\n\n## Manual Testing\n\n- [x] **Row 1** a\n\n"
                  "<details>\n<summary>log</summary>\n\n## inner\n\n</details>\n\n- [ ] **Row 2** look\n")
_GUARD_DROPPED = ("## Summary\n\nOld summary.\n\n## Manual Testing\n\n- [x] **Row 1** a\n\n"
                  "<details>\n<summary>log</summary>\n\n## inner\n\n</details>\n")
_GUARD_SUMMARY_ONLY = _GUARD_CURRENT.replace("Old summary.", "New, clearer summary.")


def test_guard_falls_back_to_current():
    calls = []

    def restore(proposed, current):
        calls.append(1)
        return proposed

    assert guard_section(_GUARD_CURRENT, _GUARD_DROPPED, restore) == _GUARD_CURRENT
    assert calls == [1]


def test_guard_keeps_proposed_without_restore():
    calls = []

    def restore(proposed, current):
        calls.append(1)
        return current

    assert guard_section(_GUARD_CURRENT, _GUARD_SUMMARY_ONLY, restore) == _GUARD_SUMMARY_ONLY
    assert calls == []


# --- fixtures -------------------------------------------------------------------------

def _corpus_bodies() -> list[str]:
    import test_armable as ta

    bodies = [b for b, _ in ta._PARITY_CORPUS] + list(ta._WINDOW_EDGE_HELD)
    bodies += [p.values[0] for p in ta._REVIEW_REPROS]
    bodies += [_DETAILS_HEADING, _OPEN_AFTER_DETAILS, _OPEN_INSIDE_DETAILS, _BARE_BRACKET,
               _TICKED_PLAIN, _H3_MANUAL, _QUOTED_MANUAL, _SENTINEL_AFTER_PROSE, _NOTES_HEADING,
               _SECOND_WINDOW, _GUARD_CURRENT, _GUARD_DROPPED, _GUARD_SUMMARY_ONLY]
    bodies += [p.values[0] for p in _NESTED_TICKED + _ACCEPTED_FLIPS]
    return bodies


def test_every_corpus_body_has_fixture():
    missing = [b for b in _corpus_bodies()
               if manual_html.fixture_html(str(FIXTURES), hashlib.sha256(b.encode("utf-8")).hexdigest()) is None]
    assert missing == []


# --- PR 4766 review repros ------------------------------------------------------------

_FENCED_HEADING_ONLY = "## Summary\n\nText.\n\n```md\n## Manual Testing\n\n- [ ] step\n```\n"
_COMMENTED_HEADING_ONLY = "## Summary\n\nText.\n\n<!--\n## Manual Testing\n- [ ] step\n-->\n"


@pytest.mark.parametrize("body", [_FENCED_HEADING_ONLY, _COMMENTED_HEADING_ONLY], ids=["fence", "comment"])
def test_quoted_heading_alone_is_no_section_not_render_failure(body):
    inp = inputs_for(body)
    assert inp.render_ok and not inp.section_found
    assert v(body) == ("UNKNOWN", "")


@pytest.mark.parametrize("body", [
    pytest.param("## Manual Testing\n\n> No manual testing needed\n\n"
                 "Please eyeball the standings page by hand.\n", id="quoted"),
    pytest.param("## Manual Testing\n\n~~No manual testing needed~~\n"
                 "Please eyeball the standings page by hand.\n", id="struck"),
    pytest.param("## Manual Testing\n\n`No manual testing needed`\n"
                 "Please eyeball the standings page by hand.\n", id="code"),
])
def test_sentinel_counts_only_as_plain_top_level_text(body):
    assert v(body) == ("HELD", "no-rows")


@pytest.mark.parametrize("block", ["<br>", "<details><summary>x</summary>y</details>"])
def test_heading_swallowed_by_html_block_holds(block):
    # GitHub prints the heading as plain text after an HTML block with no blank line,
    # while the box below still renders. The heading is lost, so the gate fails closed.
    body = f"## Summary\n\n{block}\n## Manual Testing\n\n- [ ] eyeball the page\n"
    assert not inputs_for(body).render_ok
    assert v(body)[0] == "HELD"


def test_second_heading_swallowed_by_html_block_holds():
    body = ("## Manual Testing\n\n- [x] **R1** a\n\n## Notes\n\n<br>\n## Manual Testing\n\n"
            "- [ ] eyeball the page\n")
    assert v(body) == ("HELD", "render-failed")


def test_code_span_elsewhere_does_not_excuse_a_swallowed_heading():
    body = ("Fixes the `## Manual Testing` reader.\n\n<br>\n## Manual Testing\n\n"
            "- [ ] eyeball the page\n")
    assert v(body) == ("HELD", "render-failed")


def test_h1_manual_testing_is_not_a_render_failure():
    body = "# Manual Testing\n\nSome words.\n"
    assert inputs_for(body).render_ok


@pytest.mark.parametrize("line", [
    pytest.param("`ibl5/bin/tool` no manual testing needed, but please eyeball the standings page.",
                 id="code-first"),
    pytest.param("~~Old:~~ No manual testing needed", id="struck-first"),
])
def test_sentinel_after_leading_code_or_struck_text_holds(line):
    assert v(f"## Manual Testing\n\n{line}\n") == ("HELD", "no-rows")


def test_sentinel_keeps_code_text_in_its_tail():
    inp = inputs_for("## Manual Testing\n\nNo manual testing needed — `phpunit` covers it.\n")
    assert inp.sentinel is not None and "phpunit" in inp.sentinel


@pytest.mark.parametrize("lead", ["![](x)", "<br>", "[](x)", "<span></span>", "<b></b>"],
                         ids=["empty-image", "br", "empty-link", "empty-span", "empty-b"])
def test_sentinel_after_markup_that_draws_nothing_holds(lead):
    inp = inputs_for(f"## Manual Testing\n\n{lead}No manual testing needed\n")
    assert inp.sentinel is None


def test_lone_mid_line_comment_opener_hides_no_sentinel():
    body = "## Manual Testing\n\nStrip `<!--` markers.\n\nNo manual testing needed — tests cover it.\n"
    assert inputs_for(body).sentinel is not None


def test_sentinel_inside_a_comment_does_not_count():
    body = "## Manual Testing\n\n<!--\nNo manual testing needed\n-->\n<br>No manual testing needed\n"
    assert inputs_for(body).sentinel is None


@pytest.mark.parametrize("closer", ["##", "#", "<h2></h2>"], ids=["empty-h2", "empty-h1", "raw-h2"])
def test_empty_heading_does_not_end_the_section(closer):
    body = f"## Manual Testing\n\nNo manual testing needed\n\n{closer}\n\n- [ ] **Row 2** - open\n"
    assert v(body) == ("HELD", "unchecked")


def test_comment_only_body_is_no_section():
    inp = inputs_for("<!-- template only -->\n")
    assert inp.render_ok and not inp.section_found


def test_open_step_on_continuation_line_holds():
    body = "## Manual Testing\n\n- [x] **Row 1** ran it\n  2. [ ] check prod by hand\n"
    assert v(body) == ("HELD", "unchecked")


@pytest.mark.parametrize("row", ["- [  ] **Row 2** look", "- [] **Row 2** look", "- **Row 2** [ ] check by hand"],
                         ids=["two-spaces", "empty", "mid-line"])
def test_open_looking_box_text_holds(row):
    body = f"## Manual Testing\n\n- [x] **Row 1** ran it\n{row}\n"
    assert v(body) == ("HELD", "unchecked")


@pytest.mark.parametrize("closer", ["Remaining\n---", "Remaining\n===", "# rerun", "<h2>Remaining</h2>"],
                         ids=["setext-h2", "setext-h1", "h1", "raw-h2"])
@pytest.mark.parametrize("row", ["- [ ] **R2** todo", "- [  ] **R2** todo"], ids=["box", "box-text"])
def test_open_box_after_a_new_heading_still_holds(closer, row):
    body = f"## Manual Testing\n\n- [x] **R1** done\n\n{closer}\n\n{row}\n"
    assert v(body) == ("HELD", "unchecked")


def test_ticked_box_after_a_new_heading_does_not_hold():
    body = "## Manual Testing\n\n- [x] **R1** done\n\n## Notes\n\n- [x] shipped\n"
    assert v(body) == ("CLEARED", "")


def test_open_box_before_the_section_holds():
    body = "## Plan\n\n- [ ] later\n\n## Manual Testing\n\n- [x] **R1** done\n"
    assert v(body) == ("HELD", "unchecked")


def _ticked_then_brackets(order):
    """The recorded render of a ticked row beside the section, with `[]` opening the row's text."""
    section = "## Manual Testing\n\n- [x] **R1** done\n"
    body = section + "\n## Notes\n\n- [x] shipped\n"
    html = manual_html.render_markdown(body)
    cut = html.index("<h2", 1)
    parts = {"section": html[:cut], "notes": html[cut:].replace(" shipped", " [] return case handled")}
    assert "> [] return" in parts["notes"]
    return body, "\n".join(parts[name] for name in order)


@pytest.mark.parametrize("order", [("notes", "section"), ("section", "notes")], ids=["before", "after"])
def test_ticked_box_outside_the_section_with_brackets_in_its_text_does_not_hold(order):
    body, html = _ticked_then_brackets(order)
    assert verdict(inputs_for(body, html)) == ("CLEARED", "")


def _corpus_body(case_id):
    cases = json.loads(CORPUS.read_text(encoding="utf-8"))
    return next(c["body"] for c in cases if c["id"] == case_id)


def test_guard_refuses_a_ticked_box_before_the_section():
    current = _corpus_body("near-miss-ticked-row")
    proposed = _corpus_body("before-near-miss-ticked")
    assert guard_section(current, proposed, lambda p, c: p) == current


def test_empty_brackets_in_prose_are_not_a_box():
    body = "## Manual Testing\n\n- [x] **Row 1** the list returns [] when empty\n"
    assert v(body)[0] == "CLEARED"


def test_bracket_inside_code_is_not_an_open_step():
    body = "## Manual Testing\n\n- [x] **Row 1** ran `[ ]` parsing\n"
    assert v(body) == ("CLEARED", "")


_ROW1_TICKED = "## Manual Testing\n\n- [x] **Row 1** a\n- [ ] **Row 2** b\n"
_ROW2_TICKED = "## Manual Testing\n\n- [ ] **Row 1** a\n- [x] **Row 2** b\n"


def test_guard_refuses_a_moved_tick():
    assert guard_section(_ROW1_TICKED, _ROW2_TICKED, lambda p, c: p) == _ROW1_TICKED


def test_guard_refuses_a_changed_link():
    cur = "## Manual Testing\n\n- [x] **Row 1** see [page](https://a.example/1)\n"
    prop = "## Manual Testing\n\n- [x] **Row 1** see [page](https://a.example/2)\n"
    assert guard_section(cur, prop, lambda p, c: p) == cur


@pytest.mark.parametrize("before, held", [
    ("<table><tr><td>null</td><td>[]</td></tr></table>", 0),
    ("<p>[] on a miss</p>", 0),
    ("<ul><li>[]</li></ul>", 0),
    ("<ul><li>[ ] open</li></ul><p>x<br>\n- [ ] open</p>", 2),
])
def test_bare_brackets_before_section_are_not_a_box(before, held):
    html = before + "<h2>Manual Testing</h2><p>No manual testing needed</p>"
    assert inputs_for("## Manual Testing\n\nNo manual testing needed\n", html).open_before == held
