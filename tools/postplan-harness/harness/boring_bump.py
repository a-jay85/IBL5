"""Is a PR's whole diff a patch-level bump of ibl5/package.json and ibl5/bun.lock?

A "boring" answer can waive the required /pr-review done marker (ADR-0332 addendum
2026-12-31), so every doubt, unknown shape and failed read means "review required".
`classify_pr` proves the file set, the file modes and the head SHA from git trees and
blobs. Files from the PR head are data only: nothing here checks out or runs them.

This module alone decides whether a diff is boring. `review_done.with_exemption` decides
whether that answer waives the marker. The accepted shapes differ on purpose from
`ui_dev_patch_exempt` in bin/lib/ui-change-classifier.sh.

CI runs this file from master with `python3 -I`, so it imports the standard library only.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time


class NotBoring(Exception):
    """The diff is not provably a patch-level bump. str() is the reason."""


class ReadError(Exception):
    """A GitHub read failed on every attempt. str() is the API path."""


SECTIONS = ("dependencies", "devDependencies", "overrides")
_NUM = r"(0|[1-9][0-9]{0,8})"
_SPEC_RE = re.compile(r"([\^~]?)" + _NUM + r"\." + _NUM + r"\." + _NUM)
_ENTRY_RE = re.compile(r"((?:@[A-Za-z0-9._~-]+/)?[A-Za-z0-9._~-]+)@([0-9.]+)")
_HASH_RE = re.compile(r"sha512-[A-Za-z0-9+/]{86}==")
_TRAILING_RE = re.compile(r'("(?:[^"\\]|\\.)*")|,(?=\s*[}\]])')


# -- the pure half: four file texts in, None or NotBoring out ----------------------


def _canon(v) -> str:
    return json.dumps(v, sort_keys=True)  # True and 1 stay distinct


def _pairs(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise NotBoring("duplicate JSON key")
    return out


def _load(text, what, *, lock=False) -> dict:
    """Parse one file. bun.lock is JSON with trailing commas, which a string-aware
    pattern drops first."""
    if lock:
        text = _TRAILING_RE.sub(lambda m: m.group(1) or "", text)
    try:
        data = json.loads(text, object_pairs_hook=_pairs)
    except (ValueError, RecursionError):
        raise NotBoring(f"{what} does not parse") from None
    if not isinstance(data, dict):
        raise NotBoring(f"{what} is not an object")
    return data


def patch_step(old, new) -> bool:
    """True when `new` keeps the range prefix, major and minor and raises the patch."""
    if not (isinstance(old, str) and isinstance(new, str)):
        return False
    a, b = _SPEC_RE.fullmatch(old), _SPEC_RE.fullmatch(new)
    if a is None or b is None:
        return False
    if a.group(1, 2, 3) != b.group(1, 2, 3):
        return False
    return int(b.group(4)) > int(a.group(4))


def _same_keys(base, head, where) -> None:
    if not (isinstance(base, dict) and isinstance(head, dict)):
        raise NotBoring(f"{where} is not an object")
    if set(base) != set(head):
        raise NotBoring(f"{where}: key added or removed")


def _versions(base, head, where) -> dict:
    """{name: (old, new)} for the changed names. Every change must be a patch step."""
    _same_keys(base, head, where)
    out = {}
    for name in base:
        if _canon(base[name]) == _canon(head[name]):
            continue
        if not patch_step(base[name], head[name]):
            raise NotBoring(f"{where}: {name} is not a patch step")
        out[name] = (base[name], head[name])
    return out


def _walk(base, head, where, sections) -> dict:
    """Compare one object: `sections` may move by patch steps, all else is identical."""
    _same_keys(base, head, where)
    out = {}
    for key in base:
        if key in sections:
            changed = _versions(base[key], head[key], f"{where} {key}")
            if changed:
                out[key] = changed
        elif _canon(base[key]) != _canon(head[key]):
            raise NotBoring(f"{where}: {key} changed")
    return out


def _entry(key, old, new) -> None:
    """One changed bun.lock `packages` entry: [name@version, registry, meta, hash]."""
    for e in (old, new):
        if not (isinstance(e, list) and len(e) == 4 and isinstance(e[0], str)
                and isinstance(e[2], dict) and isinstance(e[3], str)):
            raise NotBoring(f"lock {key}: unknown entry shape")
    a, b = _ENTRY_RE.fullmatch(old[0]), _ENTRY_RE.fullmatch(new[0])
    if a is None or b is None:
        raise NotBoring(f"lock {key}: unknown name or version form")
    if a.group(1) != b.group(1):
        raise NotBoring(f"lock {key}: package name changed")
    if old[1] != "" or new[1] != "":
        raise NotBoring(f"lock {key}: non-default registry")
    if not _HASH_RE.fullmatch(old[3]) or not _HASH_RE.fullmatch(new[3]):
        raise NotBoring(f"lock {key}: malformed sha512 hash")
    if _canon(old[2]) != _canon(new[2]):
        raise NotBoring(f"lock {key}: dependency map changed")
    if a.group(2) == b.group(2):
        raise NotBoring(f"lock {key}: hash changed while the version stayed")
    if not patch_step(a.group(2), b.group(2)):
        raise NotBoring(f"lock {key}: not a patch step")
    if old[3] == new[3]:
        raise NotBoring(f"lock {key}: version changed while the hash stayed")


def compare_manifests(base_pkg, head_pkg, base_lock, head_lock) -> None:
    """Return None when the change is boring. Raise NotBoring otherwise."""
    pkg = _walk(_load(base_pkg, "package.json"), _load(head_pkg, "package.json"),
                "package.json", SECTIONS)
    if not pkg:
        raise NotBoring("package.json has no version change")
    bl, hl = _load(base_lock, "bun.lock", lock=True), _load(head_lock, "bun.lock", lock=True)
    _same_keys(bl, hl, "bun.lock")
    bw, hw = bl.get("workspaces"), hl.get("workspaces")
    _same_keys(bw, hw, "bun.lock workspaces")
    if "" not in bw:
        raise NotBoring("bun.lock has no root workspace")
    moved = _walk(bw[""], hw[""], "bun.lock workspace", SECTIONS[:2])
    if any(_canon(bw[k]) != _canon(hw[k]) for k in bw if k != ""):
        raise NotBoring("bun.lock: another workspace changed")
    rest = {k: v for k, v in bl.items() if k not in ("workspaces", "packages")}
    rest_h = {k: v for k, v in hl.items() if k not in ("workspaces", "packages")}
    moved.update(_walk(rest, rest_h, "bun.lock", ("overrides",)))
    if moved != pkg:
        raise NotBoring("bun.lock and package.json change different versions")
    bp, hp = bl.get("packages"), hl.get("packages")
    _same_keys(bp, hp, "bun.lock packages")
    for key in bp:
        if _canon(bp[key]) != _canon(hp[key]):
            _entry(key, bp[key], hp[key])


# -- the GitHub half: file set, modes and head SHA from git objects ----------------

_SHA_RE = re.compile(r"[0-9a-f]{40}")
_REPO_RE = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
_PR_RE = re.compile(r"[0-9]{1,7}")
_DEFAULT_DELAYS = (2.0, 5.0)
_READ_TIMEOUT_S = 60


def _retry_delays() -> tuple:
    """IBL5_GH_RETRY_DELAYS as seconds. Unset or malformed: the default. Empty: no retry."""
    raw = os.environ.get("IBL5_GH_RETRY_DELAYS")
    if raw is None:
        return _DEFAULT_DELAYS
    try:
        out = tuple(float(tok) for tok in raw.split())
    except ValueError:
        return _DEFAULT_DELAYS
    return out if all(math.isfinite(d) and d >= 0 for d in out) else _DEFAULT_DELAYS


def _get(read, path, delays):
    for delay in (*delays, None):
        try:
            return read(path)
        except Exception:  # noqa: BLE001 - any failure retries, then becomes a ReadError
            if delay is None:
                raise ReadError(path) from None
            time.sleep(delay)


def gh_reader(*, paged=False):
    """read(path) over GH_API_CMD (default `gh api`). Raises on a bad exit or bad JSON."""
    argv = shlex.split(os.environ.get("GH_API_CMD") or "gh api")
    if paged:
        argv += ["--paginate", "--slurp"]

    def read(path):
        r = subprocess.run(argv + [path], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=_READ_TIMEOUT_S, check=True)
        return json.loads(r.stdout)

    return read


def _sha(value) -> str:
    """A SHA that is safe to put in an API path."""
    if not isinstance(value, str) or not _SHA_RE.fullmatch(value):
        raise NotBoring("malformed git SHA")
    return value


def _tree(get, repo, sha) -> dict:
    """{path: (mode, type, sha)} for one tree level."""
    data = get(f"repos/{repo}/git/trees/{_sha(sha)}")
    if data.get("truncated") is not False:
        raise NotBoring("git tree is truncated")
    out = {e["path"]: (e["mode"], e["type"], e["sha"]) for e in data["tree"]}
    if len(out) != len(data["tree"]):
        raise NotBoring("git tree repeats a path")
    return out


def _changed(base, head) -> set:
    return {p for p in {*base, *head} if base.get(p) != head.get(p)}


def _blob(get, repo, sha) -> str:
    data = get(f"repos/{repo}/git/blobs/{_sha(sha)}")
    if data["encoding"] != "base64":
        raise NotBoring("git blob is not base64")
    raw = base64.b64decode(data["content"])
    if hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest() != sha:
        raise NotBoring("git blob does not match its SHA")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise NotBoring("git blob is not UTF-8") from None


def _prove(get, repo, pr, head, out) -> None:
    """Return when PR `pr` is a patch-level bump. Raise NotBoring or ReadError otherwise."""
    pull = get(f"repos/{repo}/pulls/{pr}")
    if pull["base"]["ref"] != "master":
        raise NotBoring("base branch is not master")
    if pull["base"]["repo"]["full_name"] != repo or pull["head"]["repo"]["full_name"] != repo:
        raise NotBoring("head branch is not in this repo")
    if head is not None and pull["head"]["sha"] != head:
        raise NotBoring("head SHA moved")
    head = out["head"] = _sha(pull["head"]["sha"])
    # This count can only reject. It keeps an ordinary PR at one read.
    if type(pull["changed_files"]) is not int or pull["changed_files"] != 2:
        raise NotBoring("diff does not hold exactly two files")

    # Only the merge base comes from the compare. GitHub cuts its file list at 300.
    merge_base = get(f"repos/{repo}/compare/master...{head}?per_page=1")["merge_base_commit"]
    _sha(merge_base["sha"])
    out["tree"] = _sha(get(f"repos/{repo}/git/commits/{head}")["tree"]["sha"])

    base_root = _tree(get, repo, merge_base["commit"]["tree"]["sha"])
    head_root = _tree(get, repo, out["tree"])
    root_changed = _changed(base_root, head_root)
    if root_changed != {"ibl5"}:
        raise NotBoring("a file outside ibl5 changed")
    for root in (base_root, head_root):
        if root.get("ibl5", ())[:2] != ("040000", "tree"):
            raise NotBoring("ibl5 is not a plain directory")

    base_dir = _tree(get, repo, base_root["ibl5"][2])
    head_dir = _tree(get, repo, head_root["ibl5"][2])
    changed = _changed(base_dir, head_dir)
    if changed != {"package.json", "bun.lock"}:
        raise NotBoring("the changed files are not package.json and bun.lock")
    texts = []
    for name in ("package.json", "bun.lock"):
        for side in (base_dir, head_dir):
            entry = side.get(name, ())
            if entry[:2] != ("100644", "blob"):
                raise NotBoring(f"{name} is not a plain file on both sides")
            texts.append(_blob(get, repo, entry[2]))
    compare_manifests(*texts)


def classify_pr(read, repo, pr, head=None, delays=None) -> dict:
    """{"boring", "error", "reason", "tree", "head"} for one PR. Never raises.

    `read(path)` returns the parsed JSON of one GitHub API path. `head` pins the verdict
    to that SHA. `error` is True when a read failed, so a caller can tell "no" from
    "unknown". Both mean a review is required."""
    out = {"boring": False, "error": False, "reason": "", "tree": None, "head": None}
    delays = _retry_delays() if delays is None else delays
    try:
        _prove(lambda path: _get(read, path, delays), repo, pr, head, out)
    except NotBoring as exc:
        out["reason"] = str(exc)
    except ReadError as exc:
        out["error"] = True
        out["reason"] = f"read failed: {exc}"
    except Exception as exc:  # noqa: BLE001 - an unknown shape needs a review
        out["reason"] = f"unexpected shape ({type(exc).__name__})"
    else:
        out["boring"] = True
        out["reason"] = "patch-level dependency bump"
    return out


# -- command line --------------------------------------------------------------------


def _review_done():
    """The sibling review_done.py. `python3 -I` keeps this directory off sys.path."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review_done.py")
    spec = importlib.util.spec_from_file_location("boring_bump_review_done", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _with_comments(found, repo, pr) -> dict:
    """`found` plus "exempt": False when an earlier finding or slim hold blocks it."""
    out = {**found, "exempt": False}
    if not found["boring"]:
        return out
    try:
        pages = _get(gh_reader(paged=True), f"repos/{repo}/issues/{pr}/comments?per_page=100",
                     _retry_delays())
        comments = [c for page in pages for c in page]
        rd = _review_done()
        markers = rd.trusted_markers(comments)
        # The gate also matches a marker on the PR diff fingerprint, so a held marker from
        # another tree can decide. Without the fingerprint that hold cannot be ruled out.
        fp = None
        if any(m["fp"] and (m["unanchored"] > 0 or m["degraded"]) for m in markers):
            fp = rd.diff_fingerprint(repo, "master", found["head"], root=rd.REPO_ROOT)
            if fp is None:
                return {**out, "error": True, "reason": "PR diff fingerprint unreadable"}
        verdict = rd.marker_verdict(found["tree"], markers, fp)
        if verdict["state"] != "hold":
            # A clean marker on this tree must not read as "blocked", so ask as a wait.
            verdict = rd.with_exemption({"state": "wait", "why": ""}, markers, comments,
                                        found["tree"], found)
    except Exception as exc:  # noqa: BLE001 - unread comments may hold a finding
        return {**out, "error": True, "reason": f"comments unreadable ({type(exc).__name__})"}
    if verdict.get("exempt") is True:
        out["exempt"] = True
    else:
        out["reason"] = "an earlier review reported findings or a degraded review"
    return out


def _arg(pattern):
    def parse(value):
        if not pattern.fullmatch(value):
            raise argparse.ArgumentTypeError(f"bad value: {value!r}")
        return value
    return parse


def main(argv) -> int:
    parser = argparse.ArgumentParser(prog="boring_bump.py", allow_abbrev=False)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("classify", "exempt"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("--repo", required=True, type=_arg(_REPO_RE))
        cmd.add_argument("--pr", required=True, type=_arg(_PR_RE))
        cmd.add_argument("--head", type=_arg(_SHA_RE))
    args = parser.parse_args(argv)
    found = classify_pr(gh_reader(), args.repo, args.pr, args.head)
    ok = found["boring"]
    if args.command == "exempt":
        found = _with_comments(found, args.repo, args.pr)
        ok = found["exempt"]
    if not ok:
        # The reason can quote a key from the PR head. Drop control characters, so it
        # cannot start a new log line that CI would read as a workflow command.
        reason = "".join(c if c.isprintable() else "?" for c in found["reason"])[:300]
        print(f"REVIEW: not exempt, {reason}", file=sys.stderr)
    print(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
