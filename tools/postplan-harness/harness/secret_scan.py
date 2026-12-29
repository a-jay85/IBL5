"""Mask secrets with gitleaks before post-plan quotes agent text in public (backlog#2078).

gitleaks finds the secrets and this module replaces each finding's `Secret` value. Two
secret shapes are kept here: `_GITHUB_TOKEN`, which widens a finding and never makes one, and
`_private_keys`, which finds the keys that gitleaks cannot.
Every failure raises `ScanUnavailable`, and the caller then withholds the text: a quote that
was never scanned is never posted.

Pure helper. Never imports runner (circular).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Callable, Optional

from . import visible_text

MASK = "***"
SCAN_TIMEOUT = 30
# The launchd PATH is minimal, so fall back to the usual Homebrew locations.
GITLEAKS_FALLBACKS = ("/opt/homebrew/bin/gitleaks", "/usr/local/bin/gitleaks")
DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / ".gitleaks.toml"
# The agent writes the text, so it must not be able to opt a line out. gitleaks skips a
# line holding this comment, so the scan copy breaks the comment. The repo config also
# allowlists whole lines, so the scan uses a copy of the config without its allowlists.
_INLINE_ALLOW = re.compile(r"(?i)gitleaks:allow")
# The built-in generic-api-key rule also skips lines holding either of these. The scan
# copy breaks them too.
_BUILTIN_LINE_ALLOW = re.compile(r"--mount=(?=type=secret,)|import(?=[ \t]+\{)")
_TABLE_HEADER = re.compile(r"\s*\[\[?\s*([A-Za-z0-9_. \t-]+?)\s*\]\]?\s*(?:#.*)?")
# An allowlist spelled as a key or a quoted table name, which the stripper cannot remove.
_LEFTOVER_ALLOWLIST = re.compile(
    r"""(?im)^[ \t]*(?:\[[^\n#]*allowlist|(?:[\w"'-]+[ \t]*\.[ \t]*)*["']?allowlists?["']?[ \t]*[.=])""")
# gitleaks reports a fixed length of a GitHub token, so a longer one would keep its tail.
_GITHUB_TOKEN = re.compile(r"(?:gh[pousr]|github_pat)_[A-Za-z0-9_.-]+")
# gitleaks needs a key's last line, and a log that stops partway through a key has none. Such
# a key runs to the end of the text here. When a whole key follows a cut one, gitleaks stops
# at the second BEGIN line, so this reads on to the END line. A BEGIN line with no END is a cut
# key only when key text follows soon after. Text that just names the header has none.
_PRIVATE_KEY_NAME = r"[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----"
# The window leaves room for the header lines of an encrypted or PGP key.
_KEY_BODY_WINDOW = 1000
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/]{32,}")
_HEX_RUN = re.compile(r"[0-9A-Fa-f]+")
_PRIVATE_KEY_EDGE = re.compile(rf"(?i)-----(BEGIN|END){_PRIVATE_KEY_NAME}")
_OK_EXITS = (0, 1)           # 1 = leaks found, which is the normal case here


class ScanUnavailable(Exception):
    """The scan could not run or its report could not be read. Withhold the text."""


def _strip_allowlists(config_text: str) -> str:
    """Return the gitleaks config with the same rules and no allowlist table."""
    kept, skipping = [], False
    for line in config_text.splitlines(keepends=True):
        header = _TABLE_HEADER.fullmatch(line.rstrip("\r\n"))
        if header:
            name = header.group(1).split(".")[-1].strip().lower()
            skipping = name in ("allowlist", "allowlists")
        if not skipping:
            kept.append(line)
    stripped = "".join(kept)
    if _LEFTOVER_ALLOWLIST.search(stripped):
        raise ScanUnavailable("gitleaks config has an allowlist that cannot be removed")
    return stripped


def resolve_gitleaks(which=shutil.which, fallbacks=GITLEAKS_FALLBACKS) -> Optional[str]:
    found = which("gitleaks")
    if found:
        return found
    for p in fallbacks:
        if os.access(p, os.X_OK):
            return p
    return None


def _secrets(report_path: str) -> list[str]:
    try:
        with open(report_path, encoding="utf-8") as f:
            findings = json.load(f)
    except (OSError, ValueError) as e:
        raise ScanUnavailable(f"unreadable report: {type(e).__name__}") from e
    if not isinstance(findings, list):
        raise ScanUnavailable("report is not a list")
    out = set()
    for item in findings:
        secret = item.get("Secret") if isinstance(item, dict) else None
        if not isinstance(secret, str):
            raise ScanUnavailable("finding without a Secret string")
        if secret:            # replace("") would put the mask between every character
            out.add(secret)
    return sorted(out, key=len, reverse=True)


def _outside(start: int, end: int, holes: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The parts of start..end that no hole covers. `holes` is sorted and disjoint."""
    parts = []
    for a, b in holes:
        if b <= start or a >= end:
            continue
        if a > start:
            parts.append((start, a))
        start = b
    if start < end:
        parts.append((start, end))
    return parts


def _mask_spans(text: str, secrets: list[str], found_in: Optional[str] = None,
                keep: Optional[re.Pattern] = None) -> str:
    """Mask every occurrence of every secret. Overlapping occurrences share one mask.
    `found_in` is a same-length copy of `text` to search, when the scan read that copy.
    Text that `keep` matches stays as it is, also where a secret overlaps it."""
    haystack = text if found_in is None else found_in
    holes = [m.span() for m in keep.finditer(text)] if keep else []
    spans = []
    for secret in secrets:
        at = haystack.find(secret)
        while at != -1:
            token = _GITHUB_TOKEN.match(haystack, at)
            end = max(at + len(secret), token.end() if token else 0)
            spans += _outside(at, end, holes)
            at = haystack.find(secret, at + 1)
    out, pos = [], 0
    for start, end in sorted(spans):
        if end <= pos:
            continue
        if start >= pos:
            out.append(text[pos:start] + MASK)
        pos = end          # start < pos: the previous mask already stands for this span
    out.append(text[pos:])
    return "".join(out)


def _key_body_follows(text: str, at: int) -> bool:
    """Whether key text starts soon after `at`. About 2 in 5 characters of a key are capitals.
    A commit SHA is hex, and a file path has few capitals, so neither counts."""
    # The run may go on past the window: only its start must lie inside.
    for run in _BASE64_RUN.finditer(text, at):
        if run.start() > at + _KEY_BODY_WINDOW:
            return False
        capitals = sum("A" <= c <= "Z" for c in run[0])
        if capitals * 5 >= len(run[0]) and not _HEX_RUN.fullmatch(run[0]):
            return True
    return False


def _private_keys(text: str) -> list[str]:
    """Every private key in `text`. One without its END line runs to the end of the text."""
    keys, begin = [], None
    for edge in _PRIVATE_KEY_EDGE.finditer(text):
        if edge[1].upper() == "END":
            if begin is not None:
                keys.append(text[begin:edge.end()])
            begin = None
        elif begin is None:
            begin = edge.start()
    if begin is None:
        return keys
    for edge in _PRIVATE_KEY_EDGE.finditer(text, begin):
        if _key_body_follows(text, edge.end()):
            return keys + [text[edge.start():]]
    return keys


def open_private_key(text: str) -> str:
    """The BEGIN line of a private key that `text` starts and does not end, else ""."""
    last = None
    for last in _PRIVATE_KEY_EDGE.finditer(text):
        pass
    return last[0] if last and last[1].upper() == "BEGIN" else ""


def mask_secrets(text: str, *, binary: Optional[str] = None, config: Optional[str] = None,
                 timeout: float = SCAN_TIMEOUT, run: Callable = subprocess.run,
                 keep: Optional[re.Pattern] = None) -> str:
    """Return `visible_text.plain(text)` with every gitleaks finding and every private key,
    also one without its last line, replaced by `MASK`, so no later step can drop a character
    and join a secret. Never logs a value.
    `keep` matches fixed text of the harness's own that machines read. It is scanned like
    the rest and never replaced, so it must not match text a model can choose."""
    scan = {"binary": binary, "config": config, "timeout": timeout, "run": run}
    plain, spaced = visible_text.plain(text), visible_text.spaced(text)
    secrets = _find_secrets(plain, **scan)
    if spaced != plain:
        for secret in _find_secrets(spaced, **scan):
            # A finding over several words can hold a space that `plain` lacks. Its short
            # words would mask ordinary text.
            secrets += [secret] if secret in plain else [w for w in secret.split() if len(w) > 3]
    # gitleaks reports some values in a spelling `plain` lacks (decoded, or rewritten in the
    # scan copy), so nothing can mask them.
    if any(secret not in plain for secret in secrets):
        raise ScanUnavailable("gitleaks reported a secret that is not in the text")
    return _mask_spans(plain, secrets + _private_keys(plain), keep=keep)


def _find_secrets(text: str, *, binary: Optional[str], config: Optional[str], timeout: float,
                  run: Callable) -> list[str]:
    """Every secret gitleaks reports in `text`."""
    binary = binary or resolve_gitleaks()
    if not binary or not os.access(binary, os.X_OK):
        raise ScanUnavailable("gitleaks not found")
    config = str(config or DEFAULT_CONFIG)
    if not os.path.isfile(config):
        raise ScanUnavailable("gitleaks config not found")
    # gitleaks skips input whose bytes look like a binary file, and still reports success.
    # The blank first line moves a leading magic number off offset 0. The canary, which has
    # its own rule in the scan config, shows whether gitleaks read the text at all.
    canary = f"postplan-canary-{uuid.uuid4().hex}"
    canary_rule = f"\n[[rules]]\nid = \"postplan-canary\"\nregex = '''{canary}'''\n"
    body = _BUILTIN_LINE_ALLOW.sub("_", _INLINE_ALLOW.sub("gitleaks-allow", text))
    scan_text = f"\n{body}\n{canary}\n"
    with tempfile.TemporaryDirectory(prefix="postplan-gitleaks-") as tmp:
        report = os.path.join(tmp, "report.json")
        scan_config = os.path.join(tmp, "gitleaks.toml")
        scan_input = os.path.join(tmp, "input")
        try:
            source = Path(config).read_text(encoding="utf-8")
            Path(scan_config).write_text(_strip_allowlists(source) + canary_rule,
                                         encoding="utf-8")
        except (OSError, UnicodeError) as e:
            raise ScanUnavailable(f"gitleaks config not copied: {type(e).__name__}") from e
        argv = [binary, "stdin", "--no-banner", "--config", scan_config,
                "--report-format", "json", "--report-path", report, "--log-level", "error"]
        try:
            Path(scan_input).write_bytes(scan_text.encode("utf-8"))
            # A file, because a pipe hands gitleaks short reads and it cuts at each one.
            with open(scan_input, "rb") as stdin:
                proc = run(argv, stdin=stdin, encoding="utf-8", errors="replace",
                           capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            raise ScanUnavailable("gitleaks timed out") from e
        except (OSError, UnicodeError) as e:
            raise ScanUnavailable(f"gitleaks did not start: {type(e).__name__}") from e
        if proc.returncode not in _OK_EXITS:
            raise ScanUnavailable(f"gitleaks exited {proc.returncode}")
        secrets = _secrets(report)
    if canary not in secrets:
        raise ScanUnavailable("gitleaks did not scan the text")
    return [s for s in secrets if s != canary]
