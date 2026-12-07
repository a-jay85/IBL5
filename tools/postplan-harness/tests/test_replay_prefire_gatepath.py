"""bench/replay_prefire_gatepath.py over synthetic live run dirs."""
import importlib.util
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "bench", "replay_prefire_gatepath.py")
_spec = importlib.util.spec_from_file_location("replay_prefire_gatepath", _PATH)
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)

SINCE = ["--since", "2000-01-01"]


def _run(tmp_path, name, *, declines, actions=(), reason=None, agent_a=None):
    d = tmp_path / f"live-{name}"
    d.mkdir()
    (d / "audit.log").write_text("".join(
        f"[18:22:43] thread {cid}: gate-path decline; thread held open for a human\n" for cid in declines))
    (d / "actions.jsonl").write_text("".join(json.dumps(a) + "\n" for a in actions))
    if reason is not None:
        (d / "raw-thread-remediation-attempt0.txt").write_text(
            "I can't fix this one.\n\n" + json.dumps({"verdict": "DECLINE", "reason": reason,
                                                       "category": "gate-path"}))
    if agent_a is not None:
        (d / "raw-review-agent-a-attempt0.txt").write_text(json.dumps(agent_a))
    return d


def _code_review(*paths):
    return {"action": "pr_review_findings", "title": "Code review", "head_sha": "a" * 40,
            "findings": [{"path": p, "line": 3} for p in paths]}


def _main(capsys, tmp_path):
    rc = replay.main(["--out-dir", str(tmp_path)] + SINCE)
    out = capsys.readouterr().out
    assert rc == 0
    return dict(line.rsplit(" ", 1) for line in out.splitlines()
                if line.split(" ")[-1].isdigit() and not line.startswith("findable:")), out


def test_replay_counts_gatepath_matches(tmp_path, capsys):
    _run(tmp_path, "hit-1", declines=["11"],
         actions=[_code_review("bin/check-foo"),
                  {"action": "pr_reply_thread", "comment_id": 11, "path": "bin/check-foo"}])
    _run(tmp_path, "miss-2", declines=["22"], actions=[_code_review("ibl5/classes/X.php")],
         reason="The fix lives in bin/check-bar, which is gate-owned.")
    _run(tmp_path, "quiet-3", declines=[])
    counts, out = _main(capsys, tmp_path)
    assert counts == {"runs scanned": "3", "gate-path declines": "2", "prefire-findable": "1",
                      "not-findable": "1", "unresolved": "0"}
    assert "findable: hit-1 thread 11 bin/check-foo" in out
    assert replay.APPROXIMATION not in out


def test_replay_exact_path_match(tmp_path, capsys):
    _run(tmp_path, "near-1", declines=["11"], actions=[_code_review("bin/check-docs")],
         reason="The stripper lives in bin/check-docs-symbol-refs, under the bin/check- prefix.")
    counts, _ = _main(capsys, tmp_path)
    assert counts["prefire-findable"] == "0"
    assert counts["not-findable"] == "1"
    assert not replay.path_matches(["bin/check-docs-symbol-refs"], "bin/check-docs")
    two = replay.reason_paths("Both bin/check-a and .github/workflows/ci.yml are gate-owned.")
    assert replay.path_matches(two, "bin/check-a")
    assert replay.path_matches(two, ".github/workflows/ci.yml")


def test_replay_unresolved_when_ambiguous(tmp_path, capsys):
    _run(tmp_path, "two-1", declines=["11", "22"],
         actions=[{"action": "pr_reply_thread", "comment_id": 11, "body": "held"}],
         reason="The fix lives in bin/check-foo.", agent_a=[{"path": "bin/check-foo", "line": 1, "body": "b"}])
    counts, out = _main(capsys, tmp_path)
    assert counts["gate-path declines"] == "2"
    assert counts["unresolved"] == "2"
    assert counts["prefire-findable"] == "0"
    assert replay.APPROXIMATION in out
