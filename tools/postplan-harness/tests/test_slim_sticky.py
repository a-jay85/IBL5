"""The sticky comment with a slim reviewer record: layout, escaping, and the shell readers.

Three shell programs read the sticky: `skip-review.sh`, `bin/digest-dm-build` and the
`held-prs.sh` banner reader that `bin/pr-triage --card` uses. Each test here composes a real
sticky with `fidelity.compose_sticky(..., slim=...)` and runs the unchanged reader on it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sticky_shapes
from harness import fidelity, slim_review

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
HELD_PRS = os.path.join(ROOT, "bin", "lib", "held-prs.sh")
SKIP_REVIEW = os.path.join(ROOT, ".claude", "review-shared", "scripts", "skip-review.sh")
DIGEST_DM_BUILD = os.path.join(ROOT, "bin", "digest-dm-build")
MARKER = "<!-- pr-ready-verdict -->"


def _slim(important=(), nits=(), degraded=""):
    return {"verdict": "NOT READY" if (important or degraded) else "READY",
            "important": list(important), "nits": list(nits), "degraded": degraded}


def _terminal(fid):
    """The runner writes the plan-fidelity verdict on the terminal line; slim has its own line."""
    return fidelity.sticky_terminal(fid)


def _sticky(tmp_path, slim, tree=sticky_shapes.TREE):
    os.makedirs(str(tmp_path), exist_ok=True)
    inputs = sticky_shapes.pr3267_inputs(tmp_path, v1="READY", v2=None)
    fid = inputs["fid"]
    fid["reviewed_tree"] = tree
    fid["selected"] = "READY"
    decision = types.SimpleNamespace(armed=not (slim["important"] or slim["degraded"]),
                                     holds=[])
    return fidelity.compose_sticky(
        inputs["rebase_line"], inputs["ci_line"], fid, decision, inputs["digest"],
        fidelity.findings_excerpt(fid["verdict_path"], True), _terminal(fid),
        diff_id=fid["diff_id"], plan_hash=fid["plan_hash"],
        posted_at=inputs["posted_at"], slim=slim)


def test_sticky_nits_in_details(tmp_path):
    slim = _slim(important=["`a.php:3` SQL built by concat"],
                 nits=["`b.md:1` typo", "`c.md:2` wording"])
    body = _sticky(tmp_path, slim)
    lines = body.splitlines()
    assert "<details><summary>Nits (2)" in body
    nits_at = next(i for i, ln in enumerate(lines)
                   if ln.startswith("<details><summary>Nits (2)"))
    close_at = lines.index("</details>", nits_at)
    assert "- `b.md:1` typo" in lines[nits_at:close_at]
    assert "- `c.md:2` wording" in lines[nits_at:close_at]
    important_at = lines.index("- `a.php:3` SQL built by concat")
    digest_at = lines.index("### Merge digest")
    assert important_at < digest_at
    assert nits_at < digest_at
    assert "**Important findings (1):**" in lines
    # The hold line rides in the audit trail and reports the count.
    assert slim_review.hold_line(slim) in lines
    assert lines[-1] == MARKER


def test_sticky_escapes_marker_and_collapses_lines(tmp_path):
    slim = _slim(important=[f"`x.py:1` writes {MARKER}\ninto the\nbody"],
                 nits=[f"nit with {MARKER} too"])
    body = _sticky(tmp_path, slim)
    lines = body.splitlines()
    assert body.count(MARKER) == 1, "a finding must never repeat the sticky marker"
    assert lines[-1] == MARKER
    hit = [ln for ln in lines if ln.startswith("- `x.py:1` writes")]
    assert len(hit) == 1, "a multi-line finding collapses to one bullet line"
    assert "into the body" in hit[0]
    assert "<!--" not in hit[0] and "pr-ready-verdict (quoted)" in hit[0]
    # No stray line starts with the finding's continuation text.
    assert "into the" not in lines and "body" not in lines


def _skip_review(tmp_path, body):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "pr-branch", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@e", "-c", "user.name=T",
                    "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    tree = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"],
                          capture_output=True, text=True, check=True).stdout.strip()
    body = body(tree)
    fixture = tmp_path / "gh.json"
    fixture.write_text(json.dumps({"comments": [{
        "body": body, "author": {"login": "a-jay85"}, "authorAssociation": "OWNER",
        "createdAt": "2026-12-06T00:00:00Z"}], "headRefName": "pr-branch"}))
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    shim = shim_dir / "gh"
    shim.write_text('#!/usr/bin/env bash\n[ "${1:-}" = api ] && exit 1\n'
                    'cat "$GH_FIXTURE"\n')
    shim.chmod(0o755)
    env = dict(os.environ, GH_FIXTURE=str(fixture),
               PATH=f"{shim_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    proc = subprocess.run(["bash", SKIP_REVIEW, "9999", ""], cwd=str(repo), env=env,
                          capture_output=True, text=True)
    out = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return out[-1] if out else "", tree


def test_skip_review_reads_slim_sticky(tmp_path):
    ready = _slim(nits=["`b.md:1` typo"])
    last, tree = _skip_review(tmp_path / "ready",
                              lambda t: _sticky(tmp_path / "ready", ready, tree=t))
    assert last == f"SKIP-REVIEW {tree}", last

    held = _slim(important=["`a.php:3` SQL built by concat"])
    last, _tree = _skip_review(tmp_path / "held",
                               lambda t: _sticky(tmp_path / "held", held, tree=t))
    assert last == "RUN-REVIEW verdict-not-ready", last


def test_digest_dm_build_reads_slim_sticky(tmp_path):
    slim = _slim(important=["`a.php:3` IMPORTANT-TEXT-HERE"], nits=["`b.md:1` NIT-TEXT-HERE"])
    body = _sticky(tmp_path, slim)
    src = subprocess.run(["sed", "-n", "/^_digest_labels() {/,/^}/p", DIGEST_DM_BUILD],
                         capture_output=True, text=True, check=True).stdout
    assert src.count("_digest_labels() {") == 1
    proc = subprocess.run(["bash", "-c", src + "\n_digest_labels"], input=body,
                          capture_output=True, text=True, check=True)
    recs = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    labels = [r.split("\t", 1)[0] for r in recs]
    assert labels == ["What changed", "Why", "Watch", "Touches", "Machine-authored fixes"]
    values = dict(r.split("\t", 1) for r in recs)
    assert values["Machine-authored fixes"] == "none"
    for rec in recs:
        assert "NIT-TEXT-HERE" not in rec and "IMPORTANT-TEXT-HERE" not in rec, rec

    built = subprocess.run([DIGEST_DM_BUILD, "--pr-number", "1", "--title", "t",
                            "--url", "https://example.invalid/1"], input=body,
                           capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    assert "a thing" in built.stdout and "No merge digest for this PR" not in built.stdout
    assert "NIT-TEXT-HERE" not in built.stdout


def _banner(body):
    return subprocess.run(
        ["bash", "-c", 'source "$1"; hp_verdict_banner "$2"', "_", HELD_PRS, body],
        capture_output=True, text=True, check=True).stdout.strip()


def test_held_banner_on_important(tmp_path):
    held = _sticky(tmp_path / "h", _slim(important=["`a.php:3` SQL built by concat"]))
    assert "· auto-merge held" in held
    banner = _banner(held)
    assert "· auto-merge held" in banner and "armed" not in banner
    assert "NOT READY" in banner
    # pr-triage --card prints hp_verdict_banner's line with the bold stars stripped.
    with open(os.path.join(ROOT, "bin", "pr-triage"), encoding="utf-8") as fh:
        triage = fh.read()
    assert 'banner="$(hp_verdict_banner "$sticky")"' in triage
    assert "· auto-merge held" in banner.replace("*", "")

    degraded = _sticky(tmp_path / "d", _slim(degraded="seat error: timeout"))
    assert "· auto-merge held" in _banner(degraded)
    assert "review did not complete" in degraded

    ready = _sticky(tmp_path / "r", _slim(nits=["`b.md:1` typo"]))
    assert "· auto-merge armed" in _banner(ready)


# Moved from test_fidelity_carryforward.py when Phase 9 deleted it.
def test_sticky_marker_constants_agree():
    from harness.adapters import ghad
    assert ghad.PR_STICKY_MARKER == fidelity.STICKY_MARKER


def test_slim_sticky_records_reviewed_tree_and_holds():
    # The runner's post-ADR-0328 shape: anchors from the slim block, no digest rows,
    # the slim terminal word. text-hold-recheck and pr-cycle read these audit lines.
    from harness.state import ConditionResult
    tree = "a" * 40
    diff_id = "b" * 40
    fid = {"reviewed_tree": tree, "diff_id": diff_id, "own_id": "", "plan_hash": "c" * 64}
    decision = types.SimpleNamespace(
        armed=False, holds=[ConditionResult(8, "unresolved-findings", True, "1 thread")])
    slim = _slim(nits=["`b.md:1` typo"])
    body = fidelity.compose_sticky(
        "", "", fid, decision, [], "", "READY",
        diff_id=fid["diff_id"], plan_hash=fid["plan_hash"], own_id=fid["own_id"], slim=slim)
    lines = body.splitlines()
    assert f"**Reviewed tree:** {tree}" in lines
    assert "**Reviewed tree:** unrecorded" not in lines
    assert fidelity.machine_hold_record(decision.holds, diff_id) in lines
    assert slim_review.hold_line(slim) in lines
    assert "### Merge digest" not in body
    assert "· auto-merge armed" in lines[0]
    assert lines[-1] == MARKER


_GOOD_DIGEST = {"rows": ["**What changed:** The seat writes a digest.",
                         "**Why:** One merge message.",
                         "**Watch:** Nothing beyond the required checks."],
                "degraded": ""}


def _with_digest(slim, digest=_GOOD_DIGEST, touches=("M a.py",)):
    rec = dict(slim)
    if digest is not None:
        rec["digest"] = digest
    if touches is not None:
        rec["touches"] = list(touches)
    return rec


def test_slim_digest_rows_touches():
    lbl = fidelity.LABELS[3]
    rows = fidelity.slim_digest_rows(_with_digest(_slim(), touches=["M a", "A b", "D c"]),
                                     {}, {})
    assert rows[3] == f"{lbl} `M a`, `A b`, `D c`"
    ten = [f"M f{i}" for i in range(10)]
    rows = fidelity.slim_digest_rows(_with_digest(_slim(), touches=ten), {}, {})
    assert rows[3] == lbl + " " + ", ".join(f"`M f{i}`" for i in range(8)) + " and 2 more"
    eight = [f"M f{i}" for i in range(8)]
    rows = fidelity.slim_digest_rows(_with_digest(_slim(), touches=eight), {}, {})
    assert "more" not in rows[3]
    rows = fidelity.slim_digest_rows(_with_digest(_slim(), touches=[]), {}, {})
    assert rows[3] == f"{lbl} no file paths in the reviewed diff"
    rows = fidelity.slim_digest_rows(_with_digest(_slim(), touches=None), {}, {})
    assert rows[3] == f"{lbl} unavailable — the reviewed diff was not recorded"


def test_slim_digest_rows_fixes():
    lbl = fidelity.LABELS[4]
    rec = _with_digest(_slim())
    assert fidelity.slim_digest_rows(rec, {}, {})[4] == (
        f"{lbl} none from the local-gate fixer or the Phase 5.0 conformance fixer")
    assert fidelity.slim_digest_rows(rec, {}, {"sha": "a" * 40})[4] == (
        f"{lbl} Phase 5.0 conformance fixer, commit aaaaaaaaaaaa")
    shipped = {"status": "fixed", "retry": "passed"}
    assert fidelity.slim_digest_rows(rec, shipped, {})[4] == (
        f"{lbl} local-gate fixer (fixed, retry passed)")
    assert fidelity.slim_digest_rows(rec, shipped, {"sha": "b" * 40})[4] == (
        f"{lbl} local-gate fixer (fixed, retry passed); "
        "Phase 5.0 conformance fixer, commit bbbbbbbbbbbb")
    none = f"{lbl} none from the local-gate fixer or the Phase 5.0 conformance fixer"
    for unshipped in ({"status": "no-change"}, {"status": "fixer-error"},
                      {"status": "guard-rejected"}, {"status": "fixed", "retry": "denied"}):
        assert fidelity.slim_digest_rows(rec, unshipped, {})[4] == none, unshipped


def test_slim_digest_rows_degraded_seat():
    rows = fidelity.slim_digest_rows(
        _with_digest(_slim(degraded="seat error: Timeout"), digest=None), {}, {})
    assert len(rows) == 5
    assert rows[:3] == [f"{lbl} unavailable — seat error: Timeout"
                        for lbl in fidelity.LABELS[:3]]
    rows = fidelity.slim_digest_rows(
        _with_digest(_slim(), digest={"rows": [], "degraded": "missing **Watch:**"}), {}, {})
    assert rows[:3] == [f"{lbl} unavailable — missing **Watch:**"
                        for lbl in fidelity.LABELS[:3]]
    rows = fidelity.slim_digest_rows(
        _with_digest(_slim(degraded="post-review delta failed (X)")), {}, {})
    assert rows[:3] == _GOOD_DIGEST["rows"]


def test_slim_digest_rows_no_record():
    assert fidelity.slim_digest_rows(None, {}, {}) == []
    assert fidelity.slim_digest_rows({}, {}, {}) == []


def _digest_sticky(slim):
    fid = {"reviewed_tree": "a" * 40, "diff_id": "b" * 40, "own_id": "", "plan_hash": "c" * 64}
    decision = types.SimpleNamespace(armed=False, holds=[])
    return fidelity.compose_sticky(
        "", "", fid, decision, fidelity.slim_digest_rows(slim, {}, {}), "", "NOT READY",
        diff_id=fid["diff_id"], plan_hash=fid["plan_hash"], own_id=fid["own_id"], slim=slim)


def test_sticky_merge_digest_shape():
    slim = _with_digest(_slim(important=["`a.php:3` FINDING-TEXT-HERE"]))
    body = _digest_sticky(slim)
    lines = body.splitlines()
    assert lines.count("### Merge digest") == 1
    head = lines.index("### Merge digest")
    label_at = [next(i for i, ln in enumerate(lines) if ln.startswith(lbl))
                for lbl in fidelity.LABELS]
    assert head < label_at[0] and label_at == sorted(label_at)
    for i in label_at:
        assert lines[i] == lines[i].lstrip()
    rule = lines.index("---")
    audit = lines.index("<details><summary>Audit trail</summary>")
    assert label_at[4] < rule < audit
    assert all(not ln.strip() for ln in lines[label_at[4] + 1:rule])
    finding = next(i for i, ln in enumerate(lines) if "FINDING-TEXT-HERE" in ln)
    assert finding < head
    assert [ln for ln in lines if ln.strip()][-1] == MARKER
    plain = _digest_sticky({k: v for k, v in slim.items() if k not in ("digest", "touches")})
    assert _banner(body).split(" — ")[0] == _banner(plain).split(" — ")[0]
    assert slim_review.hold_line(slim) in lines

    garbage = _with_digest(slim, digest={"rows": [], "degraded":
                                         "unterminated MERGE DIGEST block"})
    gbody = _digest_sticky(garbage)
    assert gbody.splitlines()[0] == lines[0]
    assert slim_review.hold_line(garbage) in gbody.splitlines()
    assert slim_review.hold_line(garbage) == slim_review.hold_line(slim)
    assert "unavailable — unterminated MERGE DIGEST block" in gbody


def test_patch_id_blank_for_empty_diff():
    assert fidelity.diff_patch_id("") == ""
    assert fidelity.diff_patch_id("\n") == ""
    assert fidelity.diff_patch_id("not a diff\n") == ""
