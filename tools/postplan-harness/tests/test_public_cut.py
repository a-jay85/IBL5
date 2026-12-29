"""Process output is masked before it is cut, so a cut never leaves half a secret.

Every fixture secret is joined at run time, so no secret-shaped literal sits in this file
and the CI secret scan stays green. Like test_redact_secret_shapes.py, these run the real
gitleaks binary.
"""
import os
import random
import string
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import public_cut, secret_scan  # noqa: E402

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
