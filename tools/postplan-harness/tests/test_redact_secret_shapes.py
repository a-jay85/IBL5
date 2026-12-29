"""gitleaks masks secrets before post-plan quotes agent text on a PR (backlog#2078).

These tests run the real gitleaks binary with the repo's .gitleaks.toml. They never skip:
CI installs a pinned gitleaks in .github/workflows/python-tests.yml, and a missing binary
fails them. Every fixture secret is joined at run time, so no secret-shaped literal sits
in this file and the CI secret scan stays green.
"""
import io
import json
import os
import random
import re
import string
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner  # noqa: E402
from harness import cifix_ship, public_cut, public_text, secret_scan  # noqa: E402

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


# Seeded, so no draw can hold one of gitleaks' stop words on one run and not the next.
_RAND40 = "".join(random.Random(2078).choices(string.ascii_letters + string.digits, k=40))


_REDACTORS = pytest.mark.parametrize("redact", [runner._redact, public_cut.redact],
                                     ids=["runner", "public_cut"])
_AFTER_BEARER_TOKEN = pytest.mark.parametrize("line", [
    pytest.param("error: invalid bearer token: {}", id="error-line"),
    pytest.param("Bearer token='{}'", id="quoted-assignment"),
    pytest.param("bearer token={} rejected", id="bare-assignment"),
    pytest.param('{{"bearer token": "{}"}}', id="json"),
    pytest.param("bearer token:\n{}", id="next-line"),
    pytest.param("bad bearer token {}", id="no-separator"),
])


def _assert_gone(value, out):
    left = [value[i:i + 6] for i in range(len(value) - 5) if value[i:i + 6] in out]
    assert not left, f"fragments survived: {left[:3]}"


@_REDACTORS
@_AFTER_BEARER_TOKEN
def test_mask_public_masks_a_value_after_bearer_token(redact, line):
    _assert_gone(_RAND40, cifix_ship.mask_public(line.format(_RAND40), redact))


@_REDACTORS
def test_mask_public_scans_before_it_redacts(redact):
    """Pins the order by itself: the bearer rule alone would also hide the values above."""
    text, seen = "invalid bearer token: " + _RAND40, []
    cifix_ship.mask_public(text, redact, mask=lambda t: seen.append(t) or t)
    assert seen == [text]


@_AFTER_BEARER_TOKEN
def test_public_mask_of_text_the_runner_already_redacted(line):
    """The RESULT line goes through runner._redact before the public mask reads it."""
    once = runner._redact(line.format(_RAND40))
    _assert_gone(_RAND40, cifix_ship.mask_public(once, public_cut.redact))
    _assert_gone(_RAND40, public_cut.mask(once))


@_REDACTORS
@pytest.mark.parametrize("text,expected", [
    ("Bearer a", "Bearer ***"),
    ("Authorization: Bearer abc.def-ghi", "Authorization: Bearer ***"),
    ("Bearer token", "Bearer ***"),
    ("bearer token: a1", "bearer token: ***"),
    ("bearer token=a1", "bearer token=***"),
    ("the bearer token expired", "the bearer *** expired"),
])
def test_bearer_rule(redact, text, expected):
    assert redact(text) == expected


_WRAPPERS = ["{}", '"{}"', "'{}'", "`{}`", "<{}>", "[{}]", "({})", "{{{}}}", '\\"{}\\"', "\"'{}'\""]
_LETTERS = "".join(random.Random(5231).choices(string.ascii_letters, k=40))


@_REDACTORS
@pytest.mark.parametrize("value", [_RAND40, _LETTERS], ids=["digits", "letters"])
@pytest.mark.parametrize("word", ["bearer", "Bearer", "BEARER", "bearer token", "Bearer Token",
                                  "BEARER TOKEN", "bearer_token", "bearerToken", "bearer tokens"])
def test_bearer_rule_masks_every_wrapped_value(redact, value, word):
    for sep in (" ", ":", "=", ": ", " : ", " = ", " => ", "\n", "\\n", "\\u003d"):
        for wrapper in _WRAPPERS:
            text = "bad " + word + sep + wrapper.format(value) + " end"
            out = redact(text)
            _assert_gone(value, out)
            assert out.startswith("bad " + word), text      # gitleaks needs the word `token`
            assert out.endswith(" end"), text


@_REDACTORS
@pytest.mark.parametrize("text", [
    '{{"bearer token": "{}"}}', '{{\\"bearer token\\": \\"{}\\"}}', "h['bearer token'] = '{}'",
    "bearer token: &quot;{}&quot;", 'say\\nBearer "{}"', "Bearer{}",
])
def test_bearer_rule_other_spellings(redact, text):
    _assert_gone(_RAND40, redact(text.format(_RAND40)))


@_REDACTORS
@pytest.mark.parametrize("wrapper", _WRAPPERS + ["\\n{}\\n", "x{}"])
def test_the_other_rules_mask_every_wrapped_value(redact, wrapper):
    for prefix in ("gh" + "p_", "gh" + "s_", "github" + "_pat_"):
        _assert_gone(_RAND40, redact("see " + wrapper.format(prefix + _RAND40)))
    _assert_gone(_RAND40, redact(wrapper.format("https://me:" + _RAND40 + "@host/x")))
    _assert_gone(_RAND40, redact(wrapper.format("https:\\/\\/me:" + _RAND40 + "@host")))
    _assert_gone(_RAND40, redact(wrapper.format("https://me:p@" + _RAND40 + "@host/x")))


@_REDACTORS
def test_redact_masks_a_server_token_with_dots(redact):
    token = "gh" + "s_12345_" + "eyJh" + "." + _RAND40 + "." + _LETTERS
    out = redact("see " + token + " end")
    assert out == "see *** end"
    assert cifix_ship.mask_public("see " + token + " end", redact) == "see *** end"


@_REDACTORS
@pytest.mark.parametrize("unit", [
    "a", "a.", "bearer", "bearer ", "bearer token ", "bearer token:", "bearer=token=", "bearer]", " ",
    ":", "=", "=>", "] ", "\\/", "://", "://a", "://@", "gh" + "p_", "agh" + "p_", '"', "z@"])
@pytest.mark.parametrize("lead", ["", "bearer", "bearer token", "bearer token ", "://"])
def test_redact_is_fast_on_a_long_line(redact, unit, lead):
    text = lead + unit * (80_000 // len(unit))
    start = time.process_time()
    redact(text)
    assert time.process_time() - start < 2


def test_the_two_redact_copies_are_equal():
    """runner imports many modules, so public_cut keeps its own copy of the rules."""
    def spelled(rules):
        return [(p.pattern, p.flags, repl) for p, repl in rules]
    assert spelled(runner._REDACT_RULES) == spelled(public_cut._REDACT_RULES)
    # The two functions, not only their rules: colors, escapes and every rule once.
    texts = [
        "", "plain text", "a\0b\x1b[31mc\x1b[0m\u200bd _\bx",
        "https://me:" + _RAND40 + "@host/x", "x\\n" + "gh" + "p_" + _RAND40,
        "gh" + "\x1b[0m" + "p_" + _RAND40, "github" + "_pat_" + _RAND40,
        "Bearer \x1b[1m" + _RAND40, "bearer token: '" + _RAND40 + "'", _SEASON_HIGHS,
        *(line.decode("utf-8", errors="replace") for line in _HIDDEN_SHAPES.values()),
    ]
    assert [runner._redact(t) for t in texts] == [public_cut.redact(t) for t in texts]


_SEASON_HIGHS = "FAIL bin/test-season-highs_leaderboard_pagination (exit 1)"


@_REDACTORS
def test_redact_keeps_a_name_that_only_holds_a_token_prefix(redact):
    assert redact(_SEASON_HIGHS) == _SEASON_HIGHS
    assert cifix_ship.mask_public(_SEASON_HIGHS, redact) == _SEASON_HIGHS


@_REDACTORS
@pytest.mark.parametrize("kind", "pousr")
def test_redact_masks_a_token_glued_to_what_stands_before_it(redact, kind):
    lower = "abcdefghij" * 4      # no real token is like this: the rule still takes it at an edge
    for lead in ("", " ", "=", "/", "_", "-", ".", ":", '"', "\\n", "\\t", "\\r", "9"):
        for value in (_RAND40, _LETTERS, lower):
            out = redact("see" + lead * 2 + "gh" + kind + "_" + value + " end")
            if lead:
                assert out == "see" + lead * 2 + "*** end", lead
    for lead in ("x", "X", "high", "%0A", "\\u000a"):
        for value in (_RAND40, _LETTERS, "abcdefghijklmnopqrstuvwxy7", "abcdefghijklmnopqr***"):
            assert redact(lead + "gh" + kind + "_" + value + " end") == lead + "*** end"


@_REDACTORS
@pytest.mark.parametrize("prefix", ["gh" + "p_", "gh" + "s_", "github" + "_pat_"])
def test_mask_public_masks_all_of_an_overlong_github_token(redact, prefix):
    """gitleaks finds a fixed length, and the rest then has no prefix for `redact` to match."""
    value = _RAND40 * 3
    out = cifix_ship.mask_public("see " + prefix + value + " end", redact)
    assert out == "see *** end"


@_REDACTORS
def test_mask_public_masks_the_rest_of_a_partly_found_bearer_token(redact):
    """gitleaks finds only the fixed-length key at the front of the longer token."""
    key = "AK" + "IA" + "".join(random.Random(2127).choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", k=16))
    rest = _RAND40[:16]
    out = cifix_ship.mask_public("Authorization: Bearer " + key + "~" + rest, redact)
    assert key not in out
    assert rest not in out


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


def test_public_text_cli_max_chars_cuts_after_the_mask():
    """A cut through the value would leave a part no rule matches."""
    # The last 500 characters of the input start 6 characters before the value ends.
    text = "MYSQL_PWD=" + _PW + " " + "y" * (500 - 6 - 2) + "\n"
    r = _cli(text, "--tail", "5", "--max-chars", "500")
    assert r.returncode == 0, r.stderr
    note, kept = r.stdout.split("\n", 1)
    assert note == "(shortened to the last 500 characters)"
    assert len(kept) == 500
    _assert_gone(_PW, r.stdout)
    assert kept.endswith("yyy\n")


def test_public_text_cli_max_chars_leaves_text_that_fits():
    assert _cli("é" * 9 + "\n", "--max-chars", "10").stdout == "é" * 9 + "\n"


def test_public_text_cli_binary_bytes_do_not_grow_the_scanned_text(monkeypatch, capsysbinary):
    """Each bad byte would become three, past the one gitleaks read the caller sized for."""
    sizes, scan = [], secret_scan.mask_secrets
    monkeypatch.setattr(cifix_ship, "mask_public",
                        lambda t, redact: sizes.append(len(t.encode())) or redact(scan(t)))
    raw = b"\xff" * 70_000 + b"\nMYSQL_PWD=" + _PW.encode() + b"\n"
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))
    assert public_text.main(["--tail", "1"]) == 0
    assert sizes == [len(raw)]
    assert capsysbinary.readouterr().out == b"MYSQL_PWD=***\n"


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


def _failure_run(tmp_path, rc, *, log_text="", result="", harness_dir=HARNESS_DIR):
    """Run the two functions taken from the real script in a fresh shell that gets only
    variables, which is how the detached job runs them."""
    with open(os.path.join(REPO_DIR, "bin", "post-plan-now"), encoding="utf-8") as f:
        src = f.read()
    functions = [re.search(r"(?ms)^" + name + r"\(\) \{.*?^\}", src).group(0)
                 for name in ("postplan_public_mask", "postplan_failure_body")]
    (tmp_path / "fn.sh").write_text("\n".join(functions) + "\n")
    log = tmp_path / "run.log"
    log.write_bytes(log_text if isinstance(log_text, bytes) else log_text.encode())
    env = dict(os.environ, POSTPLAN_HARNESS_DIR=str(harness_dir), POSTPLAN_LOG_FILE=str(log),
               POSTPLAN_FAILURE_MARKER="<!-- marker -->", POSTPLAN_RUNNING_LABEL="running",
               HARNESS_RESULT=result)
    r = subprocess.run(["/bin/bash", "-c", '. "$1"; postplan_failure_body "$2" lbl now', "_",
                        str(tmp_path / "fn.sh"), str(rc)],
                       capture_output=True, text=True, env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    return r


def _failure_body(tmp_path, rc, **kwargs):
    return _failure_run(tmp_path, rc, **kwargs).stdout


@pytest.mark.parametrize("rc, kwargs", [
    (1, {"log_text": "plain line\n"}),
    (3, {"result": "RESULT: plain cause"}),
], ids=["log-tail", "cause"])
def test_failure_body_reports_why_the_mask_refused(tmp_path, rc, kwargs):
    """The comment points to the log, so the log needs the reason. The comment stays clean."""
    broken = tmp_path / "old-harness"
    (broken / "harness").mkdir(parents=True)
    (broken / "harness" / "__init__.py").write_text("")
    r = _failure_run(tmp_path, rc, harness_dir=broken, **kwargs)
    assert "public_text" in r.stderr
    assert "public_text" not in r.stdout
    assert "withheld" in r.stdout


def test_failure_body_fences_the_cause(tmp_path):
    out = _failure_body(tmp_path, 3, result="RESULT: denied by @someone\n~~~\n@other `x`")
    assert "Cause: \n\n~~~~\nRESULT: denied by @someone\n~~~\n@other `x`\n~~~~\n" in out


def test_failure_body_masks_log_tail(tmp_path):
    key_lines = [("Zk4" + "Tq9") * 10] * 8
    pem = "\n".join(["-----BEGIN " + "PRIVATE KEY-----", *key_lines,
                     "-----END " + "PRIVATE KEY-----"])
    out = _failure_body(tmp_path, 1, log_text="starting\n" + pem + "\n")
    assert key_lines[0] not in out
    assert "Last log lines:" in out


def test_failure_body_masks_a_key_that_the_log_cuts_off(tmp_path):
    lines, pem = _pem(20)
    out = _failure_body(tmp_path, 1, log_text="starting\n" + pem.split("-----END")[0])
    assert "Last log lines:" in out
    assert not [ln for ln in lines if ln in out]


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


@pytest.mark.parametrize("filler", ["z", "~", "é"])
def test_failure_body_fits_in_one_comment(tmp_path, filler):
    """GitHub rejects a comment over 65,536 characters, and the script hides that failure."""
    head, end = '{"out": "', ' the deciding words"}\n'
    width = len(filler.encode())
    line = head + filler * ((80_000 - len(head) - len(end)) // width)
    line += "." * (80_000 - len((line + end).encode())) + end
    assert len(line.encode()) == 80_000
    out = _failure_body(tmp_path, 1, log_text=line)
    assert len(out) < 60_000
    assert end in out
    assert "(shortened to the last 8,000 characters)" in out
    assert "Re-run with" in out


def test_failure_body_masks_a_secret_across_the_size_cap(tmp_path):
    # The last 8,000 characters of the log start 6 characters before the value ends.
    text = "MYSQL_PWD=" + _PW + " " + "y" * (8_000 - 6 - 2) + "\n"
    out = _failure_body(tmp_path, 1, log_text=text)
    assert "yyy\n" in out
    _assert_gone(_PW, out)


def test_failure_body_fence_outlasts_tildes_in_the_log(tmp_path):
    out = _failure_body(tmp_path, 1, log_text="one\n~~~\n@someone\n~~~~~\nlast\n")
    block = out.split("Last log lines:\n\n", 1)[1].split("\n\nRe-run", 1)[0].split("\n")
    assert block[1:-1] == ["one", "~~~", "@someone", "~~~~~", "last"]
    assert block[0] == block[-1] == "~" * 6


def test_failure_body_fence_is_three_tildes_for_a_plain_log(tmp_path):
    assert "\n~~~\nlast ~ line\n~~~\n" in _failure_body(tmp_path, 1, log_text="last ~ line\n")


def _between(part):
    """The assignment with `part` after every character, so no rule matches the raw text."""
    return part.join("MYSQL_PWD=" + _PW) + part


_HIDDEN_SHAPES = {
    "nul": _between("\0").encode(),
    "one-nul": ("MYSQL_PWD=" + _PW[:6] + "\0" + _PW[6:]).encode(),
    "nul-before": ("x\0MYSQL_PWD=" + _PW).encode(),
    "nul-around-token": ("x\0" + _STRIPE + "\0y").encode(),
    "utf-16-le-bom": b"\xff\xfe" + ("MYSQL_PWD=" + _PW).encode("utf-16-le"),
    "utf-16-be-bom": b"\xfe\xff" + ("MYSQL_PWD=" + _PW).encode("utf-16-be"),
    "utf-8-bom": _between("\ufeff").encode(),
    "bad-utf-8": b"\xff".join(bytes([b]) for b in ("MYSQL_PWD=" + _PW).encode()),
    "control-1": _between("\x01").encode(),
    "delete": _between("\x7f").encode(),
    "c1": _between("\x85").encode(),
    "form-feed": _between("\f").encode(),
    "zero-width-space": _between("\u200b").encode(),
    "word-joiner": _between("\u2060").encode(),
    "soft-hyphen": _between("\u00ad").encode(),
    "bidi": _between("\u202e").encode(),
    "variation-selector": _between("\ufe0f").encode(),
    "tag": _between("\U000e0041").encode(),
    "hangul-filler": _between("\u3164").encode(),
    "color": _between("\x1b[0;31m").encode(),
    "color-c1": _between("\x9b0m").encode(),
    "color-with-nuls": _between("\0\x1b\0[\0" + "0\0m\0").encode(),
    "link": _between("\x1b]8;;http://x\x07").encode(),
    "backspace": _between("\b").encode(),
    "bold": "".join(c + "\b" + c for c in "MYSQL_PWD=" + _PW).encode(),
    "underline": "".join("_\b" + c for c in "MYSQL_PWD=" + _PW).encode(),
    "erased-key-name": ("MYSQL_PWD=" + "\b" * 10 + _PW).encode(),
    "no-break-space": ("pass" + "word\u00a0=\u00a0" + _RAND40).encode(),
}


@pytest.mark.parametrize("shape", _HIDDEN_SHAPES)
def test_failure_body_masks_a_secret_with_hidden_characters(tmp_path, shape):
    """bash drops a NUL and a browser hides the rest, so the reader gets the bare value."""
    out = _failure_body(tmp_path, 1, log_text=b"start\n" + _HIDDEN_SHAPES[shape] + b"\nlast line\n")
    assert "last line" in out
    seen = re.sub(r"\x1b\[[0-9;]*m|\x9b0m|\x1b\]8;;http://x\x07|[^!-~\n]", "", out)
    for value in (_PW, _STRIPE, _RAND40):
        _assert_gone(value, seen)
        _assert_gone(value, out)


@pytest.mark.parametrize("shape", [s for s in _HIDDEN_SHAPES if "nul" not in s and "utf-16" not in s])
def test_failure_body_masks_a_result_with_hidden_characters(tmp_path, shape):
    """An environment variable cannot hold a NUL, so those shapes cannot come this way."""
    result = os.fsdecode(b"RESULT: denied " + _HIDDEN_SHAPES[shape])
    out = _failure_body(tmp_path, 3, result=result)
    assert "RESULT: denied" in out
    seen = re.sub(r"\x1b\[[0-9;]*m|\x9b0m|\x1b\]8;;http://x\x07|[^!-~\n]", "", out)
    _assert_gone(_PW, seen)
    _assert_gone(_RAND40, seen)


def test_public_mask_of_a_hidden_value_the_runner_already_redacted():
    """The runner redacts the RESULT line first, and an escape there hid the value."""
    once = runner._redact('bad bearer token \x1b[1m"' + _RAND40 + '"\x1b[0m')
    _assert_gone(_RAND40, cifix_ship.mask_public(once, public_cut.redact))


def test_failure_body_cannot_rebuild_a_marker(tmp_path):
    """bash would drop the NUL after the marker check and post a working marker."""
    out = _failure_body(tmp_path, 1, log_text=b"<\0!-- pr-ready-verdict -->\n")
    assert "< !-- pr-ready-verdict -->" in out


def test_failure_body_drops_the_line_that_lost_its_start(tmp_path):
    """The cut takes the key name off, and dropped NULs bring that line into the posted part."""
    tail = _PW.encode() + b"\0" * (80_000 - len(_PW) - len(b"\nlast line\n")) + b"\nlast line\n"
    out = _failure_body(tmp_path, 1, log_text=b"MYSQL_PWD=" + tail)
    assert "last line" in out
    _assert_gone(_PW, out)


def test_public_text_cli_max_bytes_keeps_a_whole_first_line():
    assert _cli("one\ntwo\nthree\n", "--max-bytes", "10").stdout == "two\nthree\n"
    assert _cli("one\ntwo\nthree\n", "--max-bytes", "9").stdout == "three\n"
    assert _cli("one\ntwo\n", "--max-bytes", "8").stdout == "one\ntwo\n"


_NO_COLOR = b"\x1b[0m"        # a reader sees nothing, so the text shrinks under --max-chars


def _colored(start, size, end=b""):
    """`size` bytes that show as `start`, a few dots and `end`."""
    room = size - len(start) - len(end)
    return start + _NO_COLOR * (room // 4) + b"." * (room % 4) + end


@pytest.mark.parametrize("end", [b"\n", b""], ids=["newline", "no-newline"])
def test_failure_body_drops_a_cut_line_that_is_the_only_one(tmp_path, end):
    kept = _colored(_PW.encode() + b" ", 80_000, b" last words" + end)
    out = _failure_body(tmp_path, 1, log_text=b"MYSQL_PWD=" + kept)
    _assert_gone(_PW, out)
    assert f"\n~~~\n{public_text.LONG_LINE_NOTE}\n~~~\n" in out
    assert "Re-run with" in out


@pytest.mark.parametrize("text,kept", [
    ("abcdefghij", ""), ("abcdefghij\n", ""), ("one\nabcdefghij", ""), ("abcdefghij\n \n", ""),
    ("one\nabcd\n", "abcd\n"), ("one\nabcde", "abcde\n"), ("one\na\nbcd", "a\nbcd\n"),
])
def test_public_text_cli_max_bytes_drops_only_a_line_that_lost_its_start(text, kept):
    assert _cli(text, "--max-bytes", "5").stdout == (kept or public_text.LONG_LINE_NOTE + "\n")


@pytest.mark.parametrize("closed", [True, False], ids=["with-end-line", "without-end-line"])
def test_failure_body_masks_a_key_whose_begin_line_is_cut_away(tmp_path, closed):
    """The rest of the key has no header, so no rule knows it for a key."""
    lines, pem = _pem(40)
    begin, end = pem.split("\n", 1)[0].encode(), pem.splitlines()[-1].encode()
    body = b"".join(_colored(ln.encode(), 2_500, b"\n") for ln in lines)
    assert len(body) > 80_000
    log = begin + b"\n" + body + (end + b"\nlast line\n" if closed else b"")
    out = _failure_body(tmp_path, 1, log_text=log)
    assert "Last log lines:" in out
    assert not [ln for ln in lines if ln in out]
    assert ("last line" in out) == closed


def test_failure_body_shows_lines_after_a_key_that_ended_above_the_cut(tmp_path):
    out = _failure_body(tmp_path, 1, log_text=_pem(3)[1] + "a plain step\n" * 8_000)
    assert "a plain step\n" * 5 in out


@pytest.mark.parametrize("name", [
    b"bad bearer token:\n", b"bad bearer token:\n\n", b"x" * 5_000 + b" bearer token:\n",
    b"bad bearer \x1b[1mto\0ken:\x1b[0m\n"], ids=["plain", "blank-line", "long", "hidden"])
def test_failure_body_masks_a_value_whose_name_is_the_line_above_the_cut(tmp_path, name):
    kept = _colored(_LETTERS.encode(), 80_000, b"\nlast line\n")
    out = _failure_body(tmp_path, 1, log_text=name + kept)
    assert "last line" in out
    assert "bearer" not in out          # what the cut took away is read, never printed
    _assert_gone(_LETTERS, out)


def test_open_private_key():
    pem = _pem(2)[1]
    begin = pem.split("\n", 1)[0]
    assert secret_scan.open_private_key("no key") == ""
    assert secret_scan.open_private_key(pem) == ""
    assert secret_scan.open_private_key(pem + "x " + begin + "\nabc") == begin


def test_failure_body_masks_a_value_named_above_the_cut_when_a_key_looks_open(tmp_path):
    """Both the open key header and the last line are context, not just the first of them."""
    value = _LETTERS[:28]       # too short to look like key text
    begin = _pem(1)[1].split("\n", 1)[0].encode()
    kept = _colored(value.encode(), 80_000, b"\nlast line\n")
    out = _failure_body(tmp_path, 1, log_text=b"looks for " + begin
                        + b"\nbad bearer token:\n" + kept)
    assert "last line" in out
    assert "bearer" not in out
    _assert_gone(value, out)


_NOT_KEY_TEXT = {
    "sha": "commit 0123456789abcdef0123456789abcdef01234567",
    "sha-capitals": "commit 0123456789ABCDEF0123456789ABCDEF01234567",
    "path": "at /Users/somebody/GitHub/IBL5/ibl5/classes/Trading/Contracts/index",
}


@pytest.mark.parametrize("line", _NOT_KEY_TEXT.values(), ids=_NOT_KEY_TEXT)
@pytest.mark.parametrize("far", [False, True], ids=["near", "above-the-cut"])
def test_failure_body_keeps_lines_after_a_named_key_header(tmp_path, line, far):
    begin = _pem(1)[1].split("\n", 1)[0]
    rest = f"{line}\nFAIL: the real cause\n".encode()
    if far:
        rest = _colored(rest, 80_000, b"\n")
    out = _failure_body(tmp_path, 1,
                        log_text=f"test_scan: looks for {begin} header\n".encode() + rest)
    assert f"{line}\nFAIL: the real cause\n" in out


def test_mask_secrets_masks_a_cut_key_after_a_named_header(monkeypatch):
    monkeypatch.setattr(secret_scan, "_find_secrets", lambda t, **k: [])
    lines, pem = _pem(5)
    begin, cut = pem.split("\n", 1)[0], pem.split("-----END")[0]
    text = f"scanner looks for {begin}\n" + "a plain step\n" * 200
    assert secret_scan.mask_secrets(text + cut) == text + "***"


def test_mask_secrets_keeps_text_that_only_names_a_key_header(monkeypatch):
    monkeypatch.setattr(secret_scan, "_find_secrets", lambda t, **k: [])
    begin = _pem(1)[1].split("\n", 1)[0]
    text = f"scanner looks for {begin}\nstep one\nstep two\nERROR: the real cause\n"
    assert secret_scan.mask_secrets(text) == text


@pytest.mark.parametrize("head", ["", "Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-256-CBC,0A1B\n\n"],
                         ids=["plain", "encrypted"])
def test_mask_secrets_masks_a_cut_key(monkeypatch, head):
    monkeypatch.setattr(secret_scan, "_find_secrets", lambda t, **k: [])
    lines, pem = _pem(2)
    cut = pem.split("\n", 1)[0] + "\n" + head + "\n".join(lines)
    assert secret_scan.mask_secrets("log: " + cut) == "log: " + secret_scan.MASK


def test_mask_secrets_finds_a_value_only_visible_with_a_blank(monkeypatch):
    """Two scans: one joins the parts, one keeps them apart. A finding of either is masked."""
    reports = iter([[], ["abcd1234"], [], ["-----BEGIN KEY abcd1234"]])
    monkeypatch.setattr(secret_scan, "_find_secrets", lambda t, **k: next(reports))
    assert secret_scan.mask_secrets("a\0abcd1234") == "a***"
    assert secret_scan.mask_secrets("-----BEGIN KEY\0abcd1234") == "*** KEY***"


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
