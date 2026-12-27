"""Markers quoted in code are body text, not block delimiters (backlog #2835)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.classify import (MANUAL_CONFIRMATION_BEGIN, MANUAL_CONFIRMATION_END,
                              REVIEWER_VERIFICATION_BEGIN, REVIEWER_VERIFICATION_END,
                              render_manual_confirmation, upsert_manual_confirmation,
                              upsert_reviewer_verification)

_MARKER_CASES = [
    pytest.param(upsert_manual_confirmation,
                 MANUAL_CONFIRMATION_BEGIN, MANUAL_CONFIRMATION_END, id="manual"),
    pytest.param(upsert_reviewer_verification,
                 REVIEWER_VERIFICATION_BEGIN, REVIEWER_VERIFICATION_END, id="reviewer"),
]


@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_markers_in_code_spans_delete_nothing(upsert, begin, end):
    body = f"intro\n\nQuoted `{begin}` keep-me `{end}` tail\n"
    assert upsert(body, "") == body


@pytest.mark.parametrize("fence", ["```", "~~~~"])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_fenced_marker_lines_survive_and_real_block_is_still_found(upsert, begin, end, fence):
    quoted = f"intro\n\n{fence}md\n{begin}\nkeep-me\n{end}\n{fence}\n"
    assert upsert(quoted, "") == quoted

    old = f"{begin}\nold\n{end}"
    new = f"{begin}\nnew\n{end}"
    body = quoted + "\n" + old + "\n\ntail\n"
    assert upsert(body, new) == quoted + "\n" + new + "\n\ntail\n"
    assert upsert(body, "") == quoted + "\n\n\ntail\n"


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_real_block_replaced_idempotently_and_removed(upsert, begin, end, eol):
    head, tail = f"intro{eol}{eol}", f"  {eol}{eol}tail{eol}"
    body = head + f"   {begin}{eol}old{eol}{end}" + tail
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert once == head + "   " + block + tail
    assert upsert(once, block) == once
    assert upsert(once, "") == head + "   " + tail


def test_rendered_block_round_trips_through_crlf_body():
    block = render_manual_confirmation("hold text")
    inserted = upsert_manual_confirmation("## Manual Testing\n\n- [x] ok\n", block)
    crlf = inserted.replace("\n", "\r\n")
    replaced = upsert_manual_confirmation(crlf, block)
    assert replaced.count(MANUAL_CONFIRMATION_BEGIN) == 1
    assert upsert_manual_confirmation(replaced, block) == replaced
    assert MANUAL_CONFIRMATION_BEGIN not in upsert_manual_confirmation(crlf, "")


@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_insert_skips_fenced_headings_so_rerun_adds_no_copy(upsert, begin, end):
    quoted = "```\n## Manual Testing\n## Next\n```\n"
    body = quoted + "\n## Manual Testing\n\n```\n## fenced\n```\n\n## After\n"
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert once.startswith(quoted)
    assert "```\n## fenced\n```" in once
    assert upsert(once, block) == once


_LIST_FENCE = "- ```\n  code\n  ```\n"


@pytest.mark.parametrize("body", [
    pytest.param("intro\n\n```\nfoo\n", id="unclosed-fence"),
    pytest.param("```\nfoo\n", id="unclosed-fence-first-line"),
    pytest.param("## Manual Testing\n\n- [x] a\n\n~~~\nfoo\n", id="unclosed-after-heading"),
    pytest.param("intro\n\n<!--\nfoo\n", id="unclosed-comment"),
    pytest.param("- ```\n  code\n", id="unclosed-list-fence"),
    pytest.param(_LIST_FENCE + "\n## Manual Testing\n\n- [x] a\n", id="list-fence"),
    pytest.param("1. - ~~~\n     code\n     ~~~\n\n## Manual Testing\n\n- [x] a\n",
                 id="nested-list-fence"),
    pytest.param("- ```\n  code\n\n## Manual Testing\n\n- [x] a\n", id="item-end-closes-fence"),
    pytest.param("10. step\n\n    ```\n    code\n\n## Manual Testing\n\n- [x] a\n",
                 id="indented-list-fence"),
    pytest.param("- - -\n```\ncode\n```\n\n## Manual Testing\n", id="thematic-break"),
    pytest.param("<!--\n```\n-->\n\n## Manual Testing\n\n- [x] a\n", id="fence-in-comment"),
    pytest.param("<pre>\n```\n</pre>\n\n## Manual Testing\n\n- [x] a\n", id="fence-in-pre"),
])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_rerun_keeps_one_visible_block_and_clear_removes_it(upsert, begin, end, body):
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert once.count(begin) == 1
    assert upsert(upsert(once, block), block) == once
    cleared = upsert(once, "")
    assert begin not in cleared and end not in cleared
    assert cleared.split() == body.split()


def test_block_lands_above_a_fence_that_never_closes():
    block = render_manual_confirmation("hold text")
    assert (upsert_manual_confirmation("intro\n\n```\nfoo\n", block)
            == f"intro\n\n{block}\n\n```\nfoo\n")


@pytest.mark.parametrize("quote", [
    "- ```\n  {b}\n  keep-me\n  {e}\n  ```\n",
    "- item\n\n  ```\n  {b}\n  keep-me\n  {e}\n  ```\n",
    "<pre>\n{b}\nkeep-me\n{e}\n</pre>\n",
])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_markers_quoted_in_list_fence_or_pre_delete_nothing(upsert, begin, end, quote):
    body = quote.format(b=begin, e=end) + "\ntail\n"
    assert upsert(body, "") == body


@pytest.mark.parametrize("quote", [
    pytest.param("Steps\n2. run it\n   ```\n{b}\nkeep-me\n{e}\n   ```\n", id="number-in-paragraph"),
    pytest.param("Title\n-\n   ```\n{b}\nkeep-me\n{e}\n   ```\n", id="setext-underline"),
    pytest.param("-\n\n   ```\n{b}\nkeep-me\n{e}\n   ```\n", id="empty-item-ended"),
    pytest.param("<div>\n```\n</div>\n\n```\n{b}\nkeep-me\n{e}\n```\n", id="fence-text-in-div"),
    pytest.param("<b>\n```\n</b>\n\n~~~\n{b}\nkeep-me\n{e}\n~~~\n", id="fence-text-in-lone-tag"),
    pytest.param("> ```\n> x\n\n```\n{b}\nkeep-me\n{e}\n```\n", id="after-open-quote-fence"),
])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_only_a_real_fence_hides_markers(upsert, begin, end, quote):
    quoted = quote.format(b=begin, e=end)
    assert upsert(quoted, "") == quoted
    old, new = f"{begin}\nold\n{end}", f"{begin}\nnew\n{end}"
    assert upsert(f"{quoted}\n{old}\n", new) == f"{quoted}\n{new}\n"


@pytest.mark.parametrize("head", [
    "<div>\n```\n</div>\n\n",
    "<details>\n<summary>x</summary>\n~~~\n</details>\n\n",
    "<b>\n```\n</b>\n\n",
    "text\n<div>\n```\n\n",
])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_fence_text_in_raw_html_does_not_hide_the_real_block(upsert, begin, end, head):
    old, new = f"{begin}\nold\n{end}", f"{begin}\nnew\n{end}"
    assert upsert(f"{head}{old}\n", new) == f"{head}{new}\n"
    assert upsert(f"{head}{old}\n", "") == f"{head}\n"


@pytest.mark.parametrize("body", ["-\n\n   ```\n", "Steps\n2. run it\n   ```\n"])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_new_block_lands_above_an_open_fence_that_only_looks_nested(upsert, begin, end, body):
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert once.index(end) < once.index("```")
    assert upsert(once, block) == once


@pytest.mark.parametrize("body", [
    "{b}\n\nkeep-me\n\n## Manual Testing\n\n- [x] a\n",
    "{e}\n\nkeep-me\n\n## Manual Testing\n\n- [x] a\n",
    "- item\nwraps here\n  ```\n  code\n\n## Manual Testing\n\n- [x] a\n",
])
@pytest.mark.parametrize("upsert,begin,end", _MARKER_CASES)
def test_rerun_leaves_an_orphan_marker_and_its_text_alone(upsert, begin, end, body):
    body = body.format(b=begin, e=end)
    block = f"{begin}\nnew\n{end}"
    once = upsert(body, block)
    assert upsert(once, block) == once
    assert upsert(once, "").split() == body.split()
