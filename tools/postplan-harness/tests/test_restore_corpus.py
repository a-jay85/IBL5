"""Corpus diff for restore_manual_testing_section (backlog#1188).

Runs the pre-#1188 restore (frozen below as _restore_v1) and the live one over
real merged PR bodies and asserts the arming gate's window (tests/md_window._manual_section)
and verdict are unchanged by every append shape. Bodies come from
tests/fixtures/pr-bodies-corpus.json, captured with
`gh pr list -R a-jay85/IBL5 --state merged --limit 50 --json number,body`.
Set PR_BODY_CORPUS=<path> to run the same assertions against a fresh capture.
"""
import json
import os
import re

import pytest

from md_window import _manual_section
from harness.armable import (_fence_step, _uncomment_lines,
                            manual_testing_clearance)
from harness.classify import (MANUAL_TESTING_SENTINEL, _MANUAL_HEADING_RE,
                              _NEXT_HEADING_RE, _manual_testing_span,
                              _cc_unglue_urls,
                              restore_manual_testing_section,
                              upsert_manual_confirmation,
                              upsert_reviewer_verification)

FIXTURE = os.environ.get("PR_BODY_CORPUS") or os.path.join(
    os.path.dirname(__file__), "fixtures", "pr-bodies-corpus.json")


def _load() -> list[tuple[int, str]]:
    with open(FIXTURE, encoding="utf-8") as fh:
        rows = json.load(fh)
    return [(r["number"], r["body"]) for r in rows if r.get("body")]


CORPUS = _load()
IDS = [f"pr{n}" for n, _ in CORPUS]


def _is_last_position(body: str) -> bool:
    span = _manual_testing_span(body)
    return span is not None and span[1] == len(body)


LAST = [(n, b) for n, b in CORPUS if _is_last_position(b)]
LAST_IDS = [f"pr{n}" for n, _ in LAST]


def _restore_v1(after: str, before: str) -> tuple[str, bool]:
    """Frozen copy of restore_manual_testing_section as merged in PR #2493:
    span end at any `^#{1,6}\\s` line, no relocation. Kept here as the OLD parse
    for the corpus diff; do not update it when the live function changes."""
    def span(body):
        m = _MANUAL_HEADING_RE.search(body)
        if not m:
            return None
        n = _NEXT_HEADING_RE.search(body[m.end():])
        return m.start(), (m.end() + n.start() if n else len(body))
    b = span(before)
    if b is None:
        return after, False
    section = before[b[0]:b[1]]
    a = span(after)
    if a is None:
        return after.rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n", True
    if after[a[0]:a[1]] == section:
        return after, False
    return after[:a[0]] + section + after[a[1]:], True


SHAPES = {
    "evidence": "\nEvidence: `bin/test-pr-cycle` ran green.\n",
    "closes": "\nCloses a-jay85/IBL5-backlog#1188\n",
    "sentinel": f"\n{MANUAL_TESTING_SENTINEL}\n",
    "ticked-row": "\n- [x] **Row 9** — bar\n",
    "unticked-row": "\n- [ ] **Row 9** — bar\n",
    "counterfeit-nospace": f"\n##Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n",
    "counterfeit-level3": f"\n### Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n",
    "counterfeit-level2": f"\n## Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n",
}


def test_corpus_is_representative():
    assert len(CORPUS) >= 20, FIXTURE
    assert all(_manual_section(b) is not None for _, b in CORPUS)
    assert len(LAST) >= 10


@pytest.mark.parametrize("number,body", CORPUS, ids=IDS)
def test_untouched_body_is_a_noop_for_old_and_new(number, body):
    assert restore_manual_testing_section(body, body) == (body, False)
    assert _restore_v1(body, body) == (body, False)


@pytest.mark.parametrize("shape", list(SHAPES))
@pytest.mark.parametrize("number,body", CORPUS, ids=IDS)
def test_gate_window_and_verdict_unchanged_by_append(number, body, shape):
    new, _ = restore_manual_testing_section(body + SHAPES[shape], body)
    assert _manual_section(new) == _manual_section(body)
    before, after = manual_testing_clearance(body), manual_testing_clearance(new)
    if shape == "unticked-row":
        # An open box appended after the section may only make the verdict stricter.
        assert after in (before, "HELD")
    else:
        assert after == before
    b = _manual_testing_span(body)
    r = _manual_testing_span(new)
    assert new[r[0]:r[1]].rstrip("\n") == body[b[0]:b[1]].rstrip("\n")


@pytest.mark.parametrize("shape", ["evidence", "closes"])
@pytest.mark.parametrize("number,body", LAST, ids=LAST_IDS)
def test_old_dropped_the_append_and_new_keeps_it_above_heading(number, body, shape):
    marker = SHAPES[shape].strip()
    old, _ = _restore_v1(body + SHAPES[shape], body)
    new, _ = restore_manual_testing_section(body + SHAPES[shape], body)
    assert marker not in old
    assert marker in new
    assert new.index(marker) < _manual_testing_span(new)[0]


@pytest.mark.parametrize("number,body", LAST, ids=LAST_IDS)
def test_old_let_a_level3_counterfeit_into_the_gate_window(number, body):
    # The closed gap: the OLD span ended at the `### ` line, so the old restore
    # was a no-op and the counterfeit stayed inside the gate's `^## `-bounded window.
    old, _ = _restore_v1(body + SHAPES["counterfeit-level3"], body)
    new, _ = restore_manual_testing_section(body + SHAPES["counterfeit-level3"], body)
    assert _manual_section(old) != _manual_section(body)
    assert _manual_section(new) == _manual_section(body)


# Insert points of the hold-notice upserts (backlog#2716).

def _confirmation_v1(body: str, block: str) -> str:
    """Frozen fence-blind insert of upsert_manual_confirmation. Do not update it."""
    m = _MANUAL_HEADING_RE.search(body)
    if m:
        return body[:m.start()] + block + "\n\n" + body[m.start():]
    return body.rstrip() + "\n\n" + block + "\n"


def _reviewer_v1(body: str, block: str) -> str:
    """Frozen fence-blind insert of upsert_reviewer_verification. Do not update it."""
    m = _MANUAL_HEADING_RE.search(body)
    n = re.search(r"^#{2,6}\s*\S", body[m.end():], re.M) if m else None
    if n:
        at = m.end() + n.start()
        return body[:at] + block + "\n\n" + body[at:]
    return body.rstrip() + "\n\n" + block + "\n"


def _has_hidden_heading(body: str) -> bool:
    """A `##`-or-deeper line sits in a fence or an HTML comment."""
    opener = None
    for raw, seen in zip(body.splitlines(), _uncomment_lines(body)):
        _, opener = _fence_step(seen, opener)
        if re.match(r"#{2,6}\s*\S", raw) and (opener is not None or seen != raw):
            return True
    return False


PLAIN = [(n, b) for n, b in CORPUS if not _has_hidden_heading(b)]


def test_insert_point_corpus_is_not_empty():
    assert PLAIN


@pytest.mark.parametrize("live,frozen", [
    (upsert_manual_confirmation, _confirmation_v1),
    (upsert_reviewer_verification, _reviewer_v1),
], ids=["confirmation", "reviewer"])
@pytest.mark.parametrize("number,body", PLAIN, ids=[f"pr{n}" for n, _ in PLAIN])
def test_insert_point_unchanged_without_hidden_heading(number, body, live, frozen):
    body = live(body, "")  # drop a block the captured body already carries
    assert live(body, "BLOCK") == frozen(body, "BLOCK")


def test_unglue_urls_changes_only_glued_urls_on_corpus():
    for _, body in CORPUS:
        for line in body.splitlines():
            out = _cc_unglue_urls(line)
            assert out.replace(" ", "") == line.replace(" ", "")
            if not re.search(r"(?:://|www\.)[^\s<`]*`", line, re.I):
                assert out == line
