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
import uuid
from pathlib import Path
from typing import Callable, Optional

from . import gitutil

MASK = "***"
SCAN_TIMEOUT = 30
# The launchd PATH is minimal, so fall back to the usual Homebrew locations.
GITLEAKS_FALLBACKS = ("/opt/homebrew/bin/gitleaks", "/usr/local/bin/gitleaks")
DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / ".gitleaks.toml"
PUBLIC_RULES = Path(__file__).with_name("public_post_gitleaks.toml")
# The agent writes the text, so it must not be able to opt a line out. gitleaks skips a
# line holding this comment, so the scan copy breaks the comment. The repo config also
# allowlists whole lines, so the scan uses a copy of the config without its allowlists.
_INLINE_ALLOW = re.compile(r"(?i)gitleaks:allow")
# The built-in generic-api-key rule also skips lines holding either of these. The scan
# copy breaks them too.
_BUILTIN_LINE_ALLOW = re.compile(r"--mount=(?=type=secret,)|import(?=[ \t]+\{)")
# The built-in global allowlist, which `useDefault` loads and no config can remove, drops
# any finding that holds these words. The public scan copy changes their last letter.
_BUILTIN_GLOBAL_ALLOW = re.compile(r"(?i)true|false|null")
_TABLE_HEADER = re.compile(r"\s*\[\[?\s*([A-Za-z0-9_. \t-]+?)\s*\]\]?\s*(?:#.*)?")
# An allowlist spelled as a key or a quoted table name, which the stripper cannot remove.
_LEFTOVER_ALLOWLIST = re.compile(
    r"""(?im)^[ \t]*(?:\[[^\n#]*allowlist|(?:[\w"'-]+[ \t]*\.[ \t]*)*["']?allowlists?["']?[ \t]*[.=])""")
_AFTER_VALUE = ",.;:)]*"
_MIN_BARE = 6
_OK_EXITS = (0, 1)           # 1 = leaks found, which is the normal case here
SCAN_CONFIG_FILES = (".gitleaks.toml", ".gitleaksignore")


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
            spans += _outside(at, at + len(secret), holes)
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


def _scan(text: str, *, binary, config, timeout, run, public: bool) -> list[str]:
    """Every secret gitleaks finds in `text`. `public` drops the config's allowlists and
    adds the public-post rules. Raises ScanUnavailable unless the scan is known to have run."""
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
        try:
            source = Path(config).read_text(encoding="utf-8")
            if public:
                extra = PUBLIC_RULES.read_text(encoding="utf-8")
                source = _strip_allowlists(source + "\n" + extra)
            Path(scan_config).write_text(source + canary_rule, encoding="utf-8")
        except (OSError, UnicodeError) as e:
            raise ScanUnavailable(f"gitleaks config not copied: {type(e).__name__}") from e
        argv = [binary, "stdin", "--no-banner", "--config", scan_config,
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
    if canary not in secrets:
        raise ScanUnavailable("gitleaks did not scan the text")
    return [s for s in secrets if s != canary]


def mask_secrets(text: str, *, binary: Optional[str] = None, config: Optional[str] = None,
                 timeout: float = SCAN_TIMEOUT, run: Callable = subprocess.run,
                 keep: Optional[re.Pattern] = None) -> str:
    """Return `text` with every gitleaks finding replaced by `MASK`. Never logs a value.
    `keep` matches fixed text of the harness's own that machines read. It is scanned like
    the rest and never replaced, so it must not match text a model can choose."""
    # Same length as `text`, so a span found in the copy is the same span in `text`.
    copy = _BUILTIN_GLOBAL_ALLOW.sub(
        lambda m: m[0][:-1] + ("X" if m[0][-1].isupper() else "x"), text)
    secrets = _scan(copy, binary=binary, config=config, timeout=timeout, run=run, public=True)
    # gitleaks reports some values in a spelling `text` lacks (decoded, or rewritten in the
    # scan copy), so nothing can mask them. Check them all before the first replacement,
    # which would hide a shorter secret that sits inside a longer one.
    if any(secret not in copy for secret in secrets):
        raise ScanUnavailable("gitleaks reported a secret that is not in the text")
    # A value found with the comma or dot after it can stand elsewhere without it.
    bare = {s.rstrip(_AFTER_VALUE) for s in secrets}
    secrets = sorted({*secrets, *(b for b in bare if len(b) >= _MIN_BARE)}, key=len, reverse=True)
    return _mask_spans(text, secrets, found_in=copy, keep=keep)


def find_secrets(text: str) -> list[str]:
    """Secrets under the repo's own .gitleaks.toml, allowlists kept, as the CI scan sees them."""
    return _scan(text, binary=None, config=None, timeout=SCAN_TIMEOUT,
                 run=subprocess.run, public=False)


def _added_lines(diff: str) -> str:
    """Added lines of a --unified=0 diff. Every line inside a hunk starts with + - or a
    backslash, so `diff --git` and `@@` at column 0 are always headers."""
    out, in_hunk = [], False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@ "):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            out.append(line[1:])
    return "\n".join(out)


def _run_git_keep_cr(args: list[str], cwd: str) -> subprocess.CompletedProcess:
    """Like `gitutil._default_run_git`, without newline translation. Text mode turns a bare CR
    into a newline, and the rest of an added line can then start like a removed line."""
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                          timeout=gitutil.GIT_TIMEOUT)
    return subprocess.CompletedProcess(proc.args, proc.returncode, proc.stdout.decode("utf-8", "replace"),
                                       proc.stderr.decode("utf-8", "replace"))


_LOG_PATCH = ("log", "-p", "--format=", "--unified=0", "--no-color", "--no-ext-diff",
              "--no-textconv", "--text", "--diff-merges=first-parent")


class _GitFailed(Exception):
    """A git read failed, so the commits were never scanned."""


def _git_out(run, args: list[str], worktree: str) -> str:
    proc = run(args, worktree)
    if proc.returncode:
        raise _GitFailed
    return proc.stdout or ""


def _commit_text(run, worktree: str, revs: list[str]) -> str:
    """Messages plus the added lines of each commit in `revs`. Commit by commit, because a
    push publishes the whole history: a secret that a later commit removes still leaks."""
    messages = _git_out(run, ["log", "--format=%B", *revs, "--"], worktree)
    if not messages.strip():
        return ""
    patches = _git_out(run, [*_LOG_PATCH, *revs, "--"], worktree)
    # gitleaks skips input that looks binary, and a committed image is full of NULs.
    return (messages + "\n" + _added_lines(patches)).replace("\0", "")


def scan_commits(worktree: str, base: str, *, run_git=None, find=find_secrets) -> str:
    """"" when base..HEAD adds no secret. Otherwise why it must not be pushed, naming no value."""
    run = run_git or _run_git_keep_cr
    try:
        config = _git_out(run, ["diff", "--name-only", "-z", base, "HEAD", "--",
                                *SCAN_CONFIG_FILES], worktree)
        text = _commit_text(run, worktree, [f"{base}..HEAD"])
    except (OSError, subprocess.SubprocessError, UnicodeError) as e:
        return f"secret scan could not run ({type(e).__name__})"
    except _GitFailed:
        return "secret scan could not run (git failed)"
    if not text:
        return "secret scan could not run (empty commit range)"
    if config.strip():
        return "commit changes the secret-scan config"
    try:
        found = find(text)
    except ScanUnavailable as e:
        return f"secret scan could not run ({e})"
    return "secret scan found a secret" if found else ""


def scan_unpublished(worktree: str, branch: str, *, remote: str = "origin",
                     agent_subject: Optional[re.Pattern] = None, run_git=None,
                     find=find_secrets) -> str:
    """Same answer as `scan_commits`, for every commit that no branch of `remote` has yet.
    It reads git and no record of an earlier run, so a commit that one run refused is still
    refused on the next. `agent_subject` marks commits an agent wrote: those may not change
    the scan config, while a person's commit may. Nothing to publish is "".

    A secret that `remote`/`branch` already holds does not count, because a rebase gives a
    published commit a new sha. After the owner pushes a false alarm by hand, runs pass."""
    run = run_git or _run_git_keep_cr
    new = ["HEAD", "--not", f"--remotes={remote}"]
    try:
        text = _commit_text(run, worktree, new)
        if not text:
            return ""
        config = _git_out(run, ["log", "--format=%s", *new, "--", *SCAN_CONFIG_FILES], worktree)
        if agent_subject and any(agent_subject.match(s) for s in config.splitlines()):
            return "commit changes the secret-scan config"
        found = find(text)
        if found:
            own = [f"refs/remotes/{remote}/{branch}", "--not", f"refs/remotes/{remote}/master"]
            known = run(["rev-parse", "--verify", "--quiet", own[0]], worktree).returncode == 0
            published = _commit_text(run, worktree, own) if known else ""
            found = [s for s in found if s not in published]
    except (OSError, subprocess.SubprocessError, UnicodeError) as e:
        return f"secret scan could not run ({type(e).__name__})"
    except _GitFailed:
        return "secret scan could not run (git failed)"
    except ScanUnavailable as e:
        return f"secret scan could not run ({e})"
    return "secret scan found a secret" if found else ""
