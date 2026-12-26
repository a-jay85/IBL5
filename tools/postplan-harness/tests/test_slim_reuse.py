"""harness/slim_reuse.py: when a later run may reuse a clean slim review (ADR-0328)."""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import slim_reuse

ANCHORS = {"reviewed_tree": "a" * 40, "diff_id": "b" * 40, "own_id": "c" * 40,
           "plan_hash": "d" * 64}
FP = "f" * 64
REAL_AGENT_DEFS = slim_reuse.AGENT_DEFS


def _rec(**over):
    rec = {"verdict": "READY", "important": [], "nits": ["`b.md:1` typo"], "degraded": "",
           "digest": {"rows": [], "degraded": "no MERGE DIGEST block"}}
    rec.update(over)
    return rec


def _stored(**over):
    """A stored entry built by hand, so entry() cannot hide a broken check in reusable()."""
    out = {"pr": "7", "anchors": dict(ANCHORS), "fingerprint": FP, "run_dir": "/out/live-1",
           "record": _rec()}
    out.update(over)
    return out


@pytest.fixture(autouse=True)
def agent_def(tmp_path, monkeypatch):
    path = tmp_path / "agent.md"
    path.write_text("agent v1")
    monkeypatch.setattr(slim_reuse, "AGENT_DEFS", (path, tmp_path / "absent.md"))
    return path


def test_identical_inputs_reuse():
    stored = _stored()
    before = copy.deepcopy(stored)
    rec, why = slim_reuse.reusable(stored, 7, dict(ANCHORS), FP)
    assert why == ""
    assert rec == {**_rec(), "reused_from": "/out/live-1"}
    rec["important"].append("late finding")
    rec["digest"]["rows"].append("x")
    assert stored == before


@pytest.mark.parametrize("key", slim_reuse.ANCHOR_KEYS)
def test_changed_anchor_rejected(key):
    rec, why = slim_reuse.reusable(_stored(), 7, {**ANCHORS, key: "0" * 40}, FP)
    assert (rec, why) == (None, f"anchor {key} changed")


@pytest.mark.parametrize("empty", ["", None])
@pytest.mark.parametrize("key", slim_reuse.ANCHOR_KEYS)
def test_empty_anchor_rejected(key, empty):
    anchors = {**ANCHORS, key: empty}
    rec, why = slim_reuse.reusable(_stored(anchors=dict(anchors)), 7, anchors, FP)
    assert (rec, why) == (None, f"anchor {key} is empty")


@pytest.mark.parametrize("pr", [8, None])
def test_other_pr_rejected(pr):
    rec, why = slim_reuse.reusable(_stored(), pr, dict(ANCHORS), FP)
    assert (rec, why) == (None, "stored review is for another PR")


@pytest.mark.parametrize("stored_fp, fp", [(FP, "0" * 64), ("", "")])
def test_changed_fingerprint_rejected(stored_fp, fp):
    rec, why = slim_reuse.reusable(_stored(fingerprint=stored_fp), 7, dict(ANCHORS), fp)
    assert (rec, why) == (None, "reviewer inputs changed")


@pytest.mark.parametrize("over", [
    {"verdict": "NOT READY", "important": ["`a.php:1` bug"]},
    {"important": ["`a.php:1` bug"]},
    {"verdict": "NOT READY"},
])
def test_held_record_rejected(over):
    rec, why = slim_reuse.reusable(_stored(record=_rec(**over)), 7, dict(ANCHORS), FP)
    assert (rec, why) == (None, "stored review is not clean")


def _no_degraded_key():
    rec = _rec()
    del rec["degraded"]
    return rec


@pytest.mark.parametrize("record", [_rec(degraded="seat error"), _rec(degraded=None),
                                    _no_degraded_key()])
def test_degraded_record_rejected(record):
    rec, why = slim_reuse.reusable(_stored(record=record), 7, dict(ANCHORS), FP)
    assert (rec, why) == (None, "stored review is not clean")


@pytest.mark.parametrize("stored, anchors", [
    (None, ANCHORS), ([], ANCHORS), ("x", ANCHORS), ({}, ANCHORS),
    (_stored(anchors=["a"]), ANCHORS), (_stored(record="clean"), ANCHORS),
    (_stored(), None),
])
def test_malformed_entry_rejected(stored, anchors):
    rec, why = slim_reuse.reusable(stored, 7, anchors, FP)
    assert rec is None
    assert why


def test_entry_is_a_snapshot():
    src = _rec()
    anchors = dict(ANCHORS)
    entry = slim_reuse.entry(src, 7, anchors, FP, "/out/live-1")
    assert entry == _stored()
    src["important"].append("late finding")
    anchors["reviewed_tree"] = "0" * 40
    assert entry == _stored()


@pytest.mark.parametrize("rec, pr, fp", [
    (_rec(verdict="NOT READY", important=["x"]), 7, FP),
    (_rec(degraded="seat error"), 7, FP),
    (_rec(), 7, ""),
    (_rec(), None, FP),
    (_rec(nits=[object()]), 7, FP),
    (None, 7, FP),
])
def test_entry_none_unless_clean(rec, pr, fp):
    assert slim_reuse.entry(rec, pr, dict(ANCHORS), fp, "/out/live-1") is None


def test_fingerprint_tracks_owner_intent(monkeypatch):
    monkeypatch.setattr(slim_reuse.owner_intent, "seat_section", lambda b: "ask one")
    first = slim_reuse.fingerprint("b", "")
    assert first and first == slim_reuse.fingerprint("b", "")
    monkeypatch.setattr(slim_reuse.owner_intent, "seat_section", lambda b: "ask two")
    second = slim_reuse.fingerprint("b", "")
    assert second and second != first


def test_fingerprint_tracks_harness_checks():
    first, second = slim_reuse.fingerprint("", "one"), slim_reuse.fingerprint("", "two")
    assert first and second and first != second


def test_fingerprint_tracks_seat_source(tmp_path, monkeypatch):
    src = tmp_path / "seat.py"
    src.write_text("v1")
    monkeypatch.setattr(slim_reuse, "SEAT_SOURCES", (src,))
    first = slim_reuse.fingerprint("", "")
    src.write_text("v2")
    second = slim_reuse.fingerprint("", "")
    assert first and second and first != second


def test_fingerprint_tracks_agent_def(agent_def):
    first = slim_reuse.fingerprint("", "")
    agent_def.write_text("agent v2")
    second = slim_reuse.fingerprint("", "")
    assert first and second and first != second


def test_fingerprint_empty_when_unreadable(tmp_path, monkeypatch, agent_def):
    assert slim_reuse.fingerprint("b", "")
    with monkeypatch.context() as m:
        m.setattr(slim_reuse, "SEAT_SOURCES", (tmp_path / "gone.py",))
        assert slim_reuse.fingerprint("b", "") == ""

    def boom(_branch):
        raise OSError("unreadable")
    with monkeypatch.context() as m:
        m.setattr(slim_reuse.owner_intent, "seat_section", boom)
        assert slim_reuse.fingerprint("b", "") == ""
    agent_def.unlink()
    assert slim_reuse.fingerprint("b", "") == ""


def test_default_paths_resolve():
    assert all(p.is_file() for p in slim_reuse.SEAT_SOURCES), slim_reuse.SEAT_SOURCES
    assert REAL_AGENT_DEFS[0].is_file(), REAL_AGENT_DEFS[0]


# The five heads two live runs reviewed (backlog#2239): True when the later run may reuse.
EXPECTED = {"2f5dedbc8d98": True, "b44ab59f5fbb": True, "4847823461db": False,
            "870f70443b4a": False, "1c8a92bb0ff3": False}


@pytest.mark.skipif(not os.environ.get("SLIM_REUSE_CORPUS"), reason="local corpus only")
def test_corpus_replay():
    files = sorted(Path(os.environ["SLIM_REUSE_CORPUS"]).glob("live-*/result.json"),
                   # order by the run's YYYYMMDD-HHMMSS stamp
                   key=lambda f: "".join(re.findall(r"\d{8}-\d{6}", f.parent.name)[-1:]))
    assert files, "no live runs found"
    runs: dict[str, list] = {}
    for f in files:
        try:
            rec = json.loads(f.read_text()).get("slim_review")
        except (ValueError, AttributeError):
            continue
        if isinstance(rec, dict) and rec.get("head"):
            runs.setdefault(rec["head"], []).append((f.parent.name, rec))
    got: dict[str, bool] = {}
    for head, seen in runs.items():
        for (name, first), (later, second) in zip(seen, seen[1:]):
            stored = slim_reuse.entry(first, 1, first.get("anchors") or {}, "corpus", name)
            rec, why = slim_reuse.reusable(stored, 1, second.get("anchors") or {}, "corpus")
            got.setdefault(head[:12], rec is not None)
            print(f"{head[:12]} {name} -> {later}: {'REUSE' if rec else 'seat: ' + why}")
    repeated = sum(len(seen) > 1 for seen in runs.values())
    print(f"heads={len(runs)} repeated={repeated} reuse={sum(got.values())}")
    assert {h: got.get(h) for h in EXPECTED} == EXPECTED
