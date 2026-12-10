from __future__ import annotations

"""The one reader and writer of the outcome verdict comment.

A behavior PR (one that changes a path not listed in bin/lib/outcome-exempt.txt)
needs an outcome line, and an Opus bot posts one sticky comment that says
whether that outcome works on a given head. This module owns the comment
format, the trusted-author filter and the path classifier. bin/check-plan,
the harness, bin/lib/pr-armable.sh and the burndown card all go through it
(directly or via bin/outcome-verdict); nothing else parses the comment.

Only `works` on the current head passes. Every other state holds.
"""

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

MARKER = "<!-- outcome-verdict -->"
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
STATES = ("works", "broken", "could-not-check", "stale", "missing", "garbled")

EXEMPT_FILE = Path(__file__).resolve().parents[3] / "bin/lib/outcome-exempt.txt"

_VERDICT_RE = re.compile(
    r"^\*\*Outcome verdict:\*\* (Works|Broken|Could not check)(?:: (.+))?$", re.M)
_HEAD_RE = re.compile(r"^\*\*Head:\*\* ([0-9a-f]{40})$", re.M)
_LINE_RE = re.compile(r"^\*\*Outcome line:\*\* (.*)$", re.M)
_SAW_RE = re.compile(r"^\*\*What I saw:\*\* (.*)$", re.M | re.S)

VERDICT_STATE = {
    "Works": "works",
    "Broken": "broken",
    "Could not check": "could-not-check",
}


class OutcomeFetchError(Exception):
    """gh could not return the PR's comments or files."""


@dataclass(frozen=True)
class Parsed:
    verdict: str          # "Works" | "Broken" | "Could not check"
    reason: str           # "" for Works
    head: str             # 40-hex sha the run used
    outcome_line: str
    saw: str


# ---------------------------------------------------------------- paths

def _exempt_patterns(path: Path = EXEMPT_FILE) -> List[re.Pattern]:
    text = path.read_text(encoding="utf-8")  # missing/unreadable raises
    pats = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pats.append(re.compile(line))
    return pats


def needs_outcome(paths: Iterable[str], exempt_file: Path = EXEMPT_FILE) -> bool:
    """True when any path matches no exempt pattern (unknown = behavior)."""
    pats = _exempt_patterns(exempt_file)
    paths = [p.strip() for p in paths if p and p.strip()]

    def _exempt(p: str) -> bool:
        return any(pat.search(p) for pat in pats)

    return any(not _exempt(p) for p in paths)


def _gh_json(args: Sequence[str], gh: str = "gh"):
    try:
        cp = subprocess.run([gh, *args], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OutcomeFetchError(f"{gh} {' '.join(args)}: {e}") from e
    if cp.returncode != 0:
        raise OutcomeFetchError(
            f"{gh} {' '.join(args)} exited {cp.returncode}: {cp.stderr.strip()[:300]}")
    out = cp.stdout.strip()
    if not out:
        return []
    # --paginate concatenates one JSON array per page: "[...][...]".
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        pass
    try:
        dec = json.JSONDecoder()
        items: list = []
        idx = 0
        while idx < len(out):
            while idx < len(out) and out[idx].isspace():
                idx += 1
            if idx >= len(out):
                break
            obj, idx = dec.raw_decode(out, idx)
            if isinstance(obj, list):
                items.extend(obj)
            else:
                items.append(obj)
        return items
    except json.JSONDecodeError as e:
        raise OutcomeFetchError(f"{gh} {' '.join(args)}: bad JSON: {e}") from e


def changed_files(pr: int, gh: str = "gh") -> List[str]:
    """Every changed path, paginated (gh pr view --json files stops at 100).

    A rename yields both names, so moving a behavior file to an exempt path
    still counts as a behavior change.
    """
    data = _gh_json(["api", f"repos/{{owner}}/{{repo}}/pulls/{pr}/files", "--paginate"], gh)
    if not isinstance(data, list):
        raise OutcomeFetchError("pulls/files did not return a list")
    return [str(f[key]) for f in data if isinstance(f, dict)
            for key in ("filename", "previous_filename") if f.get(key)]


# ---------------------------------------------------------------- comment

def render_comment(verdict: str, reason: str, head: str, outcome_line: str, saw: str) -> str:
    if verdict not in VERDICT_STATE:
        raise ValueError(f"unknown verdict {verdict!r}")
    if verdict == "Works":
        vline = "Works"
    else:
        r = " ".join((reason or "no reason given").split())
        vline = f"{verdict}: {r}"
    line = " ".join((outcome_line or "").split())
    return (
        f"{MARKER}\n"
        f"**Outcome verdict:** {vline}\n"
        f"**Head:** {head}\n"
        f"**Outcome line:** {line}\n"
        f"**What I saw:** {(saw or '').strip()}\n"
    )


def parse_comment(body: str) -> Optional[Parsed]:
    if not body:
        return None
    vm = _VERDICT_RE.search(body)
    hm = _HEAD_RE.search(body)
    if not vm or not hm:
        return None
    verdict, reason = vm.group(1), (vm.group(2) or "")
    if verdict == "Works" and reason:
        return None
    if verdict != "Works" and not reason:
        return None
    lm = _LINE_RE.search(body)
    sm = _SAW_RE.search(body)
    return Parsed(verdict=verdict, reason=reason, head=hm.group(1),
                  outcome_line=lm.group(1).strip() if lm else "",
                  saw=sm.group(1).strip() if sm else "")


def _trusted_marker_comments(comments) -> list:
    out = []
    for c in comments or []:
        if not isinstance(c, dict):
            continue
        if c.get("author_association") not in TRUSTED:
            continue
        # Start-anchored: a comment that only quotes the marker is not a verdict.
        if not (c.get("body") or "").startswith(MARKER):
            continue
        out.append(c)
    return out


def _pick(comments, head: str):
    """(state, Parsed|None) for a comment list and the current head."""
    kept = _trusted_marker_comments(comments)
    if not kept:
        return "missing", None
    parsed = parse_comment(kept[-1].get("body") or "")
    if parsed is None:
        return "garbled", None
    if parsed.head != head:
        return "stale", parsed
    return VERDICT_STATE[parsed.verdict], parsed


def state_from_comments(comments, head: str) -> str:
    return _pick(comments, head)[0]


def fetch_comments(pr: int, gh: str = "gh") -> list:
    data = _gh_json(["api", f"repos/{{owner}}/{{repo}}/issues/{pr}/comments", "--paginate"], gh)
    if not isinstance(data, list):
        raise OutcomeFetchError("issues/comments did not return a list")
    return data


def _state_and_parsed_for_pr(pr: int, head: str, gh: str = "gh"):
    try:
        comments = fetch_comments(pr, gh)
    except OutcomeFetchError as e:
        print(f"outcome-verdict: {e}", file=sys.stderr)
        return "missing", None
    return _pick(comments, head)


def state_for_pr(pr: int, head: str, gh: str = "gh") -> str:
    """Fail closed: a gh failure reads as `missing`."""
    return _state_and_parsed_for_pr(pr, head, gh)[0]


def upsert_comment(pr: int, body: str, gh: str = "gh") -> int:
    """PATCH the newest trusted marker comment, else POST a new one."""
    kept = _trusted_marker_comments(fetch_comments(pr, gh))
    payload = json.dumps({"body": body})
    if kept:
        cid = kept[-1].get("id")
        args = ["api", "-X", "PATCH", f"repos/{{owner}}/{{repo}}/issues/comments/{cid}",
                "--input", "-"]
    else:
        args = ["api", "-X", "POST", f"repos/{{owner}}/{{repo}}/issues/{pr}/comments",
                "--input", "-"]
    try:
        cp = subprocess.run([gh, *args], input=payload, capture_output=True,
                            text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OutcomeFetchError(f"{gh} {' '.join(args)}: {e}") from e
    if cp.returncode != 0:
        raise OutcomeFetchError(
            f"{gh} {' '.join(args)} exited {cp.returncode}: {cp.stderr.strip()[:300]}")
    try:
        return int(json.loads(cp.stdout).get("id"))
    except (ValueError, TypeError, AttributeError) as e:
        raise OutcomeFetchError(f"comment write returned no id: {e}") from e


# ---------------------------------------------------------------- CLI

class _Parser(argparse.ArgumentParser):
    def error(self, message):  # usage errors exit 2 (argparse default, kept explicit)
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        sys.exit(2)


def _json_line(state: str, parsed: Optional[Parsed], head: str) -> str:
    verdict = parsed.verdict if parsed else None
    return json.dumps({"state": state, "verdict": verdict,
                       "head": parsed.head if parsed else None,
                       "saw": parsed.saw if parsed else None})


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = _Parser(prog="outcome-verdict",
                description="Read, post and classify the outcome verdict comment.")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    sub.required = True

    st = sub.add_parser("state", help="exit 0 only when the verdict is Works on --head")
    src = st.add_mutually_exclusive_group(required=True)
    src.add_argument("--pr", type=int)
    src.add_argument("--comment-file")
    st.add_argument("--head", required=True)
    st.add_argument("--json", action="store_true")
    st.add_argument("--gh", default="gh", help=argparse.SUPPRESS)

    po = sub.add_parser("post", help="post or update the verdict comment")
    po.add_argument("--pr", type=int, required=True)
    po.add_argument("--file", required=True)
    po.add_argument("--gh", default="gh", help=argparse.SUPPRESS)

    ne = sub.add_parser("needs", help="exit 0 when the paths need an outcome line, 3 when not")
    ne.add_argument("paths", nargs="*")

    a = p.parse_args(argv)

    if a.cmd == "needs":
        if not a.paths:
            print("outcome-verdict needs: no paths given", file=sys.stderr)
            return 2
        return 0 if needs_outcome(a.paths) else 3

    if a.cmd == "state":
        if a.comment_file is not None:
            try:
                body = Path(a.comment_file).read_text(encoding="utf-8")
            except OSError as e:
                print(f"outcome-verdict: {e}", file=sys.stderr)
                state, parsed = "missing", None
            else:
                comments = [{"author_association": "OWNER", "body": body}]
                state, parsed = _pick(comments, a.head)
        else:
            state, parsed = _state_and_parsed_for_pr(a.pr, a.head, a.gh)
        if a.json:
            print(_json_line(state, parsed, a.head))
        else:
            print(state)
        return 0 if state == "works" else 1

    if a.cmd == "post":
        try:
            body = Path(a.file).read_text(encoding="utf-8")
        except OSError as e:
            print(f"outcome-verdict: {e}", file=sys.stderr)
            return 1
        if parse_comment(body) is None or not body.startswith(MARKER):
            print("outcome-verdict post: file is not a well-formed verdict comment",
                  file=sys.stderr)
            return 1
        try:
            cid = upsert_comment(a.pr, body, a.gh)
        except OutcomeFetchError as e:
            print(f"outcome-verdict: {e}", file=sys.stderr)
            return 1
        print(f"posted comment {cid}")
        return 0

    return 2  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
