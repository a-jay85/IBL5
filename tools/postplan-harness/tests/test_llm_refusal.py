"""A model refusal from the CLI envelope raises once: no re-ask, no other model (backlog#2421)."""
import json
import os
import subprocess
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from harness.adapters.llm import ClaudeCli, refusal_in
from harness.state import HarnessError, UsageLedger

_REFUSED = {"result": "", "stop_reason": "refusal"}
_GOOD = {"result": '{"a": 1}', "stop_reason": "end_turn"}


def _scripted(envelopes, seen, rc=0):
    def fake(argv, stdin_text, timeout, cwd, env, errors=None):
        seen.append(stdin_text)
        env_ = {"usage": {}, **envelopes.pop(0)}
        return subprocess.CompletedProcess(argv, rc, stdout=json.dumps(env_), stderr="")
    return fake


def _cli(tmp_path, monkeypatch, envelopes, seen, rc=0):
    monkeypatch.setattr("harness.adapters.llm._run_reaped", _scripted(envelopes, seen, rc))
    monkeypatch.setattr(ClaudeCli, "_gate_before_spawn", lambda self, purpose, cwd: None)
    cli = ClaudeCli(UsageLedger(), workdir=str(tmp_path / "llm-cwd"))
    os.makedirs(cli.workdir, exist_ok=True)
    return cli


def _call(cli):
    return cli.call("manual-classify", "haiku", "Return ONLY JSON.", lambda d: None)


def _tooled(cli, tmp_path):
    return cli.call_tooled("slim-review", "opus", "Review.", cwd=str(tmp_path),
                           allowed_tools=("Read",))


def _refusal_kind(fn, seen):
    with pytest.raises(HarnessError) as err:
        fn()
    assert err.value.kind == "llm-refusal"
    assert len(seen) == 1


@pytest.mark.parametrize("rc", [0, 1])
def test_call_refusal_raises_once(tmp_path, monkeypatch, rc):
    seen = []
    cli = _cli(tmp_path, monkeypatch, [dict(_REFUSED), dict(_REFUSED)], seen, rc)
    _refusal_kind(lambda: _call(cli), seen)


def test_call_refusal_with_valid_json_text(tmp_path, monkeypatch):
    seen = []
    env = {"result": '{"a": 1}', "stop_reason": "refusal"}
    cli = _cli(tmp_path, monkeypatch, [env, dict(env)], seen)
    _refusal_kind(lambda: _call(cli), seen)


@pytest.mark.parametrize("env", [
    _REFUSED,
    {"result": "no", "stop_reason": "refusal", "is_error": True},
    {"result": "", "subtype": "model_refusal_no_fallback"},
])
def test_tooled_refusal_raises_once(tmp_path, monkeypatch, env):
    seen = []
    cli = _cli(tmp_path, monkeypatch, [dict(env), dict(env)], seen)
    _refusal_kind(lambda: _tooled(cli, tmp_path), seen)


def test_text_quoting_refusal_is_not_a_refusal(tmp_path, monkeypatch):
    quoted = json.dumps({"note": '"stop_reason": "refusal"'})
    env = {"result": quoted, "stop_reason": "end_turn"}
    cli = _cli(tmp_path, monkeypatch, [dict(env)], [])
    assert _call(cli) == {"note": '"stop_reason": "refusal"'}
    assert refusal_in(json.dumps({"result": "refusal", "stop_reason": "end_turn"})) is False


def test_bad_json_still_reasks(tmp_path, monkeypatch):
    seen = []
    env = {"result": "some prose", "stop_reason": "end_turn"}
    cli = _cli(tmp_path, monkeypatch, [dict(env), dict(env)], seen)
    with pytest.raises(HarnessError) as err:
        _call(cli)
    assert err.value.kind == "llm-invalid-output"
    assert len(seen) == 2


@pytest.mark.parametrize("stdout", ["", "[]", "null", "not json"])
def test_refusal_in_non_dict(stdout):
    assert refusal_in(stdout) is False


def test_refusal_file_written_then_cleared(tmp_path, monkeypatch):
    side = tmp_path / "refusal"
    monkeypatch.setattr("harness.adapters.llm._REFUSAL_FILE", str(side))
    cli = _cli(tmp_path, monkeypatch, [dict(_REFUSED), dict(_GOOD)], [])
    with pytest.raises(HarnessError):
        _call(cli)
    assert side.read_text().splitlines()[0] == "automouse-model-refusal: v1"
    _call(cli)
    assert not side.exists()


def test_refusal_env_not_inherited():
    child = ("import os, harness.adapters.llm; "
             "print(os.environ.get('POSTPLAN_REFUSAL_FILE'))")
    out = subprocess.run([sys.executable, "-c", child], cwd=_ROOT, capture_output=True, text=True,
                         env={**os.environ, "POSTPLAN_REFUSAL_FILE": "/nonexistent/x",
                              "PYTHONPATH": _ROOT}, check=True)
    assert out.stdout.strip() == "None"
