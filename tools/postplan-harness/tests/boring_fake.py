"""Fake GitHub data for the patch-bump exemption tests. Standard library only.

It holds the PR #5363 manifests, the API routes `boring_bump.classify_pr` reads, and an
executable `gh api` shim over those routes. It knows nothing about what "boring" means.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys

from pathlib import Path

REPO = "a-jay85/IBL5"
PR = 5363
BASE_SHA = "1e08e208e014e17f0c69ea77393f903c660e578b"
HEAD_SHA = "fb31b974fc2aa04c6e638e8d6cee8bb188043208"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "boring_bump" / "pr5363"

BASE_ROOT, HEAD_ROOT = "a1" * 20, "a2" * 20
BASE_DIR, HEAD_DIR = "b1" * 20, "b2" * 20

PULL = f"repos/{REPO}/pulls/{PR}"
COMPARE = f"repos/{REPO}/compare/master...{HEAD_SHA}?per_page=1"
COMMIT = f"repos/{REPO}/git/commits/{HEAD_SHA}"
COMMENTS = f"repos/{REPO}/issues/{PR}/comments?per_page=100"


def manifests() -> tuple[str, str, str, str]:
    """(base package.json, head package.json, base bun.lock, head bun.lock)."""
    return tuple((FIXTURES / side / f"{name}.txt").read_text(encoding="utf-8")
                 for name in ("package.json", "bun.lock") for side in ("base", "head"))


def blob_sha(text: str) -> str:
    data = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def tree_path(sha: str) -> str:
    return f"repos/{REPO}/git/trees/{sha}"


def blob_path(text: str) -> str:
    return f"repos/{REPO}/git/blobs/{blob_sha(text)}"


def _entry(sha: str, mode: str = "100644", kind: str = "blob") -> dict:
    return {"mode": mode, "type": kind, "sha": sha}


def _tree_json(sha: str, entries: dict) -> dict:
    return {"sha": sha, "truncated": False,
            "tree": [{"path": p, **e} for p, e in entries.items()]}


def routes(base_pkg, head_pkg, base_lock, head_lock, *, pr=PR, head=HEAD_SHA,
           base_ref="master", comments=(), head_tree_edit=None, drop=()) -> dict:
    """{api path: JSON value} for one PR. `head_tree_edit(root, ibl5)` edits the head's
    {path: entry} maps in place. A path in `drop` is left out, so a read of it fails."""
    base_root = {"README.md": _entry("c1" * 20), "ibl5": _entry(BASE_DIR, "040000", "tree")}
    head_root = {"README.md": _entry("c1" * 20), "ibl5": _entry(HEAD_DIR, "040000", "tree")}
    base_dir = {"index.php": _entry("c2" * 20), "package.json": _entry(blob_sha(base_pkg)),
                "bun.lock": _entry(blob_sha(base_lock))}
    head_dir = {"index.php": _entry("c2" * 20), "package.json": _entry(blob_sha(head_pkg)),
                "bun.lock": _entry(blob_sha(head_lock))}
    if head_tree_edit is not None:
        head_tree_edit(head_root, head_dir)
    full = {"full_name": REPO}
    out = {
        f"repos/{REPO}/pulls/{pr}": {
            "number": pr, "state": "open", "draft": False, "changed_files": 2, "labels": [],
            "user": {"login": "a-jay85", "type": "User"},
            "base": {"ref": base_ref, "repo": full},
            "head": {"ref": "fix-bump", "sha": head, "repo": full}},
        f"repos/{REPO}/compare/master...{head}?per_page=1": {
            "merge_base_commit": {"sha": BASE_SHA, "commit": {"tree": {"sha": BASE_ROOT}}}},
        f"repos/{REPO}/git/commits/{head}": {"sha": head, "tree": {"sha": HEAD_ROOT}},
        tree_path(BASE_ROOT): _tree_json(BASE_ROOT, base_root),
        tree_path(HEAD_ROOT): _tree_json(HEAD_ROOT, head_root),
        tree_path(BASE_DIR): _tree_json(BASE_DIR, base_dir),
        tree_path(HEAD_DIR): _tree_json(HEAD_DIR, head_dir),
        f"repos/{REPO}/issues/{pr}/comments?per_page=100": [list(comments)],
    }
    for text in (base_pkg, head_pkg, base_lock, head_lock):
        content = base64.encodebytes(text.encode("utf-8")).decode("ascii")
        out[blob_path(text)] = {"encoding": "base64", "content": content}
    for path in drop:
        del out[path]
    return out


_SHIM = '''#!{python}
import json, sys
args = [a for a in sys.argv[1:] if a not in ("--paginate", "--slurp", "--input", "-")]
if args and args[0] == "api":
    del args[0]
if "POST" in args:
    with open({posts!r}, "a") as fh:
        fh.write(" ".join(args) + "\\n")
    sys.exit(0)
routes = json.load(open({data!r}))
path = args[-1] if args else ""
if path not in routes:
    sys.exit("unlisted route: " + path)
print(json.dumps(routes[path]))
'''


def write_shim(tmp_path, routes: dict) -> str:
    """Write `routes` and an executable stand-in for `gh api`; return the shim's path.
    A POST is appended to `posts.log` beside it and succeeds."""
    data, shim = Path(tmp_path) / "routes.json", Path(tmp_path) / "gh-shim"
    data.write_text(json.dumps(routes), encoding="utf-8")
    shim.write_text(_SHIM.format(python=sys.executable, data=str(data),
                                 posts=str(Path(tmp_path) / "posts.log")), encoding="utf-8")
    shim.chmod(0o755)
    return str(shim)
