"""Phase 6.5 condition (20): the removed-guards block and its Python mirror of pr_removed_guards_hold.

`bin/fixtures/removed-guards/cases.json` is the parity contract. `bin/test-postplan-arm-conditions`
runs the same rows through the shell predicate, so a one-sided change goes red in one of the two.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from harness import removed_guards as rg

REPO = Path(__file__).resolve().parents[3]
CASES = json.loads((REPO / "bin/fixtures/removed-guards/cases.json").read_text(encoding="utf-8"))
KEY_A = "try@ibl5/classes/Season/Season.php#1a2b3c4d"
KEY_B = "catch@ibl5/classes/Season/Season.php#5e6f7a8b"
ROW_A = (KEY_A, "ibl5/classes/Season/Season.php", "try", "try {")
ROW_B = (KEY_B, "ibl5/classes/Season/Season.php", "catch", "} catch (\\RuntimeException) {")


def test_shared_case_table_is_not_trivial():
    assert len(CASES) >= 16
    assert len({c["name"] for c in CASES}) == len(CASES)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_classify_body_matches_shared_case_table(case):
    assert rg.classify_body(case["body"], case["flagged_keys"]) == case["expected"]


def test_render_placeholder_when_reason_missing_holds():
    block = rg.render_block([ROW_A], {})
    assert rg.PLACEHOLDER in block
    assert rg.classify_body(block, [KEY_A]) == [f"removed-guards:UNFILLED:{KEY_A}"]


def test_render_then_classify_with_reasons_arms():
    reasons = {KEY_A: "Moved into SeasonFactory::build, same catch.",
               KEY_B: "Moved into SeasonFactory::build, same catch."}
    body = rg.upsert_block("## Summary\nx\n", rg.render_block([ROW_A, ROW_B], reasons))
    assert rg.classify_body(body, [KEY_A, KEY_B]) == []


def test_render_empty_rows_is_empty():
    assert rg.render_block([], {KEY_A: "irrelevant reason text"}) == ""


def test_upsert_removes_stale_block_on_empty():
    body = rg.upsert_block("## Summary\nx\n", rg.render_block([ROW_A], {}))
    assert rg.BEGIN in body
    cleared = rg.upsert_block(body, "")
    assert rg.BEGIN not in cleared and rg.END not in cleared
    assert cleared.startswith("## Summary\nx")


def test_upsert_replaces_in_place_and_follows_scope_notes():
    body = "## Summary\nx\n\n<!-- scope-notes:begin -->\nnote\n<!-- scope-notes:end -->\n\n## Manual Testing\nnone\n"
    once = rg.upsert_block(body, rg.render_block([ROW_A], {}))
    assert once.index("<!-- scope-notes:end -->") < once.index(rg.BEGIN) < once.index("## Manual Testing")
    twice = rg.upsert_block(once, rg.render_block([ROW_B], {}))
    assert twice.count(rg.BEGIN) == 1 and KEY_B in twice and KEY_A not in twice


def test_read_reasons_strips_tabs_and_newlines(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    gd = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "--absolute-git-dir"],
                        check=True, capture_output=True, text=True).stdout.strip()
    Path(gd, rg.REASONS_FILE).write_text(
        f"{KEY_A}\tfirst reason, later replaced\r\n"
        f"{KEY_B}\tkept\twith a tab inside\r\n"
        f"{KEY_A}\tmoved to SeasonFactory::build\n"
        "no-tab-line-is-ignored\n", encoding="utf-8")
    reasons = rg.read_reasons(str(tmp_path))
    assert reasons == {KEY_A: "moved to SeasonFactory::build", KEY_B: "kept with a tab inside"}
    assert all("\t" not in v and "\r" not in v and "\n" not in v for v in reasons.values())


def test_read_reasons_missing_file_is_empty(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert rg.read_reasons(str(tmp_path)) == {}


def _fake_root(tmp_path, script: str) -> str:
    lib = tmp_path / "bin" / "lib"
    lib.mkdir(parents=True)
    det = lib / "deleted-guards"
    det.write_text(script, encoding="utf-8")
    det.chmod(det.stat().st_mode | stat.S_IXUSR)
    return str(tmp_path)


def test_run_detector_missing_binary_fails_closed(tmp_path):
    assert rg.run_detector(str(tmp_path), "", None) == (False, [])


def test_run_detector_exit2_fails_closed(tmp_path):
    root = _fake_root(tmp_path, "#!/bin/sh\necho 'usage' >&2\nexit 2\n")
    assert rg.run_detector(root, "diff", None) == (False, [])


def test_run_detector_parses_rows_and_passes_plan(tmp_path):
    root = _fake_root(tmp_path, "#!/bin/sh\n"
                      "[ \"$3\" = --plan ] || exit 2\n"
                      f"printf 'REMOVED-GUARD\\t{KEY_A}\\tibl5/classes/Season/Season.php\\ttry\\ttry {{\\n'\n"
                      f"printf 'INTENDED\\t{KEY_B}\\tibl5/classes/Season/Season.php\\tcatch\\tx\\n'\n"
                      "exit 1\n")
    ok, rows = rg.run_detector(root, "diff", "/plan.md")
    assert ok and rows == [(KEY_A, "ibl5/classes/Season/Season.php", "try", "try {")]


def test_run_detector_replay_pr3371():
    fixture = REPO / "bin/fixtures/deleted-guards/pr3371-trimmed.diff"
    if not (REPO / "bin/lib/deleted-guards").exists() or not fixture.exists():
        pytest.fail("bin/lib/deleted-guards or its pr3371 fixture is missing")
    ok, rows = rg.run_detector(str(REPO), fixture.read_text(encoding="utf-8"), None)
    assert ok
    keys = [r[0] for r in rows]
    assert any(k.startswith("try@ibl5/classes/Season/Season.php#") for k in keys)
    assert any(k.startswith("catch@ibl5/classes/Season/Season.php#") for k in keys)


@pytest.mark.parametrize("reason,ok", [
    ("Moved to b.php.", True), ("None of these.", False), ("N/A", False), ("TBD.", False),
    ("<one-line reason required>", False), ("---------------------", False),
    ("   Moved to b.php.   ", True),
])
def test_is_substantive_boundaries(reason, ok):
    assert rg.is_substantive(reason) is ok


def _one_bullet(reason: str) -> str:
    return rg.upsert_block("## Summary\nx\n", "\n".join([
        rg.BEGIN, "## Removed guards", rg.INTRO,
        f"- `{KEY_A}` — Reason: {reason}", "  removed: `try {`", rg.END]))


@pytest.mark.parametrize("reason", ["<one-line reason required>", "n/a", "none", "TBD", ""])
def test_unfilled_reasons_classify_as_unfilled(reason):
    assert rg.classify_body(_one_bullet(reason), [KEY_A]) == [f"removed-guards:UNFILLED:{KEY_A}"]


def test_short_real_14_reason_stays_unjustified():
    reason = "Moved to b.php"
    assert len(reason) == 14
    assert rg.reason_verdict(reason) == "short"
    assert rg.classify_body(_one_bullet(reason), [KEY_A]) == [f"removed-guards:UNJUSTIFIED:{KEY_A}"]


def test_near_miss_angle_prefix_is_substantive():
    reason = "<FooGuard> moved into the caller"
    assert rg.reason_verdict(reason) == "ok"
    assert rg.classify_body(_one_bullet(reason), [KEY_A]) == []


def test_marked_substantive_reason_has_no_hold():
    reason = rg.HARNESS_MARKER + "guard moved into ValidatorX::check"
    assert rg.reason_verdict(reason) == "ok"
    assert rg.classify_body(_one_bullet(reason), [KEY_A]) == []


@pytest.mark.parametrize("reason", [rg.HARNESS_MARKER + "n/a", rg.HARNESS_MARKER,
                                    rg.HARNESS_MARKER.strip()],
                         ids=["marked_filler", "marker_only_spaced", "marker_only"])
def test_marked_filler_and_marker_only_are_unfilled(reason):
    assert rg.reason_verdict(reason) == "unfilled"
    assert rg.classify_body(_one_bullet(reason), [KEY_A]) == [f"removed-guards:UNFILLED:{KEY_A}"]


def _two_bullets(reason_a: str, reason_b: str) -> str:
    return rg.upsert_block("## Summary\nx\n", rg.render_block([ROW_A, ROW_B],
                                                               {KEY_A: reason_a, KEY_B: reason_b}))


def test_set_reason_fills_placeholder_bullet():
    real = "Moved into SeasonFactory::build, same catch."
    body = _two_bullets("", real)
    new_reason = rg.mark_reason("guard moved into ValidatorX::check")
    out = rg.set_reason(body, KEY_A, new_reason)
    assert out != body
    before, after = body.split("\n"), out.split("\n")
    assert len(before) == len(after)
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert len(changed) == 1
    assert after[changed[0]] == f"- `{KEY_A}` — Reason: {new_reason}"
    assert after[changed[0] + 1] == "  removed: `try {`"
    assert f"- `{KEY_B}` — Reason: {real}" in after
    assert rg.classify_body(out, [KEY_A, KEY_B]) == []


def test_set_reason_refuses_substantive_reason():
    real = "Moved into SeasonFactory::build, same catch."
    body = _two_bullets(real, real)
    out = rg.set_reason(body, KEY_A, rg.mark_reason("guard moved into ValidatorX::check"))
    assert out == body


def test_set_reason_missing_key_is_noop():
    body = _two_bullets("", "")
    out = rg.set_reason(body, "lock@bin/foo.sh#0badc0de", rg.mark_reason("guard moved elsewhere ok"))
    assert out == body
    assert rg.set_reason("## Summary\nno block\n", KEY_A, "a reason long enough") == \
        "## Summary\nno block\n"


def test_set_reason_keeps_crlf_lines():
    body = _two_bullets("", "").replace("\n", "\r\n")
    out = rg.set_reason(body, KEY_A, rg.mark_reason("guard moved into ValidatorX::check"))
    assert out != body
    assert out.count("\r\n") == body.count("\r\n")


@pytest.mark.parametrize("text", ["n/a", "<x>", "a reason that is\nlong enough", "moved into `Foo::bar` caller"],
                         ids=["filler", "placeholder", "newline", "backtick"])
def test_mark_reason_rejects_non_substantive(text):
    with pytest.raises(ValueError):
        rg.mark_reason(text)


def test_mark_reason_prefixes_marker():
    assert rg.mark_reason("  guard moved into ValidatorX::check ") == \
        rg.HARNESS_MARKER + "guard moved into ValidatorX::check"


# -- compact and overflow forms (PR body length guard) -----------------------

KEY_B2 = KEY_B.replace("Season.php", "SeasonTwo.php")
ROW_B2 = (KEY_B2, ROW_B[1].replace("Season.php", "SeasonTwo.php"), ROW_B[2], ROW_B[3])
LONG_REASON = "Moved into SeasonFactory::build, which keeps the very same catch."


def _two_file_body(reasons: dict) -> str:
    return rg.upsert_block("## Summary\nx\n", rg.render_block([ROW_A, ROW_B2], reasons))


def test_compact_one_missing_reason_holds():
    body = _two_file_body({KEY_A: LONG_REASON})
    compact = rg.compact_body(body)
    keys = [KEY_A, KEY_B2]
    assert "removed: `" not in compact and rg.COMPACT_NOTE in compact
    assert rg.classify_body(compact, keys) == rg.classify_body(body, keys)
    assert rg.classify_body(compact, keys) == [f"removed-guards:UNFILLED:{KEY_B2}"]
    assert rg.classify_body(compact, []) == rg.classify_body(body, [])
    assert rg.classify_body(compact, []) == [f"removed-guards:UNFILLED:{KEY_B2}"]


def test_compact_all_reasons_clears_like_full():
    reason = "x" * 60
    body = _two_file_body({KEY_A: reason, KEY_B2: reason})
    compact = rg.compact_body(body)
    for keys in ([KEY_A, KEY_B2], []):
        assert rg.classify_body(body, keys) == []
        assert rg.classify_body(compact, keys) == []


def test_compact_header_lines_never_start_with_dash():
    compact = rg.compact_body(_two_file_body({}))
    inner = compact.split(rg.BEGIN)[1].split(rg.END)[0].split("\n")
    others = [l for l in inner if not rg._BULLET_RE.match(l)]
    assert "**ibl5/classes/Season/Season.php** (1 key)" in others
    assert "**ibl5/classes/Season/SeasonTwo.php** (1 key)" in others
    assert not [l for l in others if l.startswith("- ")]


def test_compact_refuses_near_miss_bullet():
    near_miss = "- `Guard-call@x.php#zzzzzzzz` — Reason: some long reason text"
    body = _two_file_body({}).replace(rg.END, f"{near_miss}\n{rg.END}")
    assert rg.compact_body(body) is None
    overflow = rg.overflow_body(body)
    for keys in ([KEY_A, KEY_B2], []):
        assert rg.classify_body(overflow, keys) == ["removed-guards:MALFORMED"]


def test_set_reason_fills_compact_bullet():
    compact = rg.compact_body(_two_file_body({KEY_A: LONG_REASON}))
    filled = rg.set_reason(compact, KEY_B2, "a fully written reason, long enough")
    changed = [(a, b) for a, b in zip(compact.split("\n"), filled.split("\n")) if a != b]
    assert len(changed) == 1 and KEY_B2 in changed[0][1]
    assert rg.classify_body(filled, [KEY_A, KEY_B2]) == []


def test_set_reason_noop_on_overflow():
    overflow = rg.overflow_body(_two_file_body({}))
    assert rg.set_reason(overflow, KEY_A, "a fully written reason, long enough") == overflow
