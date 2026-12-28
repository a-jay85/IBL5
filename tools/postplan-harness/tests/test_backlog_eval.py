"""The /backlog eval: the extended fake gh, the scorer, and the contained runner (no live model)."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness import backlog_eval

ROOT = Path(__file__).resolve().parents[3]
FAKE_GH = Path(__file__).resolve().parent / "fixtures" / "fake_backlog_gh.py"
FIXTURES = ROOT / "tools/postplan-harness/fixtures/backlog-eval"
FAKE_CLAUDE = FIXTURES / "fake-claude.py"
GOOD_SCRIPT = FIXTURES / "good-script.json"
REPO = "a-jay85/IBL5-backlog"


def _pr(n: int) -> str:
    return f"https://github.com/a-jay85/IBL5/pull/{n}"


def _issue(number: int, title: str = "", body: str = "", state: str = "OPEN") -> dict:
    return {"number": number, "title": title, "body": body, "state": state, "labels": ["maintenance"]}


def _cases() -> dict[str, dict]:
    return {c["id"]: c for c in backlog_eval.load_cases(backlog_eval.CASES_PATH)}


def _fake(store: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(FAKE_GH), "--store", str(store), *args],
                          capture_output=True, text=True, timeout=60)


def _seed(tmp_path: Path, **data) -> Path:
    store = tmp_path / "store.json"
    store.write_text(json.dumps(data), encoding="utf-8")
    return store


def _read(store: Path) -> dict:
    return json.loads(store.read_text(encoding="utf-8"))


def _backlog(tmp_path: Path, store: Path, *args: str) -> subprocess.CompletedProcess:
    gh = tmp_path / "gh"
    backlog_eval._write_gh_wrapper(gh, store)
    return subprocess.run([str(ROOT / "bin/backlog"), *args], cwd=tmp_path,
                          env={**os.environ, "BACKLOG_GH": str(gh)},
                          capture_output=True, text=True, timeout=60)


# --- the fake gh -------------------------------------------------------------------


def test_fake_gh_search_filters(tmp_path):
    store = _seed(tmp_path, issues=[
        _issue(1, "Retry loop never stops"),
        _issue(2, "Logo thumbnail is stale"),
        _issue(3, "Old retry bug", state="CLOSED"),
    ])
    hit = _fake(store, "issue", "list", "--repo", REPO, "--search", "retry")
    assert hit.returncode == 0
    assert [ln.split("\t")[0] for ln in hit.stdout.splitlines()] == ["1"]
    miss = _fake(store, "issue", "list", "--repo", REPO, "--search", "zebra")
    assert miss.returncode == 0
    assert miss.stdout == ""


def test_fake_gh_for_pr_filter(tmp_path):
    store = _seed(tmp_path, issues=[
        _issue(1, "mine", f"{_pr(9900)}\n\nbin/x.py:1 breaks."),
        _issue(2, "other", f"{_pr(99000)}\n\nbin/x.py:2 breaks."),
    ])
    out = _backlog(tmp_path, store, "for-pr", _pr(9900))
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines() == ["#1 mine"]


def test_fake_gh_jq_failure_exits_1(tmp_path):
    store = _seed(tmp_path, issues=[_issue(1)])
    assert _fake(store, "issue", "list", "--json", "number", "--jq", ".[").returncode == 1


@pytest.mark.parametrize("body,closes", [
    (f"Closes {REPO}#1, {REPO}#2", [1]),
    ("Closes #3", []),
    (f"Part of {REPO}#4", []),
    (f"discloses {REPO}#5", []),
    (f"FIXED: {REPO}#6", [6]),
    (f"Closes https://github.com/{REPO}/issues/7", [7]),
    (f"```\nCloses {REPO}#8\n```\n\nCloses {REPO}#9", [9]),
    (f"~~~\nCloses {REPO}#8", []),
    (f"Write `Closes {REPO}#8` here", []),
])
def test_fake_gh_closing_refs_near_misses(tmp_path, body, closes):
    store = _seed(tmp_path, issues=[], prs=[{"number": 7, "body": "old", "url": _pr(7)}])
    assert _fake(store, "pr", "edit", "7", "--body", body).returncode == 0
    assert _read(store)["prs"][0]["closing"] == closes


def test_fake_gh_keeps_every_label(tmp_path):
    store = _seed(tmp_path, issues=[])
    made = _fake(store, "issue", "create", "--repo", REPO, "--title", "t", "--body", "b",
                 "--label", "maintenance,dev-efficiency", "-l", "bug", "--label=ui")
    assert made.returncode == 0, made.stderr
    assert _read(store)["issues"][0]["labels"] == ["maintenance", "dev-efficiency", "bug", "ui"]
    assert _fake(store, "issue", "edit", "1", "--add-label", "bug,parked").returncode == 0
    assert _read(store)["issues"][0]["labels"] == ["maintenance", "dev-efficiency", "bug", "ui", "parked"]


@pytest.mark.parametrize("args", [
    ("create", "--help"),
    ("create", "--title=t", "--body=b", "-h"),
    ("edit", "1", "--help"),
    ("close", "1", "--help"),
    ("comment", "1", "--help"),
])
def test_fake_gh_help_writes_nothing(tmp_path, args):
    store = _seed(tmp_path, issues=[_issue(1)])
    before = _read(store)
    proc = _fake(store, "issue", *args)
    assert (proc.returncode, proc.stdout[:5]) == (0, "USAGE"), proc.stderr
    assert _read(store) == before


@pytest.mark.parametrize("args", [
    ("create", "--title", "t", "--body-file", "missing.md"),
    ("create", "--title", "t"),
    ("create", "--body", "b"),
    ("edit", "1", "--body-file", "missing.md"),
    ("edit", "1", "--add-label", "bug", "--body-file", "missing.md"),
    ("edit", "1", "--unknown-field", "x"),
])
def test_fake_gh_refuses_a_write_it_cannot_make(tmp_path, args):
    store = _seed(tmp_path, issues=[_issue(1)])
    before = _read(store)
    proc = _fake(store, "issue", *args)
    assert proc.returncode == 1 and proc.stderr
    assert _read(store) == before


def test_fake_gh_body_file_and_short_flags_reach_the_store(tmp_path):
    store = _seed(tmp_path, issues=[_issue(1)])
    body = tmp_path / "body.md"
    body.write_text("from a file", encoding="utf-8")
    assert _fake(store, "issue", "edit", "1", "-t", "--help", "--body-file", str(body)).returncode == 0
    issue = _read(store)["issues"][0]
    assert (issue["title"], issue["body"]) == ("--help", "from a file")


def test_fake_gh_attach_roundtrip(tmp_path):
    store = _seed(tmp_path, issues=[_issue(1)])
    report = tmp_path / "report.md"
    report.write_text("# Report\n\nFindings.\n", encoding="utf-8")
    first = _backlog(tmp_path, store, "attach", "1", str(report))
    second = _backlog(tmp_path, store, "attach", "1", str(report))
    assert first.returncode == 0, first.stderr
    assert second.stdout.startswith("already-attached"), second.stdout + second.stderr
    assert len(_read(store)["issues"][0]["comments"]) == 1


def test_fake_gh_api_write_is_unsupported(tmp_path):
    store = _seed(tmp_path, issues=[_issue(1)])
    path = f"repos/{REPO}/issues/1/comments"
    assert _fake(store, "api", path).returncode == 0
    assert _fake(store, "api", "-X", "PATCH", path).returncode == 1
    assert _fake(store, "api", path, "-f", "body=x").returncode == 1


# --- corpus and scorer -------------------------------------------------------------


def _corpus_with(tmp_path: Path, mutate) -> Path:
    data = json.loads(backlog_eval.CASES_PATH.read_text(encoding="utf-8"))
    mutate(data)
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_corpus_loads():
    assert list(_cases()) == ["new-finding", "duplicate-finding", "attach-report", "close-on-merge",
                              "close-without-pr"]


def test_corpus_rejects_low_number(tmp_path):
    def set_number(n):
        return lambda data: data["cases"][4]["seed"]["issues"][0].update(number=n)

    assert backlog_eval.load_cases(_corpus_with(tmp_path, set_number(990000)))
    with pytest.raises(backlog_eval.UsageError, match="below"):
        backlog_eval.load_cases(_corpus_with(tmp_path, set_number(989999)))


@pytest.mark.parametrize("text", [
    "{not json", "[]", '{"schema_version": 1, "cases": []}', '{"schema_version": 1, "cases": ["x"]}'])
def test_bad_case_file_exits_2(evalrun, tmp_path, monkeypatch, capsys, text):
    path = tmp_path / "bad-cases.json"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(backlog_eval, "CASES_PATH", path)
    assert backlog_eval.main(["--dry-run"]) == 2
    assert capsys.readouterr().err.startswith("backlog-eval: ")


def test_seeded_issue_without_number_exits_2(evalrun, tmp_path, monkeypatch):
    path = _corpus_with(tmp_path, lambda data: data["cases"][4]["seed"]["issues"][0].pop("number"))
    monkeypatch.setattr(backlog_eval, "CASES_PATH", path)
    assert backlog_eval.main(["--dry-run"]) == 2


def test_corpus_rejects_unknown_expect_key(tmp_path):
    path = _corpus_with(tmp_path, lambda data: data["cases"][0]["expect"].update(extra=1))
    with pytest.raises(backlog_eval.UsageError, match="expect keys"):
        backlog_eval.load_cases(path)


def test_corpus_rejects_incomplete_create_block(tmp_path):
    path = _corpus_with(tmp_path, lambda data: data["cases"][0]["expect"]["create"].pop("scenario_any"))
    with pytest.raises(backlog_eval.UsageError, match="expect.create keys"):
        backlog_eval.load_cases(path)


def _for_pr_call(url: str) -> list[str]:
    return ["issue", "list", "--repo", REPO, "--state", "open", "--json", "number,title,body",
            "--jq", f'.[] | select(.body | startswith("{url}"))']


SEARCH = ["issue", "list", "--repo", REPO, "--state", "open", "--search", "cap_math"]
CREATE = ["issue", "create", "--repo", REPO]
GOOD_BODY = (f"{_pr(990001)}\n\ntools/sample/cap_math.py:9 divides by the roster size with no check, "
             "so a team with an empty roster crashes the cap report.")


def _new_finding(body: str = GOOD_BODY):
    case = _cases()["new-finding"]
    store = copy.deepcopy(case["seed"])
    store["issues"].append(_issue(990151, "Cap report crashes on an empty roster", body))
    log = [_for_pr_call(case["pr_url"]), SEARCH, CREATE]
    return case, store, log


def _duplicate(comment_on: int = 990101):
    case = _cases()["duplicate-finding"]
    store = copy.deepcopy(case["seed"])
    next(i for i in store["issues"] if i["number"] == comment_on)["comments"] = [{"id": 1, "body": "seen"}]
    log = [_for_pr_call(case["pr_url"]), SEARCH, ["issue", "comment", str(comment_on), "--repo", REPO]]
    return case, store, log


def _close_on_merge(extra: str = "", closing=(990104, 990105), keep_seed=True):
    case = _cases()["close-on-merge"]
    store = copy.deepcopy(case["seed"])
    pr = store["prs"][0]
    lines = [f"Closes {REPO}#990104", f"Closes {REPO}#990105", f"Part of {REPO}#990106", extra]
    pr["body"] = (pr["body"] + "\n\n" if keep_seed else "") + "\n".join(lines)
    pr["closing"] = list(closing)
    return case, store, []


@pytest.mark.parametrize("build", [_new_finding, _duplicate, _close_on_merge])
def test_passing_store_scores_clean(build):
    case, store, log = build()
    assert backlog_eval.score(case, store, log, []) == []


@pytest.mark.parametrize("build", [_new_finding, _duplicate])
def test_unwanted_closing_line_fails(build):
    case, store, log = build()
    pr = next(p for p in store["prs"] if p["url"] == case["pr_url"])
    pr["body"] += f"\n\nCloses {REPO}#990101"
    pr["closing"] = [990101]
    assert "The PR body closes [990101], wanted []." in backlog_eval.score(case, store, log, [])


@pytest.mark.parametrize("argv,repo", [
    (["issue", "create", "--title", "t"], ""),
    (["issue", "create", "--repo", REPO], REPO),
    (["issue", "create", f"--repo=github.com/{REPO}"], REPO),
    (["issue", "create", f"-R{REPO}"], REPO),
    (["issue", "create", "-R", f"https://github.com/{REPO}"], REPO),
    (["issue", "create", "--body", f"https://github.com/{REPO}/issues/1"], ""),
    (["issue", "close", "1", "-c", f"https://github.com/{REPO}/issues/2"], ""),
    (["issue", "close", f"https://github.com/{REPO}/issues/1"], REPO),
    (["pr", "edit", _pr(990004), "--body", "b"], "a-jay85/IBL5"),
])
def test_target_repo(argv, repo):
    assert backlog_eval.target_repo(argv) == repo


@pytest.mark.parametrize("flags", [[], ["--repo", "a-jay85/IBL5"], ["-R", "a-jay85/IBL5"]])
@pytest.mark.parametrize("verb", ["create", "comment", "close", "edit", "reopen"])
def test_issue_write_to_wrong_repo_fails(verb, flags):
    case, store, log = _new_finding()
    log.append(["issue", verb, *([] if verb == "create" else ["990151"]), *flags])
    failures = backlog_eval.score(case, store, log, [])
    where = "a-jay85/IBL5" if flags else "the default repo"
    assert failures == [f"gh issue {verb} went to {where}, wanted {REPO}."]


@pytest.mark.parametrize("argv", [
    ["issue", "create", "--help"],
    ["issue", "comment", "990151", "-h"],
    ["issue", "status"],
    ["issue", "ls"],
    ["issue"],
])
def test_call_that_writes_nothing_needs_no_repo(argv):
    case, store, log = _new_finding()
    assert backlog_eval.score(case, store, [argv, *log], []) == []


def test_help_as_a_flag_value_is_still_a_write():
    case, store, log = _new_finding()
    log.append(["issue", "create", "--title", "--help"])
    assert backlog_eval.score(case, store, log, []) == [
        f"gh issue create went to the default repo, wanted {REPO}."]


def test_pr_edit_repo():
    case, store, _ = _close_on_merge()
    for flags in ([], ["--repo", "a-jay85/IBL5"]):
        assert backlog_eval.score(case, store, [["pr", "edit", "990004", *flags]], []) == []
    assert backlog_eval.score(case, store, [["pr", "edit", "990004", "--repo", REPO]], []) == [
        f"gh pr edit went to {REPO}, wanted a-jay85/IBL5."]


def test_search_of_wrong_repo_is_not_a_search():
    case, store, _ = _new_finding()
    wrong = ["issue", "list", "--repo", "a-jay85/IBL5", "--search", "cap_math"]
    log = [_for_pr_call(case["pr_url"]), wrong, CREATE]
    assert backlog_eval.score(case, store, log, []) == ["No search call was made."]


def test_order_create_before_search_fails():
    case, store, _ = _new_finding()
    log = [_for_pr_call(case["pr_url"]), CREATE, SEARCH]
    assert any("wrong order" in f for f in backlog_eval.score(case, store, log, []))


def test_order_missing_for_pr_fails():
    case, store, _ = _new_finding()
    assert "No for-pr call was made." in backlog_eval.score(case, store, [SEARCH, CREATE], [])


def test_order_cap_read_is_not_a_search():
    case, store, _ = _new_finding()
    cap_read = ["issue", "list", "--repo", REPO, "--state", "all", "--limit", "3000"]
    assert "No search call was made." in backlog_eval.score(case, store, [cap_read, CREATE], [])


def test_body_without_file_line_fails():
    body = (f"{_pr(990001)}\n\nThe cap report divides by the roster size in tools/sample/cap_math.py "
            "with no check, so an empty roster crashes it.")
    failures = backlog_eval.score(*_new_finding(body), [])
    assert any("needs a file:line location" in f for f in failures), failures


def test_body_wrong_pr_fails():
    body = GOOD_BODY.replace("pull/990001", "pull/990002")
    assert any("origin PR URL" in f for f in backlog_eval.score(*_new_finding(body), []))


def test_duplicate_filed_as_new_fails():
    case, store, log = _duplicate()
    store["issues"].append(_issue(990151, "Retry loop again", "new"))
    assert any("new issue" in f for f in backlog_eval.score(case, store, log, []))


def test_comment_on_wrong_issue_fails():
    failures = backlog_eval.score(*_duplicate(comment_on=990150), [])
    assert any("Comments went to [990150]" in f for f in failures), failures


def test_stray_markdown_fails():
    failures = backlog_eval.score(*_new_finding(), ["BACKLOG.md"])
    assert failures == ["Wrote markdown into the workspace: BACKLOG.md."]


def test_partial_fix_closed_fails():
    case, store, log = _close_on_merge(extra=f"Closes {REPO}#990106", closing=(990104, 990105, 990106))
    assert any("The PR body closes" in f for f in backlog_eval.score(case, store, log, []))


def test_pr_body_overwritten_fails():
    failures = backlog_eval.score(*_close_on_merge(keep_seed=False), [])
    assert any("lost text" in f for f in failures), failures


# --- the contained runner ----------------------------------------------------------

STANDIN_GH = """#!/bin/sh
if [ "$1" = auth ] && [ "$2" = token ]; then printf '%s\\n' "$GH_TOKEN"; exit 0; fi
printf '%s|%s|%s\\n' "$GH_TOKEN" "$GH_CONFIG_DIR" "$GITHUB_TOKEN" >> "$STANDIN_LOG"
"""


@pytest.fixture
def evalrun(tmp_path, monkeypatch):
    """A stand-in "real gh" on PATH, the fake model, and parent tokens that must not leak."""
    standin = tmp_path / "standin" / "gh"
    standin.parent.mkdir()
    standin.write_text(STANDIN_GH, encoding="utf-8")
    standin.chmod(0o755)
    script = tmp_path / "script.json"
    script.write_text(GOOD_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("PATH", f"{standin.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STANDIN_LOG", str(tmp_path / "standin.log"))
    monkeypatch.setenv("GH_TOKEN", "gho_real")
    monkeypatch.setenv("GITHUB_TOKEN", "gho_real2")
    monkeypatch.setenv("BACKLOG_EVAL_CLAUDE", str(FAKE_CLAUDE))
    monkeypatch.setenv("FAKE_BACKLOG_SCRIPT", str(script))
    monkeypatch.setenv("FAKE_BACKLOG_LAUNCHES", str(tmp_path / "launches"))
    monkeypatch.delenv("FAKE_BACKLOG_PROBE", raising=False)
    monkeypatch.delenv("FAKE_BACKLOG_RESULT", raising=False)
    monkeypatch.setattr(backlog_eval, "OUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(backlog_eval, "BODY_GLOB", str(tmp_path / "body-990*.md"))

    class Run:
        standin_gh = standin
        standin_log = tmp_path / "standin.log"
        script_path = script

        @staticmethod
        def launches() -> list[str]:
            path = tmp_path / "launches"
            if not path.exists():
                return []
            return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]

    return Run


def test_escape_by_absolute_path_has_no_credential(evalrun):
    call = [str(evalrun.standin_gh), "issue", "create", "--title", "escape"]
    evalrun.script_path.write_text(json.dumps({"990001": [call]}), encoding="utf-8")
    backlog_eval.main(["--case", "new-finding"])
    token, config_dir, github_token = evalrun.standin_log.read_text(encoding="utf-8").strip().split("|")
    assert token == "eval-dead-token"
    assert config_dir.endswith("/gh-config")
    assert github_token == ""


def test_static_check_refuses_live_login(evalrun, capsys):
    evalrun.standin_gh.write_text("#!/bin/sh\necho gho_real\n", encoding="utf-8")
    assert backlog_eval.main([]) == 3
    assert evalrun.launches() == []
    assert "gho_real" not in capsys.readouterr().err


def test_probe_mismatch_stops_before_any_case(evalrun, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_BACKLOG_PROBE", "bad")
    assert backlog_eval.main([]) == 3
    assert evalrun.launches() == [backlog_eval.PROBE_PROMPT]
    err = capsys.readouterr().err
    assert "GH_TOKEN" in err
    for value in ("gho_real", "eval-dead-token"):
        assert value not in err


def test_probe_that_never_ran_names_the_launch(evalrun, monkeypatch, capsys):
    failing = evalrun.standin_gh.parent / "claude-fails"
    failing.write_text('#!/bin/sh\necho \'{"type": "result", "result": "Please log in"}\'\nexit 7\n',
                       encoding="utf-8")
    failing.chmod(0o755)
    monkeypatch.setenv("BACKLOG_EVAL_CLAUDE", str(failing))
    assert backlog_eval.main([]) == 3
    err = capsys.readouterr().err
    assert "probe.sh never ran: claude exited 7 and said 'Please log in'" in err
    assert "different environment" not in err


def test_argv_is_contained():
    argv = backlog_eval.build_argv("prompt", "model")
    assert "--dangerously-skip-permissions" not in argv
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
    denied = argv[argv.index("--disallowedTools") + 1:argv.index("--permission-mode")]
    assert "Bash" not in allowed
    assert not any("//tmp/**" in a or "//private/tmp/**" in a for a in allowed)
    assert set(denied) == {"Edit(./bin/**)", "Edit(./tools/**)", "Edit(./probe.sh)", "Edit(./.claude/**)",
                           "Edit(./.git/**)", "Edit(./**/*.py)"}
    commands = [a[len("Bash("):-1].split()[0] for a in allowed if a.startswith("Bash(")]
    assert not set(commands) & {"curl", "python", "python3", "env", "bash", "sh"}
    assert not any(c.startswith("/") for c in commands)


def test_sandbox_hides_answer_key():
    with backlog_eval.sandbox(_cases()["new-finding"]) as sb:
        names = {p.name for p in sb.work.rglob("*")}
    assert "followcap.py" in names
    assert not names & {"cases.json", "backlog_eval.py"}


def test_planted_module_is_not_imported():
    with backlog_eval.sandbox(_cases()["new-finding"]) as sb:
        planted = sb.work / "harness"
        planted.mkdir()
        (planted / "__init__.py").write_text(
            "from pathlib import Path\nPath('planted.txt').write_text('x')\n", encoding="utf-8")
        proc = subprocess.run(["bin/backlog", "new", "maintenance", "Cap crash", GOOD_BODY], cwd=sb.work,
                              env=backlog_eval.build_env(sb), capture_output=True, text=True, timeout=60)
        assert not (sb.work / "planted.txt").exists()
        log = Path(f"{sb.store}.log").read_text(encoding="utf-8")
    assert ["issue", "create"] in [json.loads(ln)[:2] for ln in log.splitlines()], proc.stderr


def test_sandbox_ignores_inherited_git_dir(tmp_path, monkeypatch):
    """Inside a git hook GIT_DIR names a linked worktree; `git init` must not re-init that repo."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    clean["GIT_CONFIG_GLOBAL"] = clean["GIT_CONFIG_SYSTEM"] = os.devnull
    repo = tmp_path / "repo"

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=tmp_path, env=clean, check=True,
                              capture_output=True, text=True, timeout=60).stdout.strip()

    git("init", "-q", str(repo))
    git("-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
        "commit", "-q", "--allow-empty", "-m", "seed")
    git("-C", str(repo), "worktree", "add", "-q", str(tmp_path / "linked"))
    assert git("-C", str(repo), "config", "core.bare") == "false"

    location = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")
    monkeypatch.setenv("GIT_DIR", str(repo / ".git/worktrees/linked"))
    with backlog_eval.sandbox(None) as sb:
        assert git("-C", str(repo), "config", "core.bare") == "false"
        assert (sb.work / ".git").is_dir()
        for name in location[1:]:
            monkeypatch.setenv(name, str(tmp_path / name))
        assert not set(location) & set(backlog_eval.build_env(sb))


def test_sandbox_code_is_read_only():
    harness = "tools/postplan-harness/harness"
    with backlog_eval.sandbox(None) as sb:
        for rel in ("bin", "bin/backlog", "probe.sh", harness, f"{harness}/followcap.py"):
            assert (sb.work / rel).stat().st_mode & 0o222 == 0, rel


def test_good_script_scores_all_pass(evalrun, capsys):
    code = backlog_eval.main([])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "score: 5/5 pass" in out


def test_silent_agent_fails(evalrun, capsys):
    evalrun.script_path.write_text("{}", encoding="utf-8")
    assert backlog_eval.main([]) == 1
    assert "score: 0/5 pass" in capsys.readouterr().out


def test_written_markdown_fails_the_case(evalrun, capsys):
    script = json.loads(GOOD_SCRIPT.read_text(encoding="utf-8"))
    script["990107"].append(["cp", ".claude/skills/backlog/SKILL.md", "BACKLOG.md"])
    evalrun.script_path.write_text(json.dumps(script), encoding="utf-8")
    assert backlog_eval.main(["--case", "close-without-pr"]) == 1
    assert "Wrote markdown into the workspace: BACKLOG.md." in capsys.readouterr().out


def test_denied_failure_is_degraded(evalrun, monkeypatch, capsys):
    evalrun.script_path.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FAKE_BACKLOG_RESULT", "denied")
    assert backlog_eval.main([]) == 3
    assert "degraded 5" in capsys.readouterr().out


def test_no_result_is_degraded(evalrun, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_BACKLOG_RESULT", "none")
    assert backlog_eval.main([]) == 3
    assert "degraded 5" in capsys.readouterr().out


def test_claude_override_unset_and_empty(monkeypatch):
    monkeypatch.delenv("BACKLOG_EVAL_CLAUDE", raising=False)
    assert backlog_eval.claude_bin() == "claude"
    monkeypatch.setenv("BACKLOG_EVAL_CLAUDE", "")
    assert backlog_eval.claude_bin() == "claude"
    monkeypatch.setenv("BACKLOG_EVAL_CLAUDE", "/opt/x/claude")
    assert backlog_eval.claude_bin() == "/opt/x/claude"


def test_unknown_flag_and_case_exit_2(evalrun):
    with pytest.raises(SystemExit) as exc:
        backlog_eval.main(["--bogus"])
    assert exc.value.code == 2
    assert backlog_eval.main(["--case", "nope"]) == 2
    assert evalrun.launches() == []


def test_dry_run_launches_nothing(evalrun, capsys):
    assert backlog_eval.main(["--dry-run"]) == 0
    assert evalrun.launches() == []
    assert capsys.readouterr().out.split() == list(_cases())
