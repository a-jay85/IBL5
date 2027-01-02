"""gitleaks masks secrets before post-plan quotes agent text on a PR (backlog#2078).

These tests run the real gitleaks binary with the repo's .gitleaks.toml. They never skip:
CI installs a pinned gitleaks in .github/workflows/python-tests.yml, and a missing binary
fails them. Every fixture secret is joined at run time, so no secret-shaped literal sits
in this file and the CI secret scan stays green.
"""
import base64
import io
import json
import os
import random
import re
import string
import subprocess
import sys
import textwrap
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner  # noqa: E402
from harness import cifix_ship, public_cut, public_text, secret_scan, state  # noqa: E402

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


def test_runner_uses_the_shared_redact():
    """One set of rules: a second copy in runner could drift from the one public_cut uses."""
    assert runner._redact is public_cut.redact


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


_SHORT8 = "Qz7m" + "Lp2x"
_SHORT11 = "Rk4vT" + "n8wYb3"
_LINE2 = "Hv83kd" + "TsQ2mZx9"
_PEM_BODY = ("Zk4" + "Tq9") * 20
_PEM = "-----BEGIN " + "PRIVATE KEY-----\n" + _PEM_BODY + "\n-----END " + "PRIVATE KEY-----"


def _assert_masked(text, fragments):
    out = _quote(text)
    for fragment in fragments:
        assert fragment not in out
    assert secret_scan.MASK in out


@pytest.mark.parametrize("text", [
    pytest.param('password: "str" = "' + _PW + '"', id="quoted_annotation"),
    pytest.param('password: Annotated[str, "x"] = "' + _PW + '"', id="annotated"),
    pytest.param('password: Annotated[str, Field(title="login")] = "' + _PW + '"', id="annotated_kwarg"),
])
def test_live_leak_annotation_values_masked(text):
    _assert_masked(text, [_PW])


@pytest.mark.parametrize("text,fragments", [
    pytest.param("'password' =>\n    '" + _PW + "',", [_PW], id="next_line_arrow"),
    pytest.param("password: |\n  " + _PW + "\n\n  " + _LINE2 + "\nname: x", [_PW, _LINE2], id="yaml_block"),
    pytest.param("$x = getenv('DB_PASSWORD') ?: '" + _PW + "';", [_PW], id="elvis_fallback"),
    pytest.param("Authorization: Bot " + _PW, [_PW], id="auth_bot"),
    pytest.param("Authorization: ApiKey " + _PW, [_PW], id="auth_apikey"),
    pytest.param("'Authorization' => 'Bot " + _PW + "'", [_PW], id="auth_php_array"),
    pytest.param("$h['Authorization'] = 'Token " + _PW + "';", [_PW], id="auth_subscript"),
    pytest.param("tool --secret-key " + _PW, [_PW], id="secret_key_flag"),
    pytest.param("$pass = '" + _PW + "';", [_PW], id="php_pass"),
])
def test_live_leak_shape_values_masked(text, fragments):
    _assert_masked(text, fragments)


@pytest.mark.parametrize("text", [
    pytest.param("if ($password === '" + _PW + "')", id="identical"),
    pytest.param("if ($password == '" + _PW + "')", id="equal"),
    pytest.param("if ($password !== '" + _PW + "')", id="not_identical"),
    pytest.param("if password != '" + _PW + "':", id="not_equal"),
    pytest.param("$password ===\n    '" + _PW + "'", id="next_line"),
    pytest.param("$db_pwd=='" + _PW + "'", id="pwd_unspaced"),
    pytest.param(r'{\"password\" == \"' + _PW + r'\"}', id="escaped"),
])
def test_comparison_literals_masked(text):
    _assert_masked(text, [_PW])


@pytest.mark.parametrize("text,fragments", [
    pytest.param("MYSQL_PWD=" + _SHORT8, [_SHORT8], id="pwd_8"),
    pytest.param("MYSQL_PWD=" + _SHORT11, [_SHORT11], id="pwd_11"),
    pytest.param('X_PWD="' + _SHORT8 + " " + _SHORT11 + '"', [_SHORT8, _SHORT11], id="pwd_spaced"),
    pytest.param("X_PWD=" + _PEM, [_PEM_BODY], id="pem_glued_direct"),
    pytest.param("X_PWD=" + _SHORT8 + _PEM, [_SHORT8, _PEM_BODY], id="pem_glued_after_value"),
])
def test_live_leak_pwd_values_masked(text, fragments):
    _assert_masked(text, fragments)


_WORDY = "hunter" + "twoabc"


@pytest.mark.parametrize("template", [
    "DB_PASSWORD={}", "DB_PASS={}", "password: {}", "  password: {}\nname: x",
    "DB_PASS={} mysql -u root",
])
def test_bare_low_entropy_password_masked(template):
    _assert_masked(template.format(_WORDY), [_WORDY])


_SUN = "sunshine" + "99"
_SYMBOLS = "Abc$" + "123456xyz"


@pytest.mark.parametrize("template,value", [
    pytest.param("I set `DB_PASSWORD={}` in the env.", _SUN, id="backticks"),
    pytest.param("I set `db_password={}` in the env.", _SUN, id="backticks_lower"),
    pytest.param("DB_PASSWORD={}; export DB_PASSWORD", _SUN, id="semicolon"),
    pytest.param("db_password={}; export db_password", _SUN, id="semicolon_lower"),
    pytest.param("MYSQL_ROOT_PASSWORD: {}", _SYMBOLS, id="colon_dollar"),
    pytest.param("db_password: {}", "Abc&12" + ",34;xyz", id="colon_symbols"),
    pytest.param("db_password={}", _SYMBOLS, id="equals_dollar"),
    pytest.param("db_password={}", "Abc)12" + "(3xyz9", id="parens_inside"),
    pytest.param("(password={})", _SUN, id="closing_paren"),
    pytest.param("use `password: {}` here", _SUN, id="colon_backticks"),
    pytest.param("password: {}  # local only", _SUN, id="colon_comment"),
    pytest.param("db_password_prod={}", _SUN, id="suffix_lower"),
    pytest.param("DB_PASSWORD_PROD={} run", _SUN, id="suffix_upper"),
    pytest.param("DB_PASS={}", "hunt" + "er2", id="seven_chars"),
    pytest.param("APP_SECRET={}; run", _SUN, id="secret_key"),
    pytest.param("API_TOKEN={}", _SUN, id="token_key"),
])
def test_bare_password_value_shapes_masked(template, value):
    _assert_masked(template.format(value), [value])


@pytest.mark.parametrize("text", [
    "DB_PASSWORD=$PASS", "DB_PASSWORD=${PASS:-}", "DB_PASSWORD=$(cat /run/pw)",
    "DB_PASSWORD=<your-password>", "MAX_OUTPUT_TOKENS=64000", "COMPASS=northwest",
    "connect(user=user, password=password)", "a password, then a restart",
    "password: ${DB_PASSWORD}", "passwordless: supported",
])
def test_bare_password_references_are_unchanged(text):
    assert _quote(text) == "~~~\n" + text + "\n~~~"


@pytest.mark.parametrize("text", [
    "password=$DB_PASSWORD", "connect(password=password)", "password: required for login",
    "password: str", "tokens: int = 5", "OLDPWD=/srv/app/repo", "bypass: no",
    "Authorization: the header was missing", "set `--secret-key` to use it",
])
def test_near_miss_text_is_unchanged(text):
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


@pytest.mark.parametrize("text,secret", [
    pytest.param('def connect(password: str = "' + _PW + '", verify: bool = False):', _PW,
                 id="false-on-annotation-line"),
    pytest.param("db_password: |\n  " + _PW + "\nssl: false", _PW, id="false-after-yaml-block"),
    pytest.param("password = '" + _PW + "null'", _PW, id="trailing-null"),
    pytest.param("password = 'true" + _PW + "'", _PW, id="leading-true"),
    pytest.param("MYSQL_PWD=" + _PW + "FALSE", _PW, id="upper-false"),
])
def test_mask_ignores_builtin_global_allowlist(text, secret):
    """gitleaks' global allowlist drops a finding that holds true, false or null."""
    out = secret_scan.mask_secrets(text)
    assert secret not in out
    assert secret_scan.MASK in out


def test_mask_keeps_true_false_null_outside_secrets():
    text = "true False NULL"
    assert secret_scan.mask_secrets(text) == text


@pytest.mark.parametrize("magic", ["MZ", "%PDF", r"{\rtf"])
def test_mask_scans_text_that_starts_like_a_binary_file(magic):
    """gitleaks skips input whose first bytes look like a binary file."""
    text = magic + "\nMYSQL_PWD=" + _PW
    assert secret_scan.mask_secrets(text) == magic + "\nMYSQL_PWD=" + secret_scan.MASK


def _tar_magic_at(offset):
    """A text with a password first, and the tar magic `offset` bytes into the text."""
    text = "MYSQL_PWD=" + _PW + "\n"
    return text + "x" * (offset - len(text)) + "ustar"


def test_mask_moves_text_that_holds_a_magic_number_further_in():
    """gitleaks skips input with the tar magic at byte 257. The text alone must not turn the
    scan off, so the scan runs again with the text moved."""
    out = secret_scan.mask_secrets(_tar_magic_at(256))
    assert out.startswith("MYSQL_PWD=***\n") and out.endswith("ustar")


def test_mask_fails_closed_when_gitleaks_skips_the_input(monkeypatch):
    """A skip ends with exit 0 and no findings. Only the canary tells it from a clean text."""
    monkeypatch.setattr(secret_scan, "_PADS", (1,))
    text = _tar_magic_at(256)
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
    short, long_ = "abcd1234", "abcd1234" + "efgh5678"
    report = json.dumps([{"Secret": short}, {"Secret": ""}, {"Secret": long_}])
    out = secret_scan.mask_secrets("a " + long_ + " b " + short, binary=sys.executable,
                                   run=_fake_run(1, report=report, scanned=True))
    assert out == "a *** b ***"


def _b64(text):
    return base64.b64encode(text.encode()).decode()


def _hidden(text, *encoded):
    """No fake password and no encoded copy of one is left in `text`."""
    return not [v for v in (_PW, *encoded) if v in text]


_BASIC = _b64("admin:" + _PW)
_B64_PW = _b64(_PW)
_B64_ENV = _b64("MYSQL_PWD=" + _PW)
_HEX_ENV = ("MYSQL_PWD=" + _PW).encode().hex()
_PCT_PW = _PW[:4] + "%2F" + _PW[4:]
_TWICE = _b64("q " + _B64_ENV)


@pytest.mark.parametrize("text,encoded,expected", [
    pytest.param("Authorization: Basic " + _BASIC, _BASIC, "Authorization: Basic ***", id="basic"),
    pytest.param('password="' + _B64_PW + '"', _B64_PW, 'password="***"', id="base64_password"),
    pytest.param("é zz " + _B64_ENV + " yy", _B64_ENV, "é zz *** yy", id="base64_assignment"),
    pytest.param("zz " + _HEX_ENV + " yy", _HEX_ENV, "zz *** yy", id="hex"),
    pytest.param("MYSQL_PWD=" + _PCT_PW + " yy", _PCT_PW, "MYSQL_PWD=*** yy", id="percent"),
    pytest.param("zz " + _TWICE + " yy", _TWICE, "zz *** yy", id="encoded_twice"),
])
def test_decoded_finding_masks_its_encoded_original(text, encoded, expected):
    """gitleaks reports the decoded value, which is not in the text. The post would show the
    encoded one, and anyone can decode it. A plain copy beside it changes nothing."""
    assert secret_scan.mask_secrets(text) == expected
    out = secret_scan.mask_secrets(f"DB_PASSWORD={_PW}\n{text}\nagain {encoded}\n")
    assert out == f"DB_PASSWORD=***\n{expected}\nagain ***\n"


def test_encoded_value_past_the_first_chunk_is_masked():
    """gitleaks reads stdin in chunks, and its columns are wrong past the first one."""
    out = secret_scan.mask_secrets("lorem ipsum " * 9000 + _B64_ENV + " yy\nlast line")
    assert _hidden(out, _B64_ENV)
    assert out.endswith("\nlast line")


@pytest.mark.parametrize("text,expected", [
    pytest.param("password = 'gitleaks" + ":allow" + _PW + "'", "password = '***'", id="allow_comment"),
    pytest.param("password = '--mount=type=secret," + _PW + "'", "password = '***'", id="line_word"),
    pytest.param("\ud800 MYSQL_PWD=" + _PW, " MYSQL_PWD=***", id="lone_surrogate"),
])
def test_value_the_scan_copy_rewrites_is_masked(text, expected):
    assert secret_scan.mask_secrets(text) == expected


def test_unplaced_finding_carries_the_text_with_the_others_masked():
    plain = {"Secret": _PW}
    lost = {"Secret": "abcd1234" + "efgh5678"}
    lost_place = {**plain, "Tags": ["decoded:base64"], "StartLine": 99, "EndLine": 99,
                  "StartColumn": 2, "EndColumn": 9}
    for report in ([plain, lost], [lost_place]):
        with pytest.raises(secret_scan.SecretNotLocated) as exc:
            secret_scan.mask_secrets("MYSQL_PWD=" + _PW, binary=sys.executable,
                                     run=_fake_run(1, report=json.dumps(report), scanned=True))
        assert exc.value.masked == "MYSQL_PWD=***"
        assert _PW not in str(exc.value)


def test_mask_fails_closed_when_a_secret_is_not_in_the_text():
    """A finding with no place in the text cannot be replaced, so a quote is withheld."""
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


def test_missing_public_rules_withholds(tmp_path, monkeypatch):
    monkeypatch.setattr(secret_scan, "PUBLIC_RULES", tmp_path / "no-rules.toml")
    with pytest.raises(secret_scan.ScanUnavailable):
        secret_scan.mask_secrets("x")
    assert _quote("x") == cifix_ship.QUOTE_WITHHELD


def test_overlapping_secret_spans_are_merged():
    assert secret_scan._mask_spans("a 12345678 b", ["123456", "5678", "34"]) == "a *** b"
    assert secret_scan._mask_spans("a 12345678 b", []) == "a 12345678 b"


# -- the public_text CLI and the post-plan-now failure comment ------------------

_PROSE_VALUES = ["Zq8vN" + "3xLw7", "Qwm" + "KdRtLp", "hunt" + "er2"]


@pytest.mark.parametrize("template", [
    "password: {}, then log in",
    "password: {} and more words",
    "password: {}, then {} again",
    "DB password: `{}` is set",
    "**DB password:** `{}`",
    "| DB_PASSWORD | {} |",
    "| `DB_PASSWORD` | `{}` |",
    "| DB_PASSWORD | prod | {} | x |",
    "sshpass -p {} ssh user@host",
    "sshpass -p{} ssh user@host",
    "sshpass -p '{}' ssh user@host",
    "SSHPASS={} sshpass -e ssh host",
])
@pytest.mark.parametrize("value", _PROSE_VALUES, ids=["mixed", "letters", "word-digit"])
def test_prose_table_and_sshpass_values_masked(template, value):
    assert value not in secret_scan.mask_secrets(template.replace("{}", value))


@pytest.mark.parametrize("text", [
    'password: required, then retry the login',
    'The password: must be long, with no spaces',
    'the DB password: `DB_PASSWORD` comes from the env file',
    'password: `hash_password()` is called first',
    'password: `string`',
    'password is hashed at rest, and tokens expire',
    'The password is 12 characters or more',
    '| password | varchar(255) | NO |',
    '| password | required |',
    '| `password` | `varchar(255)` | hashed |',
    '| DB_PASSWORD | set in the env file |',
    '| DB_PASSWORD | required |',
    '| input tokens | 1234567 |',
    '| MAX_OUTPUT_TOKENS | 1234567 |',
    'sshpass -f /run/pw ssh -p 2222 host',
    'use sshpass -p with a value',
    'sshpass -p "$PW" ssh host',
    'sshpass -p $PW ssh host',
    'sshpass -p <password> ssh host',
    '$password = password_hash($plain);',
    'password = sha256(value)',
    'we pass: runner2.py and others',
    'password reset: PR #1234567 fixed it',
    'Passwords: rotate them, then restart',
    'GitHub Actions reads the password: GitHub hides it, then runs',
])
def test_password_prose_is_unchanged(text):
    assert secret_scan.mask_secrets(text) == text


@pytest.mark.parametrize("text", [
    "Missing authorization: ibl5/classes/Trading/TradeController.php",
    "Missing authorization: ibl5/classes/Trading/TradeController.php:42 has no check",
    "Missing authorization: `.claude/rules/workflow-continuity.md`",
    "tests pass: confirmed",
    "tests pass: confirmed.",
])
def test_review_prose_is_not_over_masked(text):
    assert secret_scan.mask_secrets(text) == text


@pytest.mark.parametrize("template,value", [
    ("Authorization: {}", _PW),
    ("Authorization: {}.", _PW),
    ('"Authorization": "{}"', _PW),
    ("Authorization: {}", _PW + "." + _PW),
    ("pass: {}", _WORDY),
    ("  - pass: {}", _WORDY),
    ("login with pass: {}", _SUN),
])
def test_authorization_and_pass_values_still_masked(template, value):
    _assert_masked(template.format(value), [value])


def test_kept_text_survives_and_the_rest_of_an_overlapping_secret_is_masked():
    out = secret_scan.mask_secrets("MYSQL_PWD=" + _PW + "\n", keep=re.compile(_PW[4:8]))
    assert out == f"MYSQL_PWD=***{_PW[4:8]}***\n"


def _cli(text, *args):
    return subprocess.run([sys.executable, "-m", "harness.public_text", *args],
                          input=text, capture_output=True, text=True, cwd=HARNESS_DIR)


def test_public_text_cli_masks_and_tails():
    r = _cli("one\ntwo\nthree\nMYSQL_PWD=" + _SHORT8 + "\n", "--tail", "2")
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
    r = _cli("MYSQL_PWD=" + _SHORT8, "--tial", "2")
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
    def found(value):
        return [secret_scan._Finding(value, (value,), True)]
    reports = iter([[], found("abcd1234"), [], found("-----BEGIN KEY abcd1234")])
    monkeypatch.setattr(secret_scan, "_find_secrets", lambda t, **k: next(reports))
    assert secret_scan.mask_secrets("a\0abcd1234") == "a***"
    assert secret_scan.mask_secrets("-----BEGIN KEY\0abcd1234") == "*** KEY***"


def test_failure_body_masks_harness_result(tmp_path):
    out = _failure_body(tmp_path, 3, result="RESULT: push denied MYSQL_PWD=" + _SHORT8 + " by hook")
    assert _SHORT8 not in out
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


# -- the commit scan ------------------------------------------------------------

def _git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


with open(os.path.join(REPO_DIR, ".gitleaks.toml"), encoding="utf-8") as _f:
    _CONFIG = _f.read()


def _repo_with_commit(tmp_path, *, path="f.txt", base_text="one\n", new_text="one\ntwo\n",
                      message="change"):
    """A repo with a base commit and one commit on top. Returns (repo, base sha)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / ".gitleaks.toml").write_text(_CONFIG)
    (repo / path).write_text(base_text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / path).write_text(new_text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return str(repo), base


@pytest.mark.parametrize("kwargs", [
    pytest.param({"new_text": "one\nkey " + _STRIPE + "\n"}, id="in_file"),
    pytest.param({"new_text": "one\ntwo\rkey " + _STRIPE + "\n"}, id="after_bare_cr"),
    pytest.param({"new_text": "one\ntwo\r-key " + _STRIPE + "\n"}, id="dash_after_bare_cr"),
    pytest.param({"message": "fix: rotate " + _STRIPE}, id="in_message"),
])
def test_commit_scan_finds_added_secret(tmp_path, kwargs):
    repo, base = _repo_with_commit(tmp_path, **kwargs)
    out = secret_scan.scan_commits(repo, base)
    assert out == "secret scan found a secret"
    assert _STRIPE not in out


@pytest.mark.parametrize("kwargs", [
    pytest.param({}, id="clean"),
    pytest.param({"base_text": "one\nkey " + _STRIPE + "\n", "new_text": "one\n"}, id="removed"),
])
def test_commit_scan_passes_clean_and_removed_secret(tmp_path, kwargs):
    repo, base = _repo_with_commit(tmp_path, **kwargs)
    assert secret_scan.scan_commits(repo, base) == ""


def _commit(repo, path, data, message="change"):
    with open(os.path.join(repo, path), "wb") as f:
        f.write(data)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


def test_commit_scan_finds_secret_a_later_commit_removes(tmp_path):
    """A push publishes both commits, so the net diff would hide a live leak."""
    repo, base = _repo_with_commit(tmp_path, new_text="one\nkey " + _STRIPE + "\n")
    _commit(repo, "f.txt", b"one\n")
    assert secret_scan.scan_commits(repo, base) == "secret scan found a secret"


_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\xff\xfe\x00\x80"


@pytest.mark.parametrize("data,expected", [
    pytest.param(_PNG * 40, "", id="image_passes"),
    pytest.param(_PNG + ("\nkey " + _STRIPE + "\n").encode(), "secret scan found a secret",
                 id="secret_after_binary_bytes"),
])
def test_commit_scan_reads_binary_files(tmp_path, data, expected):
    repo, base = _repo_with_commit(tmp_path)
    _commit(repo, "shot.png", data)
    assert secret_scan.scan_commits(repo, base) == expected


# -- the scan before every push -------------------------------------------------

def _published_repo(tmp_path):
    """A repo whose `origin` holds master and the current branch `work`."""
    repo, _ = _repo_with_commit(tmp_path)
    _git(repo, "branch", "-M", "master")
    remote = str(tmp_path / "origin.git")
    _git(repo, "init", "-q", "--bare", remote)
    _git(repo, "remote", "add", "origin", remote)
    _git(repo, "checkout", "-qb", "work")
    _git(repo, "push", "-q", "origin", "master", "work")
    return repo


_LEAK = ("key " + _STRIPE + "\n").encode()
_AGENT = "fix(review): address thread 1 - x"


def _scan_push(repo):
    return secret_scan.scan_unpublished(repo, "work", agent_subject=runner._AGENT_SUBJECT)


@pytest.mark.parametrize("commits,expected", [
    pytest.param([], "", id="nothing_to_push"),
    pytest.param([("a", b"clean\n", "x")], "", id="clean"),
    pytest.param([("a", _LEAK, "x")], "secret scan found a secret", id="secret"),
    pytest.param([("a", _LEAK, "x"), ("a", b"gone\n", "y")], "secret scan found a secret",
                 id="secret_then_removed"),
    pytest.param([("a", _LEAK, "x"), ("b", b"clean\n", "y")], "secret scan found a secret",
                 id="secret_under_a_clean_commit"),
    pytest.param([(".gitleaks.toml", b"# x\n", _AGENT)], "commit changes the secret-scan config",
                 id="agent_config_change"),
    pytest.param([(".gitleaks.toml", (_CONFIG + "# x\n").encode(), "chore: allow a fixture")], "",
                 id="person_config_change"),
])
def test_push_scan_reads_every_unpublished_commit(tmp_path, commits, expected):
    repo = _published_repo(tmp_path)
    for commit in commits:
        _commit(repo, *commit)
    assert _scan_push(repo) == expected


_ALLOW = _CONFIG.replace("\nregexes = [", "\nregexes = [\n  '''" + _STRIPE + "''',", 1).encode()


@pytest.mark.parametrize("subject,expected", [
    ("test: add a fixture", ""), (_AGENT, "commit changes the secret-scan config"),
], ids=["person", "agent"])
def test_push_scan_uses_the_allowlist_committed_at_head(tmp_path, subject, expected):
    """The harness's own checkout is master, which does not hold the branch's new entry."""
    repo = _published_repo(tmp_path)
    _commit(repo, "fixture", _LEAK, "test: add a fixture")
    _commit(repo, ".gitleaks.toml", _ALLOW, subject)
    assert _scan_push(repo) == expected


_HELD = "commit changes the secret-scan config"


def _table_config(first=b"", second=b""):
    """A config with one line in one of two tables that lie far apart."""
    gap = b"# gap\n" * 8
    return _CONFIG.encode() + b"\n# one\n" + gap + first + b"# two\n" + gap + second


@pytest.mark.parametrize("rebased,expected", [
    pytest.param([(_table_config(first=b"# x\n"), _AGENT)], "", id="same_commit"),
    pytest.param([(_table_config(first=b"# x\n"), _AGENT + "y")], _HELD, id="other_subject"),
    pytest.param([(_table_config(first=b"# z\n"), _AGENT)], _HELD, id="other_line"),
    pytest.param([(_table_config(second=b"# x\n"), _AGENT)], _HELD, id="other_table"),
    pytest.param([(_table_config(first=b"# x\n"), _AGENT), (_table_config(), "chore: undo"),
                  (_table_config(first=b"# x\n"), _AGENT)], _HELD, id="same_commit_twice"),
])
def test_push_scan_knows_a_published_config_commit(tmp_path, rebased, expected):
    """The owner reads the held commit and pushes it by hand. A rebase gives it a new sha."""
    repo = _published_repo(tmp_path)
    _commit(repo, ".gitleaks.toml", _table_config(), "chore: two tables")
    _git(repo, "push", "-q", "origin", "work", "work:master")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, ".gitleaks.toml", _table_config(first=b"# x\n"), _AGENT)
    assert _scan_push(repo) == _HELD
    _git(repo, "push", "-q", "origin", "work")
    _git(repo, "reset", "-q", "--hard", base)
    _commit(repo, "a", b"clean\n", "x")
    for data, subject in rebased:
        _commit(repo, ".gitleaks.toml", data, subject)
    assert _scan_push(repo) == expected


def test_push_scan_holds_an_agent_copy_of_a_published_person_commit(tmp_path):
    repo = _published_repo(tmp_path)
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, ".gitleaks.toml", _ALLOW, "chore: allow a fixture")
    _git(repo, "push", "-q", "origin", "work")
    _git(repo, "reset", "-q", "--hard", base)
    _commit(repo, ".gitleaks.toml", _ALLOW, _AGENT)
    assert _scan_push(repo) == _HELD


def test_push_scan_ignores_an_uncommitted_config(tmp_path):
    repo = _published_repo(tmp_path)
    _commit(repo, "fixture", _LEAK, "x")
    with open(os.path.join(repo, ".gitleaks.toml"), "wb") as f:
        f.write(_ALLOW)
    assert _scan_push(repo) == "secret scan found a secret"


@pytest.mark.parametrize("config,why", [
    pytest.param(None, "no gitleaks config at HEAD", id="missing"),
    pytest.param(b"[allowlist\n", "gitleaks config at HEAD is not valid TOML", id="malformed"),
    pytest.param(b"# \xff\n", "gitleaks config at HEAD is not valid UTF-8", id="undecodable"),
    pytest.param(b'[Extend]\nPath = "other.toml"\n', "gitleaks config at HEAD extends another file",
                 id="extends_a_file"),
])
def test_scans_refuse_a_head_config_they_cannot_read(tmp_path, config, why):
    repo = _published_repo(tmp_path)
    if config is None:
        _git(repo, "rm", "-q", ".gitleaks.toml")
        _git(repo, "commit", "-qm", "chore: drop it")
    else:
        _commit(repo, ".gitleaks.toml", config, "chore: change it")
    base = _git(repo, "rev-parse", "HEAD")
    assert _scan_push(repo) == f"secret scan could not run ({why})"
    _commit(repo, "a", b"clean\n", "x")
    assert secret_scan.scan_commits(repo, base) == f"secret scan could not run ({why})"


# -- large pushes ----------------------------------------------------------------

_FILLER = b"plain words on one line\n" * 2500          # 60,000 bytes: one file per chunk
_PEM = "\n".join(["-----BEGIN RSA PRIVATE " + "KEY-----", *[("Zk4" + "Tq9w") * 9] * 12,
                  "-----END RSA PRIVATE " + "KEY-----"]).encode() + b"\n"


def _commit_files(repo, files):
    for name, data in files.items():
        with open(os.path.join(repo, name), "wb") as f:
            f.write(data)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "chore: many files")


@pytest.mark.parametrize("last,expected", [
    pytest.param(b"clean\n", "", id="clean"),
    pytest.param(_LEAK, "secret scan found a secret", id="secret"),
    pytest.param(_PEM, "secret scan found a secret", id="multi_line_key"),
])
def test_push_scan_reads_every_chunk(tmp_path, monkeypatch, last, expected):
    repo = _published_repo(tmp_path)
    _commit_files(repo, {**{f"f{i}": _FILLER for i in range(4)}, "z": _FILLER + last})
    chunks = []
    real = secret_scan._scan_chunk
    monkeypatch.setattr(secret_scan, "_scan_chunk",
                        lambda body, *a: chunks.append(body) or real(body, *a))
    assert _scan_push(repo) == expected
    assert len(chunks) == 5
    assert max(len(c.encode()) for c in chunks) <= secret_scan._PIECE_BYTES


@pytest.mark.parametrize("at", [44_990, 89_500, 89_990, 120_000, 163_800],
                         ids=lambda n: f"at_{n}")
@pytest.mark.parametrize("line", [b"plain words on one line\n", b"plain words, "],
                         ids=["lines", "one_long_line"])
def test_push_scan_reads_a_file_larger_than_a_chunk(tmp_path, line, at):
    """The key sits on or near a cut, so only the overlap keeps it whole."""
    repo = _published_repo(tmp_path)
    fill = line * (200_000 // len(line))
    _commit_files(repo, {"big": fill[:at] + b"\n" + _PEM + fill[at:]})
    assert _scan_push(repo) == "secret scan found a secret"


@pytest.mark.parametrize("end", ["\n", " "], ids=["lines", "one_long_line"])
def test_large_file_windows_overlap_and_lose_nothing(end):
    data = "".join(f"é{i}{end}" for i in range(40_000))
    parts = secret_scan._windows(data.encode())
    assert len(parts) > 3
    reached = 0
    for part in parts:
        at = data.index(part)
        shared = data[at:reached].encode()
        assert at == 0 or len(shared) >= secret_scan._OVERLAP_BYTES
        assert len(part.encode()) <= secret_scan._PIECE_BYTES
        reached = at + len(part)
    assert reached == len(data)


@pytest.mark.parametrize("error", ["timeout", "skipped"])
def test_push_scan_refuses_when_one_chunk_fails(tmp_path, monkeypatch, error):
    repo = _published_repo(tmp_path)
    _commit_files(repo, {**{f"f{i}": _FILLER for i in range(4)}, "z": b"last file\n" + _FILLER})
    real = subprocess.run

    def run(argv, **kw):
        if "stdin" not in argv:
            return real(argv, **kw)
        failing = b"last file" in kw["stdin"].read()
        kw["stdin"].seek(0)
        if failing and error == "timeout":
            raise subprocess.TimeoutExpired(argv, 30)
        if failing:   # exit 0 and no finding, not even the canary
            return _fake_run(0, report="[]")(argv, **kw)
        return real(argv, **kw)
    monkeypatch.setattr(secret_scan.subprocess, "run", run)
    assert _scan_push(repo).startswith("secret scan could not run (gitleaks ")


@pytest.mark.parametrize("at", range(80_000, 125_000, 6_100))
def test_mask_reads_text_of_any_size(at):
    """gitleaks can miss a value where one of its own reads ends."""
    fill = "plain words, " * 12_000
    out = secret_scan.mask_secrets(fill[:at] + "\nMYSQL_PWD=" + _PW + "\n" + fill[at:])
    assert out == fill[:at] + "\nMYSQL_PWD=***\n" + fill[at:]


def test_push_scan_passes_a_rebased_commit_whose_secret_is_already_public(tmp_path):
    repo = _published_repo(tmp_path)
    _commit(repo, "a", _LEAK, "x")
    _git(repo, "push", "-q", "origin", "work")
    _git(repo, "commit", "-q", "--amend", "-m", "same change, new sha")
    assert _scan_push(repo) == ""
    _commit(repo, "b", b"key sk_" + b"live_" + b"zY9xW7vU5tS3rQ1pN8mL6kJ4\n", "y")
    assert _scan_push(repo) == "secret scan found a secret"


@pytest.mark.parametrize("line", [
    pytest.param("zz " + _B64_ENV + " yy", id="decoded"),
    pytest.param("password = 'gitleaks" + ":allow" + _b64("x" + _PW) + "'", id="allow_comment"),
])
def test_push_scan_knows_a_published_value_by_its_own_spelling(tmp_path, line):
    """The scan reports another spelling than the commit holds. The owner's hand push of a
    false alarm must still let the next run pass."""
    repo = _published_repo(tmp_path)
    _commit(repo, "a", (line + "\n").encode(), "x")
    assert _scan_push(repo) == "secret scan found a secret"
    _git(repo, "push", "-q", "origin", "work")
    _git(repo, "commit", "-q", "--amend", "-m", "same change, new sha")
    assert _scan_push(repo) == ""


def test_push_scan_ignores_the_inline_allow_comment(tmp_path):
    """An agent writes commits too, so its own allow comment must not open the push."""
    repo = _published_repo(tmp_path)
    _commit(repo, "a", ("key " + _STRIPE + "  # gitleaks" + ":allow\n").encode(), "x")
    assert _scan_push(repo) == "secret scan found a secret"


def test_push_scan_refuses_when_it_cannot_run(tmp_path, monkeypatch):
    repo = _published_repo(tmp_path)
    _commit(repo, "a", b"clean\n", "x")
    monkeypatch.setattr(secret_scan, "resolve_gitleaks", lambda *a, **k: None)
    assert _scan_push(repo).startswith("secret scan could not run")
    assert secret_scan.scan_unpublished(str(tmp_path), "work").startswith(
        "secret scan could not run")


@pytest.mark.parametrize("data,pushed", [(_LEAK, False), (b"clean\n", True)],
                         ids=["flagged", "clean"])
def test_flagged_commit_stays_blocked_on_a_second_run(tmp_path, data, pushed):
    """The first run left the commit local. A new run must refuse it again, not push it."""
    repo = _published_repo(tmp_path)
    before = _git(repo, "rev-parse", "origin/work")
    head = _commit(repo, "a", data, _AGENT)
    for _ in range(2):
        git = runner.LiveGit(repo, push_remote="origin")
        if pushed:
            assert runner._push_with_lease_retry(git, lambda m: None, "phase2") == head
        else:
            with pytest.raises(runner.HarnessError) as exc:
                runner._push_with_lease_retry(git, lambda m: None, "phase2")
            assert exc.value.kind == "secret-scan"
            assert _STRIPE not in exc.value.detail
    on_remote = _git(repo, "ls-remote", "origin", "refs/heads/work").split()[0]
    assert on_remote == (head if pushed else before)


@pytest.mark.parametrize("subject,agent", [
    (_AGENT, True), (runner._GATE_FIX_PUSH_SUBJECT, True),
    (runner.adr_draft.ADR_COMMIT_MSG.format(number="0001", slug="a-b"), True),
    ("fix(review): tidy the page", False), ("docs: add ADR-0001 a-b", False),
    (runner.cifix.CI_FIX_COMMIT_MSG.format(n=2), True),
    (runner.conformance_fix.COMMIT_MSG, True), (runner.metafix.META_FIX_COMMIT_MSG, True),
    (runner.prosefix.PROSE_FIX_COMMIT_MSG, True), (runner._DOC_STALENESS_SUBJECT, True),
])
def test_agent_subject_matches_only_agent_commits(subject, agent):
    assert bool(runner._AGENT_SUBJECT.match(subject)) is agent


# -- runner text that is cut or flattened before it is posted --------------------

_LONG = "Zq8fake" * 60                  # long enough to cross every cut below
_LONG_LINE = "x" * 700 + " password='" + _LONG + "' end"


def _held(reason):
    cond = state.ConditionResult(9, "review", True, reason)
    arm = state.ArmDecision(armed=False, conditions=[cond])
    return runner._hold_reasons_note(_result(arm=arm))


def _result(**kw):
    return runner.RunResult(terminal=runner.TerminalState.FAILED, slug="s", **kw)


def _incomplete_note(why):
    posted = []
    gh = type("Gh", (), {"post_incomplete_review": lambda self, pr, body: posted.append(body)})()
    assert runner._note_incomplete_review(_result(pr_number=1, slim_review={"degraded": why}), 0, gh)
    return posted[0]


@pytest.mark.parametrize("show", [
    lambda t: " ".join(runner._error_tail(t)),
    lambda t: runner._cmd_text("password='" + _LONG + "' tool"),
    lambda t: runner._base_verdict_line(_result(error_kind="x", error=t[600:]), 1),
    lambda t: _held(t[600:]),
    lambda t: _incomplete_note(t[600:]),
], ids=["error_tail", "cmd_text", "verdict_line", "hold_note", "incomplete_review"])
def test_runner_text_is_masked_before_the_cut(show):
    out = show(_LONG_LINE)
    assert "Zq8fake" not in out
    assert out.strip()


def test_verdict_line_masks_before_it_joins_lines():
    """A `name: value` line only matches while the line still ends after the value."""
    res = _result(error_kind="x", error="denied\ndb_password: " + _WORDY + "\nmore words")
    out = runner._base_verdict_line(res, 1)
    assert _WORDY not in out
    assert "more words" in out


def test_verdict_line_names_a_refused_commit():
    """The generic line says the cause is unknown and no PR opened, which is false here."""
    out = runner._base_verdict_line(_result(
        error_kind="secret-scan", error="secret-scan: phase7: nothing was pushed"), 3)
    assert "kind=secret-scan" in out and "nothing was pushed" in out
    assert "secret scan refused a commit" in out


def test_failure_context_masks_before_the_output_cut():
    """The value starts before the kept tail, so the tail alone holds no key name."""
    output = "password='" + "Zq8fake" * 700 + "'\nlast line"
    res = _result()
    runner._record_failure_context(res, runner.HarnessError("git", "d", output=output))
    assert "Zq8fake" not in res.error_output_tail
    assert res.error_output_tail.endswith("last line")


# A key after a hidden character. Without that character the key is glued to the word `key`.
_GLUED_KEYS = [f"see the key{hidden}ibl_{'0f1e2d3c' * 4} in the log"
               for hidden in ("\u200b", "\x1b[31m", "\x00")]


@pytest.mark.parametrize("text", _GLUED_KEYS)
def test_a_hidden_character_before_a_key_does_not_keep_it_in_the_sticky(text):
    posted = []

    class Gh:
        def pr_sticky_verdict(self, pr, body):
            posted.append(body)

    runner._write_sticky(Gh(), 7, text, lambda m: None)
    assert "0f1e2d3c" not in posted[0]
    assert posted[0].endswith(" in the log")


@pytest.mark.parametrize("text", _GLUED_KEYS)
def test_a_hidden_character_before_a_key_does_not_keep_it_in_the_failure_note(text):
    res = _result()
    runner._record_failure_context(
        res, runner.HarnessError("git", "d", output=text, cmd=text))
    assert "0f1e2d3c" not in res.error_output_tail + res.error_cmd
    assert "0f1e2d3c" not in " ".join(runner._error_tail(res.error_output_tail))
    assert res.error_output_tail.endswith(" in the log")


def test_stored_text_with_a_hidden_character_is_withheld_when_the_scan_cannot_run(monkeypatch):
    """A later scan can work again, and it would then read the glued key."""
    monkeypatch.setattr(secret_scan, "resolve_gitleaks", lambda *a, **k: None)
    cut = runner.public_cut
    assert cut.stored(_GLUED_KEYS[0]) == cut.WITHHELD
    assert cut.stored("plain words") == "plain words"
    assert cut.stored("plain words", 5) == cut.WITHHELD


def test_runner_text_is_withheld_when_the_scan_cannot_run(monkeypatch):
    monkeypatch.setattr(secret_scan, "resolve_gitleaks", lambda *a, **k: None)
    assert runner._error_tail("password='" + _WORDY + "'") == [runner.public_cut.WITHHELD]
    assert runner._error_tail(None) == []


def test_gate_fixer_gets_the_uncut_hook_output(monkeypatch):
    """gatefix masks what it gets, so it must get the text from before the detail cut."""
    seen = {}
    monkeypatch.setattr(runner.gatefix, "attempt_gate_fix",
                        lambda llm, wt, **kw: seen.update(kw))
    error = runner.HarnessError("local-gate", _LONG_LINE[:600], output=_LONG_LINE)
    runner._attempt_gate_fix(error, llm=object(), worktree="/w", phase="phase2",
                             res=_result(), log=lambda m: None)
    assert seen["gate_text"] == _LONG_LINE


@pytest.mark.parametrize("case", ["no_gitleaks", "bad_base", "empty_range"])
def test_commit_scan_refuses_when_it_cannot_run(tmp_path, monkeypatch, case):
    repo, base = _repo_with_commit(tmp_path)
    if case == "no_gitleaks":
        monkeypatch.setattr(secret_scan, "resolve_gitleaks", lambda *a, **k: None)
    elif case == "bad_base":
        base = "0" * 40
    else:
        base = "HEAD"
    assert secret_scan.scan_commits(repo, base).startswith("secret scan could not run")


def test_commit_scan_refuses_config_change(tmp_path):
    repo, base = _repo_with_commit(tmp_path, path=".gitleaks.toml", base_text="# a\n",
                                   new_text="# b\n")
    assert secret_scan.scan_commits(repo, base) == "commit changes the secret-scan config"


# -- the fixture literal and the CI downloads -----------------------------------

def test_fixture_literal_stays_split():
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        source = f.read()
    assert "abcd1234" + "efgh5678" not in source


def test_ci_gitleaks_download_retries():
    with open(os.path.join(REPO_DIR, ".github", "workflows", "plan-checks.yml"), encoding="utf-8") as f:
        lines = [line for line in f if "curl" in line and "gitleaks.tar.gz" in line]
    assert lines
    for line in lines:
        assert "--retry 3" in line


def _gitleaks_build_step():
    """The env values and script of python-tests.yml's gitleaks build step."""
    path = os.path.join(REPO_DIR, ".github", "workflows", "python-tests.yml")
    with open(path, encoding="utf-8") as f:
        step = f.read().split("- name: Build gitleaks", 1)[1].split("- name:", 1)[0]
    env, script = step.split("run: |\n", 1)
    return dict(re.findall(r"(GITLEAKS_\w+): (\S+)", env)), textwrap.dedent(script)


@pytest.mark.parametrize("fail_first,good_sum,want_rc", [
    (0, True, 0),    # a clean build
    (2, True, 0),    # two failed tries of each command, then a good one
    (9, True, 1),    # the network never comes back
    (0, False, 1),   # the module source is not the pinned one
])
def test_ci_gitleaks_build_retries_and_checks_the_pin(tmp_path, fail_first, good_sum, want_rc):
    env, script = _gitleaks_build_step()
    shim = tmp_path / "shim"
    shim.mkdir()
    served = env["GITLEAKS_SUM"] if good_sum else "h1:other"
    (shim / "go").write_text(
        "#!/usr/bin/env bash\n"
        f'n=$(cat "{tmp_path}/$1" 2>/dev/null || echo 0); echo $((n + 1)) > "{tmp_path}/$1"\n'
        f'if [ "$n" -lt {fail_first} ]; then exit 1; fi\n'
        f"if [ \"$1\" = mod ]; then echo '{{\"Sum\": \"{served}\"}}'; exit 0; fi\n"
        'printf "#!/bin/sh\\necho built\\n" > "$GOBIN/gitleaks"; chmod +x "$GOBIN/gitleaks"\n')
    (shim / "sleep").write_text("#!/bin/sh\n")
    for tool in ("go", "sleep"):
        (shim / tool).chmod(0o755)
    # GitHub runs a step with no explicit shell as `bash -e`.
    done = subprocess.run(
        ["bash", "-e", "-c", script], capture_output=True, text=True,
        env={**os.environ, **env, "PATH": f"{shim}:{os.environ['PATH']}",
             "RUNNER_TEMP": str(tmp_path), "GITHUB_PATH": str(tmp_path / "path")})
    assert (done.returncode == 0) == (want_rc == 0), done.stdout + done.stderr
    assert ("built" in done.stdout) == (want_rc == 0)
    if not good_sum:
        assert not (tmp_path / "install").exists()


@pytest.mark.parametrize("template", [
    "define('DB_PASSWORD', '{v}');",
    'define("API_KEY","{v}");',
    '{{\\"password\\": \\"{v}\\"}}',
], ids=["define_single", "define_double", "json_escaped"])
def test_live_leak_define_and_escaped_values_masked(template):
    value = "Zq8fake" + "Value12"
    out = secret_scan.mask_secrets(template.format(v=value))
    assert value not in out
    assert secret_scan.MASK in out


@pytest.mark.parametrize("template", [
    "env('DB_PASSWORD', '{v}')",
    "$db->password('{v}');",
    "IDENTIFIED BY '{v}'",
    "IDENTIFIED WITH mysql_native_password BY '{v}'",
], ids=["env_default", "setter", "identified_by", "identified_with"])
def test_call_argument_low_entropy_values_masked(template):
    value = "hunter" + "twoabc"
    out = secret_scan.mask_secrets(template.format(v=value))
    assert value not in out
    assert secret_scan.MASK in out


@pytest.mark.parametrize("template", [
    "mysql -u root -p{} db",
    "mysqldump -h db -p'{}' iblhoops",
    "Cookie: PHPSESSID={}",
    'new PDO("mysql:host=x", "root", "{}")',
    "new \\PDO($dsn, $user,\n    '{}');",
    "new mysqli('localhost', 'root', '{}', 'db')",
    "mysqli_connect($host, $user, '{}')",
    "mysqli_real_connect($link, 'h', 'u', '{}')",
], ids=["mysql_p", "mysqldump_quoted", "cookie", "pdo", "pdo_multiline", "mysqli",
        "mysqli_connect", "real_connect"])
def test_positional_and_short_flag_secrets_masked(template):
    value = "hunter" + "twoabc"
    _assert_masked(template.format(value), [value])


@pytest.mark.parametrize("text", [
    "mysql -u root -p iblhoops", "mysql -P 3306 -u root", "mysql -p$DB_PASS db",
    "mkdir -parents x", "new PDO($dsn, $user, $password)", "PHPSESSID=$id",
])
def test_positional_and_short_flag_near_misses_are_unchanged(text):
    assert _quote(text) == "~~~\n" + text + "\n~~~"


@pytest.mark.parametrize("template", [
    "mysql -e 'select 1;' -u root -p'{}'",
    'mysql -e "select 1 | 2 & 3;" -p{} db',
    "mysql -e 'select 1;\n  select 2;' -p{} db",
    "mysql -u root \\\n  -p{} db",
    "mysql -u root \\\n-p'{}'",
    "mysql -e select\\; -p{}",
    "new mysqli($cfg['host'], $cfg['user'], '{}')",
    "mysqli_connect(getenv('DB_HOST'), 'root', '{}', 'db')",
    "new PDO(dsn(env('A', 'b'), \"c\"), $c['u'], '{}')",
    "mysqli_real_connect($this->db['x'], env('h'), 'u', '{}')",
    "$db->real_connect('h', 'u', '{}')",
    "mysqli_connect('h', 'u', '{}'), 'a', 'words'",
], ids=["quoted_semicolon", "quoted_pipe", "quoted_lines", "continued", "continued_no_indent",
        "escaped_semicolon", "array_args", "call_args", "nested_call", "real_connect_link",
        "real_connect_method", "list_after_call"])
def test_password_after_an_argument_with_quotes_or_separators_masked(template):
    value = "hunter" + "twoabc"
    _assert_masked(template.format(value), [value])


@pytest.mark.parametrize("quote", ["'", '"', "`"], ids=["single", "double", "backtick"])
@pytest.mark.parametrize("template", [
    "DB_PASSWORD={}", "db_password={}", "password: {}", "API_TOKEN={}", "mysql -p{} db",
    "sshpass -p{} ssh host", "the password is {} for now", "| DB_PASSWORD | {} |",
    "| password | {} |",
], ids=["env", "lower", "colon", "token", "mysql", "sshpass", "prose", "table_env", "table"])
def test_bare_value_that_contains_a_quote_masked_whole(template, quote):
    for head, tail in (("Fak3", "2Xw9Rt4Pk"), ("Fak3Longer9", "2Xw9Rt4Pk")):
        _assert_masked(template.format(head + quote + tail), [head, tail])


@pytest.mark.parametrize("text", [
    "mysql -e 'select 1;' -p iblhoops", "mysql -u root; mkdir -parents x",
    "new PDO(env('a'), env('b'), $password)", "new PDO($cfg['a'], $cfg['b'], getenv('X'))",
])
def test_quoted_argument_near_misses_are_unchanged(text):
    assert _quote(text) == "~~~\n" + text + "\n~~~"


def test_a_quote_that_ends_the_word_ends_the_value():
    out = secret_scan.mask_secrets('["DB_PASSWORD=' + _SUN + '","NEXT=1"]')
    assert _SUN not in out
    assert out.endswith('","NEXT=1"]')


@pytest.mark.parametrize("agent", [True, False], ids=["push", "range"])
def test_scan_reads_a_commit_with_an_empty_message(tmp_path, agent):
    repo = _published_repo(tmp_path)
    with open(os.path.join(repo, "a"), "wb") as f:
        f.write(_LEAK)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty-message", "-m", "")
    out = _scan_push(repo) if agent else secret_scan.scan_commits(repo, "master")
    assert out == "secret scan found a secret"


def test_commit_gate_fix_refuses_a_scan_config_edit(monkeypatch):
    """The retry keeps a person's subject, so the push scan would not flag it."""
    commits = []

    def _commit_all(message):
        commits.append(message)
        raise runner.HarnessError("local-gate", "denied")

    outcome = type("O", (), {"status": "fixed", "files": (".gitleaks.toml",)})()
    monkeypatch.setattr(runner, "_attempt_gate_fix", lambda *a, **k: outcome)
    monkeypatch.setattr(runner.gatefix, "record_of", lambda *a, **k: {})
    git = type("Git", (), {"commit_all": staticmethod(_commit_all)})()
    with pytest.raises(runner.HarnessError) as exc:
        runner._commit_with_gate_fix(git, None, "feat: x", lambda m: None, res=_result())
    assert exc.value.kind == "secret-scan"
    assert commits == ["feat: x"]


def test_public_text_cli_masks_when_runner_cannot_be_imported(tmp_path):
    """The failure comment needs this helper most when runner itself is broken."""
    (tmp_path / "sitecustomize.py").write_text("import sys\nsys.modules['runner'] = None\n")
    proc = subprocess.run([sys.executable, "-m", "harness.public_text"], cwd=HARNESS_DIR,
                          input=f"MYSQL_PWD={_PW}\nlast line\n".encode(), capture_output=True,
                          env=dict(os.environ, PYTHONPATH=str(tmp_path)))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == b"MYSQL_PWD=***\nlast line\n"


_FAKE = "Zq8vN" + "3xLw7Rt2"


@pytest.mark.parametrize("template", [
    "https://discord.com/api/webhooks/123456789012345678/{}" + "abcDEF123456",
    "password for root is {}",
    "SET PASSWORD = PASSWORD('{}');",
    "mysqladmin -u root password '{}'",
    "redis-cli -h db -a {} ping",
    "docker login -u bob -p {}",
    "echo 'root:{}' | chpasswd",
    "htpasswd -b /etc/.htpasswd bob {}",
    "htpasswd -nb bob {}",
    "pwd: {}",
    "lftp -u bob,{} ftp.example.test",
])
def test_common_credential_shapes_masked(template):
    out = secret_scan.mask_secrets(template.format(_FAKE))
    assert _FAKE not in out
    assert secret_scan.MASK in out


@pytest.mark.parametrize("text", [
    "the password for root is required",
    "pwd: /var/www/html",
    "redis-cli -a $REDIS_PASS ping",
    "docker login -u bob --password-stdin",
    "htpasswd -c /etc/.htpasswd bob",
    "lftp -u bob ftp.example.test",
])
def test_common_credential_near_misses_are_unchanged(text):
    assert secret_scan.mask_secrets(text) == text
