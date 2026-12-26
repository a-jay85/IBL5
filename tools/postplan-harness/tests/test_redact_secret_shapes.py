"""gitleaks masks secrets before post-plan quotes agent text on a PR (backlog#2078).

These tests run the real gitleaks binary with the repo's .gitleaks.toml. They never skip:
CI installs a pinned gitleaks in .github/workflows/python-tests.yml, and a missing binary
fails them. Every fixture secret is joined at run time, so no secret-shaped literal sits
in this file and the CI secret scan stays green.
"""
import io
import json
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner  # noqa: E402
from harness import cifix_ship, public_text, secret_scan  # noqa: E402

HARNESS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.path.dirname(os.path.dirname(HARNESS_DIR))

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


@pytest.mark.parametrize("beside", [
    pytest.param("your-api-key", id="doc-placeholder"),
    pytest.param("1234567890" + "12345678", id="snowflake-placeholder"),
    pytest.param("ibl_" + "test", id="fixture-api-key"),
    pytest.param("hunter2_" + "sentinel_xyz", id="sentinel"),
])
def test_mask_ignores_repo_allowlist(beside):
    """The agent writes the line, so an allowlisted string on it must not turn masking off."""
    out = secret_scan.mask_secrets("MYSQL_PWD=" + _PW + " " + beside + " " + _STRIPE)
    assert _PW not in out
    assert _STRIPE not in out


@pytest.mark.parametrize("beside", [
    pytest.param("--mount=type=secret,", id="docker-mount"),
    pytest.param('import { a } from "b"', id="js-import"),
])
def test_mask_ignores_builtin_line_allowlist(beside):
    """gitleaks' own generic-api-key rule also skips whole lines. Those must not count."""
    value = "Zq8Lm2" + "Xv9TnR4bKd7P"
    out = secret_scan.mask_secrets("api_" + 'key = "' + value + '" ' + beside)
    assert value not in out
    assert out.endswith(beside)


@pytest.mark.parametrize("magic", ["MZ", "%PDF", r"{\rtf"])
def test_mask_scans_text_that_starts_like_a_binary_file(magic):
    """gitleaks skips input whose first bytes look like a binary file."""
    text = magic + "\nMYSQL_PWD=" + _PW
    assert secret_scan.mask_secrets(text) == magic + "\nMYSQL_PWD=" + secret_scan.MASK


def test_mask_fails_closed_when_gitleaks_skips_the_input():
    """A magic number further in still makes gitleaks skip, with exit 0 and no findings."""
    text = "MYSQL_PWD=" + _PW + "\n"
    text += "x" * (257 - 1 - len(text)) + "ustar"     # tar magic sits at offset 257
    with pytest.raises(secret_scan.ScanUnavailable):
        secret_scan.mask_secrets(text)


@pytest.mark.parametrize("header", [
    "[allowlist]", "[[allowlists]]", "[[rules.allowlists]]", "[rules.allowlist]",
])
def test_strip_allowlists_drops_table_and_keeps_the_rest(header):
    config = ('[extend]\nuseDefault = true\n' + header + '\nregexes = [\n  "x",\n]\n'
              '[[rules]]\nid = "kept"\n')
    assert secret_scan._strip_allowlists(config) == (
        '[extend]\nuseDefault = true\n[[rules]]\nid = "kept"\n')


@pytest.mark.parametrize("config", [
    'allowlist = { regexes = ["x"] }\n',
    'allowlist.regexes = ["x"]\n',
    '["allowlist"]\nregexes = ["x"]\n',
])
def test_strip_allowlists_fails_closed_on_other_spellings(config):
    with pytest.raises(secret_scan.ScanUnavailable):
        secret_scan._strip_allowlists(config)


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


def _fake_run(returncode, report=None, exc=None, scanned=False):
    """`scanned` adds the canary finding that a real scan of the input would report."""
    def run(argv, **kw):
        if exc:
            raise exc
        if report is not None:
            body = report
            if scanned:
                canary = kw["stdin"].read().decode().splitlines()[-1]
                body = json.dumps(json.loads(report) + [{"Secret": canary}])
            path = argv[argv.index("--report-path") + 1]
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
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
    # The canary is present, so only the exit-code check can reject this one.
    pytest.param(_fake_run(126, report="[]", scanned=True), id="error-exit"),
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
    out = secret_scan.mask_secrets("a " + long_ + " b " + short, binary=sys.executable,
                                   run=_fake_run(1, report=report, scanned=True))
    assert out == "a *** b ***"


def test_mask_fails_closed_when_a_secret_is_not_in_the_text():
    """A decoded or rewritten `Secret` cannot be replaced, so the text must be withheld."""
    report = json.dumps([{"Secret": _PW}, {"Secret": "abcd1234" + "efgh5678"}])
    run = _fake_run(1, report=report, scanned=True)

    def mask(t):
        return secret_scan.mask_secrets(t, binary=sys.executable, run=run)

    text = "MYSQL_PWD=" + _PW
    with pytest.raises(secret_scan.ScanUnavailable):
        mask(text)
    assert cifix_ship.quote_proposal(text, runner._redact, mask=mask) == cifix_ship.QUOTE_WITHHELD


def test_mask_reads_secret_not_match():
    """`Match` holds the key name too. Masking it would leave a value the rule cut short."""
    report = json.dumps([{"Match": "MYSQL_PWD=" + _PW, "Secret": _PW}])
    out = secret_scan.mask_secrets("run MYSQL_PWD=" + _PW + " now", binary=sys.executable,
                                   run=_fake_run(1, report=report, scanned=True))
    assert out == "run MYSQL_PWD=*** now"


def test_overlapping_secret_spans_are_merged():
    assert secret_scan._mask_spans("a 12345678 b", ["123456", "5678", "34"]) == "a *** b"
    assert secret_scan._mask_spans("a 12345678 b", []) == "a 12345678 b"


# -- the public_text CLI and the post-plan-now failure comment ------------------

def test_kept_text_survives_and_the_rest_of_an_overlapping_secret_is_masked():
    out = secret_scan.mask_secrets("MYSQL_PWD=" + _PW + "\n", keep=re.compile(_PW[4:8]))
    assert out == f"MYSQL_PWD=***{_PW[4:8]}***\n"


def _cli(text, *args):
    return subprocess.run([sys.executable, "-m", "harness.public_text", *args],
                          input=text, capture_output=True, text=True, cwd=HARNESS_DIR)


def test_public_text_cli_masks_and_tails():
    r = _cli("one\ntwo\nthree\nMYSQL_PWD=" + _PW + "\n", "--tail", "2")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "three\nMYSQL_PWD=" + secret_scan.MASK + "\n"


def test_public_text_cli_tail_counts_newlines_only():
    text = b"ERROR: the real cause\np 1\rp 2\rp 3\rp 4\rp 5\rp 6\n"
    r = subprocess.run([sys.executable, "-m", "harness.public_text", "--tail", "5"],
                       input=text, capture_output=True, cwd=HARNESS_DIR)
    assert r.returncode == 0, r.stderr
    assert r.stdout == text


@pytest.mark.parametrize("text,expected", [("", ""), ("a", "a\n"), ("a\n\n", "a\n\n")])
def test_public_text_cli_keeps_line_ends(text, expected):
    assert _cli(text).stdout == expected


def test_public_text_cli_withholds_when_scan_unavailable(monkeypatch, capsysbinary):
    monkeypatch.setattr(secret_scan, "resolve_gitleaks", lambda *a, **k: None)
    stdin = io.TextIOWrapper(io.BytesIO(b"MYSQL_PWD=" + _PW.encode()))
    monkeypatch.setattr(sys, "stdin", stdin)
    assert public_text.main([]) == public_text.EXIT_WITHHELD == 3
    assert capsysbinary.readouterr().out == b""


def test_public_text_cli_rejects_unknown_flag():
    r = _cli("MYSQL_PWD=" + _PW, "--tial", "2")
    assert r.returncode == 2
    assert r.stdout == ""


def _failure_body(tmp_path, rc, *, log_text="", result="", harness_dir=HARNESS_DIR):
    """Run the two functions taken from the real script in a fresh shell that gets only
    variables, which is how the detached job runs them."""
    with open(os.path.join(REPO_DIR, "bin", "post-plan-now"), encoding="utf-8") as f:
        src = f.read()
    functions = [re.search(r"(?ms)^" + name + r"\(\) \{.*?^\}", src).group(0)
                 for name in ("postplan_public_mask", "postplan_failure_body")]
    (tmp_path / "fn.sh").write_text("\n".join(functions) + "\n")
    log = tmp_path / "run.log"
    log.write_text(log_text)
    env = dict(os.environ, POSTPLAN_HARNESS_DIR=str(harness_dir), POSTPLAN_LOG_FILE=str(log),
               POSTPLAN_FAILURE_MARKER="<!-- marker -->", POSTPLAN_RUNNING_LABEL="running",
               HARNESS_RESULT=result)
    r = subprocess.run(["bash", "-c", '. "$1"; postplan_failure_body "$2" lbl now', "_",
                        str(tmp_path / "fn.sh"), str(rc)],
                       capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_failure_body_masks_log_tail(tmp_path):
    key_lines = [("Zk4" + "Tq9") * 10] * 8
    pem = "\n".join(["-----BEGIN " + "PRIVATE KEY-----", *key_lines,
                     "-----END " + "PRIVATE KEY-----"])
    out = _failure_body(tmp_path, 1, log_text="starting\n" + pem + "\n")
    assert key_lines[0] not in out
    assert "Last log lines:" in out


def _pem(line_count):
    lines = [f"{i:04d}" + ("Zk4" + "Tq9") * 10 for i in range(line_count)]
    return lines, "\n".join(["-----BEGIN " + "PRIVATE KEY-----", *lines,
                             "-----END " + "PRIVATE KEY-----"]) + "\n"


@pytest.mark.parametrize("lead", [0, 40_000, 200_000])
def test_failure_body_masks_a_key_longer_than_200_lines(tmp_path, lead):
    """The whole key must reach the scan, in one gitleaks read, whatever comes before it."""
    lines, pem = _pem(210)
    out = _failure_body(tmp_path, 1, log_text="a plain step\n" * (lead // 13) + pem)
    assert "Last log lines:" in out
    assert not [ln for ln in lines if ln in out]


def test_failure_body_fence_outlasts_tildes_in_the_log(tmp_path):
    out = _failure_body(tmp_path, 1, log_text="one\n~~~\n@someone\n~~~~~\nlast\n")
    block = out.split("Last log lines:\n\n", 1)[1].split("\n\nRe-run", 1)[0].split("\n")
    assert block[1:-1] == ["one", "~~~", "@someone", "~~~~~", "last"]
    assert block[0] == block[-1] == "~" * 6


def test_failure_body_fence_is_three_tildes_for_a_plain_log(tmp_path):
    assert "\n~~~\nlast ~ line\n~~~\n" in _failure_body(tmp_path, 1, log_text="last ~ line\n")


def test_failure_body_masks_harness_result(tmp_path):
    out = _failure_body(tmp_path, 3, result="RESULT: push denied MYSQL_PWD=" + _PW + " by hook")
    assert _PW not in out
    assert "RESULT: push denied MYSQL_PWD=" + secret_scan.MASK + " by hook" in out


def test_failure_body_masks_harness_result_before_cutting(tmp_path):
    head = "RESULT: " + "x" * 1170 + " MYSQL_PWD='"
    out = _failure_body(tmp_path, 3, result=head + _PW * 4 + "' by hook")
    assert _PW[:6] not in out      # a cut before the mask leaves only a part of the value
    assert "MYSQL_PWD=" in out
    assert "x" * 1170 in out
    assert "by hook" not in out


def test_failure_body_withholds_when_scan_fails(tmp_path):
    stub = tmp_path / "stub"
    (stub / "harness").mkdir(parents=True)
    (stub / "harness" / "__init__.py").write_text("")
    (stub / "harness" / "public_text.py").write_text(
        "print(" + repr(_PW) + ")\nraise SystemExit(3)\n")
    out = _failure_body(tmp_path, 1, log_text="a line\n", harness_dir=stub)
    assert _PW not in out
    assert "Last log lines withheld" in out


def test_public_text_cli_masks_when_runner_cannot_be_imported(tmp_path):
    """The failure comment needs this helper most when runner itself is broken."""
    (tmp_path / "sitecustomize.py").write_text("import sys\nsys.modules['runner'] = None\n")
    proc = subprocess.run([sys.executable, "-m", "harness.public_text"], cwd=HARNESS_DIR,
                          input=f"MYSQL_PWD={_PW}\nlast line\n".encode(), capture_output=True,
                          env=dict(os.environ, PYTHONPATH=str(tmp_path)))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == b"MYSQL_PWD=***\nlast line\n"
