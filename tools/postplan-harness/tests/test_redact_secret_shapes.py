"""gitleaks masks secrets before post-plan quotes agent text on a PR (backlog#2078).

These tests run the real gitleaks binary with the repo's .gitleaks.toml. They never skip:
CI installs a pinned gitleaks in .github/workflows/python-tests.yml, and a missing binary
fails them. Every fixture secret is joined at run time, so no secret-shaped literal sits
in this file and the CI secret scan stays green.
"""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner  # noqa: E402
from harness import cifix_ship, secret_scan  # noqa: E402

# High-entropy values: gitleaks' generic rule skips word-like values on purpose.
_PW = "Xk29fj" + "QpL0zR7wNb"
_STRIPE = "sk_" + "live_" + "aB3dE5fG7hJ9kL1mN2pQ4rS6"


def _quote(text):
    return cifix_ship.quote_proposal(text, runner._redact)


def test_gitleaks_is_installed():
    """The other tests need the binary. Fail loudly instead of skipping."""
    assert secret_scan.resolve_gitleaks(), "gitleaks is not on PATH or in a Homebrew prefix"


@pytest.mark.parametrize("text,secret", [
    pytest.param('API_KEY: str = "' + _STRIPE + '"', _STRIPE, id="typed-assignment"),
    pytest.param("['mysql', '--password', '" + _PW + "']", _PW, id="argument-list"),
    pytest.param("MYSQL_PWD=" + _PW, _PW, id="bare-mysql-pwd"),
    pytest.param("x " + _STRIPE + " y", _STRIPE, id="bare-token"),
])
def test_quote_masks_gitleaks_findings(text, secret):
    out = _quote(text)
    assert secret not in out
    assert secret_scan.MASK in out
    assert out.startswith("~~~\n")


def test_quote_keeps_text_without_secrets():
    text = "the csrf-token validation failed"
    assert secret_scan.mask_secrets(text) == text
    assert _quote(text) == "~~~\n" + text + "\n~~~"


def test_mask_ignores_inline_allow_comment():
    """The agent writes the text, so its own `gitleaks:allow` must not opt a line out."""
    text = "MYSQL_PWD=" + _PW + "  # gitleaks" + ":allow"
    out = secret_scan.mask_secrets(text)
    assert _PW not in out
    assert out.endswith("gitleaks" + ":allow")


def test_quote_masks_secret_cut_by_quote_limit():
    text = "x " * 740 + "MYSQL_PWD=" + _PW
    start = text.index(_PW)
    assert start < cifix_ship.QUOTE_LIMIT < start + len(_PW)   # the cut lands inside it
    out = _quote(text)
    assert not [i for i in range(len(_PW) - 5) if _PW[i:i + 6] in out]


def test_quote_withheld_when_gitleaks_missing(tmp_path):
    missing = str(tmp_path / "no-gitleaks")
    with pytest.raises(secret_scan.ScanUnavailable):
        secret_scan.mask_secrets("MYSQL_PWD=" + _PW, binary=missing)
    text = "MYSQL_PWD=" + _PW
    out = cifix_ship.quote_proposal(
        text, runner._redact, mask=lambda t: secret_scan.mask_secrets(t, binary=missing))
    assert out == cifix_ship.QUOTE_WITHHELD
    assert _PW not in out


def _fake_run(returncode, report=None, exc=None):
    def run(argv, **_kw):
        if exc:
            raise exc
        if report is not None:
            path = argv[argv.index("--report-path") + 1]
            with open(path, "w", encoding="utf-8") as f:
                f.write(report)
        return subprocess.CompletedProcess(argv, returncode, "", "")
    return run


def _finding(secret):
    return json.dumps([{"RuleID": "x", "Secret": secret}])


@pytest.mark.parametrize("run", [
    pytest.param(_fake_run(0, exc=subprocess.TimeoutExpired("gitleaks", 30)), id="timeout"),
    pytest.param(_fake_run(1, report="not json"), id="unparseable-report"),
    pytest.param(_fake_run(1), id="no-report"),
    pytest.param(_fake_run(1, report='{"Secret": "x"}'), id="report-not-a-list"),
    pytest.param(_fake_run(1, report='[{"RuleID": "x"}]'), id="finding-without-secret"),
    pytest.param(_fake_run(1, report="[]"), id="leaks-but-empty-report"),
    pytest.param(_fake_run(126, report="[]"), id="error-exit"),
])
def test_mask_fails_closed(run):
    with pytest.raises(secret_scan.ScanUnavailable):
        secret_scan.mask_secrets("text", binary=sys.executable, run=run)
    out = cifix_ship.quote_proposal(
        "MYSQL_PWD=" + _PW, runner._redact,
        mask=lambda t: secret_scan.mask_secrets(t, binary=sys.executable, run=run))
    assert out == cifix_ship.QUOTE_WITHHELD


def test_mask_replaces_longest_secret_first_and_skips_empty():
    short, long_ = "abcd1234", "abcd1234efgh5678"
    report = json.dumps([{"Secret": short}, {"Secret": ""}, {"Secret": long_}])
    out = secret_scan.mask_secrets("a " + long_ + " b " + short,
                                   binary=sys.executable, run=_fake_run(1, report=report))
    assert out == "a *** b ***"


def test_mask_reads_secret_not_match():
    """`Match` holds the key name too. Masking it would leave a value the rule cut short."""
    report = json.dumps([{"Match": "MYSQL_PWD=" + _PW, "Secret": _PW}])
    out = secret_scan.mask_secrets("run MYSQL_PWD=" + _PW + " now",
                                   binary=sys.executable, run=_fake_run(1, report=report))
    assert out == "run MYSQL_PWD=*** now"
