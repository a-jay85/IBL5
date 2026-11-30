"""Mask secrets with gitleaks before post-plan quotes agent text in public (backlog#2078).

gitleaks finds the secrets and this module replaces each finding's `Secret` value. The
harness keeps no secret regexes of its own. Every failure raises `ScanUnavailable`, and
the caller then withholds the text: a quote that was never scanned is never posted.

Pure helper. Never imports runner (circular).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional

MASK = "***"
SCAN_TIMEOUT = 30
# The launchd PATH is minimal, so fall back to the usual Homebrew locations.
GITLEAKS_FALLBACKS = ("/opt/homebrew/bin/gitleaks", "/usr/local/bin/gitleaks")
DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / ".gitleaks.toml"
# gitleaks skips every line holding this comment. The agent writes the text, so the scan
# copy breaks the comment and the agent cannot opt a line out.
_INLINE_ALLOW = re.compile(r"(?i)gitleaks:allow")
_OK_EXITS = (0, 1)           # 1 = leaks found, which is the normal case here


class ScanUnavailable(Exception):
    """The scan could not run or its report could not be read. Withhold the text."""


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


def mask_secrets(text: str, *, binary: Optional[str] = None, config: Optional[str] = None,
                 timeout: float = SCAN_TIMEOUT, run: Callable = subprocess.run) -> str:
    """Return `text` with every gitleaks finding replaced by `MASK`. Never logs a value."""
    binary = binary or resolve_gitleaks()
    if not binary or not os.access(binary, os.X_OK):
        raise ScanUnavailable("gitleaks not found")
    config = str(config or DEFAULT_CONFIG)
    if not os.path.isfile(config):
        raise ScanUnavailable("gitleaks config not found")
    scan_text = _INLINE_ALLOW.sub("gitleaks-allow", text)
    with tempfile.TemporaryDirectory(prefix="postplan-gitleaks-") as tmp:
        report = os.path.join(tmp, "report.json")
        argv = [binary, "stdin", "--no-banner", "--config", config,
                "--report-format", "json", "--report-path", report, "--log-level", "error"]
        try:
            proc = run(argv, input=scan_text, text=True, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            raise ScanUnavailable("gitleaks timed out") from e
        except OSError as e:
            raise ScanUnavailable(f"gitleaks did not start: {type(e).__name__}") from e
        if proc.returncode not in _OK_EXITS:
            raise ScanUnavailable(f"gitleaks exited {proc.returncode}")
        secrets = _secrets(report)
    if proc.returncode == 1 and not secrets:
        raise ScanUnavailable("gitleaks reported leaks but the report lists none")
    for secret in secrets:
        text = text.replace(secret, MASK)
    return text
