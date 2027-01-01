"""Corpus diff for strip_manual_testing_section (backlog#2738).

Runs the fence-blind strip (frozen below as _strip_v1) and the live one over
real merged PR bodies and asserts equal output, then puts a fenced example in
front of each body and asserts the live strip leaves it whole. Bodies come from
tests/fixtures/pr-bodies-corpus.json. Set PR_BODY_CORPUS=<path> to run the same
assertions against a fresh `gh pr list --json number,body` capture.
"""
import json
import os
import re

import pytest

from harness.classify import strip_manual_testing_section

FIXTURE = os.environ.get("PR_BODY_CORPUS") or os.path.join(
    os.path.dirname(__file__), "fixtures", "pr-bodies-corpus.json")

with open(FIXTURE, encoding="utf-8") as _fh:
    CORPUS = [(r["number"], r["body"]) for r in json.load(_fh) if r.get("body")]
IDS = [f"pr{n}" for n, _ in CORPUS]

EXAMPLE = "```md\n## Manual Testing\n- [ ] x\n## After\nkept\n```\n\n"


def _strip_v1(body: str) -> tuple[str, bool]:
    """Frozen copy of the strip before backlog#2738, regexes included. It is the
    OLD parse for the corpus diff; do not update it when the live one changes."""
    m = re.search(r"^#{2,6}\s*Manual\s+Testing\b", body, re.I | re.M)
    if not m:
        return body, False
    n = re.search(r"^#{1,6}\s", body[m.end():], re.M)
    end = m.end() + n.start() if n else len(body)
    return body[:m.start()] + body[end:], True


def test_strip_corpus_is_representative():
    assert sum(_strip_v1(b)[1] for _, b in CORPUS) >= 20, FIXTURE


@pytest.mark.parametrize("number,body", CORPUS, ids=IDS)
def test_strip_matches_old_output_on_real_body(number, body):
    assert strip_manual_testing_section(body) == _strip_v1(body)


@pytest.mark.parametrize("number,body", CORPUS, ids=IDS)
def test_strip_keeps_fenced_example_before_real_body(number, body):
    rest, stripped = strip_manual_testing_section(body)
    assert strip_manual_testing_section(EXAMPLE + body) == (EXAMPLE + rest, stripped)
    assert _strip_v1(EXAMPLE + body)[0] != EXAMPLE + rest
