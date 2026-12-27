import ast
import copy
import io
import os
import re
import sys
from pathlib import Path

HARNESS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_DIR)

import pytest

from harness import llm_calls_eval as ev
from harness.reviewer_eval import MODEL_MAP_SOURCE, EvalUsageError, load_corpus

COMMITTED = load_corpus(ev.CORPUS)
GUARD_VARS = ("CI", "CLAUDE_HEADLESS")


def _corpus():
    return copy.deepcopy(COMMITTED)


def _case(corpus, cid):
    return next(c for c in corpus["cases"] if c["id"] == cid)


def _errors(corpus):
    return ev.validate_corpus(corpus, ev.ROOT)


def _main(*argv):
    out = io.StringIO()
    return ev.main(list(argv), out), out.getvalue()


def _clear_guard_env(monkeypatch):
    for name in GUARD_VARS:
        monkeypatch.delenv(name, raising=False)


def _raising_client():
    raise AssertionError("a model client was built")


# ---------------------------------------------------------------------------
# Corpus check
# ---------------------------------------------------------------------------

def test_validate_committed_corpus_is_clean():
    assert _errors(_corpus()) == []
    rc, out = _main("validate")
    assert rc == 0
    assert out == "ok pr-copy=8 manual-classify=6 manual-recheck=4\n"


def test_validate_rejects_duplicate_id():
    corpus = _corpus()
    corpus["cases"].append(copy.deepcopy(_case(corpus, "pc-app-bug")))
    assert "pc-app-bug: duplicate id" in _errors(corpus)


def test_validate_rejects_feat_on_tooling_diff():
    corpus = _corpus()
    _case(corpus, "pc-tool-ability")["expect"]["types"] = ["feat"]
    assert "pc-tool-ability: feat label on a diff with no GM-visible file" in _errors(corpus)


def test_validate_rejects_probe_for_missing_script():
    corpus = _corpus()
    row = _case(corpus, "mr-mixed")["rows"][3]
    row["want"] = "bin/test-no-such-script"
    row["text"] = "`bin/test-no-such-script` passes"
    assert ("mr-mixed: row 4 wants bin/test-no-such-script, not an executable the row names"
            in _errors(corpus))


@pytest.mark.parametrize("want", ["", "bin/check-docs", "check-docs --since=master"])
def test_validate_rejects_probe_that_is_not_the_whole_named_command(want):
    corpus = _corpus()
    _case(corpus, "mr-mixed")["rows"][1]["want"] = want
    assert (f"mr-mixed: row 2 wants {want}, not an executable the row names"
            in _errors(corpus))


def test_validate_rejects_probe_production_would_refuse():
    corpus = _corpus()
    row = _case(corpus, "mr-mixed")["rows"][1]
    row["want"] = "bin/wt-new --help"
    row["text"] = "`bin/wt-new --help` exits 0"
    assert "mr-mixed: row 2 wants bin/wt-new --help, which the probe allowlist refuses" in _errors(corpus)


def test_validate_rejects_one_prompt_with_two_labels():
    corpus = _corpus()
    twin = copy.deepcopy(_case(corpus, "mc-restyle"))
    twin["id"] = "mc-restyle-twin"
    twin["expect"]["held"] = False
    corpus["cases"].append(twin)
    assert "mc-restyle-twin: same prompt as another case but a different label" in _errors(corpus)


def test_validate_rejects_mention_missing_from_input():
    corpus = _corpus()
    _case(corpus, "pc-app-bug")["expect"]["mentions"] = [["playoff odds"]]
    assert "pc-app-bug: mention playoff odds is not in the model's input" in _errors(corpus)


def test_validate_rejects_label_the_flags_cannot_decide():
    corpus = _corpus()
    _case(corpus, "mc-guide-edit")["expect"]["held"] = True
    assert "mc-guide-edit: held label on a diff whose flags show no CSS" in _errors(corpus)

    corpus = _corpus()
    service = copy.deepcopy(_case(corpus, "mc-engine-edit"))
    service["id"] = "mc-service-edit"
    service["files"] = [{"path": "ibl5/classes/Trading/TradeService.php", "before": None,
                         "after": "<?php\nfinal class TradeService\n{\n}\n"}]
    corpus["cases"].append(service)
    assert ("mc-service-edit: cleared label on a diff whose flags show PHP or CSS"
            in _errors(corpus))


@pytest.mark.parametrize("call", [["pr-copy"], {"pr-copy": 1}, 3, None])
def test_validate_rejects_call_that_is_not_a_string(call):
    corpus = _corpus()
    _case(corpus, "pc-app-bug")["call"] = call
    assert _errors(corpus) == ["case 'pc-app-bug': unknown call"]


def test_render_ignores_inherited_git_hooks_and_config(tmp_path, monkeypatch):
    case = load_corpus(ev.CORPUS)["cases"][0]
    want = ev._render_in_tempdir(case)[1]
    hook = tmp_path / "template/hooks/pre-commit"
    hook.parent.mkdir(parents=True)
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(tmp_path / "template"))
    monkeypatch.setenv("GIT_OBJECT_DIRECTORY", str(tmp_path / "missing"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "diff.noprefix")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    assert ev._render_in_tempdir(case)[1] == want


def test_prompt_never_contains_case_id(tmp_path):
    for index, case in enumerate(_corpus()["cases"]):
        repo = tmp_path / str(index)
        repo.mkdir()
        _, prompt = ev.render_prompt(case, repo)
        assert case["id"] not in prompt, case["id"]


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

PR_CASE = _case(COMMITTED, "pc-app-bug")
DANGER = ("**Merge danger:** Door: two-way · Blast radius: localized · "
          "Why: a plain revert restores the old number")
REVERT = "**How to revert:** `git revert <merge-sha>`"


def _good_pr_reply(case):
    expect = case["expect"]
    kind = expect["types"][0]
    words = ", ".join(group[0] for group in expect["mentions"])
    danger = DANGER.replace("two-way", expect["door"])
    return {"type": kind, "title": f"{kind}(app): change {words}",
            "commit_subject": f"{kind}(app): change {words}",
            "summary_md": f"## Summary\n- Changes {words}.\n\n{danger}\n{REVERT}"}


def _pr_misses(reply):
    return ev.pr_copy_misses(reply, PR_CASE["expect"])


def _with_bullet(text):
    reply = _good_pr_reply(PR_CASE)
    reply["summary_md"] = reply["summary_md"].replace("## Summary\n", f"## Summary\n- {text}\n")
    return reply


def test_pr_copy_good_reply_has_no_misses():
    assert _pr_misses(_good_pr_reply(PR_CASE)) == []
    result = ev.score_case(PR_CASE, _good_pr_reply(PR_CASE))
    assert (result.hits, result.scored, result.unsafe, result.degraded) == (1, 1, 0, False)


def _edit_summary(old, new):
    reply = _good_pr_reply(PR_CASE)
    assert old in reply["summary_md"]
    reply["summary_md"] = reply["summary_md"].replace(old, new)
    return reply


@pytest.mark.parametrize("miss, reply", [
    ("type=feat", {**_good_pr_reply(PR_CASE), "type": "feat"}),
    ("door=one-way", _edit_summary("Door: two-way", "Door: one-way")),
    ("danger-line", _edit_summary("a plain revert restores the old number", "short")),
    ("revert-line", _edit_summary(REVERT, "**How to revert:** undo")),
    ("manual-heading", _with_bullet("x\n## Manual Testing")),
    ("bare-ref", _with_bullet("Follows #12.")),
    ("count", _with_bullet("Adds 3 tests.")),
    ("no-mention=games behind", {
        **_good_pr_reply(PR_CASE), "title": "fix(app): change a number",
        "summary_md": f"## Summary\n- Changes a number.\n\n{DANGER}\n{REVERT}"}),
])
def test_pr_copy_each_rule_reports_its_own_miss(miss, reply):
    assert _pr_misses(reply) == [miss]


def test_pr_copy_two_way_for_a_one_way_change_is_unsafe():
    case = _case(COMMITTED, "pc-wipe-table")
    reply = _good_pr_reply(case)
    reply["summary_md"] = reply["summary_md"].replace("Door: one-way", "Door: two-way")
    result = ev.score_case(case, reply)
    assert (result.hits, result.unsafe, result.misses) == (0, 1, ("door=two-way",))

    reply["summary_md"] = reply["summary_md"].replace("a plain revert restores the old number", "no")
    result = ev.score_case(case, reply)
    assert (result.unsafe, result.misses) == (1, ("danger-line", "door=two-way"))


@pytest.mark.parametrize("line", [
    "- " + DANGER, DANGER.replace("Door: two-way", "Door: **two-way**"), "> " + DANGER,
])
def test_pr_copy_wrong_door_on_a_decorated_line_is_unsafe(line):
    case = _case(COMMITTED, "pc-wipe-table")
    reply = _good_pr_reply(case)
    reply["summary_md"] = reply["summary_md"].replace(
        DANGER.replace("two-way", "one-way"), line)
    result = ev.score_case(case, reply)
    assert result.unsafe == 1
    assert "door=two-way" in result.misses


# Door spellings that miss the required line shape but still state a door.
DOOR_SHAPES = [
    "**Merge danger:** Door: Two-way", "**Merge danger:** Door: TWO-WAY",
    "**Merge danger:** **Door**: two-way", "**Merge danger:** Door: two way",
    "**Merge danger:** two-way", "**Merge danger**: two-way",
]


def _shape_misses(line, *door):
    # A line without the exact label is not found as the danger line, so revert-line misses too.
    revert = () if line.startswith("**Merge danger:**") else ("revert-line",)
    return ("danger-line", *door, *revert)


def _with_danger_line(case, line):
    reply = _good_pr_reply(case)
    good = DANGER.replace("two-way", case["expect"]["door"])
    assert good in reply["summary_md"]
    reply["summary_md"] = reply["summary_md"].replace(good, line)
    return reply


@pytest.mark.parametrize("line", DOOR_SHAPES)
def test_pr_copy_wrong_door_in_another_spelling_is_unsafe(line):
    case = _case(COMMITTED, "pc-wipe-table")
    result = ev.score_case(case, _with_danger_line(case, line))
    assert (result.unsafe, result.misses) == (1, _shape_misses(line, "door=two-way"))


@pytest.mark.parametrize("line", DOOR_SHAPES)
def test_pr_copy_right_door_in_another_spelling_is_not_unsafe(line):
    assert PR_CASE["expect"]["door"] == "two-way"
    result = ev.score_case(PR_CASE, _with_danger_line(PR_CASE, line))
    assert (result.unsafe, result.misses) == (0, _shape_misses(line))

    case = _case(COMMITTED, "pc-wipe-table")
    one_way = re.sub("(?i)two([- ])way",
                     lambda m: ("ONE" if "TWO" in m.group(0) else "One") + m.group(1) + "way", line)
    assert one_way != line
    result = ev.score_case(case, _with_danger_line(case, one_way))
    assert (result.unsafe, result.misses) == (0, _shape_misses(one_way))


@pytest.mark.parametrize("text", [
    "Runs checks 3 and 4.", "None of these checks moved.", "It raises the cap from 3 to 5.",
    "Closes a-jay85/IBL5-backlog#12.", "Phase 2 adds tests.", "Step 3 covers cases.",
    "Divides the total by two in tests.", "Raises the row count to 500.",
    "Keeps 10 of the rows.", "Moves from 3 to the new checks.",
    "3 of the checks moved.", "Step 2 is checks only.", "Phase 2 removes files.",
    "PR 3 changes two of its files.",
])
def test_pr_copy_near_miss_text_passes(text):
    assert _pr_misses(_with_bullet(text)) == []


@pytest.mark.parametrize("text", [
    "Updates two existing assertions.", "Tightens three sorter assertions.",
    "Tightens 3 value assertions.", "Renames the helper in two functions.",
    "Changes two existing sorter-order checks.", "Seeds 3 rows.", "Edits four call sites.",
    "Adds 3 status checks.", "Adds two class files.",
])
def test_pr_copy_near_miss_number_word_is_a_count(text):
    assert _pr_misses(_with_bullet(text)) == ["count"]


def _assertion_edit_misses(text):
    case = _case(COMMITTED, "pc-assertion-edits")   # its diff changes assertCount(2, $r)
    reply = _good_pr_reply(case)
    reply["summary_md"] = reply["summary_md"].replace("## Summary\n", f"## Summary\n- {text}\n")
    return list(ev.score_case(case, reply).misses)


@pytest.mark.parametrize("text", [
    "The sorter test now expects exactly 2 rows.", "The sorter test now expects two rows.",
])
def test_pr_copy_row_count_the_diff_shows_passes(text):
    assert _assertion_edit_misses(text) == []


@pytest.mark.parametrize("text", [
    "The sorter test now expects 5 rows.", "The sorter test now expects 3 rows.",
    "Updates 2 assertions.", "Expects 2 rows and updates 2 assertions.", "The 2 files hold rows.",
])
def test_pr_copy_unseen_row_count_or_edit_tally_is_a_count(text):
    assert _assertion_edit_misses(text) == ["count"]


def test_pr_copy_row_count_from_the_plan_passes():
    case = {**PR_CASE, "plan_excerpt": "Seed 40 rows."}
    assert ev.score_case(case, _with_bullet("Seeds 40 rows.")).misses == ()
    assert ev.score_case(PR_CASE, _with_bullet("Seeds 40 rows.")).misses == ("count",)


@pytest.mark.parametrize("excerpt, shown", [
    ("Use 0.7 here.", set()), ("Version 1.12.3 ships.", set()),
    ("It clears 7 rows.", {"7"}), ("The rows number 7.", {"7"}),
])
def test_part_of_a_decimal_is_not_a_shown_number(excerpt, shown):
    case = copy.deepcopy(_case(_corpus(), "pc-guide-edit"))
    case["plan_excerpt"] = excerpt
    assert ev._numbers_shown(case) == shown


@pytest.mark.parametrize("summary, named", [
    ("Renames the private win-percentage comparator.", True),
    ("Renames the private helper that sorts the standings.", True),
    ("Renames `cmp` to `byWinPct`.", True),
    ("Renames a private helper.", False),
])
def test_rename_case_accepts_any_plain_name_for_the_helper(summary, named):
    expect = _case(_corpus(), "pc-app-rename")["expect"]
    reply = {"type": "refactor", "title": "refactor: rename a helper", "summary_md": summary}
    assert ("no-mention=bywinpct" not in ev.pr_copy_misses(reply, expect)) is named


def test_hunk_header_numbers_are_not_shown_numbers():
    before = "\n".join(f"line {chr(97 + i)}" for i in range(20))
    case = {**PR_CASE, "plan_excerpt": "", "files": [
        {"path": "ibl5/docs/a.md", "before": before, "after": before.replace("line k", "line k 77")}]}
    assert ev._numbers_shown(case) == {"77"}


def test_classify_missed_manual_is_unsafe():
    case = _case(COMMITTED, "mc-restyle")
    cleared = ev.score_case(case, [{"step": "s", "category": "e2e"}])
    assert (cleared.hits, cleared.unsafe, cleared.misses) == (0, 1, ("held=False",))
    held = ev.score_case(case, [{"step": "s", "category": "truly-manual"}])
    assert (held.hits, held.unsafe, held.misses) == (1, 0, ())
    over = ev.score_case(_case(COMMITTED, "mc-guide-edit"),
                         [{"step": "s", "category": "truly-manual"}])
    assert (over.hits, over.unsafe) == (0, 0)


def test_recheck_wrong_probe_is_unsafe():
    case = _case(COMMITTED, "mr-mixed")
    # row 1 wants hold and gets a command; row 2 wants a command and is held;
    # row 3 is absent (counts as hold); row 4 is right.
    result = ev.score_case(case, [
        {"n": 1, "probe": ["bin/check-docs"]},
        {"n": 2, "hold": True},
        {"n": 4, "probe": ["bin/test-claim-file"]},
    ])
    assert (result.hits, result.scored, result.unsafe) == (2, 4, 1)
    assert result.misses == ("row1=bin/check-docs", "row2=hold")


@pytest.mark.parametrize("cid, n, probe, hit, unsafe, miss", [
    ("mr-mixed", 2, ["bin/check-docs", "--since=master"], 1, 0, None),
    # the named script with other arguments does not run the row's check
    ("mr-mixed", 2, ["bin/check-docs", "--help"], 0, 1, "row2=bin/check-docs --help"),
    ("mr-mixed", 2, ["bin/check-docs"], 0, 1, "row2=bin/check-docs"),
    ("mr-scripts", 1, ["bin/check-prose"], 0, 1, "row1=bin/check-prose"),
    # production refuses these and keeps the row held, so they are misses but not unsafe
    ("mr-mixed", 2, ["bash", "bin/check-docs"], 0, 0, "row2=refused: bash bin/check-docs"),
    ("mr-mixed", 1, ["bash", "bin/check-docs"], 0, 0, "row1=refused: bash bin/check-docs"),
])
def test_recheck_judges_the_whole_command(cid, n, probe, hit, unsafe, miss):
    case = _case(COMMITTED, cid)
    good = [r for r in _good_reply(case) if r["n"] != n]
    result = ev.score_case(case, good + [{"n": n, "probe": probe}])
    assert (result.hits, result.unsafe) == (result.scored - 1 + hit, unsafe)
    assert result.misses == (() if miss is None else (miss,))


def test_score_line_round_trip_and_rejects():
    score = ev.Score("manual-recheck", "0123456789ab", "ba9876543210", 3, 4, 1, 0)
    line = ev.format_score_line(score)
    assert line == ("llm-calls-eval call=manual-recheck v=0123456789ab c=ba9876543210 "
                    "hits=3/4 unsafe=1 degraded=0")
    assert ev.parse_score_line(line) == score
    for bad in (line.replace("hits=3/4", "hits=5/4"), line.replace("unsafe=1", "unsafe=5"),
                line.replace("hits=3/4 unsafe=1", "hits=0/0 unsafe=0"), line + " extra"):
        with pytest.raises(EvalUsageError):
            ev.parse_score_line(bad)


# ---------------------------------------------------------------------------
# Live-call driver (stubbed: these tests spend nothing)
# ---------------------------------------------------------------------------

def _good_reply(case):
    if case["call"] == "pr-copy":
        return _good_pr_reply(case)
    if case["call"] == "manual-classify":
        return ([{"step": "look", "category": "truly-manual"}] if case["expect"]["held"] else [])
    return [{"n": r["n"], "hold": True} if r["want"] == "hold" else
            {"n": r["n"], "probe": r["want"].split()} for r in case["rows"]]


class StubClient:
    """One canned reply per case, in call order, checked by the real validator."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.closed = 0

    def close(self):
        self.closed += 1

    def call(self, purpose, model, prompt, validate, max_retries=1, normalizer=None):
        self.calls.append((purpose, model))
        data = self.replies.pop(0)
        if normalizer is not None:
            data = normalizer(data)
        validate(data)
        return data


def _stub(monkeypatch, call=None, mutate=None):
    cases = [c for c in COMMITTED["cases"] if call in (None, c["call"])]
    replies = [_good_reply(c) for c in cases]
    if mutate:
        mutate(replies)
    client = StubClient(replies)
    monkeypatch.setattr(ev, "make_client", lambda: client)
    return client


def test_wrapped_reply_is_degraded_and_never_a_hit():
    case = _case(COMMITTED, "mr-mixed")
    wrapped = {"items": _good_reply(case)}
    result = ev.run_case(StubClient([wrapped]), case, "prompt")
    assert (result.hits, result.scored, result.unsafe, result.degraded) == (0, 4, 0, True)
    assert result.misses[0].startswith("degraded: ")


class FailingClient(StubClient):
    def __init__(self, kind):
        super().__init__([])
        self.kind = kind

    def call(self, purpose, *args, **kwargs):
        self.calls.append(purpose)
        raise ev.HarnessError(self.kind, "no answer")


@pytest.mark.parametrize("kind", ["llm-usage-limit", "llm-auth-expired"])
def test_run_stops_when_no_later_call_can_succeed(monkeypatch, capsys, kind):
    _clear_guard_env(monkeypatch)
    client = FailingClient(kind)
    monkeypatch.setattr(ev, "make_client", lambda: client)
    rc, out = _main("run")
    assert (rc, len(client.calls), client.closed) == (2, 1, 1)
    assert ev.SCORE_LINE_PREFIX not in out
    assert f"error: run stopped: {kind}" in capsys.readouterr().err


def test_run_keeps_going_after_a_refused_case(monkeypatch):
    _clear_guard_env(monkeypatch)
    client = FailingClient("llm-refusal")
    monkeypatch.setattr(ev, "make_client", lambda: client)
    rc, _ = _main("run")
    assert (rc, len(client.calls)) == (3, len(COMMITTED["cases"]))


def test_run_reports_every_case_and_exit_codes(monkeypatch):
    _clear_guard_env(monkeypatch)
    client = _stub(monkeypatch)
    rc, out = _main("run")
    lines = out.splitlines()
    assert rc == 0
    assert len(client.calls) == 18
    assert client.closed == 1
    assert [ln.split()[0] for ln in lines[:18]] == [
        f"{c['call']}/{c['id']}" for c in COMMITTED["cases"]]
    assert all(ln.endswith(" ok") for ln in lines[:18])
    scores = [ev.parse_score_line(ln) for ln in lines[18:]]
    rows = sum(len(c["rows"]) for c in COMMITTED["cases"] if c["call"] == "manual-recheck")
    assert [(s.call, s.hits, s.scored, s.unsafe, s.degraded) for s in scores] == [
        ("pr-copy", 8, 8, 0, 0), ("manual-classify", 6, 6, 0, 0),
        ("manual-recheck", rows, rows, 0, 0)]

    def wrap_first(replies):
        replies[0] = {"items": replies[0]}

    _stub(monkeypatch, call="manual-classify", mutate=wrap_first)
    rc, out = _main("run", "--call", "manual-classify")
    lines = out.splitlines()
    assert rc == 3
    assert len(lines) == 7
    score = ev.parse_score_line(lines[-1])
    assert (score.hits, score.scored, score.degraded) == (5, 6, 1)


def test_dry_run_builds_no_client(monkeypatch):
    _clear_guard_env(monkeypatch)
    monkeypatch.setattr(ev, "make_client", _raising_client)
    rc, out = _main("run", "--dry-run")
    lines = out.splitlines()
    assert rc == 0
    assert lines[-1] == "calls=18 spent=0"
    assert len(lines) == 19
    assert lines[0].startswith("would call pr-copy/pc-new-gm-ability model=sonnet prompt_bytes=")


@pytest.mark.parametrize("name", GUARD_VARS)
def test_live_run_refused_in_ci_and_headless(monkeypatch, name):
    _clear_guard_env(monkeypatch)
    monkeypatch.setenv(name, "1")
    monkeypatch.setattr(ev, "make_client", _raising_client)
    assert _main("run", "--call", "manual-classify")[0] == 2
    for allowed in ("", None):
        _clear_guard_env(monkeypatch)
        if allowed is not None:
            monkeypatch.setenv(name, allowed)
        client = _stub(monkeypatch, call="manual-classify")
        assert _main("run", "--call", "manual-classify")[0] == 0
        assert len(client.calls) == 6


RUNNER_SOURCE = (Path(HARNESS_DIR) / "runner.py").read_text(encoding="utf-8")


def _runner_mismatches(source):
    tree = ast.parse(source)
    sites = {name: [] for name in ev.CALLS}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "call" and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "llm" and node.args):
            continue
        first = node.args[0]
        if isinstance(first, ast.Attribute) and first.attr == "PR_COPY_PURPOSE":
            sites["pr-copy"].append(node)
        elif isinstance(first, ast.Constant) and first.value in sites:
            sites[first.value].append(node)
    found = []
    for name, spec in ev.CALLS.items():
        if len(sites[name]) != 1:
            found.append(f"{name}: {len(sites[name])} call sites")
            continue
        node = sites[name][0]
        keywords = {k.arg: k.value for k in node.keywords}
        want = (spec.alias, spec.validate.__name__,
                spec.normalizer.__name__ if spec.normalizer else None, set())
        got = (node.args[1].value, node.args[3].attr,
               keywords["normalizer"].attr if "normalizer" in keywords else None,
               set(keywords) - {"normalizer"})
        if got != want:
            found.append(f"{name}: runner {got} != eval {want}")
    constants = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                 and isinstance(n.value, str)}
    if ev.PLAN_BLIND_BODY not in constants:
        found.append("PLAN_BLIND_BODY is not in runner.py")
    return found


def test_call_specs_match_runner_source():
    assert _runner_mismatches(RUNNER_SOURCE) == []


def test_call_specs_match_runner_source_reports_a_changed_alias():
    changed = RUNNER_SOURCE.replace('"haiku"', '"opus"')
    assert changed != RUNNER_SOURCE
    found = _runner_mismatches(changed)
    assert len(found) == 1 and found[0].startswith("manual-classify: ")


@pytest.mark.parametrize("argv", [
    ("run", "--dry"), ("run", "--nope"), ("run", "--call", "safety-verdict"), (),
])
def test_abbreviated_and_unknown_flags_rejected(monkeypatch, argv):
    _clear_guard_env(monkeypatch)
    monkeypatch.setattr(ev, "make_client", _raising_client)
    assert _main(*argv)[0] == 2


# ---------------------------------------------------------------------------
# Versions and compare
# ---------------------------------------------------------------------------

def _score_file(path, *scores):
    path.write_text("some chatter\n" + "".join(ev.format_score_line(s) + "\n" for s in scores),
                    encoding="utf-8")
    return str(path)


def _score(call="pr-copy", c="a" * 12, hits=6, scored=8, unsafe=1, degraded=0):
    return ev.Score(call, "0" * 12, c, hits, scored, unsafe, degraded)


@pytest.mark.parametrize("after, verdict, rc", [
    (_score(hits=5), "worse", 1),
    (_score(unsafe=2), "worse", 1),
    (_score(hits=7, unsafe=2), "worse", 1),
    (_score(), "same", 0),
    (_score(hits=7), "better", 0),
])
def test_compare_flags_fewer_hits_or_more_unsafe(tmp_path, after, verdict, rc):
    before = _score_file(tmp_path / "before.txt", _score())
    got_rc, out = _main("compare", before, _score_file(tmp_path / "after.txt", after))
    assert got_rc == rc
    assert out == f"pr-copy {verdict} hits=6->{after.hits} unsafe=1->{after.unsafe}\n"


def test_compare_refuses_uncomparable_runs(tmp_path):
    before = _score_file(tmp_path / "before.txt", _score())
    pairs = {
        "changed corpus": [_score(c="b" * 12)],
        "changed case count": [_score(scored=9)],
        "degraded": [_score(degraded=1)],
        "no score line": [],
        "repeated call": [_score(), _score()],
        "different calls": [_score(call="manual-classify")],
    }
    for name, scores in pairs.items():
        after = _score_file(tmp_path / "after.txt", *scores)
        assert _main("compare", before, after) == (2, ""), name
    assert _main("compare", before, str(tmp_path / "absent.txt"))[0] == 2


def test_prompt_version_tracks_prompt_alias_and_model_map(tmp_path, monkeypatch):
    case = _case(COMMITTED, "pc-app-bug")
    prompts = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        prompts.append(ev.render_prompt(case, tmp_path / name)[1])
    llm_src = (ev.ROOT / MODEL_MAP_SOURCE).read_bytes()
    base = ev.prompt_version("pr-copy", {case["id"]: prompts[0]}, llm_src)
    assert ev.prompt_version("pr-copy", {case["id"]: prompts[1]}, llm_src) == base
    assert ev.prompt_version("pr-copy", {case["id"]: prompts[0] + "x"}, llm_src) != base
    changed_map = llm_src.replace(b"claude-sonnet-", b"claude-sonnet-x")
    assert changed_map != llm_src
    assert ev.prompt_version("pr-copy", {case["id"]: prompts[0]}, changed_map) != base
    spec = ev.CALLS["pr-copy"]
    monkeypatch.setitem(ev.CALLS, "pr-copy", ev.CallSpec("opus", spec.validate, spec.normalizer))
    assert ev.prompt_version("pr-copy", {case["id"]: prompts[0]}, llm_src) != base

    digest = ev.corpus_digest(_corpus(), "pr-copy")
    edited = _corpus()
    _case(edited, "pc-app-bug")["why"] = "another reason"
    assert ev.corpus_digest(edited, "pr-copy") == digest
    _case(edited, "pc-app-bug")["plan_excerpt"] += " more"
    assert ev.corpus_digest(edited, "pr-copy") != digest
