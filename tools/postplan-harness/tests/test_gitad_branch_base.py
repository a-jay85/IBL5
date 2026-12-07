import os
import shutil
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_branch_base_resolves_config_to_full_sha(repo):
    """Config stores an abbreviated SHA; branch_base() must return the full 40-char SHA."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    # Record HEAD as the iblBase (abbreviated, 7 chars)
    full_sha = subprocess.run(
        ["git", "-C", repo, "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    abbrev = full_sha[:7]
    subprocess.run(["git", "-C", repo, "config", "branch.feature.iblBase", abbrev],
                   check=True, capture_output=True)
    result = LiveGit(repo).branch_base()
    assert result is not None
    assert len(result) == 40
    assert result == full_sha


def test_branch_base_none_when_config_unset(repo):
    """No iblBase key → None, no exception."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    result = LiveGit(repo).branch_base()
    assert result is None


def test_branch_base_none_when_recorded_sha_is_unresolvable(repo):
    """A recorded SHA that is garbage → None, no raise."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    garbage = "0123456789abcdef0123456789abcdef01234567"
    subprocess.run(["git", "-C", repo, "config", "branch.feature.iblBase", garbage],
                   check=True, capture_output=True)
    result = LiveGit(repo).branch_base()
    assert result is None


def test_branch_base_accepts_an_explicit_branch_name(repo):
    """With HEAD on master, branch_base("feature") resolves feature's key."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    full_sha = subprocess.run(
        ["git", "-C", repo, "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    subprocess.run(["git", "-C", repo, "config", "branch.feature.iblBase", full_sha],
                   check=True, capture_output=True)
    # Switch back to master — no iblBase key set there
    subprocess.run(["git", "-C", repo, "checkout", "master"],
                   check=True, capture_output=True)
    g = LiveGit(repo)
    assert g.branch_base("feature") == full_sha
    assert g.branch_base() is None  # master has no key


def test_branch_base_none_on_detached_head(repo):
    """Detached HEAD → None (rev-parse --abbrev-ref returns "HEAD")."""
    subprocess.run(["git", "-C", repo, "checkout", "--detach"],
                   check=True, capture_output=True)
    result = LiveGit(repo).branch_base()
    assert result is None


def test_autoresolve_declines_cleanly_without_ibl_base(repo):
    """No iblBase → declined, reason names iblBase, no manifest written."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    key = "feature"
    manifest = f"/tmp/postplan-conflict-files-{key}.txt"
    # Ensure pre-existing file from a prior run doesn't interfere
    if os.path.exists(manifest):
        os.unlink(manifest)
    g = LiveGit(repo)
    pre_head = g.head()
    result = g.autoresolve_stacked_rebase()
    assert result.resolved is False
    assert "iblBase" in result.reason
    assert result.post_resolution_sha == ""
    assert not os.path.exists(manifest)
    assert g.head() == pre_head


def test_autoresolve_declines_on_a_dirty_tree(repo):
    """Dirty worktree at entry → declined, reason names dirty, history untouched."""
    subprocess.run(["git", "-C", repo, "checkout", "-b", "feature"],
                   check=True, capture_output=True)
    full_sha = subprocess.run(
        ["git", "-C", repo, "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    subprocess.run(["git", "-C", repo, "config", "branch.feature.iblBase", full_sha],
                   check=True, capture_output=True)
    # Dirty the tree
    open(os.path.join(repo, "dirty.txt"), "w").write("dirty\n")
    g = LiveGit(repo)
    pre_head = g.head()
    result = g.autoresolve_stacked_rebase()
    assert result.resolved is False
    assert "dirty" in result.reason
    assert g.head() == pre_head


# --- recorded parent tip (backlog#2025) ---------------------------------------

def _stack(tmp_path):
    """Bare origin plus a `work` clone: master m1, parent P1 and P2 (pushed), and
    `child` forked from origin/parent at P2 with commit C1."""
    origin = str(tmp_path / "origin.git")
    work = str(tmp_path / "work")
    clock = [1700000100]

    def git(*a, cwd=work):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
               "GIT_AUTHOR_DATE": f"@{clock[0]} +0000",
               "GIT_COMMITTER_DATE": f"@{clock[0]} +0000"}
        return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True,
                              text=True, env=env).stdout.strip()

    def commit(name):
        clock[0] += 1
        with open(os.path.join(work, f"{name}.txt"), "w") as fh:
            fh.write(f"{name}\n")
        git("add", "-A")
        git("commit", "-m", name)
        return git("rev-parse", "HEAD")

    def squash_parent_into_master():
        clock[0] += 1
        git("checkout", "-q", "master")
        git("merge", "--squash", "parent")
        git("commit", "-m", "squash parent")
        git("push", "-q", "origin", "master")
        git("checkout", "-q", "child")

    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", origin],
                   check=True, capture_output=True)
    subprocess.run(["git", "clone", "-q", origin, work], check=True, capture_output=True)
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    git("checkout", "-q", "-B", "master")
    m1 = commit("m1")
    git("push", "-q", "origin", "master")
    git("checkout", "-q", "-b", "parent")
    p1 = commit("p1")
    p2 = commit("p2")
    git("push", "-q", "origin", "parent")
    git("checkout", "-q", "--no-track", "-b", "child", "origin/parent")
    c1 = commit("c1")
    git("config", "branch.child.iblBase", "parent")
    git("config", "branch.child.iblBaseTip", p2)

    class Stack:
        pass

    st = Stack()
    st.work, st.git, st.commit = work, git, commit
    st.squash_parent_into_master = squash_parent_into_master
    st.m1, st.p1, st.p2, st.c1 = m1, p1, p2, c1
    st.adapter = LiveGit(work)
    return st


def _config(st, key):
    return subprocess.run(["git", "-C", st.work, "config", "--get", key],
                          capture_output=True, text=True).stdout.strip()


def test_replay_upstream_ignores_stale_local_parent(tmp_path):
    st = _stack(tmp_path)
    st.git("branch", "-f", "parent", st.p2)
    st.squash_parent_into_master()
    st.git("branch", "-f", "parent", st.p1)
    st.git("push", "-q", "origin", "--delete", "parent")
    st.git("fetch", "-q", "--prune", "origin")
    target = st.git("rev-parse", "origin/master")
    assert st.adapter._replay_upstream(target) == st.p2


def test_replay_upstream_uses_tip_after_parent_force_push(tmp_path):
    st = _stack(tmp_path)
    st.git("checkout", "-q", "parent")
    st.git("reset", "-q", "--hard", st.p1)
    rewritten = st.commit("unrelated")
    st.git("push", "-q", "--force", "origin", "parent")
    st.git("fetch", "-q", "origin")
    st.git("checkout", "-q", "child")
    assert st.git("rev-parse", "parent") == rewritten
    target = st.git("rev-parse", "origin/master")
    assert st.adapter._replay_upstream(target) == st.p2


def test_replay_upstream_fails_closed_without_recorded_tip(tmp_path):
    st = _stack(tmp_path)
    st.git("config", "--unset", "branch.child.iblBaseTip")
    target = st.git("rev-parse", "origin/master")
    with pytest.raises(HarnessError) as exc:
        st.adapter._replay_upstream(target)
    assert exc.value.kind == "base-resolve"


def test_replay_upstream_master_key_is_merge_base(tmp_path):
    st = _stack(tmp_path)
    st.git("config", "branch.child.iblBase", "master")
    target = st.git("rev-parse", "origin/master")
    expected = st.git("merge-base", "HEAD", "origin/master")
    assert st.adapter._replay_upstream(target) == expected


def test_tip_get_accepts_legacy_full_sha_and_rejects_near_misses(tmp_path):
    st = _stack(tmp_path)
    st.git("config", "--unset", "branch.child.iblBaseTip")
    target = st.git("rev-parse", "origin/master")
    st.git("config", "branch.child.iblBase", st.p2)
    assert st.adapter._replay_upstream(target) == st.p2
    hex_miss = "g" + "a" * 39
    st.git("branch", hex_miss, st.p2)
    for value in (st.p2[:12], st.p2[:39], hex_miss):
        st.git("config", "branch.child.iblBase", value)
        assert st.git("rev-parse", f"{value}^{{commit}}") == st.p2
        with pytest.raises(HarnessError) as exc:
            st.adapter._replay_upstream(target)
        assert exc.value.kind == "base-resolve", value


def test_record_onto_master_ends_the_stack(tmp_path):
    st = _stack(tmp_path)
    st.git("rebase", "-q", "--onto", "origin/master", st.p2, "child")
    assert st.adapter._record_onto("origin/master") is True
    assert _config(st, "branch.child.iblBase") == "master"
    assert _config(st, "branch.child.iblBaseTip") == ""


def test_record_onto_parent_moves_the_tip(tmp_path):
    st = _stack(tmp_path)
    st.git("checkout", "-q", "parent")
    st.git("reset", "-q", "--hard", st.p2)
    p3 = st.commit("p3")
    st.git("push", "-q", "origin", "parent")
    st.git("checkout", "-q", "child")
    st.git("rebase", "-q", "--onto", p3, st.p2, "child")
    assert st.adapter._record_onto("origin/parent") is True
    assert _config(st, "branch.child.iblBase") == "parent"
    assert _config(st, "branch.child.iblBaseTip") == p3


def test_record_onto_refuses_onto_outside_branch_and_leaves_config(tmp_path):
    st = _stack(tmp_path)
    st.git("checkout", "-q", "parent")
    outside = st.commit("p3")
    st.git("checkout", "-q", "child")
    config = os.path.join(st.work, ".git", "config")
    with open(config, "rb") as fh:
        before = fh.read()
    assert st.adapter._record_onto(outside) is False
    with open(config, "rb") as fh:
        assert fh.read() == before


def test_record_onto_after_rebase_onto(tmp_path):
    st = _stack(tmp_path)
    st.squash_parent_into_master()
    st.adapter.rebase_onto("origin/master")
    assert st.git("rev-list", "--count", "origin/master..HEAD") == "1"
    assert _config(st, "branch.child.iblBase") == "master"
    assert _config(st, "branch.child.iblBaseTip") == ""


def test_autoresolve_declines_without_recorded_tip(tmp_path):
    st = _stack(tmp_path)
    st.git("config", "--unset", "branch.child.iblBaseTip")
    st.squash_parent_into_master()
    pre_head = st.adapter.head()
    result = st.adapter.autoresolve_stacked_rebase()
    assert result.resolved is False
    assert "no provable parent tip" in result.reason
    assert st.adapter.head() == pre_head


# --- heal a merged parent (branch_base_heal_merged_parent) --------------------

import json
import time

from harness.adapters import gitad

_FAKE_GH = r'''
import json, os, re, subprocess, sys, time

args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as fh:
    fh.write(" ".join(args) + "\n")
if args[:2] == ["pr", "view"]:
    key = "commits" if len(args) > 2 and re.fullmatch(r"\d+", args[2]) else "own"
elif args[:2] == ["pr", "list"]:
    key = "list"
elif args[:2] == ["api", "graphql"]:
    key = "graphql"
else:
    sys.exit(1)
with open(os.environ["FAKE_GH_SCENARIO"]) as fh:
    entry = json.load(fh).get(key)
if entry is None:
    sys.exit(1)
if entry.get("sleep"):
    time.sleep(entry["sleep"])
if entry.get("rc"):
    sys.stderr.write(entry.get("stderr", ""))
    sys.exit(entry["rc"])
expr = args[args.index("--jq") + 1]
docs = entry["pages"] if key == "graphql" else [entry["json"]]
for doc in docs:
    proc = subprocess.run(["jq", "-r", expr], input=json.dumps(doc),
                          capture_output=True, text=True)
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    if proc.returncode:
        sys.exit(proc.returncode)
'''


def _heal_gh(tmp_path, monkeypatch, scenario):
    assert shutil.which("jq"), "jq is required by the fake gh"
    (tmp_path / "gh-scenario.json").write_text(json.dumps(scenario))
    bindir = tmp_path / "ghbin"
    bindir.mkdir(exist_ok=True)
    gh = bindir / "gh"
    gh.write_text(f"#!{sys.executable}\n{_FAKE_GH}")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_SCENARIO", str(tmp_path / "gh-scenario.json"))
    monkeypatch.setenv("FAKE_GH_LOG", str(tmp_path / "gh.log"))


def _commit_at(st, msg, email, epoch):
    with open(os.path.join(st.work, f"{msg}-{epoch}.txt"), "w") as fh:
        fh.write(f"{msg} {epoch}\n")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_COMMITTER_NAME": "t",
           "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_EMAIL": email,
           "GIT_AUTHOR_DATE": f"{epoch} +0000", "GIT_COMMITTER_DATE": f"{epoch} +0000"}
    for argv in (["add", "-A"], ["commit", "-q", "-m", msg]):
        subprocess.run(["git", "-C", st.work, *argv], check=True, capture_output=True, env=env)
    return st.git("rev-parse", "HEAD")


def _heal(st, target, pre=""):
    return subprocess.run(
        ["bash", "-c", f'. "$1" && {pre} branch_base_heal_merged_parent "$2" "$3" "$4"',
         "bb", str(gitad.BRANCH_BASE_LIB), st.work, "child", target],
        capture_output=True, text=True, stdin=subprocess.DEVNULL)


def _gh_doc(sha_head, commits, pages, base="master", listing=None):
    return {
        "own": {"json": {"baseRefName": base}},
        "list": {"json": listing if listing is not None else [
            {"number": 7, "state": "MERGED", "baseRefName": "master", "isCrossRepository": False}]},
        "commits": {"json": {"headRefOid": sha_head, "commits": [{"oid": c} for c in commits]}},
        "graphql": {"pages": pages},
    }


def _gql_page(filtered, nodes):
    return {"data": {"repository": {"pullRequest": {"timelineItems": {
        "filteredCount": filtered,
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [{"beforeCommit": {"oid": b}, "afterCommit": {"oid": a}} for b, a in nodes]}}}}}


def _unset_tip(st):
    subprocess.run(["git", "-C", st.work, "config", "--unset", "branch.child.iblBaseTip"],
                   capture_output=True)


def _squash_and_prune(st, delete_parent=True):
    st.squash_parent_into_master()
    if delete_parent:
        st.git("push", "-q", "origin", "--delete", "parent")
    st.git("fetch", "-q", "--prune", "origin")


def _happy(tmp_path, monkeypatch, delete_parent=True, offline=False, mutate=None):
    st = _stack(tmp_path)
    _squash_and_prune(st, delete_parent)
    st.git("checkout", "-q", "-B", "child", "origin/master")
    _commit_at(st, "own", "child@t", 1700000100)
    st.git("config", "branch.child.iblBase", "parent")
    _unset_tip(st)
    scenario = _gh_doc(st.p2, [st.p1, st.p2], [_gql_page(0, [])])
    if mutate:
        mutate(scenario)
    if not offline:
        monkeypatch.delenv("BRANCH_BASE_OFFLINE", raising=False)
    _heal_gh(tmp_path, monkeypatch, scenario)
    return st, st.git("rev-parse", "origin/master")


def _fp(tmp_path, monkeypatch, pages=None):
    st = _stack(tmp_path)
    st.git("checkout", "-q", "--detach", "origin/master")
    x = _commit_at(st, "x", "t@t", 1700000010)
    st.git("checkout", "-q", "--detach", "origin/master")
    y = _commit_at(st, "y", "t@t", 1700000020)
    st.git("checkout", "-q", "--detach", "origin/master")
    st.git("merge", "--squash", y)
    st.git("commit", "-q", "-m", "squash y")
    st.git("push", "-q", "origin", "HEAD:master")
    st.git("push", "-q", "origin", "--delete", "parent")
    st.git("fetch", "-q", "--prune", "origin")
    st.fp_x, st.fp_y = x, y
    st.git("config", "branch.child.iblBase", "parent")
    _unset_tip(st)
    monkeypatch.delenv("BRANCH_BASE_OFFLINE", raising=False)
    scenario = _gh_doc(y, [y], pages if pages is not None else [_gql_page(1, [(x, y)])])
    _heal_gh(tmp_path, monkeypatch, scenario)
    return st


def _fp_child_on_x(st):
    st.git("checkout", "-q", "-B", "child", st.fp_x)
    _commit_at(st, "own", "child@t", 1700000200)


def test_heal_merged_parent_switches_stack_to_master(tmp_path, monkeypatch, capsys):
    st, target = _happy(tmp_path, monkeypatch)
    assert st.adapter._replay_upstream(target) == st.git("merge-base", "HEAD", "origin/master")
    assert _config(st, "branch.child.iblBase") == "master"
    assert _config(st, "branch.child.iblBaseTip") == ""
    cap = capsys.readouterr()
    assert ("branch-base: healed child: parent PR #7 (parent) merged into master; "
            "iblBase parent -> master, replaying from the merge-base") in cap.out + cap.err
    assert st.adapter.merge_target() == "origin/master"


def test_heal_refuses_parent_commit_in_final_list(tmp_path, monkeypatch):
    st = _stack(tmp_path)
    _squash_and_prune(st)
    _unset_tip(st)
    monkeypatch.delenv("BRANCH_BASE_OFFLINE", raising=False)
    _heal_gh(tmp_path, monkeypatch, _gh_doc(st.m1, [st.p1, st.p2], [_gql_page(0, [])]))
    assert _heal(st, st.git("rev-parse", "origin/master")).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_refuses_commit_from_force_pushed_parent_head(tmp_path, monkeypatch):
    st = _fp(tmp_path, monkeypatch)
    _fp_child_on_x(st)
    assert _heal(st, st.git("rev-parse", "origin/master")).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_refuses_rewritten_parent_commit_by_author(tmp_path, monkeypatch):
    st = _fp(tmp_path, monkeypatch)
    st.git("checkout", "-q", "-B", "child", "origin/master")
    env = {**os.environ, "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_COMMITTER_DATE": "1700000300 +0000"}
    subprocess.run(["git", "-C", st.work, "cherry-pick", st.fp_x],
                   check=True, capture_output=True, env=env)
    assert st.git("rev-parse", "HEAD") != st.fp_x
    _commit_at(st, "own", "child@t", 1700000200)
    assert _heal(st, st.git("rev-parse", "origin/master")).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_refuses_open_parent_pr(tmp_path, monkeypatch):
    def mutate(sc):
        sc["list"]["json"].append(
            {"number": 8, "state": "OPEN", "baseRefName": "master", "isCrossRepository": False})
    st, target = _happy(tmp_path, monkeypatch, mutate=mutate)
    assert _heal(st, target).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_refuses_reused_parent_head_name(tmp_path, monkeypatch):
    def mutate(sc):
        sc["list"]["json"].append(
            # Cross-repo keeps merged_ok at 1, so only the merged_all guard refuses.
            {"number": 9, "state": "MERGED", "baseRefName": "master", "isCrossRepository": True})
    st, target = _happy(tmp_path, monkeypatch, mutate=mutate)
    assert _heal(st, target).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_refuses_own_pr_base_not_master(tmp_path, monkeypatch):
    st, target = _happy(tmp_path, monkeypatch,
                        mutate=lambda sc: sc["own"]["json"].update(baseRefName="other-parent"))
    assert _heal(st, target).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_gh_error_keeps_base_resolve_stop(tmp_path, monkeypatch):
    def mutate(sc):
        sc["own"] = {"rc": 1, "stderr": "error connecting to api.github.com"}
    st, target = _happy(tmp_path, monkeypatch, mutate=mutate)
    with pytest.raises(HarnessError) as exc:
        st.adapter._replay_upstream(target)
    assert exc.value.kind == "base-resolve"
    assert "rc=3" in exc.value.detail
    assert "unblock-base-done" in exc.value.detail
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_gh_timeout_declines_within_budget(tmp_path, monkeypatch):
    def mutate(sc):
        sc["own"] = {"sleep": 8, "rc": 1}
    st, target = _happy(tmp_path, monkeypatch, mutate=mutate)
    start = time.monotonic()
    proc = _heal(st, target, pre="BRANCH_BASE_GH_TIMEOUT_SECS=1;")
    assert proc.returncode == 1
    assert time.monotonic() - start < 5
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_skipped_when_offline(tmp_path, monkeypatch):
    st, target = _happy(tmp_path, monkeypatch, offline=True)
    with pytest.raises(HarnessError) as exc:
        st.adapter._replay_upstream(target)
    assert exc.value.kind == "base-resolve"
    log = tmp_path / "gh.log"
    assert not log.exists() or log.read_text() == ""


def test_heal_refuses_target_off_master(tmp_path, monkeypatch):
    st, _ = _happy(tmp_path, monkeypatch, delete_parent=False)
    assert _heal(st, st.git("rev-parse", "origin/parent")).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"


def test_heal_refuses_incomplete_force_push_history(tmp_path, monkeypatch):
    st = _fp(tmp_path, monkeypatch, pages=[_gql_page(1, [])])
    _fp_child_on_x(st)
    assert _heal(st, st.git("rev-parse", "origin/master")).returncode == 1
    assert _config(st, "branch.child.iblBase") == "parent"
