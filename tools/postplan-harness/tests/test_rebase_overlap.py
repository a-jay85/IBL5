"""`runner._rebase_overlap` on a real git repo: the PR's files that the master commits a
rebase pulled in also changed, and master's diff for just those files."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner

_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def _git(d, *args):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(d), *args],
                          check=True, capture_output=True, text=True, env=_ENV).stdout.strip()


def _write(d, rel, text):
    (Path(d) / rel).write_text(text)


def test_rebase_overlap_files_and_master_diff(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "master")
    _write(repo, "a.py", "one\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    _write(repo, "b.py", "b\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "pr")
    _write(repo, "a.py", "one\ntwo\nthree\nfour\nfive\nsix\nPR SEVEN\n")
    _write(repo, "c.py", "c\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "pr work")
    pre_head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "master")
    _write(repo, "a.py", "MASTER ONE\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    _write(repo, "m.md", "m\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "master moved")
    target = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "pr")
    _git(repo, "rebase", "-q", "master")

    files, master_diff = runner._rebase_overlap(str(repo), pre_head, target)

    assert files == ["a.py"]
    assert "+MASTER ONE" in master_diff
    assert "PR SEVEN" not in master_diff
    assert "m.md" not in master_diff


def test_rebase_overlap_pr_rename_master_edit(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "master")
    _write(repo, "a.php", "one\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "pr")
    _git(repo, "mv", "a.php", "b.php")
    _git(repo, "commit", "-qm", "pr rename")
    pre_head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "master")
    _write(repo, "a.php", "MASTER ONE\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    _git(repo, "commit", "-qam", "master edits")
    target = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "pr")
    _git(repo, "rebase", "-q", "master")

    files, master_diff = runner._rebase_overlap(str(repo), pre_head, target)

    assert files == ["a.php", "b.php"]
    assert "+MASTER ONE" in master_diff
