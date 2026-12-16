"""The proof comment: what it may say, when it counts, when it goes stale."""
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import outcome_verdict as ov  # noqa: E402
from harness import proof_receipt as pr  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
HEAD = "a" * 40
CONTROL = "ibl5/modules/Trade/index.php"
LIVE_DIFF = f"""diff --git a/{CONTROL} b/{CONTROL}
index 1111111..2222222 100644
--- a/{CONTROL}
+++ b/{CONTROL}
@@ -1,3 +1,4 @@
 <?php
+$id = $_POST['id'];
 run($id);
 done();
"""


def _live(diff=LIVE_DIFF, **over):
    report = ov.classify_diff(diff)
    base = pr.Receipt(
        login="a-jay85", head=HEAD, levels=report.levels, source="snapshot:2026-12-15",
        patch_key=pr.patch_key(diff, report) or "0" * 40, controls=report.controls,
        steps=(pr.Step("success", "browser", CONTROL, ("ibl_trades",), 4, 5),
               pr.Step("refuse", "browser", CONTROL, ("ibl_trades",), 5, 5)))
    return report, replace(base, **over)


def _comment(body, login="a-jay85", at="2026-12-15T10:00:00Z"):
    return {"author": {"login": login}, "body": body, "createdAt": at}


def _state(receipt, diff=LIVE_DIFF, comments=None, runs=None):
    report = ov.classify_diff(diff)
    comments = [_comment(pr.render(receipt))] if comments is None else comments
    return pr.read_state(comments, pr.patch_key(diff, report), report, runs)


def test_current_live_pass():
    report, r = _live()
    assert report.levels == ("live",)
    assert pr.parse_receipt(pr.render(r)) == r
    state, reason, summary = _state(r)
    assert (state, reason) == ("pass", "")
    line = pr.card_line(state, report, summary)
    assert line.startswith("tested: pass | level: live | by: a-jay85")
    assert "changed: ibl_trades:4->5" in line


def _git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_GLOBAL": "/dev/null"}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture
def repo(tmp_path):
    """A repo with a feature branch that edits one control, and a later master commit."""
    _git(tmp_path, "init", "-q", "-b", "master")
    target = tmp_path / CONTROL
    target.parent.mkdir(parents=True)
    target.write_text("".join(f"line {i}\n" for i in range(40)))
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    _git(tmp_path, "checkout", "-qb", "feature")
    lines = target.read_text().splitlines(True)
    target.write_text("".join(lines[:30]) + "$id = $_POST['id'];\n" + "".join(lines[30:]))
    _git(tmp_path, "commit", "-qam", "feature")
    return tmp_path


def _pr_diff(repo):
    return _git(repo, "diff", "-U3", "master...feature")


def test_pass_survives_clean_rebase_and_docs_commit(repo):
    _, r = _live(_pr_diff(repo))
    assert _state(r, _pr_diff(repo))[0] == "pass"
    _git(repo, "checkout", "-q", "master")
    target = repo / CONTROL
    target.write_text("a new first line\nand one more\n" + target.read_text())
    _git(repo, "commit", "-qam", "master moves the line numbers")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "rebase", "-q", "master")
    assert _state(r, _pr_diff(repo))[0] == "pass"
    (repo / "README.md").write_text("docs\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "docs")
    assert _state(r, _pr_diff(repo))[0] == "pass"


def test_behavior_change_is_stale(repo):
    _, r = _live(_pr_diff(repo))
    target = repo / CONTROL
    target.write_text(target.read_text().replace("$_POST['id']", "$_POST['other']"))
    _git(repo, "commit", "-qam", "behavior")
    assert _state(r, _pr_diff(repo))[0] == "stale"


def test_mode_flip_moves_the_key():
    tool = ("diff --git a/bin/x b/bin/x\nindex 1111111..2222222 100644\n--- a/bin/x\n+++ b/bin/x\n"
            "@@ -1 +1 @@\n-a\n+b\n")
    flipped = tool.replace("index 1111111..2222222 100644",
                           "old mode 100644\nnew mode 100755\nindex 1111111..2222222")
    keys = {pr.patch_key(d, ov.classify_diff(d)) for d in (tool, flipped)}
    assert len(keys) == 2


def test_untrusted_author():
    _, r = _live()
    body = pr.render(r)
    assert _state(r, comments=[_comment(body, "someone-else")])[0] == "untrusted"
    assert _state(r, comments=[{"body": body}])[0] == "untrusted"
    assert _state(r, comments=[])[0] == "missing"
    both = [_comment(body), _comment("<!-- ibl5-proof:v1 -->\nnoise", "someone-else",
                                     "2026-12-16T00:00:00Z")]
    assert _state(r, comments=both)[0] == "pass"


def test_garbled_marker():
    _, r = _live()
    body = pr.render(r)
    for broken in (body.replace('"head":', '"head"'), body.replace('"login":"a-jay85",', ""),
                   body.replace("ibl5-proof:v1", "ibl5-proof:v2"), pr.MARKER_OPEN + "\nhi\n",
                   body.replace('"steps":[{', '"steps":[7,{')):
        assert broken != body
        assert _state(r, comments=[_comment(broken)])[0] == "garbled"
    newest_wins = [_comment(body), _comment(pr.MARKER_OPEN + "\nhi\n", at="2026-12-16T00:00:00Z")]
    assert _state(r, comments=newest_wins)[0] == "garbled"


def test_refusal_only_fails():
    _, r = _live(steps=(pr.Step("refuse", "browser", CONTROL, ("ibl_trades",), 4, 4),))
    assert "no success step" in pr.validate_live(r, [CONTROL], ["ibl_trades"])
    assert _state(r)[0] == "failed"


@pytest.mark.parametrize("table", ["ibl_votes_ASG", "ibl_votes_EOY"])
def test_uppercase_suffix_table_renders(table):
    _, r = _live(steps=(pr.Step("success", "browser", CONTROL, (table,), 4, 5),))
    assert pr.parse_receipt(pr.render(r)) == r


def test_success_step_without_db_change_fails():
    flat = (pr.Step("success", "browser", CONTROL, ("ibl_trades",), 4, 4),)
    _, r = _live(steps=flat)
    assert "a success step changed no row count" in pr.validate_live(r, [CONTROL], ["ibl_trades"])
    assert _state(r)[0] == "failed"
    _, r = _live()
    assert pr.validate_live(r, [CONTROL], ["ibl_trades"]) == []
    assert "a success step names a table that did not change" in pr.validate_live(
        r, [CONTROL], ["ibl_plr"])


def test_diff_control_missing_from_steps_fails():
    _, r = _live()
    other = "ibl5/modules/Waivers/index.php"
    assert "1 changed control(s) with no success step" in pr.validate_live(
        r, [CONTROL, other], ["ibl_trades"])


def test_limit_outside_closed_list_fails():
    _, r = _live()
    assert pr.validate_live(r, [CONTROL], None) == []
    assert "limit outside the closed list" in pr.validate_live(
        replace(r, limits=("page",)), [CONTROL], None)
    with pytest.raises(ValueError):
        pr.render(replace(r, limits=("page",)))
    for step in (pr.Step("planned-row", "cli", CONTROL, limit="discord"),
                 pr.Step("planned-row", "browser", "12", limit="discord")):
        assert "limit on a diff control or a browser step" in pr.validate_live(
            replace(r, steps=(*r.steps, step)), [CONTROL], None)
    planned = pr.Step("planned-row", "cli", "12", limit="discord")
    assert pr.validate_live(replace(r, steps=(*r.steps, planned)), [CONTROL], None) == []


PRIVATE = ("someone@example.com", "10.20.30.40", "d" * 64, "ghp_" + "Z" * 36,
           "The owner said to trade him")


@pytest.mark.parametrize("value", [*PRIVATE, *(f"ibl5/ {v}" for v in PRIVATE),
                                   "ibl5/x\n| injected |", "ibl5/x --> <b>"])
def test_marker_redacts_private_values(value):
    _, r = _live()
    step = r.steps[0]
    tries = [replace(r, **{f: value}) for f in ("login", "head", "source", "patch_key", "result",
                                                 "reason")]
    tries += [replace(r, **{f: (value,)}) for f in ("levels", "limits", "workflows", "controls")]
    tries += [replace(r, steps=(replace(step, **{f: value}),))
              for f in ("kind", "mode", "control", "result", "limit", "rows_before")]
    tries.append(replace(r, steps=(replace(step, tables=(value,)),)))
    tries.append(replace(r, controls=(value,), steps=(replace(step, control=value),)))
    for bad in tries:
        with pytest.raises(ValueError) as exc:
            pr.render(bad)
        assert value not in str(exc.value)


def test_workflow_receipt_needs_a_green_run():
    wf = ".github/workflows/tests.yml"
    diff = f"diff --git a/{wf} b/{wf}\nindex 1..2 100644\n--- a/{wf}\n+++ b/{wf}\n@@ -1 +1 @@\n-a: 1\n+a: 2\n"
    report = ov.classify_diff(diff)
    r = pr.Receipt("a-jay85", HEAD, report.levels, "fixture", pr.patch_key(diff, report),
                   workflows=(wf,))
    assert _state(r, diff, runs={wf: True})[0] == "pass"
    for runs in (None, {}, {wf: False}, lambda: {wf: False}):
        assert _state(r, diff, runs=runs)[0] == "missing"


def test_enforce_env_can_only_turn_on(monkeypatch):
    monkeypatch.setattr(pr, "ENFORCE", True)
    monkeypatch.setenv("IBL5_PROOF_ENFORCE", "0")
    assert pr.enforce_on() is True


def _trial_counts():
    """The last `Trial counts:` line in the proof ADR, as {group: {name: n}}."""
    adrs = sorted((REPO / "ibl5/docs/decisions").glob("*pr-proof-before-ready.md"))
    lines = [ln for a in adrs for ln in a.read_text().splitlines() if ln.startswith("Trial counts:")]
    return _parse_counts(lines[-1]) if lines else {}


def _parse_counts(line):
    out = {}
    for part in line.removeprefix("Trial counts:").split(";"):
        group = part.split()[0]
        row = {k: int(v) for k, v in re.findall(r"([a-z-]+)=(\d+)", part)}
        row["ran"] = sum(row.get(k, 0) for k in ("pass", "failed", "could-not-run"))
        out[group] = row
    return out


def _bar_met(counts):
    if not {"survey", "tool"} <= set(counts):
        return False
    for group in ("survey", "tool"):
        c = counts[group]
        if c.get("ran", 0) < 5 or c.get("could-not-run", 0) * 5 > c["ran"]:
            return False
    return counts["survey"].get("live", 0) >= 3


def test_enforce_flip_requires_trial_counts():
    good = {"survey": {"ran": 5, "live": 3, "could-not-run": 1},
            "tool": {"ran": 5, "could-not-run": 1}}
    assert _bar_met(good)
    for group, change in (("survey", {"ran": 4}), ("survey", {"live": 2}),
                          ("survey", {"could-not-run": 2}), ("tool", {"ran": 4}),
                          ("tool", {"could-not-run": 2})):
        assert not _bar_met({**good, group: {**good[group], **change}})
    assert not _bar_met({})
    line = ("Trial counts: survey pass=3 failed=1 could-not-run=1 live=3; "
            "tool pass=4 failed=1 could-not-run=0")
    assert _bar_met(_parse_counts(line))
    assert not _bar_met(_parse_counts(line.replace("live=3", "live=2")))
    assert not pr.ENFORCE or _bar_met(_trial_counts())
