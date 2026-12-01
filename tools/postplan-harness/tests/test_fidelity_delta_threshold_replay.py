"""The delta threshold replay (bench/fidelity_delta_threshold_replay.py).

Every fixture tree lives under tmp_path; CI never reads tools/postplan-harness/out/.
The script runs as a child process under -I, the way an operator runs it.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "bench" / "fidelity_delta_threshold_replay.py"
PLAN = "# Plan\n\n## Critical Files\n- `src/a.py`\n- `src/b.py`\n"
LOG = "[10:00:00] phase5.5 fidelity: "


def file_diff(path: str, n: int, tag: str) -> str:
    body = "".join(f"+{tag} {i}\n" for i in range(n))
    return (f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
            f"index 0000000..1111111\n--- /dev/null\n+++ b/{path}\n"
            f"@@ -0,0 +1,{n} @@\n{body}")


def make_run(root: Path, name: str, lines: list[str], a: int, b: int,
             tag: str = "y", path: str = "src/a.py") -> Path:
    d = root / name
    (d / "fidelity-packet").mkdir(parents=True)
    (d / "audit.log").write_text("".join(LOG + line + "\n" for line in lines))
    (d / "fidelity-packet" / "diff.patch").write_text(
        file_diff(path, a, tag) + file_diff("src/b.py", b, "b"))
    (d / "fidelity-packet" / "plan.md").write_text(PLAN)
    return d


def anchor_run(root: Path, slug: str, stamp: str, b: int,
               path: str = "src/a.py") -> Path:
    name = f"live-{slug}-{stamp}"
    return make_run(root, name, ["delta declined (no-record)",
                                 f"delta record: wrote anchor {name} (READY)"],
                    a=10, b=b, tag="x", path=path)


def standard_tree(root: Path) -> None:
    anchor_run(root, "grow", "20261101-100000-1", b=600)
    make_run(root, "live-grow-20261102-100000-2", ["delta declined (too-large)"], a=250, b=600)
    anchor_run(root, "small", "20261103-100000-3", b=300)
    make_run(root, "live-small-20261104-100000-4",
             ["review: delta (anchor live-small-20261103-100000-3, 1 file(s), "
              "50/350 lines, prior deltas 0)"], a=50, b=300)
    anchor_run(root, "ratio", "20261105-100000-5", b=100)
    make_run(root, "live-ratio-20261106-100000-6", ["delta declined (delta-ratio)"], a=160, b=100)


def run(out_dir: Path, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "--harness-root", str(ROOT),
                           "--out-dir", str(out_dir), *flags],
                          capture_output=True, text=True, timeout=120)


BASE = "replayed: 3 (size-declined 2, admitted 1)"
LATE = ["delta declined (too-large)"]


def lines(r):
    return r.stdout.splitlines()


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_replay_reproduces_logged_outcomes(tmp_path):
    standard_tree(tmp_path)
    r = run(tmp_path)
    assert r.returncode == 0, r.stderr
    for want in (BASE, "unreplayable: 0", "rule-drift: 0", "parity-break: 0"):
        assert want in lines(r)


def test_candidate_unlock_counts(tmp_path):
    standard_tree(tmp_path)
    r = run(tmp_path)
    for want in ("MAX_DELTA_LINES=250 unlock: 1 ['live-grow-20261102-100000-2']",
                 "MAX_DELTA_RATIO=0.6 unlock: 0",
                 "MAX_DELTA_RATIO=0.75 unlock: 1 ['live-ratio-20261106-100000-6']",
                 "MAX_DELTA_FILES=16 unlock: 0"):
        assert want in lines(r)


def test_parity_break_is_listed_and_exits_1(tmp_path):
    anchor_run(tmp_path, "liar", "20261101-100000-1", b=600)
    make_run(tmp_path, "live-liar-20261102-100000-2", LATE, a=20, b=600)
    r = run(tmp_path)
    assert r.returncode == 1
    assert "parity-break: 1 ['live-liar-20261102-100000-2']" in lines(r)
    for want in ("replayed: 1 (size-declined 1, admitted 0)",
                 "MAX_DELTA_LINES=1000 unlock: 0", "MAX_DELTA_FILES=16 unlock: 0"):
        assert want in lines(r)


def test_run_without_anchor_is_unreplayable(tmp_path):
    standard_tree(tmp_path)
    make_run(tmp_path, "live-orphan-20261107-100000-7", LATE, a=250, b=600)
    r = run(tmp_path)
    assert r.returncode == 0
    assert "unreplayable: 1 ['live-orphan-20261107-100000-7']" in lines(r)
    assert BASE in lines(r)


def test_until_drops_later_runs(tmp_path):
    standard_tree(tmp_path)
    make_run(tmp_path, "live-grow-20261201-100000-9", LATE, a=250, b=600)
    assert BASE in lines(run(tmp_path, "--until", "20261130-235959"))
    assert "replayed: 4 (size-declined 3, admitted 1)" in lines(run(tmp_path))


def test_malformed_until_is_rejected(tmp_path):
    standard_tree(tmp_path)
    r = run(tmp_path, "--until", "2026-11-30")
    assert r.returncode == 2 and "YYYYMMDD-HHMMSS" in r.stderr
    assert run(tmp_path, "--until=20261130").returncode == 2


def test_unknown_flag_is_rejected(tmp_path):
    standard_tree(tmp_path)
    r = run(tmp_path, "--lines", "300")
    assert r.returncode == 2 and "unrecognized arguments" in r.stderr


def test_missing_out_dir_exits_2(tmp_path):
    r = run(tmp_path / "absent")
    assert r.returncode == 2 and "no corpus:" in r.stderr and r.stdout == ""


def test_replay_writes_nothing(tmp_path):
    standard_tree(tmp_path)
    before = snapshot(tmp_path)
    r = run(tmp_path)
    assert r.returncode == 0 and snapshot(tmp_path) == before


def test_carry_forward_decline_line_is_not_a_case(tmp_path):
    standard_tree(tmp_path)
    make_run(tmp_path, "live-near-20261108-100000-8",
             ["review: full (carry-forward declined: too-large)"], a=250, b=600)
    r = run(tmp_path)
    assert BASE in lines(r) and "unreplayable: 0" in lines(r)


def test_gate_path_growth_is_rule_drift(tmp_path):
    anchor_run(tmp_path, "drift", "20261109-100000-10", b=600, path="bin/owner-approve")
    make_run(tmp_path, "live-drift-20261110-100000-11", LATE, a=250, b=600,
             path="bin/owner-approve")
    r = run(tmp_path)
    assert r.returncode == 0, r.stdout
    for want in ("replayed: 1 (size-declined 1, admitted 0)",
                 "rule-drift: 1 ['live-drift-20261110-100000-11']",
                 "parity-break: 0", "MAX_DELTA_LINES=1000 unlock: 0"):
        assert want in lines(r)


def _saved_id(run_dir: Path) -> str:
    diff = (run_dir / "fidelity-packet" / "diff.patch").read_text()
    out = subprocess.run(["git", "patch-id", "--verbatim"], input=diff,
                         capture_output=True, text=True, check=True).stdout
    return out.split()[0]


def _log_id(run_dir: Path, diff_id: str) -> None:
    with open(run_dir / "audit.log", "a") as fh:
        fh.write(f"{LOG}review: full (carry-forward declined: diff-changed) "
                 f"diff-id={diff_id} own-id=- own-arm=-\n")


def test_saved_diff_differing_from_logged_id_is_unreplayable(tmp_path):
    for who in ("current", "anchor"):
        root = tmp_path / who
        root.mkdir()
        anchor = anchor_run(root, "moved", "20261101-100000-1", b=600)
        cur = make_run(root, "live-moved-20261102-100000-2", LATE, a=20, b=600)
        _log_id(anchor if who == "anchor" else cur, "f" * 40)
        r = run(root)
        assert "unreplayable: 1 ['live-moved-20261102-100000-2']" in lines(r)
        assert "replayed: 0 (size-declined 0, admitted 0)" in lines(r)
        assert "parity-break: 0" in lines(r) and r.returncode == 0
        assert "MAX_DELTA_LINES=1000 unlock: 0" in lines(r)


def test_saved_diff_matching_logged_id_is_replayed(tmp_path):
    anchor = anchor_run(tmp_path, "same", "20261101-100000-1", b=600)
    cur = make_run(tmp_path, "live-same-20261102-100000-2", LATE, a=250, b=600)
    _log_id(anchor, _saved_id(anchor))
    _log_id(cur, _saved_id(cur))
    r = run(tmp_path)
    assert "replayed: 1 (size-declined 1, admitted 0)" in lines(r)
    assert "unreplayable: 0" in lines(r)
