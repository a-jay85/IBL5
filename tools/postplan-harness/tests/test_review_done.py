"""Post-plan arms a PR only after /pr-review finished on its current tree.

Covers the marker grammar and gate (harness/review_done.py), the shell writer
(bin/lib/post-review-findings.sh), the arm gate and the settle call in runner.py, the
bin/pr-review-now runner tail, and review-owed.sh's marker check.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from pathlib import Path

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(HARNESS_ROOT))
sys.path.insert(0, HARNESS_ROOT)

import runner
from harness import fidelity, review_done
from harness.adapters import ghad

PRF_LIB = os.path.join(REPO_ROOT, "bin", "lib", "post-review-findings.sh")
PR_REVIEW_NOW = os.path.join(REPO_ROOT, "bin", "pr-review-now")
REVIEW_OWED = os.path.join(REPO_ROOT, ".claude", "review-shared", "scripts", "review-owed.sh")
RUNNER_PY = os.path.join(HARNESS_ROOT, "runner.py")

T1 = "1" * 40
T2 = "2" * 40
F1 = "c" * 40
F2 = "d" * 40
H1 = "a" * 40
SLIM_CLEAR = {"held": False, "important": 0, "degraded": False, "why": ""}
# Captured from `marker_verdict(...)["why"]` for one unanchored finding (PR #4792 sticky).
UNANCH1 = "1 important /pr-review finding(s) not on a diff line"


def _comment(tree, imp=0, unanch=0, deg=False, assoc="OWNER"):
    return {"author_association": assoc,
            "body": review_done.marker_body(tree, imp, unanch, deg)}


# -- grammar and verdict (harness/review_done.py) ---------------------------------


def test_marker_line_round_trips_through_marker_re():
    line = review_done.marker_line(T1, 3, 1, True)
    m = review_done.MARKER_RE.fullmatch(line)
    assert m is not None, line
    assert m.groups() == (T1, "3", "1", "1", None)
    body = review_done.marker_body(T1, 0, 0, False)
    assert body.splitlines()[-1] == review_done.marker_line(T1, 0, 0, False)


def test_marker_regex_rejects_near_misses():
    good = review_done.marker_line(T1, 0, 0, False)
    assert review_done.MARKER_RE.search(good)
    near = [
        good.replace(T1, T1[:39]),
        good.replace("v1", "v2"),
        good.replace(" degraded=0", ""),
        f"see {good} here",
    ]
    for text in near:
        assert not review_done.MARKER_RE.search(text), text
    assert review_done.trusted_markers([{"author_association": "OWNER", "body": near[0]}]) == []


def test_marker_parses_optional_fp():
    line = review_done.marker_line(T1, 3, 1, True, F1)
    assert review_done.MARKER_RE.fullmatch(line).groups() == (T1, "3", "1", "1", F1)
    body = review_done.marker_body(T1, 0, 0, False, fp=F1)
    assert review_done.trusted_markers([{"author_association": "OWNER", "body": body}]) == [
        {"tree": T1, "important": 0, "unanchored": 0, "degraded": False, "fp": F1}]


def test_marker_without_fp_still_parses():
    got = review_done.trusted_markers([_comment(T1)])
    assert got == [{"tree": T1, "important": 0, "unanchored": 0, "degraded": False, "fp": None}]


def test_marker_near_miss_fp_rejected():
    good = review_done.marker_line(T1, 0, 0, False, F1)
    near = [
        good.replace(F1, F1[:39]),
        good.replace(F1, F1.upper()),
        good.replace(f" degraded=0 fp={F1}", f" fp={F1} degraded=0"),
        good.replace(f" fp={F1}", f" fp={F1} fp={F2}"),
        good.replace(f" fp={F1}", f" fp={F1} x=1"),
    ]
    for text in near:
        assert text != good
        assert review_done.trusted_markers(
            [{"author_association": "OWNER", "body": text}]) == [], text


def test_marker_line_rejects_bad_fp():
    for bad in (F1[:39], F1.upper(), "", F1 + "\n", 7):
        with pytest.raises(ValueError):
            review_done.marker_line(T1, 0, 0, False, bad)


def test_marker_line_emits_fp():
    assert review_done.marker_line(T1, 0, 0, False, F1) == (
        f"<!-- pr-review-done: v1 tree={T1} important=0 unanchored=0 degraded=0 fp={F1} -->")
    assert "fp=" not in review_done.marker_line(T1, 0, 0, False)


def test_diff_fingerprint_is_none_on_any_failure(tmp_path):
    lib = tmp_path / "bin" / "lib"
    lib.mkdir(parents=True)
    call = lambda: review_done.diff_fingerprint("o/r", "master", H1, root=str(tmp_path))
    assert call() is None  # no lib file
    for body, want in ((f"echo {F1}", F1), ("echo nope", None),
                       (f"echo {F1}; return 1", None)):
        (lib / "pr-diff-fingerprint.sh").write_text("pdf_pr_fingerprint() { %s; }\n" % body)
        assert call() == want, body
    (lib / "pr-diff-fingerprint.sh").write_text(
        'pdf_pr_fingerprint() { [ "$*" = "o/r master %s" ] && echo %s; }\n' % (H1, F1))
    assert call() == F1


def test_verdict_waits_when_marker_absent():
    assert review_done.marker_verdict(T1, [])["state"] == "wait"


def test_verdict_waits_on_marker_for_other_tree():
    markers = review_done.trusted_markers([_comment(T2)])
    assert markers and markers[0]["tree"] == T2
    assert review_done.marker_verdict(T1, markers)["state"] == "wait"


def test_verdict_holds_on_unanchored_important():
    markers = review_done.trusted_markers([_comment(T1, imp=1, unanch=1)])
    assert review_done.marker_verdict(T1, markers)["state"] == "hold"


def test_verdict_passes_clean_and_anchored_only_marker():
    for c in (_comment(T1), _comment(T1, imp=2, unanch=0)):
        markers = review_done.trusted_markers([c])
        assert review_done.marker_verdict(T1, markers)["state"] == "pass", c


def test_untrusted_author_marker_is_ignored():
    for assoc in ("CONTRIBUTOR", "NONE", "", None):
        markers = review_done.trusted_markers([_comment(T1, assoc=assoc)])
        assert markers == [], assoc
        assert review_done.marker_verdict(T1, markers)["state"] == "wait"


def test_verdict_holds_on_degraded():
    markers = review_done.trusted_markers([_comment(T1, deg=True)])
    assert review_done.marker_verdict(T1, markers)["state"] == "hold"


def _mk(tree, fp=None, unanch=0, deg=False):
    return {"tree": tree, "important": unanch, "unanchored": unanch, "degraded": deg, "fp": fp}


def test_verdict_passes_on_fp_match_when_tree_differs():
    v = review_done.marker_verdict(T1, [_mk(T2, F1)], F1)
    assert v == {"state": "pass", "why": f"/pr-review done on PR diff {F1[:12]}"}
    v = review_done.marker_verdict(T1, [_mk(T1, F2)], F1)
    assert v == {"state": "pass", "why": f"/pr-review done on tree {T1[:12]}"}


def test_verdict_fp_none_is_tree_only():
    for fp in (None, "", F1[:39], F1.upper(), F1 + "\n", 7):
        assert review_done.marker_verdict(T1, [_mk(T2, F1)], fp)["state"] == "wait", fp
    assert review_done.marker_verdict(T1, [_mk(T2, None)], F1)["state"] == "wait"


def test_verdict_newest_match_wins_hold_after_pass():
    # An older pass on the tree, a newer hold on the same PR diff: the hold decides.
    v = review_done.marker_verdict(T1, [_mk(T1), _mk(T2, F1, unanch=1)], F1)
    assert v["state"] == "hold"
    v = review_done.marker_verdict(T1, [_mk(T2, F1, deg=True), _mk(T1)], F1)
    assert v["state"] == "pass"


def test_settle_status_prefixes():
    ss = review_done.settle_status
    assert ss({"state": "pass", "why": "x"}) == {"state": "success", "description": ""}
    assert ss({"state": "wait", "why": "x"}) == {"state": "pending",
                                                 "description": "REVIEW-WAIT: x"}
    assert ss({"state": "hold", "why": "x"}) == {"state": "pending",
                                                 "description": "REVIEW-HOLD: x"}
    assert len(ss({"state": "hold", "why": "x" * 400})["description"]) == 140


def _settle_cli(stdin, *argv):
    return subprocess.run([sys.executable, "-I", review_done.__file__, *(argv or ("settle",))],
                          input=stdin, capture_output=True, text=True, timeout=60)


def test_settle_cli_pass_wait_hold():
    def run(tree, fp, comments):
        r = _settle_cli(json.dumps({"current_tree": tree, "current_fp": fp,
                                    "comments": comments}))
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    marker = {"author_association": "OWNER",
              "body": review_done.marker_body(T1, 0, 0, False, fp=F1)}
    assert run(T1, None, [marker]) == {"state": "success", "description": ""}
    assert run(T2, F1, [marker]) == {"state": "success", "description": ""}
    got = run(T2, None, [marker])
    assert got["state"] == "pending"
    assert got["description"].startswith("REVIEW-WAIT: no /pr-review done marker")
    got = run(T1, None, [_comment(T1, deg=True)])
    assert got["state"] == "pending"
    assert got["description"].startswith("REVIEW-HOLD: /pr-review degraded")


def test_settle_without_exempt_key_still_waits():
    r = _settle_cli(json.dumps({"current_tree": T1, "current_fp": F1, "comments": []}), "settle")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["state"] == "pending"
    assert out["description"].startswith("REVIEW-WAIT: ")


BORING = {"boring": True, "error": False, "reason": "patch-level dependency bump",
          "tree": T1, "head": "9" * 40}


def _settle_exempt(comments, exempt, tree=T1):
    """The settle CLI's answer with the classifier's JSON under `exempt`."""
    r = _settle_cli(json.dumps({"current_tree": tree, "current_fp": F1, "comments": comments,
                                "exempt": exempt}), "settle")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _waits(out):
    assert out["state"] == "pending"
    assert out["description"].startswith("REVIEW-WAIT: ")


def test_exemption_turns_wait_into_visible_pass():
    assert _settle_exempt([], BORING) == {
        "state": "success",
        "description": "REVIEW-EXEMPT: patch-level dependency bump, no /pr-review needed"}


def test_exemption_never_changes_a_hold():
    held = [_comment(T1, unanch=1)]
    out = _settle_exempt(held, BORING)
    assert out["state"] == "pending" and out["description"].startswith("REVIEW-HOLD: ")
    assert out == _settle_exempt(held, None)
    for verdict in ({"state": "hold", "why": "x"}, {"state": "pass", "why": "y"}):
        assert review_done.with_exemption(verdict, [], [], T1, BORING) is verdict


@pytest.mark.parametrize("kw", [{"imp": 1}, {"unanch": 1}, {"deg": True}])
def test_exemption_refused_by_findings_marker_on_older_tree(kw):
    _waits(_settle_exempt([_comment(T2, **kw)], BORING))
    # A newer clean marker on any tree lifts the block.
    assert _settle_exempt([_comment(T2, **kw), _comment(T2)], BORING)["state"] == "success"


@pytest.mark.parametrize("slim", ["<!-- slim-review: v1 important=1 degraded=0 -->",
                                  "<!-- slim-review: v1 important=0 degraded=1 -->",
                                  "<!-- slim-review: v1 important=x degraded=0 -->"])
def test_exemption_refused_by_slim_hold_on_any_tree(slim):
    other = review_done.sticky_fp_line(T2, "8" * 40)
    _waits(_settle_exempt([_sticky_comment(_sticky_body(slim, other))], BORING))
    clean = "<!-- slim-review: v1 important=0 degraded=0 -->"
    assert _settle_exempt([_sticky_comment(_sticky_body(clean, other))],
                          BORING)["state"] == "success"


@pytest.mark.parametrize("kw", [{"unanch": 1}, {"deg": True}])
def test_exemption_refused_when_fp_unreadable_and_a_held_marker_has_one(kw):
    markers = [_mk(T2, fp="a" * 40, **kw), _mk("3" * 40, fp="b" * 40)]
    comments = [{"author_association": "OWNER",
                 "body": review_done.marker_body(m["tree"], 0, m["unanchored"],
                                                 m["degraded"], m["fp"])} for m in markers]
    data = {"current_tree": T1, "current_fp": None, "comments": comments, "exempt": BORING}
    _waits(json.loads(_settle_cli(json.dumps(data), "settle").stdout))
    data["current_fp"] = "c" * 40
    assert json.loads(_settle_cli(json.dumps(data), "settle").stdout)["state"] == "success"
    assert review_done.held_marker_unmatchable(markers, None)
    assert not review_done.held_marker_unmatchable(markers, "c" * 40)


def test_exemption_refused_for_another_tree():
    _waits(_settle_exempt([], BORING, tree=T2))


@pytest.mark.parametrize("value", ["true", 1, None, False])
def test_exemption_needs_literal_true(value):
    _waits(_settle_exempt([], {**BORING, "boring": value}))


def test_untrusted_marker_does_not_block():
    assert _settle_exempt([_comment(T2, imp=3, assoc="NONE")], BORING)["state"] == "success"


def test_settle_cli_bad_stdin_exits_2():
    good = {"current_tree": T1, "current_fp": None, "comments": []}
    for drop in good:
        r = _settle_cli(json.dumps({k: v for k, v in good.items() if k != drop}))
        assert (r.returncode, r.stdout) == (2, ""), drop
    for text in ("", "not json", "[]", json.dumps(dict(good, comments=7))):
        r = _settle_cli(text)
        assert (r.returncode, r.stdout) == (2, ""), text
    r = _settle_cli(json.dumps(good), "post")
    assert (r.returncode, r.stdout) == (2, "")


# -- post-plan sticky hold (settle verdict, backlog#2476) --------------------------

FIXTURES = os.path.join(REPO_ROOT, "bin", "fixtures", "pr-triage")
HELD_PRS_LIB = os.path.join(REPO_ROOT, "bin", "lib", "held-prs.sh")


def _fixture(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return fh.read()


def _sticky_body(slim, key=None, banner="READY"):
    """A post-plan sticky: banner, audit trail with the slim line (and key line), marker."""
    lines = [f"**{banner}**", "", "<details><summary>Audit trail</summary>", ""]
    lines.append(slim)
    if key is not None:
        lines.append(key)
    lines += ["", "</details>", "", banner, review_done.STICKY_MARKER]
    return "\n".join(lines)


def _slim(imp=0, deg=0):
    return f"<!-- slim-review: v1 important={imp} degraded={deg} -->"


def _sticky_comment(body, assoc="OWNER"):
    return {"author_association": assoc, "body": body}


def _settle_verdict(comments, tree=T1, fp=F1):
    r = _settle_cli(json.dumps({"current_tree": tree, "current_fp": fp, "comments": comments}))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


PARITY_BODIES = [
    _fixture("sticky-slim-important.txt"),
    _fixture("sticky-slim-degraded.txt"),
    _fixture("sticky-4818-not-ready.txt"),
    "x\n" + _slim(0, 0) + "\n",
    "no slim line here\n",
    _slim(2, 0) + "\n" + _slim(0, 0) + "\n",
    _slim(0, 0) + "\n" + _slim(2, 0) + "\n",
    _slim(1, 0).replace(" -->", " -->\r") + "\r\n",
    "<!-- slim-review: v1 important=0 degraded=2 -->\n",
    "<!-- slim-review: v1 important=x degraded=0 -->\n",
    "<!-- slim-review: v2 important=1 degraded=0 -->\n",
    _slim(0, 1),
]


@pytest.mark.parametrize("body", PARITY_BODIES)
def test_slim_held_parity_with_bash(body):
    r = subprocess.run(["bash", "-c", '. "$1/bin/lib/held-prs.sh"; hp_slim_held "$2"',
                        "_", REPO_ROOT, body], capture_output=True, text=True, timeout=60)
    assert r.returncode in (0, 1), r.stderr
    assert (r.returncode == 0) == review_done.slim_held(body), body


def test_slim_counts_near_miss():
    sc = review_done.slim_counts
    assert sc("<!-- slim-review: v1 important=0 degraded=2 -->") == "unreadable"
    assert sc("<!-- slim-review: v1 important=x degraded=0 -->") == "unreadable"
    assert sc("<!-- slim-review: v2 important=1 degraded=0 -->") is None
    assert sc("the slim review found important=1") is None
    assert sc("") is None
    assert sc(_slim(3, 1)) == (3, True)
    assert sc(_slim(0, 0) + "\n" + _slim(2, 0)) == (2, False)
    assert sc(_slim(2, 0) + "\n<!-- slim-review: v1 important=0 degraded=2 -->") == "unreadable"


def test_marker_copies_match_owners():
    from harness import slim_review
    assert review_done.STICKY_MARKER == fidelity.STICKY_MARKER
    assert review_done.SLIM_LINE_RE.pattern == slim_review.HOLD_LINE_RE.pattern


def test_sticky_fp_line_round_trips_and_rejects_bad_values():
    line = review_done.sticky_fp_line(T1, F1)
    m = review_done.STICKY_FP_RE.fullmatch(line)
    assert m is not None and m.groups() == (T1, F1)
    assert line.startswith(review_done.STICKY_FP_PREFIX)
    for bad in ("abc", "A" * 40, T1 + "\n", "", None):
        with pytest.raises(ValueError):
            review_done.sticky_fp_line(bad, F1)
        with pytest.raises(ValueError):
            review_done.sticky_fp_line(T1, bad)


def test_trusted_sticky_picks_last_trusted():
    ts = review_done.trusted_sticky
    mine = _sticky_body(_slim(1, 0))
    other = _sticky_body(_slim(0, 0))
    assert ts([_sticky_comment(other), _sticky_comment(mine)]) == mine
    assert ts([_sticky_comment(mine), _sticky_comment(other, "NONE")]) == mine
    assert ts([_sticky_comment(mine), _sticky_comment(other, "CONTRIBUTOR")]) == mine
    not_last = mine + "\ntrailing prose"
    assert ts([_sticky_comment(not_last)]) is None
    assert ts([]) is None
    assert ts([_sticky_comment(mine, "NONE")]) is None


def test_settle_sticky_ready_banner_important_holds():
    got = _settle_verdict([_comment(T1), _sticky_comment(_sticky_body(_slim(1, 0)))])
    assert got == {"state": "pending",
                   "description": "REVIEW-HOLD: post-plan review holds (1 important finding(s))"}


def test_settle_sticky_degraded_holds():
    got = _settle_verdict([_comment(T1), _sticky_comment(_sticky_body(_slim(0, 1)))])
    assert got == {"state": "pending",
                   "description": "REVIEW-HOLD: post-plan review holds (slim review degraded)"}


def test_settle_sticky_clean_passes():
    got = _settle_verdict([_comment(T1), _sticky_comment(_sticky_body(_slim(0, 0)))])
    assert got == {"state": "success", "description": ""}


def test_settle_no_sticky_passes():
    assert _settle_verdict([_comment(T1)]) == {"state": "success", "description": ""}
    # A sticky with no slim line is not held either, as in hp_slim_held.
    bare = _sticky_comment("NOT READY\n" + review_done.STICKY_MARKER)
    assert _settle_verdict([_comment(T1), bare]) == {"state": "success", "description": ""}


def test_settle_untrusted_sticky_ignored():
    held = _sticky_body(_slim(1, 0))
    got = _settle_verdict([_comment(T1), _sticky_comment(held, "NONE")])
    assert got == {"state": "success", "description": ""}


def test_settle_marker_missing_still_waits():
    got = _settle_verdict([_sticky_comment(_sticky_body(_slim(1, 0)))])
    assert got["state"] == "pending"
    assert got["description"].startswith(review_done.REVIEW_WAIT_PREFIX)


def test_settle_held_sticky_rebase_same_diff_holds():
    key = review_done.sticky_fp_line(T2, F1)
    got = _settle_verdict([_comment(T1), _sticky_comment(_sticky_body(_slim(1, 0), key))],
                          tree=T1, fp=F1)
    assert got["state"] == "pending"
    assert got["description"].startswith("REVIEW-HOLD: post-plan review holds")


def test_settle_held_sticky_same_tree_holds():
    key = review_done.sticky_fp_line(T1, F2)
    got = _settle_verdict([_comment(T1), _sticky_comment(_sticky_body(_slim(0, 1), key))],
                          tree=T1, fp=F1)
    assert got["state"] == "pending"


def test_settle_held_sticky_new_code_clean_marker_passes():
    key = review_done.sticky_fp_line(T2, F2)
    comments = [_comment(T1), _sticky_comment(_sticky_body(_slim(1, 0), key))]
    assert _settle_verdict(comments, tree=T1, fp=F1) == {"state": "success", "description": ""}
    got = _settle_verdict(comments, tree=T1, fp=None)
    assert got["state"] == "pending"
    assert got["description"].startswith("REVIEW-HOLD: post-plan review holds")


def test_settle_legacy_sticky_without_key_holds():
    legacy = _fixture("sticky-4818-not-ready.txt")
    assert review_done.STICKY_FP_PREFIX not in legacy
    for tree, fp in ((T1, F1), (T2, F2), (T1, None)):
        got = _settle_verdict([_comment(tree), _sticky_comment(legacy)], tree=tree, fp=fp)
        assert got == {"state": "pending",
                       "description": "REVIEW-HOLD: post-plan review holds (1 important finding(s))"}


def test_settle_unreadable_sticky_holds():
    bad_slim = _sticky_body("<!-- slim-review: v1 important=0 degraded=2 -->")
    bad_key = _sticky_body(_slim(1, 0), "<!-- sticky-fp: v1 tree=abc -->")
    for body in (bad_slim, bad_key):
        got = _settle_verdict([_comment(T1), _sticky_comment(body)])
        assert got == {"state": "pending",
                       "description": "REVIEW-HOLD: post-plan sticky unreadable"}


def test_settle_sticky_hold_description_shape():
    pr_triage = Path(REPO_ROOT, "bin", "pr-triage").read_text(encoding="utf-8")
    failures = ["PR number unknown", "PR unreadable", "head tree unreadable",
                "review marker unreadable", "review verdict unreadable"]
    for f in failures:
        assert f"REVIEW-HOLD: {f}" in pr_triage, f
    bodies = [_sticky_body(_slim(7, 0)), _sticky_body(_slim(0, 1)),
              _sticky_body("<!-- slim-review: v1 important=0 degraded=2 -->"),
              _sticky_body(_slim(1, 0), "<!-- sticky-fp: v1 tree=abc -->")]
    for body in bodies:
        got = _settle_verdict([_comment(T1), _sticky_comment(body)])
        desc = got["description"]
        assert desc.startswith("REVIEW-HOLD: ") and len(desc) <= 140
        assert desc not in {f"REVIEW-HOLD: {f}" for f in failures}


# -- shell writer (bin/lib/post-review-findings.sh) -------------------------------

GH_STUB = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$GH_LOG"
if [ "$1" = pr ] && [ "$2" = diff ]; then cat "$GH_DIFF"; exit 0; fi
if [ "$1" = pr ] && [ "$2" = view ]; then printf '%s\n' "$GH_HEAD"; exit 0; fi
if [ "$1" = pr ] && [ "$2" = comment ]; then
    if [ "$4" = --body ]; then printf '%s\n' "$5" >> "$GH_MARKERS"
    else cat "$5" >> "$GH_COMMENTS"; fi
    exit 0
fi
if [ "$1" = api ] && [ "$2" = --method ]; then exit "${GH_REVIEW_RC:-0}"; fi
if [ "$1" = api ]; then printf '%s\n' "$GH_TREE"; exit 0; fi
exit 1
"""

DIFF = """diff --git a/a.php b/a.php
index 1111111..2222222 100644
--- a/a.php
+++ b/a.php
@@ -1,1 +1,3 @@
 x
+y
+z
"""


@pytest.fixture
def prf(tmp_path):
    stub = tmp_path / "gh"
    stub.write_text(GH_STUB)
    stub.chmod(0o755)
    (tmp_path / "pr.diff").write_text(DIFF)
    env = dict(os.environ, GH_CMD=str(stub), REPO_SLUG="o/r", GH_LOG=str(tmp_path / "log"),
               GH_DIFF=str(tmp_path / "pr.diff"), GH_HEAD=H1, GH_TREE=T1,
               GH_MARKERS=str(tmp_path / "markers"), GH_COMMENTS=str(tmp_path / "comments"),
               PRF_DONE_FAIL_FLAG=str(tmp_path / "done-failed"))

    def run(script: str, **extra):
        e = dict(env, **extra)
        r = subprocess.run(["bash", "-c", f'source "{PRF_LIB}"\n{script}'], env=e,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           timeout=60)
        p = tmp_path / "markers"
        markers = p.read_text() if p.exists() else ""
        return r, markers

    run.tmp = tmp_path
    return run


def _marker_lines(text):
    return [ln for ln in text.splitlines() if ln.startswith("<!-- pr-review-done:")]


def _shell_line(prf, tree, imp, unanch, deg):
    r, _ = prf(f"prf_review_done_line {tree} {imp} {unanch} {deg}")
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_shell_writer_line_parses_with_python_regex(prf):
    line = _shell_line(prf, T1, 2, 1, 1)
    m = review_done.MARKER_RE.fullmatch(line)
    assert m is not None, line
    assert m.groups() == (T1, "2", "1", "1", None)
    assert line == review_done.marker_line(T1, 2, 1, True)


def test_post_review_findings_marker_counts_off_diff_important(prf):
    findings = prf.tmp / "f.json"
    findings.write_text(
        '[{"path":"a.php","line":2,"body":"on","score":90,"label":"important"},'
        '{"path":"a.php","line":50,"body":"off","score":90,"label":"important"},'
        '{"path":"a.php","line":60,"body":"nit","score":50,"label":"nit"}]')
    r, markers = prf(f'post_review_findings 7 {H1} "Code review" "{findings}"')
    assert r.returncode == 0, r.stderr
    lines = _marker_lines(markers)
    assert lines == [review_done.marker_line(T1, 2, 1, False)], markers
    # A summary posted from inside post_review_findings leaves the one marker to it.
    _, markers2 = prf('f() { local _prf_in_findings=1; '
                      f'post_review_summary 8 "Code review" "x" {H1}; }}; f')
    assert len(_marker_lines(markers2)) == 1, markers2


def test_post_review_summary_marker_only_for_code_review(prf):
    r, markers = prf(f'post_review_summary 7 "Code review" "No issues found." {H1}')
    assert r.returncode == 0, r.stderr
    assert _marker_lines(markers) == [review_done.marker_line(T1, 0, 0, False)]
    (prf.tmp / "markers").unlink()
    r, markers = prf(f'post_review_summary 7 "Security audit" "No issues found." {H1}')
    assert r.returncode == 0, r.stderr
    assert _marker_lines(markers) == []


def test_post_review_findings_invalid_head_marks_degraded(prf):
    findings = prf.tmp / "empty.json"
    findings.write_text("[]")
    for head in ('""', "deadbeef"):
        if (prf.tmp / "markers").exists():
            (prf.tmp / "markers").unlink()
        r, markers = prf(f'post_review_findings 7 {head} "Code review" "{findings}"')
        assert r.returncode == 0, r.stderr
        assert _marker_lines(markers) == [review_done.marker_line(T1, 0, 0, True)], head
        assert "pr view 7 --json headRefOid" in (prf.tmp / "log").read_text()


# -- arm gate (runner._arm_open_pr) -----------------------------------------------


class FakeGh(ghad.RecordingGh):
    """Replay gh with a review-done reader and an armed flag that follows actions."""

    def __init__(self, out_dir, *, armed=False, comments=None, current_tree=T1,
                 head_tree=None, sticky="sticky", raises=None, current_fp=None,
                 sticky_on_reread=None, sticky_write_raises=None):
        super().__init__(str(out_dir), {"auto_merge_armed": armed})
        self._comments = comments or []
        self._current = current_tree
        self._head_tree = head_tree
        self._sticky = sticky
        self._raises = raises
        self._current_fp = current_fp
        self._sticky_on_reread = sticky_on_reread
        self._sticky_write_raises = sticky_write_raises
        self.sticky_writes: list[str] = []

    def pr_auto_merge_armed(self, pr):
        state = bool(self.fixture.get("auto_merge_armed"))
        for a in self.actions():
            if a.get("action") == "pr_merge_auto":
                state = True
            elif a.get("action") == "pr_disable_auto_merge":
                state = False
        return state

    def pr_arm_sticky_body(self, pr):
        if self._sticky_on_reread is not None and \
                "pr_merge_auto" in [a.get("action") for a in self.actions()]:
            return self._sticky_on_reread
        return self._sticky

    def pr_sticky_verdict(self, pr, body):
        if self._sticky_write_raises:
            raise self._sticky_write_raises
        parent = getattr(super(), "pr_sticky_verdict", None)
        if callable(parent):
            parent(pr, body)
        self.sticky_writes.append(body)
        self._sticky = body

    def post_review_done_marker(self, pr, body):
        # Live gh posts as the owner's account, so a later read sees a trusted marker.
        super().post_review_done_marker(pr, body)
        self._comments.append({"author_association": "OWNER", "body": body})

    def pr_review_done_inputs(self, pr, head=None):
        if self._raises:
            raise self._raises
        return {"current_tree": self._current,
                "head_tree": self._head_tree or self._current,
                "comments": list(self._comments),
                "current_fp": self._current_fp}


@pytest.fixture
def held(monkeypatch):
    """Record `_mark_sticky_held` reasons; stub the slim hold read."""
    calls: list[str] = []
    monkeypatch.setattr(runner, "_mark_sticky_held",
                        lambda gh, pr, log, reason, body=None: calls.append(reason))
    monkeypatch.setattr(runner, "_slim_hold", lambda *a, **k: False)
    return calls


def _held_sticky(*reasons, verdict="READY"):
    banner = "**READY** - plan matches · auto-merge " + ("held" if reasons else "armed")
    lines = [banner]
    if reasons:
        lines += ["", fidelity.ARM_HELD_MARKER] + [f"Auto-merge held: {r}" for r in reasons]
    lines += ["", verdict, fidelity.STICKY_MARKER]
    return "\n".join(lines) + "\n"


@pytest.fixture
def live_sticky(monkeypatch):
    """Real `_mark_sticky_held` and sticky reads; only the slim hold read is stubbed."""
    monkeypatch.setattr(runner, "_slim_hold", lambda *a, **k: False)


def _settle_live(gh, *, rc=0, prior=False, head=H1):
    logs: list[str] = []
    line = runner._review_done_settle(gh, 7, rc=rc, head=head, prior=prior, log=logs.append)
    return line, logs


def _acts(gh):
    return [a["action"] for a in gh.actions()]


def _arm(gh, verdict="READY"):
    logs: list[str] = []
    ok = runner._arm_open_pr(gh, 7, logs.append, verdict=verdict, source="test",
                             slim=SLIM_CLEAR)
    return ok, logs


def test_arm_waits_without_marker_and_marks_nothing_held(tmp_path, held):
    gh = FakeGh(tmp_path)
    ok, logs = _arm(gh)
    assert ok is False
    assert "pr_merge_auto" not in _acts(gh)
    assert held == []
    assert any("WAITING" in ln for ln in logs), logs


def test_arm_wait_disarms_an_armed_pr(tmp_path, held):
    gh = FakeGh(tmp_path, armed=True)
    ok, _ = _arm(gh)
    assert ok is False
    assert _acts(gh).count("pr_disable_auto_merge") == 1
    assert held == []


def test_arm_holds_and_disarms_on_unanchored_marker(tmp_path, held):
    gh = FakeGh(tmp_path, armed=True, comments=[_comment(T1, imp=1, unanch=1)])
    ok, _ = _arm(gh)
    assert ok is False
    assert "pr_disable_auto_merge" in _acts(gh)
    assert "pr_merge_auto" not in _acts(gh)
    assert len(held) == 1 and "not on a diff line" in held[0]


def test_verdict_decline_precedes_review_done_wait(tmp_path, held):
    gh = FakeGh(tmp_path)
    ok, _ = _arm(gh, verdict="NOT READY")
    assert ok is False
    assert len(held) == 1 and "NOT READY" in held[0]


def test_live_gh_defines_review_done_reader():
    assert "pr_review_done_inputs" in ghad.LiveGh.__dict__
    assert "post_review_done_marker" in ghad.LiveGh.__dict__
    assert issubclass(ghad.LiveGh, ghad.RecordingGh)


def test_arm_holds_when_review_done_unreadable(tmp_path, held):
    gh = FakeGh(tmp_path, raises=RuntimeError("boom"))
    ok, _ = _arm(gh)
    assert ok is False
    assert "pr_merge_auto" not in _acts(gh)
    assert len(held) == 1 and "unreadable" in held[0]


def test_arm_without_reader_keeps_todays_behavior(tmp_path, held):
    gh = ghad.RecordingGh(str(tmp_path), {})
    assert not hasattr(gh, "pr_review_done_inputs")
    ok, logs = _arm(gh)
    assert ok is True
    assert "pr_merge_auto" in _acts(gh)
    assert any("no reader" in ln for ln in logs), logs


# -- settle (runner._review_done_settle) -------------------------------------------


def _settle(gh, monkeypatch, *, rc=0, prior=False, verdict="READY", head=H1):
    monkeypatch.setattr(runner, "_sticky_gate_verdict", lambda g, p, log: verdict)
    logs: list[str] = []
    line = runner._review_done_settle(gh, 7, rc=rc, head=head, prior=prior, log=logs.append)
    return line, logs


def _written(gh):
    return [a["body"] for a in gh.actions() if a.get("action") == "review_done_marker"]


@pytest.mark.parametrize("rc,prior", [(0, False), (0, True), (124, False)])
def test_settle_no_sticky_without_marker_ends_held(tmp_path, monkeypatch, held, rc, prior):
    # No marker at all would leave the PR at REVIEW-WAIT, and a clean one would pass a PR
    # that nothing reviewed. The arm state stays as the owner left it.
    gh = FakeGh(tmp_path, armed=True, sticky=None)
    line, _ = _settle(gh, monkeypatch, rc=rc, prior=prior)
    assert line.startswith("HELD /pr-review degraded")
    assert _written(gh)[0].splitlines()[-1] == review_done.marker_line(T1, 0, 0, True)
    assert _acts(gh) == ["review_done_marker"]
    assert held == []
    # A second skip adds no second marker. A later real review passes the PR.
    _settle(gh, monkeypatch, rc=rc, prior=prior)
    assert len(_written(gh)) == 1
    gh._comments.append(_comment(T1))
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("SKIP")


def test_settle_no_sticky_reviewed_pr_is_left_alone(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path, armed=True, sticky=None, comments=[_comment(T1)])
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("SKIP")
    assert gh.actions() == []
    assert held == []


def test_settle_no_sticky_keeps_a_marker_that_matches_the_diff(tmp_path, monkeypatch, held):
    class FpGh(FakeGh):
        def pr_diff_fingerprint(self, pr, head):
            return F1

        def pr_review_done_inputs(self, pr, head=None):
            return {**super().pr_review_done_inputs(pr, head), "current_fp": F1}

    done = {"author_association": "OWNER",
            "body": review_done.marker_body(T2, 0, 0, False, fp=F1)}
    gh = FpGh(tmp_path, sticky=None, comments=[done])
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("SKIP")
    assert gh.actions() == []


def test_settle_no_sticky_unreadable_inputs_leaves_the_arm_alone(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path, armed=True, sticky=None, raises=RuntimeError("x"))
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("HELD review-done inputs unreadable")
    assert gh.actions() == []
    assert held == []


def test_settle_unknown_start_head_ends_held(tmp_path, monkeypatch, held):
    class NoHead(FakeGh):
        def pr_review_done_inputs(self, pr, head=None):
            return {**super().pr_review_done_inputs(pr, head), "head_tree": None}

    gh = NoHead(tmp_path)
    line, _ = _settle(gh, monkeypatch, rc=0, head="")
    assert line.startswith("HELD /pr-review degraded")
    assert _written(gh)[0].splitlines()[-1] == review_done.marker_line(T1, 0, 0, True)
    assert "pr_merge_auto" not in _acts(gh)


def test_settle_skip_trivial_writes_clean_marker_and_arms(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path)
    line, _ = _settle(gh, monkeypatch, rc=0)
    assert line == "ARMED"
    bodies = _written(gh)
    assert len(bodies) == 1
    assert bodies[0].splitlines()[-1] == review_done.marker_line(T1, 0, 0, False)
    assert "pr_merge_auto" in _acts(gh)


def test_settle_timeout_writes_degraded_marker_and_holds(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path)
    line, _ = _settle(gh, monkeypatch, rc=124)
    assert line.startswith("HELD")
    assert _written(gh)[0].splitlines()[-1] == review_done.marker_line(T1, 0, 0, True)
    assert "pr_merge_auto" not in _acts(gh)
    assert len(held) == 1


def test_settle_clean_marker_does_not_arm_a_verdict_held_pr(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path, comments=[_comment(T1)])
    line, _ = _settle(gh, monkeypatch, verdict="NOT READY")
    assert line.startswith("NOT-ARMED")
    assert "pr_merge_auto" not in _acts(gh)
    assert len(held) == 1 and "NOT READY" in held[0]


def test_settle_prior_review_without_marker_holds(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path)
    line, _ = _settle(gh, monkeypatch, rc=0, prior=True)
    assert line.startswith("HELD")
    assert _written(gh)[0].splitlines()[-1] == review_done.marker_line(T1, 0, 0, True)
    assert "pr_merge_auto" not in _acts(gh)


def test_settle_tree_moved_waits(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path, current_tree=T2, head_tree=T1, comments=[_comment(T1)])
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("WAIT")
    assert "pr_merge_auto" not in _acts(gh)
    assert held == []


def _fp_gh(tmp_path, current_fp, *, deg=False, armed=False):
    """A post-plan sticky PR reviewed at T1/F1 whose head then moved to tree T2."""
    class FpGh(FakeGh):
        def pr_diff_fingerprint(self, pr, head):
            return F1

        def pr_review_done_inputs(self, pr, head=None):
            return {**super().pr_review_done_inputs(pr, head), "current_fp": current_fp}

    done = {"author_association": "OWNER",
            "body": review_done.marker_body(T1, 0, 0, deg, fp=F1)}
    return FpGh(tmp_path, armed=armed, current_tree=T2, head_tree=T1, comments=[done])


@pytest.mark.parametrize("armed", [False, True])
def test_settle_tree_moved_with_the_same_diff_arms(tmp_path, monkeypatch, held, armed):
    gh = _fp_gh(tmp_path, F1, armed=armed)
    line, _ = _settle(gh, monkeypatch)
    assert line == "ARMED"
    assert ("pr_merge_auto" in _acts(gh)) is not armed
    assert "pr_disable_auto_merge" not in _acts(gh)
    assert _written(gh) == []
    assert held == []


@pytest.mark.parametrize("current_fp", [F2, None])
def test_settle_tree_moved_with_another_diff_waits(tmp_path, monkeypatch, held, current_fp):
    gh = _fp_gh(tmp_path, current_fp)
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("WAIT")
    assert "pr_merge_auto" not in _acts(gh)
    assert held == []


def test_settle_tree_moved_with_the_same_diff_keeps_a_degraded_hold(tmp_path, monkeypatch, held):
    gh = _fp_gh(tmp_path, F1, deg=True)
    line, _ = _settle(gh, monkeypatch)
    assert line.startswith("HELD /pr-review degraded")
    assert "pr_merge_auto" not in _acts(gh)
    assert len(held) == 1


def test_settle_existing_marker_is_not_duplicated(tmp_path, monkeypatch, held):
    gh = FakeGh(tmp_path, comments=[_comment(T1)])
    line, _ = _settle(gh, monkeypatch)
    assert line == "ARMED"
    assert _written(gh) == []


def test_settle_marker_carries_reviewed_heads_fp(tmp_path, monkeypatch, held):
    asked = []

    class FpGh(FakeGh):
        def pr_diff_fingerprint(self, pr, head):
            asked.append((pr, head))
            return F1

    gh = FpGh(tmp_path, head_tree=T1)
    _settle(gh, monkeypatch, rc=0)
    assert asked == [(7, H1)]
    assert f" fp={F1} -->" in _written(gh)[0]
    # No review head: the marker never claims a diff nobody reviewed.
    gh2 = FpGh(tmp_path, head_tree=T1)
    _settle(gh2, monkeypatch, rc=0, head="")
    assert len(asked) == 1


def test_settle_flags_reject_bad_input():
    cases = [
        ["--review-done-settle", "abc", "--review-rc", "0"],
        ["--review-rc", "0"],
        ["--review-done-settle", "5", "--review-rc", "0", "--review-head", "xyz"],
    ]
    for argv in cases:
        r = subprocess.run([sys.executable, RUNNER_PY, *argv], capture_output=True,
                           text=True, cwd=HARNESS_ROOT, timeout=60,
                           stdin=subprocess.DEVNULL)
        assert r.returncode == 2, (argv, r.stdout, r.stderr)


# -- bin/pr-review-now runner tail -------------------------------------------------


def _runner_heredoc() -> str:
    text = open(PR_REVIEW_NOW).read()
    start = text.index("cat <<'RUNNER_EOF'\n") + len("cat <<'RUNNER_EOF'\n")
    end = text.index("\nRUNNER_EOF\n", start)
    return text[start:end]


def _notify_fn() -> str:
    body = _runner_heredoc()
    m = re.search(r"^notify\(\) \{\n.*?^\}\n", body, re.M | re.S)
    assert m, "notify() not found in the runner heredoc"
    return m.group(0)


def test_runner_settles_after_rc_and_before_notify(tmp_path):
    body = _runner_heredoc()
    p = tmp_path / "runner.sh"
    p.write_text(body)
    r = subprocess.run(["bash", "-n", str(p)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    i_rc = body.index("rc=$?")
    i_settle = body.index("--review-done-settle")
    i_notify = body.index("\nnotify() {")
    assert i_rc < i_settle < i_notify
    prior = body[body.index('if [ "$PRIOR_REVIEW" = 1 ]; then'):]
    prior = prior[:prior.index("\nelse\n")]
    assert "exit 0" not in prior
    assert "rc=0" in prior


def _run_notify(tmp_path, rc, prior, arm_line):
    script = (
        'count="$1"; shift\n'
        'ljob_dm_ready() { return 0; }\n'
        'ljob_dm_send() { printf "x" >> "$count"; printf "%s\\n---\\n" "$2" >> "$count.msg"; }\n'
        + _notify_fn()
        + 'rc="$1"; PRIOR_REVIEW="$2"; ARM_LINE="$3"; PR=7; LOG=/dev/null\nnotify\n'
    )
    count = tmp_path / f"dm-{rc}-{prior}-{arm_line.split()[0]}"
    subprocess.run(["bash", "-c", script, "notify-test", str(count), str(rc), prior, arm_line],
                   check=True, capture_output=True, text=True, timeout=30)
    sent = count.read_text() if count.exists() else ""
    msgs = (tmp_path / (count.name + ".msg"))
    return len(sent), msgs.read_text() if msgs.exists() else ""


def test_notify_sends_exactly_one_dm_per_outcome(tmp_path):
    n, msg = _run_notify(tmp_path, 0, "0", "ARMED")
    assert n == 1 and "arm: ARMED" in msg
    n, msg = _run_notify(tmp_path, 124, "0", "HELD /pr-review degraded")
    assert n == 1
    assert "RESULT failed — killed by the 3600s timeout" in msg
    assert "arm: HELD" in msg
    n, msg = _run_notify(tmp_path, 1, "0", "HELD /pr-review degraded")
    assert n == 1 and "claude exited 1" in msg
    n, _ = _run_notify(tmp_path, 0, "1", "ARMED")
    assert n == 0
    n, msg = _run_notify(tmp_path, 0, "1", "HELD /pr-review degraded")
    assert n == 1 and "arm: HELD" in msg
    n, msg = _run_notify(tmp_path, 0, "1", "NOT-ARMED arm: gh pr merge --auto failed")
    assert n == 1 and "arm: NOT-ARMED" in msg


# -- review-owed.sh marker check ---------------------------------------------------


def _review_owed(tmp_path, *args):
    env = dict(os.environ, REVIEW_OWED_PR_REVIEW_NOW=str(tmp_path / "no-such-prn"))
    return subprocess.run(["bash", REVIEW_OWED, *args], capture_output=True, text=True,
                          env=env, timeout=20, stdin=subprocess.DEVNULL)


def _owed_inputs(tmp_path, prf, marker_tree, assoc="OWNER", degraded=0):
    sticky = tmp_path / "sticky.md"
    # The sticky alone owes a review (its recorded tree is stale), so only a marker
    # for the current tree can read REVIEW-CURRENT.
    sticky.write_text(f"**Reviewed tree:** {'b' * 40}\n<!-- pr-ready-verdict -->\n"
                      "REVIEW-COVERAGE: CURRENT\nREADY\n")
    line = _shell_line(prf, marker_tree, 0, 0, degraded)
    import json
    markers = tmp_path / "markers.json"
    markers.write_text(json.dumps([{"author_association": assoc,
                                    "body": f"done\r\n\r\n{line}"}]))
    return ["7", "--sticky-file", str(sticky), "--current-tree", T1,
            "--markers-file", str(markers), "--dry-run"]


def test_review_owed_marker_for_current_tree_is_current(tmp_path, prf):
    r = _review_owed(tmp_path, *_owed_inputs(tmp_path, prf, T1))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1] == f"REVIEW-CURRENT {T1}"
    assert f"REVIEW-DONE-TREE: {T1}" in r.stdout
    assert "DRY-RUN:" not in r.stdout


def test_review_owed_marker_for_old_tree_fires(tmp_path, prf):
    r = _review_owed(tmp_path, *_owed_inputs(tmp_path, prf, T2))
    assert r.returncode == 0, r.stderr
    assert "DRY-RUN:" in r.stdout
    assert r.stdout.splitlines()[-1].startswith("REVIEW-OWED")
    assert "REVIEW-DONE-TREE: none" in r.stdout


def test_review_owed_degraded_marker_for_current_tree_fires(tmp_path, prf):
    # A degraded review (timeout, usage limit, failed post) is transient: the next
    # run owes it again instead of reading the tree as reviewed.
    r = _review_owed(tmp_path, *_owed_inputs(tmp_path, prf, T1, degraded=1))
    assert r.returncode == 0, r.stderr
    assert "DRY-RUN:" in r.stdout
    assert r.stdout.splitlines()[-1].startswith("REVIEW-OWED")
    assert "REVIEW-DONE-TREE: none" in r.stdout


def test_review_owed_newest_degraded_marker_beats_older_clean_one(tmp_path, prf):
    # Parity with marker_verdict: the newest matching marker decides. An older clean
    # marker on the same PR diff must not hide a newer degraded one on the current tree.
    import json
    args = _owed_inputs(tmp_path, prf, T2)
    old = review_done.marker_body(T2, 0, 0, False, fp=F1)
    new = review_done.marker_body(T1, 0, 0, True, fp=F1)
    comments = [{"author_association": "OWNER", "body": old},
                {"author_association": "OWNER", "body": new}]
    (tmp_path / "markers.json").write_text(json.dumps(comments))
    args += ["--current-fp", F1]
    r = _review_owed(tmp_path, *args)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1].startswith("REVIEW-OWED"), r.stdout
    verdict = review_done.marker_verdict(T1, review_done.trusted_markers(comments), F1)
    assert verdict["state"] == "hold"
    # Reversed order: the newest marker is clean, so the review is current.
    (tmp_path / "markers.json").write_text(json.dumps(comments[::-1]))
    r = _review_owed(tmp_path, *args)
    assert r.stdout.splitlines()[-1] == f"REVIEW-CURRENT {T1}", r.stdout


def test_review_owed_ignores_untrusted_marker(tmp_path, prf):
    r = _review_owed(tmp_path, *_owed_inputs(tmp_path, prf, T1, assoc="NONE"))
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1].startswith("REVIEW-OWED")


def test_review_owed_markers_file_requires_value(tmp_path):
    r = _review_owed(tmp_path, "7", "--markers-file")
    assert r.returncode == 2
    assert "DRY-RUN:" not in r.stdout and "FIRED:" not in r.stdout


class _InputsGh:
    """gh stand-in whose only method hands gate_state a fixed inputs dict."""
    def __init__(self, **inputs):
        self._inputs = inputs

    def pr_review_done_inputs(self, pr, head=None):
        return self._inputs


def _owner_marker(tree, fp):
    return [{"author_association": "OWNER", "user": {"login": "me"},
             "body": review_done.marker_body(tree, 0, 0, False, fp=fp)}]


def test_gate_state_passes_current_fp():
    gh = _InputsGh(current_tree="a" * 40, comments=_owner_marker("b" * 40, F1), current_fp=F1)
    assert review_done.gate_state(gh, 7, lambda m: None)["state"] == "pass"


def test_gate_state_missing_fp_is_tree_only():
    gh = _InputsGh(current_tree="a" * 40, comments=_owner_marker("b" * 40, F1))
    assert review_done.gate_state(gh, 7, lambda m: None)["state"] == "wait"


# -- a clean review clears a stale unanchored hold (backlog#2440) ------------------


def _m(unanch=0, tree=T1, imp=1, deg=False, fp=None):
    return {"tree": tree, "important": imp, "unanchored": unanch, "degraded": deg, "fp": fp}


def test_unanchored_reason_literal_today():
    assert review_done.marker_verdict(T1, [_m(unanch=1)])["why"] == UNANCH1


def test_settle_mixed_held_lines_keep_hold(tmp_path, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1, "slim review degraded"),
                comments=[_comment(T1, imp=0, unanch=0)])
    line, _ = _settle_live(gh)
    assert line.startswith("NOT-ARMED"), line
    assert "pr_merge_auto" not in _acts(gh)
    assert gh.sticky_writes == []


def test_settle_clean_marker_clears_stale_unanchored_hold(tmp_path, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1),
                comments=[_comment(T1, imp=2, unanch=1), _comment(T1, imp=0, unanch=0)])
    line, _ = _settle_live(gh)
    assert line == "ARMED", line
    assert "pr_merge_auto" in _acts(gh)


def test_unanchored_reason_matches_held_line_re():
    assert review_done.UNANCHORED_HELD_RE.fullmatch(
        "Auto-merge held: " + review_done.unanchored_reason(2))
    assert review_done.unanchored_reason(1) == UNANCH1
    assert review_done.marker_verdict(T1, [_m(unanch=3)])["why"] == \
        review_done.unanchored_reason(3)


@pytest.mark.parametrize("line", [
    "Auto-merge held: " + UNANCH1 + "; /pr-review degraded",
    "Auto-merge held: 0 important /pr-review finding(s) not on a diff line",
    "Auto-merge held: important /pr-review finding(s) not on a diff line",
    "Auto-merge held:",
    "- (2) Auto-merge held: " + UNANCH1,
    "Auto-merge held: slim review found 1 important finding(s)",
])
def test_unanchored_held_re_rejects_near_misses(line):
    assert review_done.UNANCHORED_HELD_RE.fullmatch(line) is None


def test_deciding_marker_picks_newest_match():
    # A `mine[0]` pick (the oldest match) would return `clean` first and pass the hold.
    clean, unanch = _m(unanch=0, imp=0), _m(unanch=1)
    assert review_done.deciding_marker(T1, [clean, unanch]) is unanch
    assert review_done.marker_verdict(T1, [clean, unanch])["state"] == "hold"
    assert review_done.deciding_marker(T1, [unanch, clean]) is clean
    assert review_done.marker_verdict(T1, [unanch, clean])["state"] == "pass"
    assert review_done.deciding_marker(T1, [_m(tree=T2)]) is None


def test_append_sticky_hold_adds_line_to_held_sticky(tmp_path):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1))
    logs: list[str] = []
    runner._append_sticky_hold(gh, 7, logs.append, "ci-fix plan guard")
    assert len(gh.sticky_writes) == 1, logs
    lines = gh.sticky_writes[0].splitlines()
    at = lines.index(f"Auto-merge held: {UNANCH1}")
    assert lines[at + 1] == "Auto-merge held: ci-fix plan guard"


def test_append_sticky_hold_skips_duplicate_line(tmp_path):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1))
    logs: list[str] = []
    runner._append_sticky_hold(gh, 7, logs.append, "ci-fix plan guard")
    runner._append_sticky_hold(gh, 7, logs.append, "ci-fix plan guard")
    gh._sticky = _held_sticky()
    runner._append_sticky_hold(gh, 7, logs.append, "ci-fix plan guard")
    assert len(gh.sticky_writes) == 1, logs


def test_settle_plan_guard_hold_after_unanchored_hold_refuses(tmp_path, monkeypatch, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1))
    logs: list[str] = []
    monkeypatch.setattr(runner.plan_guard, "arm_blockers", lambda gh: ("ci-fix plan guard",))
    runner._plan_guard_hold_now(gh, 7, logs.append)
    monkeypatch.setattr(runner.plan_guard, "arm_blockers", lambda gh: ())
    gh._comments.append(_comment(T1, imp=0, unanch=0))
    line, _ = _settle_live(gh)
    assert line.startswith("NOT-ARMED"), line
    assert "pr_merge_auto" not in _acts(gh)


def test_none_verdict_decline_does_not_relay(tmp_path, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1), comments=[_comment(T1)])
    logs: list[str] = []
    ok = runner._arm_open_pr(gh, 7, logs.append, verdict=None, source="last sticky",
                             slim=SLIM_CLEAR)
    assert ok is False
    assert gh.sticky_writes == []


def test_settle_slim_decline_does_not_relay(tmp_path, monkeypatch, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1), comments=[_comment(T1)])
    monkeypatch.setattr(runner, "_slim_hold", lambda *a, **k: True)
    line, _ = _settle_live(gh)
    assert line.startswith("NOT-ARMED"), line
    assert gh.sticky_writes == []


@pytest.mark.parametrize("chosen,is_fallback", [
    (_m(tree=T2, imp=0), False),
    (_m(imp=1), False),
    (_m(unanch=1, imp=0), False),
    (_m(imp=0, deg=True), False),
    (_m(imp=0), True),
    (None, False),
], ids=["fp_only", "important", "unanchored", "degraded", "fallback", "none"])
def test_marker_clears_stale_hold_refuses(chosen, is_fallback):
    fallbacks = [chosen] if is_fallback else []
    assert runner._marker_clears_stale_hold(chosen, T1, fallbacks) is False


def test_marker_clears_stale_hold_accepts_clean_tree_marker():
    clean = {"tree": T1, "important": 0, "unanchored": 0, "degraded": False, "fp": None}
    assert runner._marker_clears_stale_hold(clean, T1, []) is True


def test_settle_own_fallback_marker_does_not_clear(tmp_path, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1))
    # The second run reads the first run's fallback back from the PR comments.
    for _ in range(2):
        line, _ = _settle_live(gh, rc=0, prior=False)
        assert line.startswith("NOT-ARMED"), line
        assert "pr_merge_auto" not in _acts(gh)
    assert _written(gh) == [f"{runner._SETTLE_FALLBACK_TAG}\n"
                            f"{review_done.marker_body(T1, 0, 0, False)}"]
    # A real review posted afterwards still clears the hold.
    gh._comments.append(_comment(T1, imp=0, unanch=0))
    line, _ = _settle_live(gh)
    assert line == "ARMED", line


def test_settle_important_rereview_then_clean_review_arms(tmp_path, live_sticky):
    gh = FakeGh(tmp_path, sticky=_held_sticky(UNANCH1),
                comments=[_comment(T1, imp=2, unanch=0)])
    line, _ = _settle_live(gh)
    assert line.startswith("NOT-ARMED"), line
    assert gh.sticky_writes == []
    gh._comments.append(_comment(T1, imp=0, unanch=0))
    line, _ = _settle_live(gh)
    assert line == "ARMED", line


def _bare_header_sticky():
    lines = _held_sticky(UNANCH1).splitlines()
    at = lines.index(f"Auto-merge held: {UNANCH1}") + 1
    lines[at:at] = ["Auto-merge held:", "- (2) Plan fidelity"]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("body", [
    _held_sticky(UNANCH1, "slim review degraded"),
    _held_sticky(UNANCH1 + "; /pr-review degraded"),
    _bare_header_sticky(),
    _held_sticky(),
    None,
], ids=["mixed", "suffixed", "bare_header", "unmarked", "none"])
def test_sticky_without_stale_hold_refuses(body):
    assert runner._sticky_without_stale_unanchored_hold(body) is None


def test_sticky_without_stale_hold_strips_block_and_flips_banner():
    body = _held_sticky(UNANCH1, UNANCH1.replace("1 ", "2 ", 1))
    out = runner._sticky_without_stale_unanchored_hold(body)
    assert out is not None
    assert fidelity.ARM_HELD_MARKER not in out
    assert not any(ln.startswith("Auto-merge held") for ln in out.splitlines())
    assert out.splitlines()[0].endswith("· auto-merge armed")
    assert "\n\n\n" not in out
    assert fidelity.sticky_arming_verdict(out) == "READY"


def test_sticky_clear_replays_captured_4792_sticky():
    body = (Path(__file__).parent / "fixtures" / "sticky-held-unanchored-4792.txt").read_text()
    assert fidelity.sticky_arming_verdict(body) is None
    out = runner._sticky_without_stale_unanchored_hold(body)
    assert out is not None
    assert fidelity.sticky_arming_verdict(out) == "READY"
    assert fidelity.ARM_HELD_MARKER not in out
    assert not any(ln.startswith("Auto-merge held") for ln in out.splitlines())
    assert out.splitlines()[0].endswith("· auto-merge armed")


def _gh_4792(tmp_path, **kw):
    return FakeGh(tmp_path, sticky=_held_sticky(UNANCH1),
                  comments=[_comment(T1, imp=2, unanch=1), _comment(T1, imp=0, unanch=0)], **kw)


def test_settle_clear_rewrites_sticky_to_armed(tmp_path, live_sticky):
    gh = _gh_4792(tmp_path)
    line, _ = _settle_live(gh)
    assert line == "ARMED", line
    last = gh.sticky_writes[-1]
    assert fidelity.ARM_HELD_MARKER not in last.splitlines()
    assert not any(ln.startswith("Auto-merge held") for ln in last.splitlines())
    assert "· auto-merge armed" in last
    assert fidelity.sticky_arming_verdict(last) == "READY"


def test_settle_clear_survives_failed_sticky_rewrite(tmp_path, live_sticky):
    gh = _gh_4792(tmp_path, sticky_write_raises=RuntimeError("boom"))
    line, logs = _settle_live(gh)
    assert line == "ARMED", line
    assert "pr_disable_auto_merge" not in _acts(gh)
    assert any("sticky clear FAILED" in ln for ln in logs), logs


def test_settle_disarms_when_hold_lands_during_settle(tmp_path, live_sticky):
    gh = _gh_4792(tmp_path, sticky_on_reread=_held_sticky(UNANCH1, "ci-fix plan guard"))
    line, _ = _settle_live(gh)
    assert line.startswith("NOT-ARMED"), line
    acts = _acts(gh)
    assert "pr_merge_auto" in acts and "pr_disable_auto_merge" in acts
    assert acts.index("pr_disable_auto_merge") > acts.index("pr_merge_auto")
    assert gh.sticky_writes == []


_FOOT = "\n\n<!-- claude-attribution --><sub>Written by Claude</sub>"
_HELD = "NOT READY\n<!-- slim-review: v1 important=1 degraded=0 -->\n<!-- pr-ready-verdict -->"


def _owner(body, assoc="OWNER"):
    return {"author_association": assoc, "body": body}


def test_trusted_sticky_stamped_footer_found():
    assert review_done.trusted_sticky([_owner(_HELD + _FOOT)]) == _HELD
    assert review_done.trusted_sticky([_owner((_HELD + _FOOT).replace("\n", "\r\n") + "\r\n")]) == _HELD


def test_trusted_sticky_stamped_quote_rejected():
    assert review_done.trusted_sticky([_owner(_HELD + "\n\nquoted above" + _FOOT)]) is None


def test_trusted_sticky_footer_then_prose_rejected():
    assert review_done.trusted_sticky([_owner(_HELD + _FOOT + "\n\nlater prose")]) is None


def test_trusted_sticky_midbody_footer_kept():
    body = "note" + _FOOT + "\nmore\n" + review_done.STICKY_MARKER
    assert review_done.trusted_sticky([_owner(body)]) == body


def test_trusted_sticky_stamped_stranger_ignored():
    got = review_done.trusted_sticky([_owner(_HELD + _FOOT), _owner("READY\n" + review_done.STICKY_MARKER + _FOOT, "NONE")])
    assert got == _HELD
