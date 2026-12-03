"""Fails when a harness test reads the gitignored replay scenarios (backlog#2173).

A test that loads them skips in CI and in every fresh worktree, so the behavior it guards
can break and still merge green. Build a tracked scenario in tests/arming_scenarios.py.
"""
import glob
import os
import re

import pytest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
# A string literal holding the path, or the path split across os.path.join arguments.
_LITERAL_PATH = re.compile(r"""['"][^'"\n]*fixtures/scenarios""")
_SPLIT_PATH = re.compile(r"""['"]fixtures['"]\s*,\s*['"]scenarios['"]""")


def hits(text):
    return bool(_LITERAL_PATH.search(text) or _SPLIT_PATH.search(text))


def offending(tests_dir=TESTS_DIR):
    own = os.path.basename(__file__)
    bad = []
    for path in sorted(glob.glob(os.path.join(tests_dir, "*.py"))):
        if os.path.basename(path) == own:
            continue
        with open(path, encoding="utf-8") as fh:
            if hits(fh.read()):
                bad.append(os.path.basename(path))
    return bad


def test_no_harness_test_reads_gitignored_scenarios():
    assert offending() == []


@pytest.mark.parametrize("text, expected", [
    ('path = os.path.join(ROOT, "fixtures/scenarios", slug)', True),
    ('p = os.path.join(here, "..", "fixtures/scenarios/x/fixture.json")', True),
    ("p = os.path.join(ROOT, 'fixtures', 'scenarios', slug)", True),
    ("The real replay fixtures under fixtures/scenarios/ are gitignored", False),
    ('FIXTURES = os.path.join(ROOT, "tests", "fixtures", "fidelity-shadow")', False),
    ('see "fixtures" and the scenarios list', False),
])
def test_scenario_path_pattern_near_misses(text, expected):
    assert hits(text) is expected
