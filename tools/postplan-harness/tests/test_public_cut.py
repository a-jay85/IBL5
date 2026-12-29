"""Process output is masked before it is cut, so a cut never leaves half a secret.

Every fixture secret is joined at run time, so no secret-shaped literal sits in this file
and the CI secret scan stays green. Like test_redact_secret_shapes.py, these run the real
gitleaks binary.
"""
import json
import os
import random
import string
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import (adr_draft, conflict, conflict_fix, conflict_ladder, gatefix,  # noqa: E402
                     lockfile_regen, netretry, public_cut, secret_scan, snapshot_regen)
from harness.adapters import ghad, gitad, llm, probe  # noqa: E402
from harness.state import HarnessError, UsageLedger  # noqa: E402

_VALUE = "Xk29fj" + "QpL0zR7wNb" + "Tq8vYc3mHs" + "6dGa1eJu4K" + "oP5iB"
_ASSIGN = "pass" + "word='"
_MARKER = "pre-push-adr-hook:"
# Seeded, so no draw can hold one of gitleaks' stop words on one run and not the next.
_RAND40 = "".join(random.Random(2078).choices(string.ascii_letters + string.digits, k=40))


def _head(limit, lead=""):
    """Text whose secret straddles a `[:limit]` cut: 20 characters of the value fit."""
    filler = "." * (limit - 20 - len(_ASSIGN) - len(lead) - 1)
    return f"{lead}{filler}\n{_ASSIGN}{_VALUE}'\nlast line"


def _tail(limit):
    """Text whose secret straddles a `[-limit:]` cut: 20 characters of the value fit."""
    return f"first line\n{_ASSIGN}{_VALUE}'\n" + "." * (limit - 20 - 2)


def _assert_clean(out):
    leaked = [_VALUE[i:i + 6] for i in range(len(_VALUE) - 5) if _VALUE[i:i + 6] in out]
    assert not leaked, f"fragments of the secret survived: {leaked[:3]}"


def _proc(rc=1, stdout="", stderr=""):
    return subprocess.CompletedProcess([], rc, stdout=stdout, stderr=stderr)


@pytest.fixture
def no_scan(monkeypatch):
    monkeypatch.setattr(secret_scan, "resolve_gitleaks", lambda *a, **k: None)


# --- cut() ---------------------------------------------------------------------

@pytest.mark.parametrize("text,tail", [(_head(200), False), (_tail(200), True)],
                         ids=["head", "tail"])
def test_cut_masks_a_straddling_secret(text, tail):
    out = public_cut.cut(text, 200, tail=tail)
    assert len(out) <= 200
    _assert_clean(out)


@pytest.mark.parametrize("text", ["", None, "short text"])
def test_cut_returns_short_text_unchanged(text):
    assert public_cut.cut(text, 50) == (text or "")


@pytest.mark.parametrize("tail", [False, True])
def test_cut_of_plain_text_is_the_plain_slice(tail):
    text = "".join(f"line {i} of ordinary output\n" for i in range(40))
    assert public_cut.cut(text, 100, tail=tail) == (text[-100:] if tail else text[:100])


def test_mask_lines_masks_a_key_over_many_lines():
    key = ["-----BEGIN RSA PRIVATE " + "KEY-----", *[("Zk4" + "Tq9w") * 9] * 6,
           "-----END RSA PRIVATE " + "KEY-----"]
    out = public_cut.mask_lines(["before", *key, "after"])
    assert (len(out), out[0], out[-1]) == (10, "before", "after")
    assert not [ln for ln in key if ln in out]
    assert public_cut.mask_lines([]) == []


_BEGIN, _END = ("-----%s RSA PRIVATE " % w + "KEY-----" for w in ("BEGIN", "END"))


@pytest.mark.parametrize("last", [[], [_END[:20]]])
def test_mask_lines_masks_a_key_without_its_last_line(last):
    lines = [("Zk4" + "Tq9w") * 9] * 6
    out = public_cut.mask_lines(["before", _BEGIN, *lines, *last])
    assert (len(out), out[0]) == (8 + len(last), "before")
    assert not [ln for ln in (_BEGIN, *lines, *last) if ln in out]


def test_mask_hides_a_whole_key_after_a_cut_one():
    cut, whole = [("Zk4" + "Tq9w") * 9] * 6, [("Xb7" + "Lm2v") * 9] * 6
    out = public_cut.mask("\n".join(["before", _BEGIN, *cut, _BEGIN, *whole, _END, "after"]))
    assert out == "before\n***\nafter"


def test_mask_lines_without_a_scan_withholds_each_line(no_scan):
    assert public_cut.mask_lines(["a", "b"]) == [public_cut.WITHHELD] * 2


def test_mask_scans_before_it_redacts(monkeypatch):
    """The bearer rule once ate the word `token`, which gitleaks needs to see."""
    text, seen = "error: invalid bearer token: " + _RAND40, []
    monkeypatch.setattr(secret_scan, "mask_secrets", lambda t, keep=None: seen.append(t) or t)
    public_cut.mask(text)
    assert seen == [text]


@pytest.mark.parametrize("lead,trail", [
    pytest.param("error: invalid bearer token: ", "", id="error-line"),
    pytest.param("Bearer token='", "'", id="quoted-assignment"),
])
def test_mask_hides_a_value_after_bearer_token(lead, trail):
    out = public_cut.mask(lead + _RAND40 + trail)
    assert not [i for i in range(35) if _RAND40[i:i + 6] in out]


@pytest.mark.parametrize("tail", [False, True])
def test_cut_to_nothing_returns_nothing(tail):
    assert public_cut.cut("some ordinary output", 0, tail=tail) == ""


def test_cut_without_a_scan_withholds_but_keeps_markers(no_scan):
    out = public_cut.cut(_head(200, _MARKER), 200, keep=(_MARKER, "absent"))
    assert out == f"{public_cut.WITHHELD} {_MARKER}"


@pytest.mark.parametrize("tail", [False, True])
def test_cut_still_cuts_text_that_starts_with_the_note(tail):
    """An earlier step can leave the note at the top of text that scans fine."""
    text = public_cut.WITHHELD + "\n" + "ordinary words " * 40
    assert public_cut.cut(text, 100, tail=tail) == (text[-100:] if tail else text[:100])


def test_mask_lines_keeps_lines_after_one_that_is_the_note():
    lines = [public_cut.WITHHELD, "plain line"]
    assert public_cut.mask_lines(lines) == lines


def test_a_found_value_cannot_rewrite_a_classifier_phrase():
    text = f"{_ASSIGN}{_VALUE}'\n! [remote {_VALUE}] main -> main"
    assert public_cut.mask(text) == f"{_ASSIGN}***'\n! [remote ***] main -> main"
    kept = public_cut.mask(text, keep=(f"remote {_VALUE}",))
    assert kept == f"{_ASSIGN}***'\n! [remote {_VALUE}] main -> main"


@pytest.mark.parametrize("template", [
    r'$password = \"{}\";',
    r'DB_PASSWORD=\"{}\"',
    r"DB_PASSWORD=\'{}\'",
    r'$_ENV[\"DB_PASS\"] = \"{}\";',
    r'{{\"password\": \"{}\"}}',
    r'define(\"DB_PASS\", \"{}\");',
    r'$db->password(\"{}\");',
    r'new PDO(\"mysql:host=db\", \"root\", \"{}\");',
    r'mysqli_connect($host, $user, \"{}\");',
], ids=["var", "env", "single", "index", "json", "define", "setter", "pdo", "mysqli"])
def test_mask_hides_a_value_in_escaped_quotes(template):
    fake = "fake" + "Horse" + "battery"
    assert public_cut.mask(template.format(fake)) == template.format("***")


# --- gitad ---------------------------------------------------------------------

def _git(tmp_path, monkeypatch, *, rc=1, stdout="", stderr="", push_only=False):
    """LiveGit whose git calls return the given result (only `push` with push_only)."""
    git = gitad.LiveGit(str(tmp_path), push_remote="origin")

    def bounded(args, **kw):
        if push_only and "push" not in args:
            return _proc(0, stdout="abc123\n")
        if kw.get("text") is False:
            return _proc(rc, stdout.encode(), stderr.encode())
        return _proc(rc, stdout, stderr)

    monkeypatch.setattr(git, "_bounded", bounded)
    monkeypatch.setattr(git, "branch", lambda: "topic")
    return git


def _raised(fn):
    with pytest.raises(HarnessError) as info:
        fn()
    return info.value


@pytest.mark.parametrize("method", ["_run", "_run_bytes"])
@pytest.mark.parametrize("text,limit", [(_head(600, _MARKER), 600), (_head(400), 400)],
                         ids=["local-gate", "git"])
def test_git_run_denial_is_masked(tmp_path, monkeypatch, method, text, limit):
    git = _git(tmp_path, monkeypatch, stderr=text)
    err = _raised(lambda: getattr(git, method)("status"))
    assert err.kind == ("local-gate" if limit == 600 else "git")
    _assert_clean(err.detail)


@pytest.mark.parametrize("method", ["push", "push_ff"])
@pytest.mark.parametrize("lead,kind", [
    (_MARKER, "local-gate"),
    ("Could not resolve host\n", netretry.REMOTE_UNREACHABLE_KIND),
    ("rejected\n", "push-failed"),
    (gitad.PLAN_ROWS_MARKER, gitad.PLAN_ROWS_KIND),
], ids=["gate", "unreachable", "rejected", "plan-rows"])
def test_push_refusal_is_masked(tmp_path, monkeypatch, method, lead, kind):
    netretry.reset_outage_latch()
    git = _git(tmp_path, monkeypatch, stdout=_head(600, lead), push_only=True)
    err = _raised(getattr(git, method))
    assert err.kind == kind
    _assert_clean(err.detail)


def test_commit_all_denial_is_masked(tmp_path, monkeypatch):
    git = gitad.LiveGit(str(tmp_path))
    monkeypatch.setattr(git, "_refuse_if_journal_pending", lambda: None)
    monkeypatch.setattr(git, "_run", lambda *a, **k: "file\0")
    monkeypatch.setattr(gitad, "run_bounded", lambda *a, **k: _proc(stderr=_head(800)))
    err = _raised(lambda: git.commit_all("msg"))
    assert err.kind == "local-gate"
    _assert_clean(err.detail)


def test_prove_lostwork_output_is_masked(tmp_path, monkeypatch):
    git = gitad.LiveGit(str(tmp_path))
    monkeypatch.setattr(git, "_run", lambda *a, **k: "script\n")
    real = subprocess.run

    def run(argv, *a, **k):
        return _proc(stdout=_head(400)) if argv[0] == "bash" else real(argv, *a, **k)

    monkeypatch.setattr(gitad.subprocess, "run", run)
    ok, out = git.prove_lostwork("pytest-public-cut")
    assert not ok
    _assert_clean(out)


@pytest.mark.parametrize("marker,check", [
    (_MARKER, lambda e: gitad.classify_local_gate_denial(e.detail) == "adr"),
    (gitad._STALE_BASE_MARKER, gitad.is_stale_base),
], ids=["gate-class", "stale-base"])
def test_classifiers_read_a_withheld_denial(tmp_path, monkeypatch, no_scan, marker, check):
    git = _git(tmp_path, monkeypatch, stderr=_head(600, marker))
    err = _raised(lambda: git._run("status"))
    _assert_clean(err.detail)
    assert check(err)


@pytest.mark.parametrize("lead,check", [
    ("stale info\n", gitad.is_stale_lease),
    (gitad.PLAN_ROWS_MARKER, lambda e: gitad.PLAN_ROWS_MARKER in e.detail),
], ids=["stale-lease", "plan-rows"])
def test_push_classifiers_read_a_withheld_refusal(tmp_path, monkeypatch, no_scan, lead, check):
    git = _git(tmp_path, monkeypatch, stdout=_head(600, lead), push_only=True)
    err = _raised(git.push_ff)
    _assert_clean(err.detail)
    assert check(err)


def test_rate_limit_rewrap_keeps_the_uncut_output():
    text = "x" * (HarnessError.OUTPUT_KEEP + 100)
    wrapped = netretry._rate_limited(HarnessError("gh", "d", output=text), "note")
    assert wrapped.full_output == text


# --- other modules -------------------------------------------------------------

def test_gatefix_snapshot_failure_is_masked(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise HarnessError("git", _head(200 - len("git: ")))

    monkeypatch.setattr(gatefix, "snapshot", boom)
    out = gatefix.attempt_gate_fix(None, tmp_path, gate_text="", failed_cmd="c",
                                   log=lambda m: None)
    assert out.status == "snapshot-failed"
    _assert_clean(out.reason)


def test_adr_draft_gate_detail_is_masked(tmp_path, monkeypatch):
    monkeypatch.setattr(adr_draft, "_run_script", lambda *a, **k: (1, _head(300)))
    err = _raised(lambda: adr_draft.draft(None, None, str(tmp_path), str(tmp_path),
                                          lambda m: None))
    assert err.kind == "adr-draft-failed"
    _assert_clean(err.detail)


def test_gh_error_is_masked(tmp_path, monkeypatch):
    gh = ghad.LiveGh.__new__(ghad.LiveGh)
    gh.worktree, gh.timeout = str(tmp_path), 5
    real = subprocess.run

    def run(argv, *a, **k):
        return _proc(stderr=_head(400)) if argv[0] == "gh" else real(argv, *a, **k)

    monkeypatch.setattr(ghad.subprocess, "run", run)
    _assert_clean(_raised(lambda: gh._gh_once("pr", "view")).detail)


def test_fix_summary_is_masked():
    lead = "." * (conflict_fix.FIX_SUMMARY_CAP - 20 - len(_ASSIGN))
    _assert_clean(conflict_fix.summarize(f"{lead}{_ASSIGN}{_VALUE}'"))


def _cli(tmp_path, monkeypatch, reply):
    monkeypatch.setattr(llm, "_run_reaped", lambda *a, **k: _proc(stdout=reply))
    monkeypatch.setattr(llm.ClaudeCli, "_gate_before_spawn", lambda *a: None)
    return llm.ClaudeCli(UsageLedger(), workdir=str(tmp_path))


def test_llm_non_json_error_is_masked(tmp_path, monkeypatch):
    cli = _cli(tmp_path, monkeypatch, _head(200))
    err = _raised(lambda: cli.call("p", "sonnet", "prompt", lambda d: None, max_retries=0))
    assert err.kind == "llm-invalid-output"
    _assert_clean(err.detail)


def test_llm_envelope_error_is_masked_before_flattening(tmp_path, monkeypatch):
    reply = json.dumps({"is_error": True, "subtype": "error_max_turns",
                        "result": _head(llm.ENVELOPE_ERROR_TEXT_CAP)})
    cli = _cli(tmp_path, monkeypatch, reply)
    err = _raised(lambda: cli.call_tooled("p", "sonnet", "prompt", cwd=str(tmp_path),
                                          allowed_tools=("Read",)))
    assert err.kind == "llm-tooled-error"
    _assert_clean(err.detail)


def test_llm_auth_wording_survives_a_withheld_reply(tmp_path, monkeypatch, no_scan):
    cli = _cli(tmp_path, monkeypatch, _head(200, "Failed to authenticate\n"))
    err = _raised(lambda: cli.call("p", "sonnet", "prompt", lambda d: None, max_retries=0))
    assert err.kind == "llm-auth-expired"
    assert "Failed to authenticate" in err.detail
    _assert_clean(err.detail)


def test_ladder_regenerate_failure_is_masked(tmp_path, monkeypatch):
    monkeypatch.setattr(conflict_ladder.subprocess, "run",
                        _fake_command("gen", stderr=_tail(300)))
    target = conflict_ladder.GeneratedFile("f", ("gen",))
    with pytest.raises(RuntimeError) as info:
        conflict_ladder.regenerate(lambda *a: "", lambda *a: (1, ""), worktree=str(tmp_path),
                                   master_sha="abc", candidates=(target,))
    _assert_clean(str(info.value))


def test_ladder_trail_is_masked():
    entry = _head(conflict_ladder.LADDER_TRAIL_CAP // 2)
    _assert_clean(conflict_ladder._trail_text(["." * 900, entry]))


def test_lockfile_regen_failure_is_masked(tmp_path):
    entry = SimpleNamespace(lock="l", argv=("gen",), cwd=".")
    with pytest.raises(lockfile_regen.LockfileRegenError) as info:
        lockfile_regen.regen_lockfile(
            entry, run=lambda *a: "", worktree=str(tmp_path), master_sha="abc",
            runner=lambda *a, **k: _proc(stderr=_tail(300)))
    _assert_clean(str(info.value))


def _fake_command(name, **result):
    """subprocess.run stand-in for one program; gitleaks still runs for real."""
    real = subprocess.run

    def run(argv, *a, **k):
        return _proc(**result) if argv[0] == name else real(argv, *a, **k)

    return run


def test_snapshot_runner_detail_is_masked(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot_regen.subprocess, "run",
                        _fake_command("fake-php", stdout=_tail(300)))
    result = snapshot_regen.host_runner("fake-php")(str(tmp_path), "t.php", {}, 5)
    _assert_clean(result.detail)


def test_decline_reason_is_masked():
    reply = _tail(conflict.DECLINE_REASON_CAP) + "\nFAILED"
    out = conflict._decline_reason("a.php", reply)
    assert out.startswith("resolver declined: a.php (model: ")
    _assert_clean(out)


def test_decline_reason_says_when_the_scan_could_not_run(no_scan):
    out = conflict._decline_reason("a.php", _tail(300) + "\nFAILED")
    assert public_cut.WITHHELD in out
    _assert_clean(out)


def test_probe_stderr_tail_is_masked(tmp_path, monkeypatch):
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k: _proc(stderr=_tail(400)))
    live = probe.LiveProbe(str(tmp_path))
    ok, tail = live.run(["grep", "x"], 5)
    assert not ok
    _assert_clean(tail)
