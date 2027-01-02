"""Mask secrets with gitleaks before post-plan quotes agent text in public (backlog#2078).

gitleaks finds the secrets and this module replaces each finding's `Secret` value, plus the
encoded original when gitleaks decoded the value first. Two secret shapes are kept here:
`_GITHUB_TOKEN`, which widens a finding and never makes one, and `_private_keys`, which finds
the keys that gitleaks cannot. A scan that did not run raises `ScanUnavailable`, and callers
that quote text then withhold it. A scan that ran masks all it can place. A finding it cannot
place raises the subclass `SecretNotLocated`, which carries the text with the other findings
masked. The sticky comment is the one caller that still posts: it holds the lines that stop a
merge.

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
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from . import gitutil

from . import visible_text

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
# copy breaks them too. Every rewrite keeps the length, so a place in the copy is the same
# place in the text.
_BUILTIN_LINE_ALLOW = re.compile(r"--mount=(?=type=secret,)|import(?=[ \t]+\{)")
# The built-in global allowlist, which `useDefault` loads and no config can remove, drops
# any finding that holds these words. The public scan copy changes their last letter.
_BUILTIN_GLOBAL_ALLOW = re.compile(r"(?i)true|false|null")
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
_AFTER_VALUE = ",.;:)]*"
_MIN_BARE = 6
# gitleaks reads stdin in chunks of this many bytes. It can miss a secret at the end of one,
# and past the first one the columns it reports can be wrong.
_CHUNK_BYTES = 100_000
# The most text one gitleaks run gets. It leaves room in a chunk for the pad and the canary.
_PIECE_BYTES = 90_000
# How much of a too-large file two neighbouring runs share. A 16384-bit private key is
# about 13,000 bytes.
_OVERLAP_BYTES = 16_000
_SCAN_WORKERS = 4
# Blank lines put before the text. A magic number at a fixed offset hides the text from
# gitleaks, so a scan that missed the canary is tried once more with the text moved.
_PADS = (1, 700)
_OK_EXITS = (0, 1)           # 1 = leaks found, which is the normal case here
SCAN_CONFIG_FILES = (".gitleaks.toml", ".gitleaksignore")


class ScanUnavailable(Exception):
    """The scan could not run or its report could not be read. Withhold the text."""


class SecretNotLocated(ScanUnavailable):
    """The scan ran, and a finding matches no place in the text. `masked` is the text with
    every other finding masked. Withhold it too, unless the post itself must go out."""

    def __init__(self, message: str, masked: str = ""):
        super().__init__(message)
        self.masked = masked


class _Finding(NamedTuple):
    """`spellings` are the pieces of the scanned text that hold the secret: the value as it
    stands, and the encoded original of a decoded one. `placed` is False when one of these
    was not found."""
    secret: str
    spellings: tuple[str, ...]
    placed: bool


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


def _report(report_path: str) -> list[dict]:
    try:
        with open(report_path, encoding="utf-8") as f:
            findings = json.load(f)
    except (OSError, ValueError) as e:
        raise ScanUnavailable(f"unreadable report: {type(e).__name__}") from e
    if not isinstance(findings, list):
        raise ScanUnavailable("report is not a list")
    for item in findings:
        if not isinstance(item, dict) or not isinstance(item.get("Secret"), str):
            raise ScanUnavailable("finding without a Secret string")
    return [f for f in findings if f["Secret"]]   # an empty value would match everywhere


def _same_start(a: str, b: str) -> int:
    """How many leading characters `a` and `b` share."""
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


def _original(item: dict, lines: list[bytes]) -> str:
    """The piece of the scanned text that a finding was read from, or "". gitleaks reports a
    decoded match at the place of its encoded original. `lines` are the scanned lines."""
    try:
        first, last = int(item["StartLine"]) - 1, int(item["EndLine"]) - 1
        start, end = int(item["StartColumn"]) - 2, int(item["EndColumn"]) - 1
    except (KeyError, TypeError, ValueError):
        return ""
    if not 0 < first <= last < len(lines):
        return ""
    whole = b"\n".join(lines[first:last + 1])
    stop = len(whole) - len(lines[last]) + end
    exact = sum(map(len, lines)) + len(lines) <= _CHUNK_BYTES and 0 <= start < stop <= len(whole)
    if not exact:
        return whole.decode("utf-8", "replace").strip()
    piece = whole[start:stop].decode("utf-8", "replace")
    # Leave the field name in front of the value and the quote after it readable. Only text
    # that stands the same in the match, outside the secret, is left out.
    match, secret = item.get("Match"), item["Secret"]
    at = match.find(secret) if isinstance(match, str) else -1
    if at == -1:
        return piece.strip()
    head = _same_start(piece, match[:at])
    tail = _same_start(piece[head:][::-1], match[at + len(secret):][::-1])
    return piece[head:len(piece) - tail].strip()


def _locate(report: list[dict], body: str, scan_text: str) -> list[_Finding]:
    lines = scan_text.encode("utf-8").split(b"\n")
    out = []
    for item in report:
        secret = item["Secret"]
        spellings = [secret] if secret in body else []
        placed = bool(spellings)
        # The value of a decoded finding can stand elsewhere in plain. Both must be masked.
        if not placed or any(str(t).startswith("decoded:") for t in item.get("Tags") or ()):
            original = _original(item, lines)
            placed = bool(original) and original in body
            if placed:
                spellings.append(original)
        out.append(_Finding(secret, tuple(spellings), placed))
    return out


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


def _windows(data: bytes) -> list[str]:
    """`data` in pieces of at most `_PIECE_BYTES`. Neighbours share at least `_OVERLAP_BYTES`,
    so a secret at a cut is whole in one of them. A cut falls on a line end where it can."""
    out, start = [], 0
    while len(data) - start > _PIECE_BYTES:
        end = start + _PIECE_BYTES
        line_end = data.rfind(b"\n", start + _PIECE_BYTES // 2, end) + 1
        end = line_end or _char_start(data, end)
        out.append(data[start:end].decode("utf-8", "replace"))
        back = end - _OVERLAP_BYTES
        start = data.rfind(b"\n", back - _OVERLAP_BYTES, back) + 1 or _char_start(data, back)
    out.append(data[start:].decode("utf-8", "replace"))
    return out


def _char_start(data: bytes, at: int) -> int:
    """The start of the UTF-8 character that holds byte `at`."""
    while data[at] & 0xC0 == 0x80:
        at -= 1
    return at


def _chunks(pieces: list[str]) -> list[str]:
    """`pieces` joined by newlines into texts that gitleaks reads in one go. Cuts fall between
    pieces, except inside a piece that is too large by itself."""
    out, held, size = [], [], 0
    for piece in pieces:
        data = piece.encode("utf-8", "replace")
        if held and size + len(data) > _PIECE_BYTES:
            out.append("\n".join(held))
            held, size = [], 0
        if len(data) > _PIECE_BYTES:
            out += _windows(data)
        else:
            held.append(piece)
            size += len(data) + 1
    if held:
        out.append("\n".join(held))
    return out


def _scan_copy(text: str) -> str:
    """`text` with the words broken that make gitleaks skip a line. The length stays."""
    copy = _BUILTIN_LINE_ALLOW.sub(lambda m: m[0][:-1] + "_", _INLINE_ALLOW.sub("gitleaks-allow", text))
    # A lone surrogate cannot be sent to a process. It becomes one "?".
    return copy.encode("utf-8", "replace").decode("utf-8")


def _scan(pieces: list[str], *, binary, source: str, timeout, run) -> list[tuple[str, list[_Finding]]]:
    """Each chunk of `pieces` with the secrets found in it, under the config text `source`.
    Every chunk is a gitleaks run with its own canary and its own timeout. Raises
    ScanUnavailable unless every one of them is known to have run."""
    binary = binary or resolve_gitleaks()
    if not binary or not os.access(binary, os.X_OK):
        raise ScanUnavailable("gitleaks not found")

    def one(chunk: str) -> tuple[str, list[_Finding]]:
        return chunk, _scan_chunk(_scan_copy(chunk), binary, source, timeout, run)

    pool = ThreadPoolExecutor(_SCAN_WORKERS)
    try:
        return list(pool.map(one, _chunks(pieces)))
    finally:
        pool.shutdown(cancel_futures=True)   # one failed chunk settles the answer


def _scan_chunk(body: str, binary: str, source: str, timeout, run) -> list[_Finding]:
    """Every secret gitleaks finds in `body`, which fits in one of its reads."""
    # gitleaks skips input whose bytes look like a binary file, and still reports success.
    # The canary, which has its own rule in the scan config, shows whether it read the text.
    canary = f"postplan-canary-{uuid.uuid4().hex}"
    canary_rule = f"\n[[rules]]\nid = \"postplan-canary\"\nregex = '''{canary}'''\n"
    with tempfile.TemporaryDirectory(prefix="postplan-gitleaks-") as tmp:
        report = os.path.join(tmp, "report.json")
        scan_config = os.path.join(tmp, "gitleaks.toml")
        scan_input = os.path.join(tmp, "input")
        argv = [binary, "stdin", "--no-banner", "--config", scan_config,
                "--report-format", "json", "--report-path", report, "--log-level", "error"]
        for pad in _PADS:
            scan_text = "\n" * pad + f"{body}\n{canary}\n"
            try:
                Path(scan_config).write_text(source + canary_rule, encoding="utf-8")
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
            found = _report(report)
            if any(f["Secret"] == canary for f in found):
                return _locate([f for f in found if f["Secret"] != canary], body, scan_text)
    raise ScanUnavailable("gitleaks did not scan the text")


def _public_config(config: Optional[str]) -> str:
    """The harness's own config without its allowlists, plus the public-post rules."""
    path = Path(config or DEFAULT_CONFIG)
    if not path.is_file():
        raise ScanUnavailable("gitleaks config not found")
    try:
        source = path.read_text(encoding="utf-8")
        extra = PUBLIC_RULES.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as e:
        raise ScanUnavailable(f"gitleaks config not read: {type(e).__name__}") from e
    return _strip_allowlists(source + "\n" + extra)


def _find_secrets(copy: str, *, binary: Optional[str], config: Optional[str], timeout: float,
                  run: Callable) -> list[_Finding]:
    """Every gitleaks finding in `copy`, under the public-post rules."""
    scanned = _scan([copy], binary=binary, source=_public_config(config), timeout=timeout, run=run)
    return [f for _, found in scanned for f in found]


def _public_copy(text: str) -> str:
    """`_scan_copy`, with the words broken too that drop a finding. The length stays."""
    return _scan_copy(_BUILTIN_GLOBAL_ALLOW.sub(
        lambda m: m[0][:-1] + ("X" if m[0][-1].isupper() else "x"), text))


def mask_secrets(text: str, *, binary: Optional[str] = None, config: Optional[str] = None,
                 timeout: float = SCAN_TIMEOUT, run: Callable = subprocess.run,
                 keep: Optional[re.Pattern] = None) -> str:
    """Return `visible_text.plain(text)` with every gitleaks finding and every private key,
    also one without its last line, replaced by `MASK`, so no later step can drop a character
    and join a secret. Never logs a value.
    For a value gitleaks decoded, the encoded original is replaced as well.
    `keep` matches fixed text of the harness's own that machines read. It is scanned like
    the rest and never replaced, so it must not match text a model can choose.
    Raises ScanUnavailable when the scan did not run. Raises SecretNotLocated, with the
    other findings masked in it, when a finding matches no place in the text."""
    scan = {"binary": binary, "config": config, "timeout": timeout, "run": run}
    plain, spaced = visible_text.plain(text), visible_text.spaced(text)
    copy = _public_copy(plain)
    found = _find_secrets(copy, **scan)
    secrets = {s for f in found for s in f.spellings}
    if spaced != plain:
        extra = _find_secrets(_public_copy(spaced), **scan)
        found = found + extra
        for secret in {s for f in extra for s in f.spellings}:
            # A finding over several words can hold a space that `plain` lacks. Its short
            # words would mask ordinary text.
            secrets.update([secret] if secret in copy else [w for w in secret.split() if len(w) > 3])
    placed = all(f.placed for f in found) and all(s in copy for s in secrets)
    # A value found with the comma or dot after it can stand elsewhere without it.
    bare = {s.rstrip(_AFTER_VALUE) for s in secrets}
    secrets = sorted({*secrets, *(b for b in bare if len(b) >= _MIN_BARE), *_private_keys(copy)},
                     key=len, reverse=True)
    masked = _mask_spans(plain, secrets, found_in=copy, keep=keep)
    if not placed:
        raise SecretNotLocated("gitleaks reported a secret that is not in the text", masked)
    return masked


def find_secrets(pieces: list[str], config: str) -> list[str]:
    """Secrets in text about to be pushed, under the gitleaks config text `config`. Each one
    is spelled as its piece spells it, so a decoded value comes back as its encoded original.

    `config` is the one committed at the scanned HEAD, so a person's allowlist entry counts
    in the push that adds it. The callers refuse an agent's change to that file first.

    It uses the rules and the content allowlists of the CI secret scan, and it is stricter
    in three ways. An inline allow comment (`_INLINE_ALLOW`) and the line words gitleaks
    skips (`_BUILTIN_LINE_ALLOW`) do not count, because an agent can write them. The text
    has no file paths, so no path allowlist applies. .gitleaksignore is not used either. A
    commit that passes CI only through one of these is refused here, and a person must push
    it by hand."""
    out = []
    for chunk, found in _scan(pieces, binary=None, source=config, timeout=SCAN_TIMEOUT,
                              run=subprocess.run):
        copy = _scan_copy(chunk)
        for f in found:
            for s in (*f.spellings, *(() if f.placed else (f.secret,))):
                at = copy.find(s)
                out.append(s if at == -1 else chunk[at:at + len(s)])
    return out


def _added_lines(diff: str) -> list[str]:
    """Added lines of a --unified=0 diff, one text per file. Every line inside a hunk starts
    with + - or a backslash, so `diff --git` and `@@` at column 0 are always headers."""
    files, out, in_hunk = [], [], False
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            in_hunk = False
            out = []
            files.append(out)
        elif line.startswith("@@ "):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            out.append(line[1:])
    return ["\n".join(lines) for lines in files if lines]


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


def _commit_text(run, worktree: str, revs: list[str]) -> list[str]:
    """Messages, then the added lines of each file in each commit of `revs`. Commit by commit,
    because a push publishes the whole history: a secret that a later commit removes still
    leaks. Empty when `revs` holds no commit."""
    if not _git_out(run, ["rev-list", "--max-count=1", *revs, "--"], worktree).strip():
        return []
    messages = _git_out(run, ["log", "--format=%B", *revs, "--"], worktree)
    patches = _git_out(run, [*_LOG_PATCH, *revs, "--"], worktree)
    # gitleaks skips input that looks binary, and a committed image is full of NULs.
    return [piece.replace("\0", "") for piece in (messages, *_added_lines(patches))]


def _head_config(run, worktree: str) -> str:
    """The gitleaks config committed at HEAD. Never the file in the working tree, which can
    hold an edit that no commit guard has seen."""
    try:
        text = _git_out(run, ["show", f"HEAD:{SCAN_CONFIG_FILES[0]}"], worktree)
    except _GitFailed as e:
        raise ScanUnavailable("no gitleaks config at HEAD") from e
    # Imported here because macOS system Python 3.9 has no tomllib, and bin/postplan-fix
    # imports this module under it.
    try:
        import tomllib
    except ImportError as e:
        raise ScanUnavailable("this Python has no tomllib to read the gitleaks config") from e
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ScanUnavailable("gitleaks config at HEAD is not valid TOML") from e
    if "\ufffd" in text:
        raise ScanUnavailable("gitleaks config at HEAD is not valid UTF-8")
    # gitleaks reads its keys in any case. The other file would not come from this commit.
    if any(k.lower() == "extend" and isinstance(v, dict) and any(n.lower() == "path" for n in v)
           for k, v in parsed.items()):
        raise ScanUnavailable("gitleaks config at HEAD extends another file")
    return text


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
        found = find(text, _head_config(run, worktree))
    except ScanUnavailable as e:
        return f"secret scan could not run ({e})"
    except (OSError, subprocess.SubprocessError, UnicodeError) as e:
        return f"secret scan could not run ({type(e).__name__})"
    return "secret scan found a secret" if found else ""


def _config_changes(run, worktree: str, revs: list[str]) -> Counter:
    """(subject, patch of the scan config) of each commit of `revs` that touches it. A rebase
    moves the blob ids and line numbers, so they are left out. The context lines stay: they
    show which table of the file a line went into."""
    out = Counter()
    for entry in _git_out(run, ["log", "--format=%H %s", *revs, "--", *SCAN_CONFIG_FILES],
                          worktree).splitlines():
        sha, _, subject = entry.partition(" ")
        patch = _git_out(run, ["show", "-p", "--format=", "--unified=3", "--no-color",
                               "--no-ext-diff", "--no-textconv", "--text", "--no-renames",
                               "--diff-merges=first-parent", sha, "--", *SCAN_CONFIG_FILES],
                         worktree)
        out[subject, re.sub(r"(?m)^(?:index .*|@@ .*)$", "", patch)] += 1
    return out


def scan_unpublished(worktree: str, branch: str, *, remote: str = "origin",
                     agent_subject: Optional[re.Pattern] = None, run_git=None,
                     find=find_secrets) -> str:
    """Same answer as `scan_commits`, for every commit that no branch of `remote` has yet.
    It reads git and no record of an earlier run, so a commit that one run refused is still
    refused on the next. `agent_subject` marks commits an agent wrote: those may not change
    the scan config, while a person's commit may. Nothing to publish is "".

    A secret or a config commit that `remote`/`branch` already holds does not count, because a
    rebase gives a published commit a new sha. After the owner pushes a false alarm by hand,
    runs pass. A config commit must have the same subject and patch as the published one."""
    run = run_git or _run_git_keep_cr
    new = ["HEAD", "--not", f"--remotes={remote}"]
    try:
        text = _commit_text(run, worktree, new)
        if not text:
            return ""
        own = [f"refs/remotes/{remote}/{branch}", "--not", f"refs/remotes/{remote}/master"]
        known = run(["rev-parse", "--verify", "--quiet", own[0]], worktree).returncode == 0
        config = _config_changes(run, worktree, new) if agent_subject else Counter()
        if config and known:
            config -= _config_changes(run, worktree, own)
        if any(agent_subject.match(subject) for subject, _ in config):
            return "commit changes the secret-scan config"
        found = find(text, _head_config(run, worktree))
        if found:
            published = "\n".join(_commit_text(run, worktree, own)) if known else ""
            found = [s for s in found if s not in published]
    except (OSError, subprocess.SubprocessError, UnicodeError) as e:
        return f"secret scan could not run ({type(e).__name__})"
    except _GitFailed:
        return "secret scan could not run (git failed)"
    except ScanUnavailable as e:
        return f"secret scan could not run ({e})"
    return "secret scan found a secret" if found else ""
