import os
import re
import subprocess
import sys
import tempfile
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness.adapters.gitad as gitad
from harness.adapters.gitad import LiveGit
from harness.state import HarnessError


@pytest.fixture()
def repo():
    d = tempfile.mkdtemp(prefix="postplan-git-test-")
    def sh(*a):
        subprocess.run(["git", "-C", d, *a], check=True, capture_output=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    subprocess.run(["git", "init", "-b", "master", d], check=True, capture_output=True)
    subprocess.run(["git", "-C", d, "config", "user.email", "t@t"], check=True, capture_output=True)
    subprocess.run(["git", "-C", d, "config", "user.name", "t"], check=True, capture_output=True)
    open(os.path.join(d, "a.txt"), "w").write("base\n")
    sh("add", "-A"); sh("commit", "-m", "base")
    return d


def test_dirty_commit_and_changed_files(repo):
    g = LiveGit(repo)
    assert g.branch() == "master"
    assert not g.is_dirty()
    open(os.path.join(repo, "b.php"), "w").write("<?php\n")
    assert g.is_dirty()
    assert g.changed_files(base="HEAD") == ["b.php"]
    sha = g.commit_all("chore: add b")
    assert sha and not g.is_dirty()
    assert g.commit_all("noop") == ""      # nothing staged -> no empty commit


def _rename_repo(repo):
    """Feature branch where a.txt was `git mv`ed to c.txt and committed; rename
    detection is forced on so the test does not depend on the runner's git config."""
    def sh(*a):
        subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True)
    sh("config", "diff.renames", "true")
    sh("checkout", "-b", "feature")
    sh("mv", "a.txt", "c.txt")
    sh("commit", "-m", "rename a to c")
    return repo


def test_changed_files_lists_only_rename_target(repo):
    """Characterization (pre-impl): `changed_files` keeps git's rename-detected shape
    and lists only the NEW path. Phase 2 must not widen this list, because it feeds
    classify(), scope conformance and denied_gate_edits.

    Mutation caught: add `--no-renames` to `LiveGit.changed_files` and `a.txt`
    appears; the equality fails.
    """
    _rename_repo(repo)
    g = LiveGit(repo)
    assert g.changed_files(base="master") == ["c.txt"]


def test_conformance_files_includes_rename_source_and_target(repo):
    """Mutation caught: drop `--no-renames` from `conformance_files`."""
    _rename_repo(repo)
    g = LiveGit(repo)
    got = g.conformance_files(base="master")
    assert "a.txt" in got and "c.txt" in got
    assert set(g.changed_files(base="master")) <= set(got)


def test_conformance_files_counts_deleted_file(repo):
    """Mutation caught: filter `D` status out of the no-renames output."""
    def sh(*a):
        subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True)
    sh("checkout", "-b", "feature")
    sh("rm", "a.txt")
    sh("commit", "-m", "delete a")
    g = LiveGit(repo)
    assert "a.txt" in g.conformance_files(base="master")
    assert "a.txt" in g.changed_files(base="master")


def test_conformance_files_includes_untracked(repo):
    """Mutation caught: drop the `ls-files --others` arm."""
    open(os.path.join(repo, "d.php"), "w").write("<?php\n")
    g = LiveGit(repo)
    assert "d.php" in g.conformance_files(base="HEAD")


def test_changes_to_commit_and_branch_head_subject(repo):
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    g = LiveGit(repo)
    g.stage_all()
    assert not g.has_changes_to_commit()
    assert g.branch_head_subject(base="master") == ""   # never borrows master's "base"
    open(os.path.join(repo, "b.php"), "w").write("<?php\n")
    g.stage_all()
    assert g.has_changes_to_commit()
    g.commit_all("fix: add b")
    assert not g.has_changes_to_commit()
    assert g.branch_head_subject(base="master") == "fix: add b"


def test_dirty_tree_ships_from_merge_base(repo):
    """post-plan-now fires on a DIRTY worktree: uncommitted + untracked changes
    must appear in diff_vs_base, or every run is a false nothing-to-ship."""
    g = LiveGit(repo)
    open(os.path.join(repo, "new.sh"), "w").write("#!/bin/bash\n")   # untracked
    open(os.path.join(repo, "a.txt"), "a").write("edit\n")            # unstaged
    g.stage_all()
    diff = g.diff_vs_base(base="HEAD")
    assert "new.sh" in diff and "edit" in diff
    assert set(g.changed_files(base="HEAD")) == {"a.txt", "new.sh"}
    assert g.modified_files(base="HEAD") == ["a.txt"]


def test_diff_vs_base_uses_merge_base_not_two_dot(repo):
    """base moving ahead must not reverse-bleed its commits into our diff."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    open(os.path.join(repo, "mine.txt"), "w").write("mine\n")
    g = LiveGit(repo)
    g.stage_all()
    g.commit_all("mine")
    subprocess.run(["git", "-C", repo, "checkout", "master"], check=True, capture_output=True)
    open(os.path.join(repo, "master-only.txt"), "w").write("m\n")
    gm = LiveGit(repo)
    gm.stage_all()
    gm.commit_all("master moved")
    subprocess.run(["git", "-C", repo, "checkout", "feature"], check=True, capture_output=True)
    diff = LiveGit(repo).diff_vs_base(base="master")
    assert "mine.txt" in diff and "master-only.txt" not in diff


def test_rebase_onto_moved_base(repo):
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    open(os.path.join(repo, "mine.txt"), "w").write("mine\n")
    g = LiveGit(repo)
    g.stage_all(); g.commit_all("mine")
    subprocess.run(["git", "-C", repo, "checkout", "master"], check=True, capture_output=True)
    open(os.path.join(repo, "other.txt"), "w").write("m\n")
    gm = LiveGit(repo)
    gm.stage_all(); gm.commit_all("master moved")
    master_tip = gm.head()
    subprocess.run(["git", "-C", repo, "checkout", "feature"], check=True, capture_output=True)
    g.rebase_onto(base="master")
    assert g._merge_base("master") == master_tip     # feature now sits on master tip


def test_rebase_conflict_aborts_and_types_failure(repo):
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    open(os.path.join(repo, "a.txt"), "w").write("feature version\n")
    g = LiveGit(repo)
    g.stage_all(); g.commit_all("feature edit")
    subprocess.run(["git", "-C", repo, "checkout", "master"], check=True, capture_output=True)
    open(os.path.join(repo, "a.txt"), "w").write("master version\n")
    gm = LiveGit(repo)
    gm.stage_all(); gm.commit_all("conflicting master edit")
    subprocess.run(["git", "-C", repo, "checkout", "feature"], check=True, capture_output=True)
    with pytest.raises(HarnessError) as e:
        g.rebase_onto(base="master")
    assert e.value.kind == "rebase-conflict"
    assert not g.is_dirty()                          # abort restored the tree


def test_push_disabled_is_typed_failure(repo):
    g = LiveGit(repo)   # no push_remote configured
    with pytest.raises(HarnessError) as e:
        g.push()
    assert e.value.kind == "push-disabled"


def test_push_after_rebase_uses_force_with_lease(repo):
    """push() must succeed after rebase_onto() rewrites SHAs (non-fast-forward scenario)."""
    bare = tempfile.mkdtemp(prefix="postplan-bare-")
    subprocess.run(["git", "clone", "--bare", repo, bare], check=True, capture_output=True)
    subprocess.run(["git", "-C", repo, "remote", "add", "origin", bare],
                   check=True, capture_output=True)

    # Create feature branch, push it to bare remote
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    open(os.path.join(repo, "feat.txt"), "w").write("feat\n")
    g = LiveGit(repo, push_remote="origin")
    g.stage_all(); g.commit_all("feat")
    subprocess.run(["git", "-C", repo, "push", "origin", "feature"],
                   check=True, capture_output=True)

    # Advance master in the bare repo so rebase is needed
    subprocess.run(["git", "-C", repo, "checkout", "master"], check=True, capture_output=True)
    open(os.path.join(repo, "other.txt"), "w").write("other\n")
    gm = LiveGit(repo, push_remote="origin")
    gm.stage_all(); gm.commit_all("master moved")
    subprocess.run(["git", "-C", repo, "push", "origin", "master"],
                   check=True, capture_output=True)

    # Back on feature: fetch + rebase rewrites SHAs → plain push would fail
    subprocess.run(["git", "-C", repo, "checkout", "feature"], check=True, capture_output=True)
    subprocess.run(["git", "-C", repo, "fetch", "origin", "master"],
                   check=True, capture_output=True)
    g.rebase_onto(base="origin/master")

    # push() must succeed (--force-with-lease handles the diverged remote)
    g.push()  # raises HarnessError("git", ...) if plain push, passes if --force-with-lease


def _fake_proc(returncode, stdout="", stderr=""):
    class P:
        pass
    p = P()
    p.returncode, p.stdout, p.stderr = returncode, stdout, stderr
    return p


def test_push_gate_denial_is_kind_local_gate(monkeypatch):
    """pre-push-adr-hook denial must not be a generic 'git' failure: the kind is what
    drives the fail-closed exit 3 that skips the ~1M-token skill fallback."""
    monkeypatch.setattr(gitad, "run_bounded", lambda *a, **k: _fake_proc(
        1, stderr="pre-push-adr-hook: a decision-trigger surface is being pushed without an ADR."))
    with pytest.raises(HarnessError) as e:
        LiveGit("/tmp", push_remote="origin").push()
    assert e.value.kind == "local-gate"


def test_commit_gate_denial_on_stdout_is_detected(monkeypatch):
    """bin/pre-commit-hook runs its checks with 2>&1 and echoes to STDOUT, so
    stderr-only detection would miss every commit-path denial."""
    monkeypatch.setattr(gitad, "run_bounded", lambda *a, **k: _fake_proc(
        1, stdout="FAIL  .claude/rules/x.md  16374 bytes  cap 16000\nOne or more checks failed:\n"))
    with pytest.raises(HarnessError) as e:
        LiveGit("/tmp")._run("commit", "-m", "x")
    assert e.value.kind == "local-gate"
    assert "One or more checks failed" in e.value.detail


def test_ordinary_git_failure_stays_kind_git(monkeypatch):
    """Negative path: transient/real git errors must still fall back to the skill."""
    monkeypatch.setattr(gitad, "run_bounded", lambda *a, **k: _fake_proc(
        1, stderr="fatal: could not read from remote repository"))
    with pytest.raises(HarnessError) as e:
        LiveGit("/tmp")._run("fetch", "origin")
    assert e.value.kind == "git"


_DOC_STALE_DETAIL = (
    ".claude/rules/example.md: body changed but last_verified not bumped (still 2026-09-01)\n"
    "\n"
    "Bump last_verified on the doc(s) above (and confirm the content is\n"
    "still accurate) before committing."
)
_BYTE_BUDGET_DETAIL = (
    "FAIL  .claude/rules/x.md  16374 bytes  cap 16000\n"
    "One or more checks failed:\n"
    "\n"
    "Trim the rule(s) above (or move detail into a path-scoped *-detail.md\n"
    "companion) before committing."
)
_ADR_DETAIL = "pre-push-adr-hook: a decision-trigger surface is being pushed without an ADR."


def test_classify_names_each_hook_class():
    assert gitad.classify_local_gate_denial(_ADR_DETAIL) == "adr"
    assert gitad.classify_local_gate_denial(_BYTE_BUDGET_DETAIL) == "byte-budget"
    assert gitad.classify_local_gate_denial(_DOC_STALE_DETAIL) == "doc-staleness"


@pytest.mark.parametrize("detail", [
    "",
    "One or more checks failed:\n",                     # generic summary, no cause named
    "Fix the above doc issues before committing.",      # check-docs --no-staleness arm
    "gofmt: unformatted Go files (run gofmt -w):\nmain.go",
    "Author identity unknown\n\n*** Please tell me who you are.",
    "nothing to commit, working tree clean",
])
def test_classify_unrecognised_denials_are_unknown(detail):
    """Fail-closed default. commit_all() raises local-gate on ANY non-zero commit
    exit, so non-hook git failures arrive here and must NOT reach remediation."""
    assert gitad.classify_local_gate_denial(detail) == "unknown"


RULE_FAIL = "FAIL  /wt/.claude/rules/x.md  9000 bytes  always-loaded (path-unscoped) tier  cap 5200"
SKILL_FAIL = ("FAIL  .claude/skills/reset-ready/SKILL.md  28001 bytes  capped file  cap 28000  "
              "over by 1")


def hook_denial(root, *fail_lines):
    """Commit output of the real bin/pre-commit-hook when the byte gate prints fail_lines."""
    wt = os.path.join(str(root), "hook-wt")
    os.makedirs(os.path.join(wt, "bin"))
    os.makedirs(os.path.join(wt, ".claude/rules"))
    subprocess.run(["git", "init", "-q", wt], check=True, capture_output=True)
    gate_out = "".join(f"echo '{ln}'\n" for ln in (*fail_lines, "One or more checks failed:"))
    for name, body in (("check-docs", ""), ("check-rules-byte-budget", gate_out + "exit 1\n")):
        path = os.path.join(wt, "bin", name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o755)
    with open(os.path.join(wt, ".claude/rules/x.md"), "w", encoding="utf-8") as fh:
        fh.write("x\n")
    subprocess.run(["git", "-C", wt, "add", ".claude"], check=True, capture_output=True)
    hook = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "bin",
                        "pre-commit-hook")
    proc = subprocess.run([hook], cwd=wt, capture_output=True, text=True)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    return proc.stdout


@pytest.mark.parametrize("fails,rule,skill", [
    pytest.param((RULE_FAIL,), True, False, id="rule-only"),
    pytest.param((SKILL_FAIL,), False, True, id="skill-only"),
    pytest.param((RULE_FAIL, SKILL_FAIL), True, True, id="both"),
    pytest.param((), True, False, id="no-fail-line"),
])
def test_pre_commit_hook_byte_budget_advice_matches_the_file_kind(tmp_path, fails, rule, skill):
    """Runs the real hook, so rewording either guidance line fails here."""
    out = hook_denial(tmp_path, *fails)
    assert (gitad.RULE_OVER_MARKER in out) is rule
    assert (gitad.SKILL_OVER_MARKER in out) is skill
    assert gitad.classify_local_gate_denial(out) == "byte-budget"
    guidance = out[out.index("Trim the "):]
    assert any(m in guidance for m in gitad._LOCAL_GATE_MARKERS)


@pytest.mark.parametrize("fail,marker", [
    pytest.param("FAIL  zz-dead.md  paths: glob matches no tracked file: no/such/dir/**",
                 gitad.DEAD_GLOB_MARKER, id="dead-glob"),
    pytest.param("FAIL  .claude/rules/x.md:7  now names bin/foo, which this change also edits, "
                 "but no paths: glob matches it", gitad.UNCOVERED_FILE_MARKER, id="uncovered"),
    pytest.param("FAIL  prose-style.md is path-scoped but .claude/rules/auto-commit.md no "
                 "longer names it", gitad.STUB_POINTER_MARKER, id="stub"),
    pytest.param("FAIL  always-loaded rule NOT in allowlist",
                 gitad.UNLISTED_RULE_MARKER, id="unlisted"),
    pytest.param("FAIL  allowlisted always-loaded rule missing or newly path-scoped:",
                 gitad.MISSING_RULE_MARKER, id="missing"),
])
def test_non_cap_byte_budget_denial_classifies_byte_budget(tmp_path, fail, marker):
    """Alone, and ahead of a doc-staleness line, so it never reaches auto-remediation."""
    out = hook_denial(tmp_path, fail)
    assert marker in out and gitad.RULE_OVER_MARKER not in out
    assert gitad.classify_local_gate_denial(out) == "byte-budget"
    assert gitad.classify_local_gate_denial(_DOC_STALE_DETAIL + "\n" + out) == "byte-budget"


def test_classify_precedence_is_fail_closed():
    """A blob naming two classes resolves to the one a human must clear."""
    assert gitad.classify_local_gate_denial(_DOC_STALE_DETAIL + "\n" + _ADR_DETAIL) == "adr"
    assert gitad.classify_local_gate_denial(
        _DOC_STALE_DETAIL + "\n" + _BYTE_BUDGET_DETAIL) == "byte-budget"


def test_class_discriminators_are_declared_hook_markers():
    """Structural pin: classification reuses the hook protocol already enumerated in
    _LOCAL_GATE_MARKERS. Inventing a new discriminator string fails this."""
    for _name, marker in gitad._GATE_CLASSES:
        assert marker in gitad._LOCAL_GATE_MARKERS


def test_classify_degrades_to_unknown_when_marker_is_truncated_away():
    """commit_all truncates at [:800] and the guidance line comes last. Losing it
    must yield the fail-closed 'unknown', never a remediable class."""
    long_blob = ("FAIL  .claude/rules/pad.md  16374 bytes  cap 16000\n" * 40)[:800]
    assert "Trim the rule(s) above" not in long_blob
    assert gitad.classify_local_gate_denial(long_blob) == "unknown"


def test_diff_vs_base_non_utf8_bytes(repo):
    """Regression pin for UnicodeDecodeError: a file containing byte 0x9e must
    produce a str result (with U+FFFD replacements), not raise.

    Fails on master (text=True without errors="replace") and passes after Phase 1."""
    g = LiveGit(repo)
    bin_path = os.path.join(repo, "binary.bin")
    with open(bin_path, "wb") as f:
        f.write(b"binary\x9ebytes")
    subprocess.run(["git", "-C", repo, "add", "binary.bin"], check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", repo, "commit", "-m", "add binary file"],
                   check=True, capture_output=True,
                   env={**os.environ,
                        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    result = g.diff_vs_base(base="HEAD~1")
    assert isinstance(result, str), "diff_vs_base must return str, not raise"
    assert "�" in result, "U+FFFD replacement character must appear for byte 0x9e"


def _install_reject_hook(repo, body):
    """Write an executable pre-commit hook into the THROWAWAY fixture repo only."""
    hooks = os.path.join(repo, ".git", "hooks")
    os.makedirs(hooks, exist_ok=True)
    hook = os.path.join(hooks, "pre-commit")
    assert hook.startswith(tempfile.gettempdir()), f"refusing to write a hook at {hook}"
    with open(hook, "w") as fh:
        fh.write(body)
    os.chmod(hook, 0o755)
    return hook


def test_commit_rejected_by_an_unenumerated_hook_message_is_local_gate(repo):
    """THE Phase 1 defect: a hook message absent from _LOCAL_GATE_MARKERS is still a gate.

    `gofmt: unformatted Go files` is bin/pre-commit-hook's real wording and matches none
    of the four markers, so on master this commit types "git" -> exit 1 -> the 16-minute
    zombie skill session. The hook below lives in the THROWAWAY fixture repo.
    """
    _install_reject_hook(repo, "#!/bin/sh\n"
                               "echo 'gofmt: unformatted Go files (run gofmt -w):'\n"
                               "exit 1\n")
    g = LiveGit(repo)
    with open(os.path.join(repo, "b.txt"), "w") as fh:
        fh.write("blocked\n")
    with pytest.raises(HarnessError) as ei:
        g.commit_all("chore: should be rejected")
    assert ei.value.kind == "local-gate", f"kind was {ei.value.kind!r}"
    assert "gofmt" in ei.value.detail, "the gate's own reason must survive"


def test_commit_gate_detail_is_never_empty(repo):
    """Negative path -- a silent hook still produces a non-empty detail.

    A hook that prints nothing (an `exit 1` and no output) would give an empty
    stderr AND stdout; without the synthesized fallback, verdict_line would print
    `kind=local-gate: no detail` and the operator would have nothing to act on.
    """
    _install_reject_hook(repo, "#!/bin/sh\nexit 1\n")
    g = LiveGit(repo)
    with open(os.path.join(repo, "c.txt"), "w") as fh:
        fh.write("silent\n")
    with pytest.raises(HarnessError) as ei:
        g.commit_all("chore: silently rejected")
    assert ei.value.kind == "local-gate"
    assert ei.value.detail.strip(), "detail must never be empty"


def test_commit_all_still_returns_a_sha_when_no_hook_rejects(repo):
    """Preserve-current-behaviour -- the happy path is unchanged by the retyping."""
    g = LiveGit(repo)
    with open(os.path.join(repo, "d.txt"), "w") as fh:
        fh.write("ok\n")
    sha = g.commit_all("chore: accepted")
    assert len(sha) == 40, f"expected a full sha, got {sha!r}"


def test_drop_commit_restores_head_with_postplan_reflog_subject(repo):
    """LiveGit.drop_commit(pre) moves HEAD back and writes a reflog subject
    collapse-guard.sh does not read as a history rewrite."""
    g = LiveGit(repo)
    pre = g.head()
    os.makedirs(os.path.join(repo, "bin"), exist_ok=True)
    open(os.path.join(repo, "bin", "check-x"), "w").write("#!/bin/sh\n")
    sha = g.commit_all("fix(review): gate edit")
    assert sha and sha != pre

    assert g.drop_commit(pre) == ""

    assert g.head() == pre
    assert not os.path.exists(os.path.join(repo, "bin", "check-x"))      # dropped file is gone
    assert not g.is_dirty()
    status = subprocess.run(["git", "-C", repo, "status", "--porcelain"],
                            capture_output=True, text=True).stdout
    assert status == ""
    subject = subprocess.run(["git", "-C", repo, "reflog", "-1", "--format=%gs"],
                             capture_output=True, text=True).stdout.strip()
    assert subject == "postplan: updating HEAD"
    assert not re.match(r"^(rebase|reset:|filter-branch|amend)", subject)


def test_drop_commit_returns_error_text_on_bad_target(repo):
    g = LiveGit(repo)
    err = g.drop_commit("0000000000000000000000000000000000000000")
    assert err != ""
    assert g.head() != ""            # HEAD untouched, repo still usable


pytestmark = pytest.mark.xdist_group("real_timeout")


def test_commit_all_timeout_raises_precommit_hang_and_reaps(repo, tmp_path, monkeypatch):
    """A pre-commit hook that hangs is bounded: typed precommit-hang (not local-gate),
    the hook's process group is reaped, and the index.lock git left behind is cleared.

    Mutation caught: drop _clear_stale_index_lock() and the lock assertion fails; drop
    the run_bounded swap and the elapsed assertion fails (bare run blocks 300s).
    """
    _install_reject_hook(repo, f"#!/bin/bash\nsleep 300 &\necho $! > {tmp_path}/grandchild.pid\nsleep 300\n")
    monkeypatch.setattr(gitad, "COMMIT_HOOK_TIMEOUT", 1)
    g = LiveGit(repo)
    with open(os.path.join(repo, "slow.txt"), "w") as fh:
        fh.write("hangs\n")
    start = time.monotonic()
    with pytest.raises(HarnessError) as ei:
        g.commit_all("chore: hook hangs")
    assert time.monotonic() - start < 15
    assert ei.value.kind == "precommit-hang", f"kind was {ei.value.kind!r}"
    assert "commit" in ei.value.detail
    grandchild = int((tmp_path / "grandchild.pid").read_text().strip())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(grandchild, 0)
            time.sleep(0.1)
        except ProcessLookupError:
            break
    else:
        pytest.fail("grandchild survived the process-group reap")
    rel = subprocess.run(["git", "-C", repo, "rev-parse", "--git-path", "index.lock"],
                         check=True, capture_output=True, text=True).stdout.strip()
    lock = rel if os.path.isabs(rel) else os.path.join(repo, rel)
    assert not os.path.exists(lock), "a reaped commit must not leave index.lock behind"


def test_commit_all_hook_denial_stays_local_gate_under_bounded_run(repo):
    """Negative path -- the timeout wiring does not swallow an ordinary hook denial.

    Mutation caught: treating every HarnessError as a timeout, or raising
    subprocess-timeout on a nonzero rc, turns kind into something other than local-gate.
    """
    _install_reject_hook(repo, "#!/bin/sh\necho nope\nexit 1\n")
    g = LiveGit(repo)
    with open(os.path.join(repo, "denied.txt"), "w") as fh:
        fh.write("denied\n")
    with pytest.raises(HarnessError) as ei:
        g.commit_all("chore: denied")
    assert ei.value.kind == "local-gate", f"kind was {ei.value.kind!r}"
    assert "nope" in ei.value.detail


# ---------------------------------------------------------------------------
# Phase 1: real-git push() contract tests
# ---------------------------------------------------------------------------

def _git_env():
    return {**os.environ,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def test_push_uses_origin_tip_lease_when_remote_has_branch(tmp_path):
    """After initial push, subsequent push() uses the remote tip sha as the
    --force-with-lease value, not the zero sha used for first-push."""
    worktree = tmp_path / "wt"
    bare = tmp_path / "bare"
    worktree.mkdir(); bare.mkdir()
    env = _git_env()

    def sh(*args):
        subprocess.run(list(args), check=True, capture_output=True, env=env)

    sh("git", "init", "-b", "my-branch", str(worktree))
    sh("git", "-C", str(worktree), "config", "user.email", "t@t")
    sh("git", "-C", str(worktree), "config", "user.name", "t")
    (worktree / "f.txt").write_text("hello\n")
    sh("git", "-C", str(worktree), "add", "-A")
    sh("git", "-C", str(worktree), "commit", "-m", "init")
    sh("git", "init", "--bare", str(bare))
    sh("git", "-C", str(worktree), "remote", "add", "origin", str(bare))
    sh("git", "-C", str(worktree), "push", "origin", "my-branch")

    origin_tip = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "refs/remotes/origin/my-branch"],
        capture_output=True, text=True,
    ).stdout.strip()
    assert origin_tip, "push must set tracking ref refs/remotes/origin/my-branch"

    g = LiveGit(str(worktree), push_remote="origin")
    recorded = []
    orig = g._run_out

    def spy(*args):
        recorded.append(args)
        return orig(*args)

    g._run_out = spy
    g.push()

    push_calls = [a for a in recorded if a and a[0] == "push"]
    assert push_calls, "no push argv recorded"
    argv = push_calls[0]
    assert any(f"--force-with-lease=refs/heads/my-branch:{origin_tip}" in str(a) for a in argv), \
        f"expected --force-with-lease=refs/heads/my-branch:{origin_tip} in argv, got: {argv}"
    assert any("HEAD:refs/heads/my-branch" in str(a) for a in argv), \
        f"expected HEAD:refs/heads/my-branch in argv, got: {argv}"


def test_push_raises_stale_lease_when_remote_holds_untracked_branch(tmp_path):
    """push() raises push-failed with 'stale-lease:' when the remote has the branch
    but the worktree has no refs/remotes tracking ref — the shape is_stale_lease() keys on."""
    bare = tmp_path / "bare"
    worktree = tmp_path / "wt"
    seeder = tmp_path / "seed"
    bare.mkdir(); worktree.mkdir(); seeder.mkdir()
    env = _git_env()

    def sh(*args):
        subprocess.run(list(args), check=True, capture_output=True, env=env)

    sh("git", "init", "--bare", str(bare))
    sh("git", "init", "-b", "my-branch", str(seeder))
    sh("git", "-C", str(seeder), "config", "user.email", "t@t")
    sh("git", "-C", str(seeder), "config", "user.name", "t")
    (seeder / "f.txt").write_text("seed\n")
    sh("git", "-C", str(seeder), "add", "-A")
    sh("git", "-C", str(seeder), "commit", "-m", "seed")
    sh("git", "-C", str(seeder), "remote", "add", "origin", str(bare))
    sh("git", "-C", str(seeder), "push", "origin", "my-branch")

    sh("git", "init", "-b", "my-branch", str(worktree))
    sh("git", "-C", str(worktree), "config", "user.email", "t@t")
    sh("git", "-C", str(worktree), "config", "user.name", "t")
    (worktree / "local.txt").write_text("local\n")
    sh("git", "-C", str(worktree), "add", "-A")
    sh("git", "-C", str(worktree), "commit", "-m", "local")
    sh("git", "-C", str(worktree), "remote", "add", "origin", str(bare))
    # Intentionally no fetch: refs/remotes/origin/my-branch does not exist locally

    g = LiveGit(str(worktree), push_remote="origin")
    with pytest.raises(HarnessError) as exc_info:
        g.push()
    assert exc_info.value.kind == "push-failed"
    assert "stale-lease:" in exc_info.value.detail


def test_push_raises_push_failed_in_detached_head(tmp_path):
    """push() refuses to push from a detached HEAD state."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    env = _git_env()

    def sh(*args):
        subprocess.run(list(args), check=True, capture_output=True, env=env)

    sh("git", "init", "-b", "main", str(worktree))
    sh("git", "-C", str(worktree), "config", "user.email", "t@t")
    sh("git", "-C", str(worktree), "config", "user.name", "t")
    (worktree / "f.txt").write_text("x\n")
    sh("git", "-C", str(worktree), "add", "-A")
    sh("git", "-C", str(worktree), "commit", "-m", "init")
    head_sha = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        capture_output=True, text=True,
    ).stdout.strip()
    sh("git", "-C", str(worktree), "checkout", "--detach", head_sha)

    g = LiveGit(str(worktree), push_remote="origin")
    with pytest.raises(HarnessError) as exc_info:
        g.push()
    assert exc_info.value.kind == "push-failed"
    assert "detached HEAD" in exc_info.value.detail


@pytest.mark.parametrize("script,expected_ok", [
    ("echo TREE-EQUIVALENT\nexit 0\n", True),
    ("echo TREE-EQUIVALENT\nexit 1\n", False),   # marker without a zero exit
    ("echo all good\nexit 0\n", False),           # zero exit without the marker
    (None, False),                                # lostwork.sh absent at pinned master
])
def test_prove_lostwork_conjunctive_gate(repo, script, expected_ok):
    """#828: prove_lostwork passes only when stdout has TREE-EQUIVALENT AND the exit is 0."""
    if script is not None:
        path = os.path.join(repo, ".claude", "review-shared", "scripts")
        os.makedirs(path)
        open(os.path.join(path, "lostwork.sh"), "w").write("#!/bin/sh\n" + script)
        subprocess.run(["git", "-C", repo, "add", "-f", ".claude"], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", repo, "commit", "-m", "lostwork"], check=True,
                       capture_output=True, env=_git_env())
    subprocess.run(["git", "-C", repo, "update-ref", "refs/remotes/origin/master", "HEAD"],
                   check=True, capture_output=True)
    ok, evidence = LiveGit(repo).prove_lostwork(f"gate-test-{os.path.basename(repo)}")
    assert ok is expected_ok, evidence
    if script is None:
        assert "lostwork.sh not found" in evidence


def _install_slow_clean_filter(repo, tmp_path, startup_delay=0):
    script = tmp_path / "slow-clean.sh"
    delay = f"sleep {startup_delay}\n" if startup_delay else ""
    pid = f"{tmp_path}/filter.pid"
    script.write_text(f"#!/bin/bash\n{delay}echo $$ > {pid}.tmp && mv {pid}.tmp {pid}\nsleep 30\ncat\n")
    script.chmod(0o755)
    with open(os.path.join(repo, ".gitattributes"), "w") as fh:
        fh.write("*.slow filter=slow\n")
    subprocess.run(["git", "-C", repo, "config", "filter.slow.clean", str(script)],
                   check=True, capture_output=True)


def _prepare_git_add_hang(repo, tmp_path, startup_delay=0) -> str:
    _install_slow_clean_filter(repo, tmp_path, startup_delay)
    subprocess.run(["git", "-C", repo, "add", ".gitattributes"], check=True, capture_output=True)
    subprocess.run(["git", "-C", repo, "commit", "-m", "attrs"], check=True, capture_output=True)
    with open(os.path.join(repo, "x.slow"), "w") as fh:
        fh.write("slow\n")
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def _git_add_hang_attempt(repo, monkeypatch):
    def attempt(timeout):
        monkeypatch.setattr(gitad, "GIT_OP_TIMEOUT", timeout)
        with pytest.raises(HarnessError) as ei:
            LiveGit(repo).commit_all("m")
        assert ei.value.kind == "subprocess-timeout", f"kind was {ei.value.kind!r}"
        assert ei.value.kind != "precommit-hang"
        assert "step 'git add'" in ei.value.detail
    return attempt


def _head(repo) -> str:
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def test_git_add_hang_raises_subprocess_timeout_naming_step(repo, tmp_path, monkeypatch,
                                                            pid_reap_witness):
    """A hang in commit_all's `git add -A` leg is bounded and named, and it stays
    subprocess-timeout: only the commit leg (the hook) is precommit-hang.

    Mutation caught: revert _run to a bare subprocess.run and git add finishes after
    30s, the commit lands, so the raise and HEAD assertions fail.
    The timeout escalates only while filter.pid is missing, and a pid that never
    appears fails the test (backlog#1801).
    """
    pre = _prepare_git_add_hang(repo, tmp_path)
    pid_reap_witness(_git_add_hang_attempt(repo, monkeypatch), tmp_path / "filter.pid",
                     "filter process")
    assert _head(repo) == pre
    assert not os.path.exists(os.path.join(repo, ".git", "index.lock"))


def test_git_add_hang_witnesses_reap_when_filter_starts_late(repo, tmp_path, monkeypatch,
                                                             pid_reap_witness):
    """The filter writes its pid 1.5s after start, so the 1s attempt cannot see it and the
    witness must escalate to 2s or 4s (backlog#1801)."""
    pre = _prepare_git_add_hang(repo, tmp_path, startup_delay=1.5)
    witnessed = pid_reap_witness(_git_add_hang_attempt(repo, monkeypatch),
                                 tmp_path / "filter.pid", "filter process")
    assert witnessed in (2, 4)
    assert _head(repo) == pre
    assert not os.path.exists(os.path.join(repo, ".git", "index.lock"))


def test_run_out_and_run_bytes_are_bounded(repo, tmp_path, monkeypatch):
    """Mutation caught: revert _run_out (returns (0, sha)) or _run_bytes (returns bytes)
    to a bare subprocess.run, and its raise assertion fails."""
    _install_slow_clean_filter(repo, tmp_path)
    with open(os.path.join(repo, "x.slow"), "w") as fh:
        fh.write("slow\n")
    monkeypatch.setattr(gitad, "GIT_OP_TIMEOUT", 1)
    g = LiveGit(repo)
    for call in (g._run_out, g._run_bytes):
        start = time.monotonic()
        with pytest.raises(HarnessError) as ei:
            call("hash-object", "x.slow")
        assert time.monotonic() - start < 15
        assert ei.value.kind == "subprocess-timeout"
        assert "step 'git hash-object'" in ei.value.detail


def test_network_subcommands_use_git_net_timeout(repo, monkeypatch):
    """Mutation caught: make _git_timeout always return GIT_OP_TIMEOUT and the list is
    [3, 3, 3, 3]."""
    monkeypatch.setattr(gitad, "GIT_OP_TIMEOUT", 3)
    monkeypatch.setattr(gitad, "GIT_NET_TIMEOUT", 7)
    recorded = []

    def fake_run_bounded(argv, **kwargs):
        recorded.append(kwargs["timeout"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(gitad, "run_bounded", fake_run_bounded)
    g = LiveGit(repo)
    g._run("fetch", "origin", "master")
    g._run_out("push", "origin", "HEAD:refs/heads/x")
    g._run_out("ls-remote", "origin")
    g._run("status")
    assert recorded == [7,7,7,3]  # fetch, push, ls-remote, then a local call


def test_precommit_hang_makes_no_commit(repo, tmp_path, monkeypatch):
    """Mutation caught: pass timeout=None on the commit leg and the hook exits 0 after
    30s, the commit lands, so the raise and HEAD assertions fail."""
    _install_reject_hook(repo, "#!/bin/bash\nsleep 30\nexit 0\n")
    monkeypatch.setattr(gitad, "COMMIT_HOOK_TIMEOUT", 1)
    with open(os.path.join(repo, "slow.txt"), "w") as fh:
        fh.write("slow\n")
    pre = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True).stdout.strip()
    start = time.monotonic()
    with pytest.raises(HarnessError) as ei:
        LiveGit(repo).commit_all("m")
    assert time.monotonic() - start < 15
    assert ei.value.kind == "precommit-hang", f"kind was {ei.value.kind!r}"
    assert "hung past 1s" in ei.value.detail
    assert "commit (pre-commit hook)" in ei.value.detail
    post = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()
    assert post == pre
    assert not os.path.exists(os.path.join(repo, ".git", "index.lock"))


def test_carried_conflict_flag_survives_two_clean_syncs(repo, tmp_path, monkeypatch):
    """A carried condition-(14) marker keeps the hold across two clean rebases in a row.

    Mutation caught: drop `_rebind_carried_flag` from the clean-replay returns and the
    second sync finds the first resolving SHA gone, so the marker is dropped as stale."""
    import harness.armable as armable
    import harness.premerge as premerge

    def sh(*a):
        return subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True,
                              text=True).stdout.strip()

    flag = str(tmp_path / "flag")
    monkeypatch.setattr(armable, "conflict_flag_path", lambda branch, tmp_dir="/tmp": flag)
    monkeypatch.setattr(premerge, "load", lambda key: None)
    sh("checkout", "-b", "feature-two-syncs")
    open(os.path.join(repo, "f.txt"), "w").write("f\n")
    sh("add", "-A")
    sh("commit", "-m", "feat: f")
    armable.record_conflict_resolution("feature-two-syncs", sh("rev-parse", "HEAD"))
    g = LiveGit(repo)
    for n in (1, 2):
        sh("checkout", "master")
        open(os.path.join(repo, f"m{n}.txt"), "w").write("m\n")
        sh("add", "-A")
        sh("commit", "-m", f"master {n}")
        sh("checkout", "feature-two-syncs")
        g.rebase_onto("master")
        assert os.path.exists(flag), f"marker dropped after sync {n}"
        assert g.last_conflict_flag_state == "carried"
    assert open(flag).read().split().count(sh("rev-parse", "HEAD")) == 1
