"""The keep/remove/hold classifier for `[unplanned-scope]` fidelity findings."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from harness import adr_draft, cifix, conformance_fix, fidelity, prosefix, unplanned_scope as us

GRID = "ibl5/design/components/negotiate.css"
TAGGED = f"- [BLOCKING] [unplanned-scope] Remove or plan the button grid in {GRID}."
FEAT = "feat: confine quick offer presets to three in a row"


def _classify(text=TAGGED, *, changed=(GRID,), subjects=None, preserve=(), removed=()):
    return us.classify(
        text,
        changed_paths=changed,
        subjects_by_path=subjects if subjects is not None else {},
        must_preserve=preserve,
        removed_guard_paths=removed,
    )


def _git(path, *args):
    return subprocess.run(["git", *args], cwd=str(path), check=True,
                          capture_output=True, text=True).stdout.strip()


def _repo_with_subjects(path, rel, subjects):
    """A throwaway repo with one base commit, then one commit per subject touching `rel`."""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "master")
    _git(path, "config", "user.email", "t@example.com")
    _git(path, "config", "user.name", "T")
    (path / "README").write_text("base\n", encoding="utf-8")
    _git(path, "add", "README")
    _git(path, "commit", "-q", "-m", "base")
    base = _git(path, "rev-parse", "HEAD")
    target = path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    for i, subject in enumerate(subjects):
        target.write_text(f"{i}\n", encoding="utf-8")
        _git(path, "add", rel)
        _git(path, "commit", "-q", "-m", subject)
    return base


def test_untagged_check3_finding_is_not_unplanned():
    assert not us.is_unplanned_scope("- [BLOCKING] Scope creep: unplanned grid in negotiate.css")
    assert not us.is_unplanned_scope("- [BLOCKING] [unplanned-scopes] x")
    assert not us.is_unplanned_scope("- [BLOCKING] x [unplanned-scope]")
    assert us.is_unplanned_scope("- [BLOCKING] [unplanned-scope] x")
    assert us.is_unplanned_scope("- [NOTE] [unplanned-scope] x")


def test_machine_subjects_match_harness_constants():
    samples = [
        fidelity.REMEDIATION_COMMIT_MSG,
        cifix.CI_FIX_COMMIT_MSG.format(n=2),
        conformance_fix.COMMIT_MSG,
        prosefix.PROSE_FIX_COMMIT_MSG,
        adr_draft.ADR_COMMIT_MSG.format(number="0210", slug="x"),
        us.VR_BASELINE_SUBJECT,
    ]
    for subject in samples:
        assert us.is_machine_commit(subject), subject


def test_user_subjects_are_not_machine():
    assert not us.is_machine_commit(FEAT)
    assert not us.is_machine_commit("chore: address review comments")
    assert not us.is_machine_commit("chore: address Phase 5.5 plan-fidelity findings (manual)")


def test_classify_remove_when_only_machine_commits():
    assert _classify(subjects={GRID: [fidelity.REMEDIATION_COMMIT_MSG]}) == "remove"


def test_classify_keep_when_user_commit_touched_path():
    subjects = {GRID: ["chore: address Phase 5.5 plan-fidelity findings", FEAT]}
    assert _classify(subjects=subjects) == "keep"


def test_classify_keep_when_no_path_cited():
    text = "- [BLOCKING] [unplanned-scope] Remove the button grid."
    assert _classify(text, subjects={GRID: [fidelity.REMEDIATION_COMMIT_MSG]}) == "keep"


def test_classify_keep_when_history_empty():
    assert _classify(subjects={GRID: []}) == "keep"
    assert _classify(subjects={}) == "keep"


def test_classify_keep_when_one_of_two_cited_paths_has_a_user_commit():
    other = "ibl5/classes/Other.php"
    text = f"- [BLOCKING] [unplanned-scope] Remove {GRID} and {other}."
    subjects = {GRID: [fidelity.REMEDIATION_COMMIT_MSG], other: [FEAT]}
    assert _classify(text, changed=(GRID, other), subjects=subjects) == "keep"


def test_classify_hold_on_must_preserve_conflict():
    subjects = {GRID: [fidelity.REMEDIATION_COMMIT_MSG]}
    assert _classify(subjects=subjects, preserve=(GRID,), removed=(GRID,)) == "hold"


def test_classify_no_hold_for_removed_guard_outside_must_preserve():
    assert _classify(subjects={GRID: [FEAT]}, removed=(GRID,)) == "keep"


def test_classify_no_hold_for_must_preserve_path_with_no_removed_guard():
    assert _classify(subjects={GRID: [FEAT]}, preserve=(GRID,)) == "keep"


def test_classify_untagged_returns_none():
    assert _classify("- [BLOCKING] Rename the helper.") is None


def test_must_preserve_paths_parses_section():
    plan = (
        "# Plan\n\n"
        "## Must preserve\n\n"
        "- `a/b.py` keeps its guard.\n"
        "- `c/d.md` the sentence `not this one` stays.\n\n"
        "### Intended removals\n\n"
        "- `e/f.py` goes away.\n\n"
        "## Critical Files\n\n"
        "- `g/h.py`\n"
    )
    assert us.must_preserve_paths(plan) == {"a/b.py", "c/d.md"}
    assert us.must_preserve_paths("## Must preserve notes\n\n- `a/b.py`\n") == set()
    assert us.must_preserve_paths("# Plan with no such section\n") == set()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_commit_subjects_for_real_git(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/a.txt", ["first subject", "second subject"])

    got = us.commit_subjects_for(str(repo), base, ["src/a.txt", "src/untouched.txt"])
    assert got == {"src/a.txt": ["second subject", "first subject"], "src/untouched.txt": []}

    assert us.commit_subjects_for(str(repo), "0" * 39 + "1", ["src/a.txt"]) == {"src/a.txt": []}


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_subjects_for_follows_a_rename_on_the_branch(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/old.txt", ["user wrote this"])
    (repo / "src" / "old.txt").write_text("".join(f"line {i}\n" for i in range(40)), encoding="utf-8")
    _git(repo, "add", "src/old.txt")
    _git(repo, "commit", "-m", "user grew this")
    _git(repo, "mv", "src/old.txt", "src/new.txt")
    _git(repo, "commit", "-m", "fix: machine rename")

    assert us._subjects_for(str(repo), base, "src/new.txt") == [
        "fix: machine rename", "user grew this", "user wrote this"]


MACHINE = fidelity.REMEDIATION_COMMIT_MSG
NEEDS_GIT = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _lines(tag, n=30):
    return "".join(f"{tag} line {i}\n" for i in range(n))


def _commit_file(repo, rel, text, subject):
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    _git(repo, "add", rel)
    _git(repo, "commit", "-q", "-m", subject)


def _rename_rewrite(repo, old, new, subject, also=None):
    """One commit that moves `old` to `new` and replaces every line, so git sees add plus delete."""
    (repo / new).parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "mv", old, new)
    (repo / new).write_text(_lines(f"rewrite {new}"), encoding="utf-8")
    _git(repo, "add", new)
    if also:
        (repo / also).write_text(_lines(f"edit {also}"), encoding="utf-8")
        _git(repo, "add", also)
    _git(repo, "commit", "-q", "-m", subject)


def _tagged(path):
    return f"- [BLOCKING] [unplanned-scope] Remove or plan {path}."


def _two_hop_chain(repo):
    base = _repo_with_subjects(repo, "src/a.css", [])
    _commit_file(repo, "src/a.css", _lines("user"), FEAT)
    _rename_rewrite(repo, "src/a.css", "src/b.css", MACHINE)
    _rename_rewrite(repo, "src/b.css", "src/c.css", MACHINE)
    return base


@NEEDS_GIT
def test_commit_subjects_for_folds_history_across_rename_and_rewrite(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/old.css", [])
    _commit_file(repo, "src/old.css", _lines("user"), FEAT)
    _rename_rewrite(repo, "src/old.css", "src/new.css", MACHINE)

    # git alone loses the user commit: this is the backlog#1789 premise.
    assert us._subjects_for(str(repo), base, "src/new.css") == [MACHINE]
    subjects = us.commit_subjects_for(str(repo), base, ["src/new.css"])
    assert subjects == {"src/new.css": [MACHINE, FEAT]}
    assert _classify(_tagged("src/new.css"), changed=("src/new.css",), subjects=subjects) == "keep"


@NEEDS_GIT
def test_rename_rewrite_of_machine_file_stays_remove_when_commit_also_edits_user_file(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/user.txt", [FEAT])
    _commit_file(repo, "src/a.css", _lines("machine"), MACHINE)
    _rename_rewrite(repo, "src/a.css", "src/b.css", MACHINE, also="src/user.txt")

    subjects = us.commit_subjects_for(str(repo), base, ["src/b.css"])
    assert subjects == {"src/b.css": [MACHINE]}
    assert _classify(_tagged("src/b.css"), changed=("src/b.css",), subjects=subjects) == "remove"


@NEEDS_GIT
def test_commit_subjects_for_folds_a_two_hop_chain(tmp_path):
    repo = tmp_path / "repo"
    base = _two_hop_chain(repo)
    assert us.commit_subjects_for(str(repo), base, ["src/c.css"]) == {"src/c.css": [MACHINE, FEAT]}


@NEEDS_GIT
def test_chain_past_max_depth_maps_to_empty(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    base = _two_hop_chain(repo)
    monkeypatch.setattr(us, "_MAX_INHERIT_DEPTH", 1)
    subjects = us.commit_subjects_for(str(repo), base, ["src/c.css"])
    assert subjects == {"src/c.css": []}
    assert _classify(_tagged("src/c.css"), changed=("src/c.css",), subjects=subjects) == "keep"


@NEEDS_GIT
def test_failed_fold_lookup_maps_to_empty(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/old.css", [])
    _commit_file(repo, "src/old.css", _lines("user"), MACHINE)
    _rename_rewrite(repo, "src/old.css", "src/new.css", MACHINE)
    real = us._git_out
    monkeypatch.setattr(us, "_git_out",
                        lambda wt, *args: None if args[0] == "diff-tree" else real(wt, *args))
    subjects = us.commit_subjects_for(str(repo), base, ["src/new.css"])
    assert subjects == {"src/new.css": []}
    assert _classify(_tagged("src/new.css"), changed=("src/new.css",), subjects=subjects) == "keep"


@NEEDS_GIT
def test_fold_reads_a_deleted_path_with_spaces(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/old name.css", [])
    _commit_file(repo, "src/old name.css", _lines("user"), FEAT)
    _rename_rewrite(repo, "src/old name.css", "src/new.css", MACHINE)
    assert us.commit_subjects_for(str(repo), base, ["src/new.css"]) == {"src/new.css": [MACHINE, FEAT]}


@NEEDS_GIT
def test_pure_rename_subjects_are_not_duplicated(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, "src/old.txt", ["user wrote this"])
    (repo / "src" / "old.txt").write_text(_lines("user"), encoding="utf-8")
    _git(repo, "add", "src/old.txt")
    _git(repo, "commit", "-q", "-m", "user grew this")
    _git(repo, "mv", "src/old.txt", "src/new.txt")
    _git(repo, "commit", "-q", "-m", "fix: machine rename")
    want = ["fix: machine rename", "user grew this", "user wrote this"]
    assert us._subjects_for(str(repo), base, "src/new.txt") == want
    assert us.commit_subjects_for(str(repo), base, ["src/new.txt"]) == {"src/new.txt": want}


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_non_utf8_commit_subject_maps_to_empty_and_keeps(tmp_path):
    repo = tmp_path / "repo"
    base = _repo_with_subjects(repo, GRID, [])
    target = repo / GRID
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("grid\n", encoding="utf-8")
    _git(repo, "add", GRID)
    # `git commit` rewrites a Latin-1 message to UTF-8, so write the commit object directly.
    identity = b"T <t@example.com> 1700000000 +0000"
    raw = (b"tree " + _git(repo, "write-tree").encode() + b"\n"
           b"parent " + base.encode() + b"\n"
           b"author " + identity + b"\ncommitter " + identity + b"\n\ncaf\xe9 grid\n")
    made = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"],
                          cwd=str(repo), input=raw, check=True, capture_output=True)
    _git(repo, "update-ref", "HEAD", made.stdout.decode().strip())

    assert us._subjects_for(str(repo), base, GRID) == []
    subjects = us.commit_subjects_for(str(repo), base, [GRID])
    assert subjects == {GRID: []}
    assert _classify(subjects=subjects) == "keep"


def _cli_fixture(tmp_path):
    """A repo with a user commit on one path and a fixer commit on another, plus inputs."""
    repo = tmp_path / "repo"
    user_path, fix_path = "src/user.css", "src/fixer.css"
    base = _repo_with_subjects(repo, user_path, [FEAT])
    (repo / fix_path).write_text("fix\n", encoding="utf-8")
    _git(repo, "add", fix_path)
    _git(repo, "commit", "-q", "-m", fidelity.REMEDIATION_COMMIT_MSG)
    verdict = tmp_path / "verdict.md"
    verdict.write_text(
        "## FINDINGS\n"
        f"- [BLOCKING] [unplanned-scope] Remove the grid in {user_path}. Next action: go.\n"
        f"- [BLOCKING] [unplanned-scope] Remove the helper in {fix_path}.\n"
        "- [BLOCKING] Rename the helper.\n"
        "\nNOT READY\n", encoding="utf-8")
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n\n## Must preserve\n\n## Critical Files\n", encoding="utf-8")
    # The detector is bin/lib/deleted-guards under --worktree; a temp repo has none.
    guards = repo / "bin" / "lib" / "deleted-guards"
    guards.parent.mkdir(parents=True)
    guards.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    guards.chmod(0o755)
    args = ["--verdict", str(verdict), "--plan", str(plan), "--base", base,
            "--worktree", str(repo)]
    return args, user_path, fix_path


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_cli_prints_branch_lines(tmp_path, capsys):
    args, user_path, fix_path = _cli_fixture(tmp_path)
    assert us.main(args) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"KEEP\tRemove the grid in {user_path}\t{user_path}",
        f"REMOVE\tRemove the helper in {fix_path}.\t{fix_path}",
    ]


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_cli_render_block(tmp_path, capsys):
    args, user_path, fix_path = _cli_fixture(tmp_path)
    assert us.main([*args, "--render-block"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("<!-- kept-unplanned:begin -->\n")
    assert user_path in out
    assert fix_path not in out


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_cli_tagged_note_items_count(tmp_path, capsys):
    args, user_path, _ = _cli_fixture(tmp_path)
    verdict = args[args.index("--verdict") + 1]
    with open(verdict, "w", encoding="utf-8") as fh:
        fh.write(f"## FINDINGS\n- [NOTE] [unplanned-scope] Doc bump in {user_path}.\n\nREADY\n")
    assert us.main(args) == 0
    assert capsys.readouterr().out == f"KEEP\tDoc bump in {user_path}.\t{user_path}\n"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_cli_bad_base_exits_3(tmp_path, capsys):
    args, _, _ = _cli_fixture(tmp_path)
    args[args.index("--base") + 1] = "0" * 39 + "1"
    assert us.main(args) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "unplanned_scope: git diff" in captured.err


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_cli_detector_failure_exits_3(tmp_path, capsys):
    args, _, _ = _cli_fixture(tmp_path)
    repo = args[args.index("--worktree") + 1]
    guards = f"{repo}/bin/lib/deleted-guards"
    with open(guards, "w", encoding="utf-8") as fh:
        fh.write("#!/usr/bin/env bash\nexit 2\n")
    assert us.main(args) == 3
    assert capsys.readouterr().out == ""


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_cli_non_utf8_diff_exits_3_without_traceback(tmp_path):
    args, _, _ = _cli_fixture(tmp_path)
    repo = Path(args[args.index("--worktree") + 1])
    (repo / "latin1.txt").write_bytes(b"caf\xe9\n")
    _git(repo, "add", "latin1.txt")
    _git(repo, "commit", "-q", "-m", "add a Latin-1 file")

    proc = subprocess.run(
        [sys.executable, "-m", "harness.unplanned_scope", *args],
        cwd=str(Path(us.__file__).resolve().parents[1]),
        env={**os.environ, "PYTHONUTF8": "1"},
        capture_output=True, text=True, timeout=60,
    )

    assert proc.returncode == 3
    assert "Traceback" not in proc.stderr
    assert "unplanned_scope: git diff" in proc.stderr
    assert proc.stdout == ""


def test_cli_missing_verdict_exits_2(tmp_path, capsys):
    plan = tmp_path / "plan.md"
    plan.write_text("# Plan\n", encoding="utf-8")
    code = us.main(["--verdict", str(tmp_path / "gone.md"), "--plan", str(plan),
                    "--base", "HEAD", "--worktree", str(tmp_path)])
    assert code == 2
    assert capsys.readouterr().out == ""


def test_cli_usage_error_exits_2(capsys):
    with pytest.raises(SystemExit) as caught:
        us.main(["--verdict", "x"])
    assert caught.value.code == 2


P2105 = "tools/postplan-harness/harness/unplanned_scope.py"
PNG2105 = "ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots/home.png"


def test_cited_paths_names_short_name_and_path_forms():
    for form in ("unplanned_scope.py", f"./{P2105}", f"b/{P2105}", f"/Users/x/wt/{P2105}"):
        text = f"- [BLOCKING] [unplanned-scope] Edits {form} beyond the plan."
        assert us.cited_paths(text, [P2105, "bin/other"]) == [P2105], form


def test_cited_paths_keeps_changed_paths_order():
    text = "- [NOTE] [unplanned-scope] Touches `alpha.sh` and `zeta.sh`."
    assert us.cited_paths(text, ["bin/zeta.sh", "bin/alpha.sh"]) == ["bin/zeta.sh", "bin/alpha.sh"]


def test_cited_paths_ambiguous_name_cites_neither():
    text = "- [NOTE] [unplanned-scope] Touches `x.py` and c/y.py."
    assert us.cited_paths(text, ["a/x.py", "b/x.py", "c/y.py"]) == ["c/y.py"]


def test_cited_paths_prose_word_cites_nothing():
    text = "- [BLOCKING] [unplanned-scope] None of these run steps changed checks 3 and 4."
    assert us.cited_paths(text, ["bin/run", "bin/checks"]) == []


def test_finding_cited_still_none_on_ambiguous_name():
    text = "Touches `x.py` and c/y.py."
    assert us._finding_cited(text, ["a/x.py", "b/x.py", "c/y.py"]) is None
    assert us._finding_cited("Touches c/y.py.", ["a/x.py", "c/y.py"]) == frozenset({"c/y.py"})


def test_kept_block_and_approval_stay_literal():
    other = "ibl5/classes/Foo.php"
    changed = [P2105, other]
    text = f"- [BLOCKING] [unplanned-scope] Edits {other} and unplanned_scope.py."
    block = us.render_kept_block([{"hold": "12", "text": text}], {"changed_paths": changed})
    line = next(ln for ln in block.splitlines() if ln.startswith("- "))
    assert line.endswith(f"(`{other}`)")
    approval = us.OwnerApproval(words="ship it", kept_span=line, created_at="2026-11-30T00:00:00Z")
    assert not us.approval_covers(text, approval, changed)
    assert us._same_change_key("- [BLOCKING] [unplanned-scope] Edits unplanned_scope.py.", changed) is None


def _ctx2105(changed, subjects, preserved=(), removed=()):
    return {"changed_paths": changed, "subjects_by_path": subjects,
            "must_preserve": set(preserved), "removed_guard_paths": set(removed)}


def test_classify_short_name_machine_only_stays_keep():
    text = "- [BLOCKING] [unplanned-scope] Regenerated home.png outside the plan."
    ctx = _ctx2105([PNG2105, "bin/other"], {PNG2105: [us.VR_BASELINE_SUBJECT]})
    assert us.cited_paths(text, ctx["changed_paths"]) == [PNG2105]
    assert us.classify(text, **ctx) == "keep"


def test_classify_short_name_user_commit_blocks_remove():
    foo = "ibl5/classes/Foo.php"
    text = f"- [BLOCKING] [unplanned-scope] Regenerated {PNG2105} after editing Foo.php."
    ctx = _ctx2105([PNG2105, foo], {PNG2105: [us.VR_BASELINE_SUBJECT], foo: ["feat: add foo"]})
    assert us.classify(text, **ctx) == "hold"


def test_classify_ambiguous_name_never_removes():
    vr = [us.VR_BASELINE_SUBJECT]
    text = f"- [BLOCKING] [unplanned-scope] Regenerated {PNG2105} and x.png."
    ctx = _ctx2105([PNG2105, "a/x.png", "b/x.png"], {PNG2105: vr, "a/x.png": vr, "b/x.png": vr})
    assert us.classify(text, **ctx) == "hold"


def test_classify_ambiguous_candidate_preserved_holds():
    text = "- [BLOCKING] [unplanned-scope] Dropped the check in guard.sh."
    ctx = _ctx2105(["a/guard.sh", "b/guard.sh"],
                   {"a/guard.sh": ["fix: x"], "b/guard.sh": ["fix: y"]},
                   preserved={"a/guard.sh"}, removed={"a/guard.sh"})
    assert us.classify(text, **ctx) == "hold"


def test_classify_short_name_preserved_removed_holds():
    g = "bin/lib/guard.sh"
    text = "- [BLOCKING] [unplanned-scope] Dropped the check in guard.sh."
    ctx = _ctx2105([g, "bin/other"], {g: ["fix: x"]}, preserved={g}, removed={g})
    assert us.classify(text, **ctx) == "hold"


def test_classify_exact_machine_only_still_removes():
    text = f"- [BLOCKING] [unplanned-scope] Regenerated {PNG2105} outside the plan."
    ctx = _ctx2105([PNG2105, "bin/other"], {PNG2105: [us.VR_BASELINE_SUBJECT]})
    assert us.classify(text, **ctx) == "remove"
