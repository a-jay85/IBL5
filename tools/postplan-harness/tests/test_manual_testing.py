"""Tests for harness.manual_testing — Phase 6.7 execution logic."""
import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import hidden_lines
from harness import manual_testing as mt
from harness.adapters.probe import FixtureProbe
from harness import armable

SHA = "abc123"


@pytest.fixture(autouse=True)
def _isolated_rows_file(monkeypatch, tmp_path):
    """Redirect the tick input file into tmp_path for every test in this module.

    run() calls append_cli_passes unconditionally, so without this each test would
    create or append to the live /tmp/pr-ready-manual-rows-<pr>.txt a real harness
    run reads.
    """
    monkeypatch.setattr(mt, "ROWS_TMPFILE", str(tmp_path / "pr-ready-manual-rows-{pr}.txt"))


@pytest.fixture(autouse=True)
def _no_real_wt_stack(monkeypatch, tmp_path):
    monkeypatch.setattr(mt, "WT_STACK_PATH", tmp_path / "absent" / "wt-stack")


class FakeGh:
    def __init__(self, bodies):
        self.bodies = list(bodies)
        self.calls = 0

    def pr_body(self):
        b = self.bodies[min(self.calls, len(self.bodies) - 1)]
        self.calls += 1
        return b

    def pr_body_fresh(self):
        return self.pr_body()


class CachedFakeGh:
    """LiveGh after runner.py:497 wrote the body: pr_body() serves the cached harness
    copy, pr_body_fresh() reaches GitHub. Lets a test tell the two reads apart."""

    def __init__(self, cached, fresh):
        self.cached, self.fresh = cached, fresh
        self.fresh_calls = 0

    def pr_body(self):
        return self.cached

    def pr_body_fresh(self):
        self.fresh_calls += 1
        return self.fresh


class RecordingGh:
    """LiveGh stand-in with a writable remote. pr_body_fresh() loads the remote into the
    cache, pr_body() serves the cache, pr_edit_body() records the call and (unless
    drop_edits) lands it on the remote."""

    def __init__(self, remote, drop_edits=False):
        self.remote, self.cache = remote, remote
        self.drop_edits = drop_edits
        self.edits = []

    def pr_body(self):
        return self.cache

    def pr_body_fresh(self):
        self.cache = self.remote
        return self.cache

    def pr_edit_body(self, pr, body):
        self.edits.append((pr, body))
        if not self.drop_edits:
            self.remote = body


# ---------------------------------------------------------------------------
# _load_script — blob loading + path preference
# ---------------------------------------------------------------------------

def _make_show_blob(mapping: dict):
    """Return a show_blob function backed by a dict of {ref: content}."""
    def _show(ref: str) -> str:
        return mapping.get(ref, "")
    return _show


def test_loader_review_shared_only():
    content = "#!/bin/bash\necho done\n"
    show = _make_show_blob({
        f"{SHA}:.claude/review-shared/scripts/wt-bring-up.sh": content,
    })
    path = mt._load_script(show, SHA, mt.BRINGUP_SCRIPT_PATHS, 99)
    assert path is not None
    assert path.exists()
    # The loaded content matches the review-shared script
    assert "done" in path.read_text()


def test_loader_pr_ready_only():
    content = "#!/bin/bash\necho done\n"
    show = _make_show_blob({
        f"{SHA}:.claude/review-shared/scripts/wt-bring-up.sh": content,
    })
    path = mt._load_script(show, SHA, mt.BRINGUP_SCRIPT_PATHS, 100)
    assert path is not None
    assert path.exists()


def test_loader_review_shared_found():
    content_a = "#!/bin/bash\necho review-shared\n"
    show = _make_show_blob({
        f"{SHA}:.claude/review-shared/scripts/wt-bring-up.sh": content_a,
    })
    path = mt._load_script(show, SHA, mt.BRINGUP_SCRIPT_PATHS, 101)
    assert path is not None
    content = path.read_text()
    assert "review-shared" in content


def test_loader_missing():
    show = _make_show_blob({})
    path = mt._load_script(show, SHA, mt.BRINGUP_SCRIPT_PATHS, 102)
    assert path is None


# ---------------------------------------------------------------------------
# docker_available — gate tests
# ---------------------------------------------------------------------------

BODY_ONE_ROW = "## Manual Testing\n\n- [ ] **Row 1** — `bin/test-foo`\n"
BODY_ONE_ROW_TICKED = BODY_ONE_ROW.replace("- [ ]", "- [x]")


def _make_scripts_show():
    """Return a show_blob that provides all three scripts."""
    script_content = "#!/bin/bash\necho done\n"
    keys = [
        f"{SHA}:.claude/review-shared/scripts/wt-bring-up.sh",
        f"{SHA}:.claude/review-shared/scripts/manual-rows.sh",
        f"{SHA}:.claude/review-shared/scripts/tick-rows.sh",
    ]
    return _make_show_blob({k: script_content for k in keys})


def _base_run_kwargs(monkeypatch, show=None, extra_body=None):
    """Set up the minimal monkeypatches and return run() kwargs."""
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))
    if show is None:
        show = _make_scripts_show()
    body = extra_body or BODY_ONE_ROW
    return dict(
        pr=1, worktree="/fake/worktree", body=body,
        gh=FakeGh([body, body, body]),
        probe=FixtureProbe({}),
        show_blob=show,
        master_sha=SHA,
        head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )


def test_docker_not_on_path(monkeypatch):
    monkeypatch.setattr(mt.shutil, "which", lambda _: None)
    result = mt.run(
        pr=1, worktree="/fake/worktree",
        body=BODY_ONE_ROW,
        gh=FakeGh([BODY_ONE_ROW]),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA,
        head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    assert result.skipped_reason == "docker-not-on-path"
    assert result.ran is False
    assert result.all_ticked is False


def test_docker_daemon_unreachable(monkeypatch):
    import subprocess as sp

    monkeypatch.setattr(mt.shutil, "which", lambda cmd: "/usr/bin/docker")

    class _CompletedResult:
        returncode = 1
        stdout = ""
        stderr = "Cannot connect"

    monkeypatch.setattr(sp, "run", lambda *a, **kw: _CompletedResult())
    result = mt.run(
        pr=1, worktree="/fake/worktree",
        body=BODY_ONE_ROW,
        gh=FakeGh([BODY_ONE_ROW]),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA,
        head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    assert result.skipped_reason == "docker-daemon-unreachable"


def test_docker_probe_timeout(monkeypatch):
    import subprocess as sp

    monkeypatch.setattr(mt.shutil, "which", lambda cmd: "/usr/bin/docker")
    monkeypatch.setattr(
        sp, "run",
        lambda *a, **kw: (_ for _ in ()).throw(sp.TimeoutExpired(cmd=["docker"], timeout=10)),
    )
    result = mt.run(
        pr=1, worktree="/fake/worktree",
        body=BODY_ONE_ROW,
        gh=FakeGh([BODY_ONE_ROW]),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA,
        head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    assert result.skipped_reason == "docker-probe-timeout"


# ---------------------------------------------------------------------------
# pending_rows
# ---------------------------------------------------------------------------

def test_pending_rows():
    body = (
        "## Manual Testing\n\n"
        "- [ ] **Row 1** — some description\n"
        "- [x] **Row 2** — already done\n"
        "- [x] bin/test-foo - bare bullet (no bold)\n"
        "> - [ ] **Row 3** — quoted line\n"
    )
    rows = mt.pending_rows(body)
    ids = [(r[0], r[2]) for r in rows]
    # Only bold rows inside section (not quoted)
    assert ("Row 1", False) in ids
    assert ("Row 2", True) in ids
    # bare bullet and quoted line excluded
    row_ids = [r[0] for r in rows]
    assert "Row 3" not in row_ids
    assert len([r for r in rows if "bin/test-foo" in r[0]]) == 0


def test_pending_rows_skips_a_fenced_example():
    example = "```markdown\n## Manual Testing\n\n- [ ] **Row 9** — example\n\n## Notes\n```\n\n"
    real = "## Manual Testing\n\n- [ ] **Row 1** — real\n"
    assert [r[0] for r in mt.pending_rows(example + real)] == ["Row 1"]
    assert mt.pending_rows(example) == []


def test_pending_rows_fenced_heading_does_not_end_the_section():
    body = "## Manual Testing\n\n```\n## Notes\n```\n\n- [ ] **Row 1** — real\n\n## Notes\n- [ ] **Row 2** — no\n"
    assert [r[0] for r in mt.pending_rows(body)] == ["Row 1"]


_EXAMPLES = pytest.mark.parametrize("opener,closer", [
    ("```markdown", "```"), ("~~~~", "~~~~"), ("  ````md", "  `````"),
    ("<!-- example", "-->"), ("<pre>", "</PRE>"), ("<pre\tclass=x>", "</pre>"),
    ("<?php", "?>"), ("<!DOCTYPE html", ">"), ("<![CDATA[", "]]>")])


@_EXAMPLES
def test_pending_rows_skips_a_hidden_row_in_the_section(opener, closer):
    body = f"## Manual Testing\n\n{opener}\n- [ ] **Row 1** — example\n{closer}\n\n- [ ] **Row 1** — real\n"
    assert [r[1] for r in mt.pending_rows(body)] == ["— real"]


SCRIPTS = Path(__file__).resolve().parents[3] / ".claude/review-shared/scripts"


def _run_row_script(tmp_path, name, body, *, script_dir=None, harness_env=True):
    """Run a row script with its machine paths moved to tmp_path and fake `gh` and `curl`.
    `harness_env=False` leaves POSTPLAN_HARNESS_DIR unset, so the script looks for the module.
    Returns (stdout, the body `gh pr edit` was given or None)."""
    text = (SCRIPTS / name).read_text()
    # First: on Linux tmp_path starts with /tmp/, so a later run would rewrite the paths put in below.
    text = text.replace('"/tmp/', f'"{tmp_path}/')
    text = text.replace("/Users/ajaynicolas/GitHub/IBL5/", f"{tmp_path}/main/")
    text = text.replace("/Users/ajaynicolas/GitHub/IBL5-worktrees", str(tmp_path / "wts"))
    (tmp_path / "wts/slug").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "body").write_text(body)
    fakes = {"gh": f'[ "$2" = view ] && cat "{tmp_path}/body" || cp "$5" "{tmp_path}/edited"',
             "curl": "printf '200 '"}
    for tool, line in fakes.items():
        (tmp_path / "bin" / tool).write_text(f"#!/bin/sh\n{line}\n")
        (tmp_path / "bin" / tool).chmod(0o755)
    script = (script_dir or tmp_path) / name
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(text)
    env = {**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}",
           "POSTPLAN_HARNESS_DIR": mt.HARNESS_DIR, "POSTPLAN_PYTHON": sys.executable}
    if not harness_env:
        del env["POSTPLAN_HARNESS_DIR"]
    # A relative path from the script's folder: the script must resolve it before its own cd.
    out = subprocess.run(["bash", name, "7", "slug"], env=env, check=True, cwd=script.parent,
                         capture_output=True, text=True, timeout=30).stdout
    edited = tmp_path / "edited"
    return out, edited.read_text() if edited.exists() else None


@_EXAMPLES
def test_a_passing_example_does_not_tick_the_real_row(tmp_path, opener, closer):
    """The example names a page that loads. The real row needs a person to look."""
    body = (f"{opener}\n## Manual Testing\n\n- [ ] **Row 1** — /ibl5/index.php loads\n{closer}\n\n"
            "## Manual Testing\n\n- [ ] **Row 1** — the page looks right\n"
            "- [ ] **Row 2** — /ibl5/index.php loads\n")
    out, _ = _run_row_script(tmp_path, "manual-rows.sh", body)
    assert out.splitlines() == ["ROW Row 1 SKIP-HUMAN", "ROW Row 2 PASS", "MANUAL-ROWS-COMPLETE"]
    _, edited = _run_row_script(tmp_path, "tick-rows.sh", body)
    assert edited == body.replace("[ ] **Row 2**", "[x] **Row 2**")


@_EXAMPLES
def test_tick_leaves_an_example_row_alone(tmp_path, opener, closer):
    example = f"{opener}\n- [ ] **Row 1** — example\n{closer}\n"
    (tmp_path / "pr-ready-manual-rows-7.txt").write_text("ROW Row 1 PASS\n")
    _, edited = _run_row_script(tmp_path, "tick-rows.sh", example + "- [ ] **Row 1** — real\n")
    assert edited == example + "- [x] **Row 1** — real\n"


def test_tick_reads_an_id_as_plain_text(tmp_path):
    (tmp_path / "pr-ready-manual-rows-7.txt").write_text("ROW a.b|c&\\\\d PASS\n")
    body = "- [ ] **a.b|c&\\\\d** — real\n- [ ] **axb|c&\\\\d** — other\n"
    _, edited = _run_row_script(tmp_path, "tick-rows.sh", body)
    assert edited == body.replace("[ ] **a.b", "[x] **a.b")


def test_both_row_scripts_hide_the_same_lines():
    """The harness loads each script alone into /tmp, so they cannot share a file."""
    parts = (r"^SCRIPT_DIR=.*?^cd ", r"^mark_hidden_lines\(\) \{.*?^\}", r"^stop_unmarked\(\) \{.*?^\}")
    for part in parts:
        a, b = (re.search(part, (SCRIPTS / n).read_text(), re.M | re.S)[0]
                for n in ("manual-rows.sh", "tick-rows.sh"))
        assert a == b


_LOOKUP_BODY = ("```\n- [ ] **Row 1** — example\n```\n\n## Manual Testing\n\n"
                "```\n- [ ] **Row 2** — /ibl5/example.php\n```\n\n- [ ] **Row 1** — /ibl5/index.php loads\n")


def _add_harness(root):
    shutil.copytree(Path(mt.HARNESS_DIR) / "harness", root / "tools/postplan-harness/harness",
                    ignore=shutil.ignore_patterns("__pycache__"))


def _assert_rows_run_and_tick(tmp_path, **kw):
    out, _ = _run_row_script(tmp_path, "manual-rows.sh", _LOOKUP_BODY, harness_env=False, **kw)
    assert out.splitlines() == ["ROW Row 1 PASS", "MANUAL-ROWS-COMPLETE"]
    _, edited = _run_row_script(tmp_path, "tick-rows.sh", _LOOKUP_BODY, harness_env=False, **kw)
    assert edited == _LOOKUP_BODY.replace("[ ] **Row 1** — /", "[x] **Row 1** — /")


def test_a_row_script_uses_the_module_in_its_own_tree(tmp_path):
    """The main checkout is still old: it has a harness but no hidden_lines.py."""
    (tmp_path / "main/tools/postplan-harness/harness").mkdir(parents=True)
    _add_harness(tmp_path / "own")
    _assert_rows_run_and_tick(tmp_path, script_dir=tmp_path / "own/.claude/review-shared/scripts")


def test_a_row_script_prefers_its_own_tree_to_the_main_checkout(tmp_path):
    main = tmp_path / "main/tools/postplan-harness/harness"
    main.mkdir(parents=True)
    (main / "hidden_lines.py").write_text("raise SystemExit('the wrong copy ran')\n")
    _add_harness(tmp_path / "own")
    _assert_rows_run_and_tick(tmp_path, script_dir=tmp_path / "own/.claude/review-shared/scripts")


def test_a_row_script_alone_in_tmp_uses_the_main_checkout(tmp_path):
    _add_harness(tmp_path / "main")
    _assert_rows_run_and_tick(tmp_path, script_dir=tmp_path / "a/b/c/d")


def test_a_row_script_alone_in_tmp_uses_origin_master_when_the_main_checkout_is_old(tmp_path):
    """Right after a merge, an old harness loads the new script into /tmp and sets no variable."""
    (tmp_path / "main/tools/postplan-harness/harness").mkdir(parents=True)
    wt = tmp_path / "wts/slug"
    _add_harness(wt)
    for args in (["init", "-q"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                  "commit", "-q", "--no-verify", "-m", "x"],
                 ["update-ref", "refs/remotes/origin/master", "HEAD"]):
        subprocess.run(["git", *args], cwd=wt, check=True, capture_output=True)
    shutil.rmtree(wt / "tools")
    _assert_rows_run_and_tick(tmp_path, script_dir=tmp_path / "a/b/c/d")


@pytest.mark.parametrize("name", ["manual-rows.sh", "tick-rows.sh"])
def test_a_row_script_stops_when_no_tree_has_the_module(tmp_path, name):
    (tmp_path / "pr-ready-manual-rows-7.txt").write_text("ROW Row 1 PASS\n")
    with pytest.raises(subprocess.CalledProcessError) as e:
        _run_row_script(tmp_path, name, _LOOKUP_BODY, script_dir=tmp_path / "a/b/c/d", harness_env=False)
    assert "The main checkout is behind. Update " in e.value.stdout
    assert e.value.stdout.startswith("STOP: ") and len(e.value.stdout.splitlines()) == 1
    assert not (tmp_path / "edited").exists()


@pytest.mark.parametrize("before", [
    "1. Run it:\n   ```bash\n   make\n   ```\n",
    "- ```bash\n  make\n  ```\n",
    "```\nmake\n```\t\n",
    "- a\n\n  ```\n  never closed\n",
    "- ```\n  make\n    ```\n",
])
def test_a_fence_before_the_section_does_not_hide_its_rows(tmp_path, before):
    """The script and pending_rows find the same row, and the script ticks it."""
    body = before + "\n## Manual Testing\n\n- [ ] **Row 1** — /ibl5/index.php loads\n"
    assert [r[0] for r in mt.pending_rows(body)] == ["Row 1"]
    out, _ = _run_row_script(tmp_path, "manual-rows.sh", body)
    assert out.splitlines() == ["ROW Row 1 PASS", "MANUAL-ROWS-COMPLETE"]
    _, edited = _run_row_script(tmp_path, "tick-rows.sh", body)
    assert edited == body.replace("[ ] **Row 1**", "[x] **Row 1**")


@pytest.mark.parametrize("between,ids", [("## Notes\n\n", ["Row 1"]), ("", ["Row 1", "Row 2"])])
def test_a_second_section_reads_the_same_in_both(tmp_path, between, ids):
    """Another heading ends the section for good. A repeated heading right after it does not."""
    section = "## Manual Testing\n\n- [ ] **Row %d** — /ibl5/index.php loads\n\n"
    body = section % 1 + between + section % 2
    assert [r[0] for r in mt.pending_rows(body)] == ids
    out, _ = _run_row_script(tmp_path, "manual-rows.sh", body)
    assert out.splitlines() == [f"ROW {i} PASS" for i in ids] + ["MANUAL-ROWS-COMPLETE"]


@pytest.mark.parametrize("name", ["manual-rows.sh", "tick-rows.sh"])
def test_a_row_script_stops_when_it_cannot_parse_the_body(tmp_path, monkeypatch, name):
    monkeypatch.setattr(mt, "HARNESS_DIR", str(tmp_path / "absent"))
    (tmp_path / "pr-ready-manual-rows-7.txt").write_text("ROW Row 1 PASS\n")
    with pytest.raises(subprocess.CalledProcessError) as e:
        _run_row_script(tmp_path, name, "## Manual Testing\n\n- [ ] **Row 1** — x\n")
    assert "STOP: could not tell" in e.value.stdout and "COMPLETE" not in e.value.stdout
    assert not (tmp_path / "edited").exists()


def test_run_script_tells_the_script_where_the_harness_is(tmp_path):
    script = tmp_path / "s.sh"
    script.write_text('echo "- [ ] a" | (cd "$POSTPLAN_HARNESS_DIR" && '
                      '"$POSTPLAN_PYTHON" -m harness.hidden_lines)\n')
    assert mt._run_script(script, [], 30, str(tmp_path)) == (0, "V- [ ] a\n", "")


def test_hidden_lines_gives_back_every_byte_of_a_line():
    body = "a\r\n```\r\n\x0c\u2028b\r\n```\r\n\nlast"
    marked = hidden_lines.mark(body).split("\n")[:-1]
    assert "\n".join(m[1:] for m in marked) == body
    assert "".join(m[0] for m in marked) == "VHHHVV"


def test_pending_rows_still_found_when_fence_state_is_unknown():
    body = "Text\n2. a\n\n  ```\n  b\n  ```\n\n## Manual Testing\n\n- [ ] **Row 1** — real\n"
    assert [r[0] for r in mt.pending_rows(body)] == ["Row 1"]


# ---------------------------------------------------------------------------
# resolve_slug
# ---------------------------------------------------------------------------

def test_resolve_slug_accepts_a_worktree_under_the_root(monkeypatch, tmp_path):
    # tmp_path stands in for WORKTREES_ROOT so the case does not depend on which
    # worktrees happen to exist on this machine.
    (tmp_path / "some-slug").mkdir()
    monkeypatch.setattr(mt, "WORKTREES_ROOT", str(tmp_path))
    slug, err = mt.resolve_slug(str(tmp_path / "some-slug"))
    assert slug == "some-slug"
    assert err == ""


def test_resolve_slug_rejects_path_outside_worktrees_root(monkeypatch, tmp_path):
    monkeypatch.setattr(mt, "WORKTREES_ROOT", str(tmp_path))
    slug, err = mt.resolve_slug("/tmp/nope")
    assert slug == ""
    assert err == "worktree-not-under-worktrees-root"


# ---------------------------------------------------------------------------
# bring_up
# ---------------------------------------------------------------------------

def _fake_script_up(path, args, timeout_s, cwd=None):
    return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""


def _fake_script_already_up(path, args, timeout_s, cwd=None):
    return 0, "BRINGUP: ALREADY-UP\nBRINGUP-COMPLETE\n", ""


def _fake_script_skip_peer_dirty(path, args, timeout_s, cwd=None):
    return 0, "BRINGUP: SKIP peer-dirty\nBRINGUP-COMPLETE\n", ""


def _fake_script_not_ready(path, args, timeout_s, cwd=None):
    return 0, "BRINGUP: NOT-READY\nBRINGUP-COMPLETE\n", ""


def _fake_script_no_sentinel(path, args, timeout_s, cwd=None):
    return 0, "BRINGUP: UP\n", ""


from pathlib import Path as _Path

_FAKE_PATH = _Path("/tmp/fake-script.sh")


def test_bringup_states_up(monkeypatch):
    monkeypatch.setattr(mt, "_run_script", _fake_script_up)
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "UP"


def test_bringup_states_already_up(monkeypatch):
    monkeypatch.setattr(mt, "_run_script", _fake_script_already_up)
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "ALREADY-UP"


def test_bringup_states_skip_peer_dirty(monkeypatch):
    monkeypatch.setattr(mt, "_run_script", _fake_script_skip_peer_dirty)
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "SKIP-peer-dirty"


def test_bringup_states_not_ready(monkeypatch):
    monkeypatch.setattr(mt, "_run_script", _fake_script_not_ready)
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "NOT-READY"


def test_bringup_states_failed(monkeypatch):
    monkeypatch.setattr(mt, "_run_script",
                        lambda *a, **kw: (0, "BRINGUP: FAILED\nBRINGUP-COMPLETE\n", ""))
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "FAILED"


# Every BRINGUP line wt-bring-up.sh can print, mapped to "do the manual rows run".
_BRINGUP_CORPUS = {
    "BRINGUP: UP http://${SLUG}.localhost/ibl5/": True,
    "BRINGUP: ALREADY-UP": True,
    "BRINGUP: SKIP peer-dirty": False,
    "BRINGUP: NOT-READY": False,
    "BRINGUP: FAILED containers did not start": False,
    "BRINGUP: FAILED stack start exited rc=${start_rc}; the database may be partly seeded": False,
    "BRINGUP: FAILED running stack came from a failed start (${why})": False,
}


def test_bringup_corpus_maps_every_line(monkeypatch):
    script = _Path(__file__).resolve().parents[3] / ".claude/review-shared/scripts/wt-bring-up.sh"
    literals = set(re.findall(r'echo "(BRINGUP: [^"]+)"', script.read_text()))
    assert literals == set(_BRINGUP_CORPUS)

    def state_of(stdout):
        monkeypatch.setattr(mt, "_run_script", lambda *a, **kw: (0, stdout, ""))
        return mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")

    for literal, usable in _BRINGUP_CORPUS.items():
        line = re.sub(r"\$\{[^}]+\}", "sample", literal)
        state = state_of(f"{line}\nBRINGUP-COMPLETE\n")
        assert (state in ("UP", "ALREADY-UP")) is usable, f"{literal} -> {state}"
        if literal.startswith("BRINGUP: FAILED"):
            assert state == "FAILED", f"{literal} -> {state}"

    near_miss = state_of("STACK: start-failed rc=1\nBRINGUP-COMPLETE\n")
    assert near_miss not in ("UP", "ALREADY-UP")


def test_bringup_states_timeout(monkeypatch):
    monkeypatch.setattr(mt, "_run_script",
                        lambda *a, **kw: (-1, "", "timeout"))
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "bringup-timeout"


def test_bringup_incomplete_no_sentinel(monkeypatch):
    monkeypatch.setattr(mt, "_run_script", _fake_script_no_sentinel)
    result = mt.bring_up(_FAKE_PATH, 1, "slug", "/worktree")
    assert result == "incomplete"


def test_bringup_states_not_ready_stops_executors(monkeypatch):
    # bringup returns NOT-READY → no rows should run
    script_calls = []

    def fake_run(path, args, timeout_s, cwd=None):
        script_calls.append(str(path))
        return 0, "BRINGUP: NOT-READY\nBRINGUP-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    result = mt.run(**_base_run_kwargs(monkeypatch, extra_body=BODY_ONE_ROW))
    assert result.rows == []
    assert result.ticked == []


def test_bringup_failure_stops_pass(monkeypatch):
    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: FAILED\nBRINGUP-COMPLETE\n", ""
        return 0, "", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    kwargs = _base_run_kwargs(monkeypatch, extra_body=BODY_ONE_ROW)
    gh = kwargs["gh"]
    result = mt.run(**kwargs)
    assert result.ran is True
    assert result.rows == []
    assert result.ticked == []
    assert result.all_ticked is False
    assert "bringup-stopped:FAILED" in result.errors
    # No confirm re-fetch: a stopped pass must not reach any gh call.
    assert gh.calls == 0


def _recording_fake(bringup_line):
    calls = []

    def fake_run(path, args, timeout_s, cwd=None):
        calls.append((str(path), list(args)))
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, f"{bringup_line}\nBRINGUP-COMPLETE\n", ""
        if name.endswith("wt-stack"):
            return 0, "STACK: not-owned (left running)\n", ""
        return 0, "", ""

    return calls, fake_run


def _make_helper(monkeypatch, tmp_path):
    helper = tmp_path / "wt-stack"
    helper.write_text("#!/bin/bash\n")
    monkeypatch.setattr(mt, "WT_STACK_PATH", helper)
    return helper


def test_stack_stop_runs_after_bringup_failure(monkeypatch, tmp_path):
    _make_helper(monkeypatch, tmp_path)
    calls, fake_run = _recording_fake("BRINGUP: FAILED")
    monkeypatch.setattr(mt, "_run_script", fake_run)
    kwargs = _base_run_kwargs(monkeypatch, extra_body=BODY_ONE_ROW)
    gh = kwargs["gh"]
    result = mt.run(**kwargs)
    stops = [c for c in calls if c[0].endswith("wt-stack")]
    assert len(stops) == 1
    assert stops[0][1] == ["stop", "harness-manual-rows-execute"]
    assert "bringup-stopped:FAILED" in result.errors
    assert gh.calls == 0


def test_stack_stop_runs_after_rows_return(monkeypatch, tmp_path):
    _make_helper(monkeypatch, tmp_path)
    calls, fake_run = _recording_fake("BRINGUP: UP http://x.localhost/ibl5/")
    monkeypatch.setattr(mt, "_run_script", fake_run)
    mt.run(**_base_run_kwargs(monkeypatch, extra_body=BODY_ONE_ROW))
    assert calls[-1][0].endswith("wt-stack")
    assert calls[-1][1] == ["stop", "harness-manual-rows-execute"]


def test_stack_stop_skipped_when_helper_missing(monkeypatch):
    calls, fake_run = _recording_fake("BRINGUP: FAILED")
    monkeypatch.setattr(mt, "_run_script", fake_run)
    mt.run(**_base_run_kwargs(monkeypatch, extra_body=BODY_ONE_ROW))
    assert not [c for c in calls if c[0].endswith("wt-stack")]
    assert mt.stop_stack("s", "/w") == "skipped-missing"


def test_stack_stop_not_called_without_slug(monkeypatch, tmp_path):
    _make_helper(monkeypatch, tmp_path)
    calls, fake_run = _recording_fake("BRINGUP: UP http://x.localhost/ibl5/")
    monkeypatch.setattr(mt, "_run_script", fake_run)
    kwargs = _base_run_kwargs(monkeypatch, extra_body=BODY_ONE_ROW)
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("", "no-worktree"))
    mt.run(**kwargs)
    assert not [c for c in calls if c[0].endswith("wt-stack")]


def test_stop_stack_parses_verdict(monkeypatch, tmp_path):
    _make_helper(monkeypatch, tmp_path)
    _calls, fake_run = _recording_fake("BRINGUP: FAILED")
    monkeypatch.setattr(mt, "_run_script", fake_run)
    assert mt.stop_stack("s", "/w") == "not-owned (left running)"


# ---------------------------------------------------------------------------
# HTTP rows error paths
# ---------------------------------------------------------------------------

def test_rows_incomplete(monkeypatch):
    call_count = [0]

    def fake_run(path, args, timeout_s, cwd=None):
        call_count[0] += 1
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        # manual-rows.sh without sentinel
        return 0, "ROW Row 1 PASS\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    kwargs = _base_run_kwargs(monkeypatch)
    result = mt.run(**kwargs)
    assert "rows-incomplete" in result.errors


def test_rows_timeout(monkeypatch):
    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        return -1, "", "timeout"

    monkeypatch.setattr(mt, "_run_script", fake_run)
    kwargs = _base_run_kwargs(monkeypatch)
    result = mt.run(**kwargs)
    assert "rows-timeout" in result.errors


# ---------------------------------------------------------------------------
# cli_argv
# ---------------------------------------------------------------------------

def test_cli_argv_rejected():
    result = mt.cli_argv("run `rm -rf /tmp/x` then check")
    assert result is None


def test_cli_argv_accepted():
    result = mt.cli_argv("`pytest tools/postplan-harness/tests`")
    assert result == ["pytest", "tools/postplan-harness/tests"]


def test_cli_argv_no_backticks():
    result = mt.cli_argv("no backticks here")
    assert result is None


# ---------------------------------------------------------------------------
# override guard: SKIP-HUMAN rows not ticked
# ---------------------------------------------------------------------------

class TickAwareGh:
    """Body flips to all-ticked once the fake tick script ran, like a real tick would."""

    def __init__(self, before):
        self.before = before
        self.after = before.replace("- [ ]", "- [x]")
        self.ticked = False

    def pr_body(self):
        return self.after if self.ticked else self.before

    def pr_body_fresh(self):
        return self.pr_body()


def _run_guard_case(monkeypatch, verdict):
    body = (
        "## Manual Testing\n\n"
        "- [ ] **Row 1** — `bin/test-foo`\n"
    )
    gh = TickAwareGh(body)
    tick_calls = []

    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            # Worst case: tick marks every row, so only the pass_ids guard can stop it.
            tick_calls.append(args)
            gh.ticked = True
            return 0, "TICKED: 1\nTICKED-ROW: Row 1\nTICK-COMPLETE\n", ""
        return 0, f"ROW Row 1 {verdict}\nMANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    result = mt.run(
        pr=1, worktree="/fake/worktree", body=body,
        gh=gh,
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    return result, tick_calls


def test_override_guard_skip_human(monkeypatch):
    result, tick_calls = _run_guard_case(monkeypatch, "SKIP-HUMAN")
    assert tick_calls == []
    assert "Row 1" not in result.ticked


def test_override_guard_pass_row_is_ticked(monkeypatch):
    """Contrast case: the same harness ticks a PASS row, so the guard test is meaningful."""
    result, tick_calls = _run_guard_case(monkeypatch, "PASS")
    assert len(tick_calls) == 1
    assert "Row 1" in result.ticked


# ---------------------------------------------------------------------------
# test_mixed_body (requirement a)
# ---------------------------------------------------------------------------

def test_mixed_body(monkeypatch):
    body = (
        "## Manual Testing\n\n"
        "- [ ] **Row 1** — `bin/test-postplan-arm-conditions` exits 0\n"
        "- [ ] **Row 2** — /ibl5/standings.php returns 200\n"
        "- [ ] **Row 3** — the standings table spacing looks right\n"
    )
    # Post-tick body: Row 1 ticked, others not
    post_body = (
        "## Manual Testing\n\n"
        "- [x] **Row 1** — `bin/test-postplan-arm-conditions` exits 0\n"
        "- [ ] **Row 2** — /ibl5/standings.php returns 200\n"
        "- [ ] **Row 3** — the standings table spacing looks right\n"
    )

    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            return 0, "TICKED: 1\nTICKED-ROW: Row 1\nTICK-COMPLETE\n", ""
        # manual-rows: Row 1 SKIP-NOURL, Row 2 FAIL, Row 3 SKIP-HUMAN
        return (
            0,
            "ROW Row 1 SKIP-NOURL\nROW Row 2 FAIL http-500\nROW Row 3 SKIP-HUMAN\nMANUAL-ROWS-COMPLETE\n",
            "",
        )

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    rows_file = mt.ROWS_TMPFILE.format(pr=1)

    result = mt.run(
        pr=1, worktree="/fake/worktree", body=body,
        gh=FakeGh([post_body]),
        probe=FixtureProbe({"probes": {"bin/test-postplan-arm-conditions": True}}),
        show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    assert result.ticked == ["Row 1"]
    assert result.all_ticked is False
    assert armable.all_rows_ticked(post_body) is False
    with open(rows_file) as _f:
        assert _f.read().strip() == "ROW Row 1 PASS"


# ---------------------------------------------------------------------------
# test_all_passing (requirement b)
# ---------------------------------------------------------------------------

def test_all_passing(monkeypatch):
    body = (
        "## Manual Testing\n\n"
        "- [ ] **Row 1** — `bin/test-foo`\n"
        "- [ ] **Row 2** — /ibl5/page.php returns 200\n"
    )
    post_body = (
        "## Manual Testing\n\n"
        "- [x] **Row 1** — `bin/test-foo`\n"
        "- [x] **Row 2** — /ibl5/page.php returns 200\n"
    )

    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            return 0, "TICKED: 2\nTICKED-ROW: Row 1\nTICKED-ROW: Row 2\nTICK-COMPLETE\n", ""
        return (
            0,
            "ROW Row 1 PASS\nROW Row 2 PASS\nMANUAL-ROWS-COMPLETE\n",
            "",
        )

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    result = mt.run(
        pr=1, worktree="/fake/worktree", body=body,
        gh=RecordingGh(post_body),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    assert result.all_ticked is True
    assert result.sentinel == "written"
    assert armable.all_rows_ticked(post_body) is True


# ---------------------------------------------------------------------------
# test_tick_skipped_on_zero_passes
# ---------------------------------------------------------------------------

def test_tick_skipped_on_zero_passes(monkeypatch):
    tick_calls = []

    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            tick_calls.append(args)
            return 0, "TICKED: 0\nTICK-COMPLETE\n", ""
        # all rows fail
        return 0, "ROW Row 1 FAIL err\nMANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    result = mt.run(**_base_run_kwargs(monkeypatch))
    # tick() is called but skips when pass_ids is empty — the script itself is not called
    assert len(tick_calls) == 0


# ---------------------------------------------------------------------------
# test_tick_unconfirmed
# ---------------------------------------------------------------------------

def test_tick_unconfirmed_when_live_body_still_unticked(monkeypatch):
    body = BODY_ONE_ROW

    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            return 0, "TICKED: 2\nTICK-COMPLETE\n", ""
        return 0, "ROW Row 1 PASS\nMANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    # GitHub still shows the row unticked after tick-rows.sh reported TICKED: 2
    result = mt.run(
        pr=1, worktree="/fake/worktree", body=body,
        gh=CachedFakeGh(cached=body, fresh=body),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=lambda: "tree1",
        live=True, log=lambda s: None,
    )
    assert result.all_ticked is False
    assert any(e.startswith("tick-unconfirmed:") for e in result.errors)
    assert result.ticked == []


# ---------------------------------------------------------------------------
# test_tree_gate
# ---------------------------------------------------------------------------

def test_tree_gate(monkeypatch):
    tick_calls = []

    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            tick_calls.append(args)
            return 0, "TICKED: 1\nTICK-COMPLETE\n", ""
        return 0, "ROW Row 1 PASS\nMANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))

    # head_tree: first call "tree1", second call "tree2"
    call_count = [0]

    def _head_tree():
        call_count[0] += 1
        return "tree1" if call_count[0] == 1 else "tree2"

    result = mt.run(
        pr=1, worktree="/fake/worktree", body=BODY_ONE_ROW,
        gh=FakeGh([BODY_ONE_ROW, BODY_ONE_ROW]),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=_head_tree,
        live=True, log=lambda s: None,
    )
    assert len(tick_calls) == 0
    assert "tree-moved-mid-pass" in result.errors


# ---------------------------------------------------------------------------
# confirm() reads the live body
# ---------------------------------------------------------------------------

def test_confirm_sees_out_of_band_tick_via_fresh_read(monkeypatch):
    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            return 0, "TICKED: 1\nTICK-COMPLETE\n", ""
        return 0, "ROW Row 1 PASS\nMANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    kwargs = _base_run_kwargs(monkeypatch)
    kwargs["gh"] = CachedFakeGh(cached=BODY_ONE_ROW, fresh=BODY_ONE_ROW_TICKED)
    result = mt.run(**kwargs)
    assert result.ticked == ["Row 1"]
    assert result.all_ticked is True
    assert not any(e.startswith("tick-unconfirmed:") for e in result.errors)


def test_confirm_unit_reads_fresh_body_once():
    gh = CachedFakeGh(cached=BODY_ONE_ROW, fresh=BODY_ONE_ROW_TICKED)
    errors: list[str] = []
    confirmed, all_ticked = mt.confirm(gh, ["Row 1"], errors)
    assert confirmed == ["Row 1"]
    assert all_ticked is True
    assert errors == []
    assert gh.fresh_calls == 1


def test_confirm_empty_fresh_body_reports_empty_body():
    gh = CachedFakeGh(cached=BODY_ONE_ROW, fresh="")
    errors: list[str] = []
    result = mt.confirm(gh, ["Row 1"], errors)
    assert result == ([], False)
    assert errors == ["tick-unconfirmed:empty-body"]


# ---------------------------------------------------------------------------
# test_no_exception_escapes
# ---------------------------------------------------------------------------

def test_replay_mode_skips(monkeypatch):
    result = mt.run(
        pr=1, worktree="/fake/worktree",
        body=BODY_ONE_ROW,
        gh=FakeGh([BODY_ONE_ROW]),
        probe=FixtureProbe({}),
        show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=lambda: "tree1",
        live=False, log=lambda s: None,
    )
    assert result.skipped_reason == "replay-mode"
    assert result.ran is False


def test_no_exception_escapes(monkeypatch):
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))
    monkeypatch.setattr(mt, "_run_script", lambda *a, **kw: (_ for _ in ()).throw(OSError("disk full")))

    result = mt.run(**_base_run_kwargs(monkeypatch))
    assert isinstance(result, mt.ManualTestingResult)
    assert any(e.startswith("manual-testing-error:") for e in result.errors)


# ---------------------------------------------------------------------------
# _GhShim
# ---------------------------------------------------------------------------

def test_ghshim_pr_body_fresh_hits_gh_each_call(monkeypatch):
    calls = []
    outs = iter(["body-1\n", "body-2\n"])

    def fake_run(argv, **kw):
        calls.append(argv)
        return types.SimpleNamespace(returncode=0, stdout=next(outs), stderr="")

    monkeypatch.setattr(mt.subprocess, "run", fake_run)
    shim = mt._GhShim(42)
    assert shim.pr_body() == "body-1"
    assert shim.pr_body_fresh() == "body-2"
    assert len(calls) == 2
    for argv in calls:
        assert argv[:3] == ["gh", "pr", "view"]
        assert "42" in argv


def test_ghshim_pr_body_fresh_empty_on_gh_failure(monkeypatch):
    monkeypatch.setattr(
        mt.subprocess, "run",
        lambda argv, **kw: types.SimpleNamespace(returncode=1, stdout="junk", stderr="boom"),
    )
    assert mt._GhShim(42).pr_body_fresh() == ""


# ---------------------------------------------------------------------------
# LiveGh seam: confirm() re-fetches after a harness write
# ---------------------------------------------------------------------------

def test_confirm_with_live_gh_refetches_after_harness_write(tmp_path, monkeypatch):
    import json as _json
    from harness.adapters.ghad import LiveGh

    gh = LiveGh(str(tmp_path), str(tmp_path), "some-branch")
    github = {"body": BODY_ONE_ROW}
    views = []

    def fake_gh(*args, input_text=None):
        if args[:2] == ("pr", "view"):
            views.append(args)
            return _json.dumps({"number": 7, "title": "t", "body": github["body"],
                                "headRefOid": "abc", "labels": [], "state": "OPEN"})
        return ""

    monkeypatch.setattr(gh, "_gh", fake_gh)

    gh.pr_edit_body(7, BODY_ONE_ROW)          # runner.py:497 write, sets _body_override
    assert len(views) == 1                    # pr_edit_body reads live to carry CI blocks
    views.clear()
    github["body"] = BODY_ONE_ROW_TICKED      # tick-rows.sh out of band
    errors: list[str] = []
    confirmed, all_ticked = mt.confirm(gh, ["Row 1"], errors)
    assert confirmed == ["Row 1"]
    assert all_ticked is True
    assert errors == []
    assert len(views) == 1
    # runner.py:585 and :674 call pr_body() next; served from refilled _meta, no extra view
    assert "- [x] **Row 1**" in gh.pr_body()
    assert len(views) == 1


# ---------------------------------------------------------------------------
# upsert_ticked_sentinel (pure writer)
# ---------------------------------------------------------------------------

from harness import classify

TICKED_BODY = (
    "## Summary\n\nx\n\n## Manual Testing\n\n"
    "- [x] **Row 1** — run bin/test-foo\n- [x] **Row 2** — check the log line\n\n"
    "<!-- files-changed:begin -->\n- a.sh\n<!-- files-changed:end -->\n")
PARTIAL_BODY = TICKED_BODY.replace("- [x] **Row 2**", "- [ ] **Row 2**")
COUNTERFEIT_PREFIX = (
    "<!-- manual-confirmation:begin -->\n## Manual confirmation needed\n\n"
    "> No manual testing needed — quoted from the plan\n> - [x] **Row 1** — quoted\n"
    "<!-- manual-confirmation:end -->\n\n")


def test_upsert_ticked_sentinel_inserts_first_line_under_heading():
    out, changed = mt.upsert_ticked_sentinel(TICKED_BODY)
    assert changed is True
    after = out.split("## Manual Testing\n", 1)[1]
    assert after.startswith(
        "\n" + classify.MANUAL_TESTING_SENTINEL_TICKED + "\n\n- [x] **Row 1**")
    assert out.startswith("## Summary\n\nx\n\n## Manual Testing\n")
    assert out.endswith("<!-- files-changed:begin -->\n- a.sh\n<!-- files-changed:end -->\n")
    assert out.replace("\n" + classify.MANUAL_TESTING_SENTINEL_TICKED + "\n", "", 1) == TICKED_BODY


def test_upsert_ticked_sentinel_is_idempotent():
    once, _ = mt.upsert_ticked_sentinel(TICKED_BODY)
    twice, changed = mt.upsert_ticked_sentinel(once)
    assert twice == once
    assert changed is False


def test_upsert_ticked_sentinel_noop_when_sentinel_present():
    for sentinel in (classify.MANUAL_TESTING_SENTINEL, classify.MANUAL_TESTING_SENTINEL_STATIC):
        body = TICKED_BODY.replace(
            "## Manual Testing\n\n", "## Manual Testing\n\n" + sentinel + "\n\n", 1)
        assert mt.upsert_ticked_sentinel(body) == (body, False)


def test_upsert_ticked_sentinel_noop_when_row_unticked():
    assert mt.upsert_ticked_sentinel(PARTIAL_BODY) == (PARTIAL_BODY, False)


def test_upsert_ticked_sentinel_noop_without_section():
    body = "## Summary\n\nx\n"
    assert mt.upsert_ticked_sentinel(body) == (body, False)


def test_upsert_ticked_sentinel_noop_when_window_has_no_rows():
    for body in ("## Manual Testing\n\nprose only\n", "## Manual Testing"):
        assert mt.upsert_ticked_sentinel(body) == (body, False)


def test_upsert_ticked_sentinel_ignores_quoted_counterfeit():
    body = COUNTERFEIT_PREFIX + TICKED_BODY
    out, changed = mt.upsert_ticked_sentinel(body)
    assert changed is True
    assert out.startswith(COUNTERFEIT_PREFIX)
    real = out.split("## Manual Testing\n", 1)[1]
    assert real.startswith("\n" + classify.MANUAL_TESTING_SENTINEL_TICKED + "\n\n- [x] **Row 1**")


def test_ticked_sentinel_clears_python_predicate():
    out, _ = mt.upsert_ticked_sentinel(TICKED_BODY)
    assert armable.manual_testing_clearance(out, changed_files=()) == "CLEARED"
    # A non-empty changed-file list arms the tail keyword scan; the wording must pass it.
    assert armable.manual_testing_clearance(out, changed_files=("a.sh",)) == "CLEARED"
    assert armable.all_rows_ticked(out)
    assert "verified by" not in classify.MANUAL_TESTING_SENTINEL_TICKED.lower()
    assert armable.SENTINEL_RE.match(classify.MANUAL_TESTING_SENTINEL_TICKED)


# ---------------------------------------------------------------------------
# run() writes the ticked-rows sentinel
# ---------------------------------------------------------------------------

SENT_PRE_BODY = (
    "## Manual Testing\n\n"
    "- [ ] **Row 1** — `bin/test-foo`\n"
    "- [ ] **Row 2** — /ibl5/page.php returns 200\n"
)
SENT_POST_BODY = SENT_PRE_BODY.replace("- [ ]", "- [x]")


def _sentinel_run(monkeypatch, gh, *, rows_out="ROW Row 1 PASS\nROW Row 2 PASS\n",
                  head_tree=lambda: "tree1", live=True, tick_enabled=True, logs=None):
    def fake_run(path, args, timeout_s, cwd=None):
        name = str(path)
        if "bring-up" in name or "wt-bring" in name:
            return 0, "BRINGUP: UP\nBRINGUP-COMPLETE\n", ""
        if "tick" in name:
            return 0, "TICKED: 2\nTICK-COMPLETE\n", ""
        return 0, rows_out + "MANUAL-ROWS-COMPLETE\n", ""

    monkeypatch.setattr(mt, "_run_script", fake_run)
    monkeypatch.setattr(mt, "docker_available", lambda: (True, ""))
    monkeypatch.setattr(mt, "resolve_slug", lambda w: ("harness-manual-rows-execute", ""))
    return mt.run(
        pr=1, worktree="/fake/worktree", body=SENT_PRE_BODY,
        gh=gh, probe=FixtureProbe({}), show_blob=_make_scripts_show(),
        master_sha=SHA, head_tree=head_tree, live=live,
        log=(logs.append if logs is not None else (lambda s: None)),
        tick_enabled=tick_enabled,
    )


def test_run_all_passing_writes_ticked_sentinel(monkeypatch):
    gh = RecordingGh(SENT_POST_BODY)
    logs = []
    res = _sentinel_run(monkeypatch, gh, logs=logs)
    assert res.sentinel == "written"
    assert len(gh.edits) == 1
    edited = gh.edits[0][1]
    assert edited.split("## Manual Testing\n", 1)[1].startswith(
        "\n" + classify.MANUAL_TESTING_SENTINEL_TICKED + "\n")
    assert armable.manual_testing_clearance(edited, changed_files=()) == "CLEARED"
    assert any("sentinel=written" in l for l in logs)


def test_run_partial_pass_writes_no_sentinel(monkeypatch):
    partial = SENT_POST_BODY.replace("- [x] **Row 2**", "- [ ] **Row 2**")
    gh = RecordingGh(partial)
    res = _sentinel_run(monkeypatch, gh, rows_out="ROW Row 1 PASS\nROW Row 2 FAIL http-500\n")
    assert res.all_ticked is False
    assert gh.edits == []
    assert res.sentinel == "not-attempted"


def test_run_tree_moved_before_sentinel_skips_write(monkeypatch):
    calls = [0]

    def _head_tree():
        calls[0] += 1
        return "aaa" if calls[0] <= 2 else "bbb"

    gh = RecordingGh(SENT_POST_BODY)
    res = _sentinel_run(monkeypatch, gh, head_tree=_head_tree)
    assert res.sentinel == "skipped:tree-moved"
    assert "tree-moved-before-sentinel" in res.errors
    assert gh.edits == []


def test_run_sentinel_unconfirmed_records_error(monkeypatch):
    gh = RecordingGh(SENT_POST_BODY, drop_edits=True)
    res = _sentinel_run(monkeypatch, gh)
    assert res.sentinel == "unconfirmed"
    assert "sentinel-unconfirmed" in res.errors
    assert len(gh.edits) == 1


def test_run_sentinel_already_present_is_noop(monkeypatch):
    remote = SENT_POST_BODY.replace(
        "## Manual Testing\n\n",
        "## Manual Testing\n\n" + classify.MANUAL_TESTING_SENTINEL + "\n\n", 1)
    gh = RecordingGh(remote)
    res = _sentinel_run(monkeypatch, gh)
    assert res.sentinel == "skipped:already-present"
    assert gh.edits == []


def test_run_sentinel_reports_a_section_it_cannot_place(monkeypatch):
    # `2.` under text may or may not open an item, so the fence's owner is unknown.
    remote = "text\n2. b\n\n   ```\n   code\n   ```\n\n" + SENT_POST_BODY
    gh = RecordingGh(remote)
    res = _sentinel_run(monkeypatch, gh)
    assert res.sentinel == "skipped:section-not-found"
    assert gh.edits == []


def test_run_replay_mode_never_edits_body(monkeypatch):
    gh = RecordingGh(SENT_POST_BODY)
    res = _sentinel_run(monkeypatch, gh, live=False)
    assert gh.edits == []
    assert res.skipped_reason == "replay-mode"
    assert res.sentinel == "not-attempted"


def test_run_tick_disabled_never_edits_body(monkeypatch):
    gh = RecordingGh(SENT_POST_BODY)
    res = _sentinel_run(monkeypatch, gh, tick_enabled=False)
    assert gh.edits == []
    assert res.sentinel == "not-attempted"


def test_run_sentinel_write_refreshes_cached_body(monkeypatch):
    gh = RecordingGh(SENT_POST_BODY)
    res = _sentinel_run(monkeypatch, gh)
    assert res.sentinel == "written"
    assert classify.MANUAL_TESTING_SENTINEL_TICKED in gh.pr_body()


# ---------------------------------------------------------------------------
# Real-body fixture (PR 2871) and shell-twin drift
# ---------------------------------------------------------------------------

from pathlib import Path

_PR2871 = Path(__file__).resolve().parent / "fixtures" / "pr2871_body.txt"


def test_pr2871_fixture_is_all_ticked_without_sentinel():
    body = _PR2871.read_text()
    assert armable.all_rows_ticked(body)
    assert armable.manual_testing_clearance(body, changed_files=()) == "HELD"


def test_pr2871_fixture_gets_exactly_one_sentinel_line():
    body = _PR2871.read_text()
    out, changed = mt.upsert_ticked_sentinel(body)
    assert changed is True
    assert armable.manual_testing_clearance(out, changed_files=()) == "CLEARED"
    lines = body.splitlines()
    at = next(i for i, l in enumerate(lines) if l.startswith("## Manual Testing"))
    expected = lines[:at + 1] + ["", classify.MANUAL_TESTING_SENTINEL_TICKED] + lines[at + 1:]
    assert out.splitlines() == expected


def test_ticked_sentinel_pinned_in_shell_twin_test():
    here = Path(__file__).resolve()
    root = next(p for p in here.parents if (p / "bin" / "test-postplan-arm-conditions").is_file())
    text = (root / "bin" / "test-postplan-arm-conditions").read_text()
    assert text.count(classify.MANUAL_TESTING_SENTINEL_TICKED) >= 2
