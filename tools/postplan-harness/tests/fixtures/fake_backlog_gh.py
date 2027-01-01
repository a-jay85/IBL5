#!/usr/bin/env python3
"""Stateful fake `gh` for the IBL5-backlog repo.

Usage: fake_backlog_gh.py --store <path.json> <gh args...>

Store JSON: {"issues": [{"number", "title", "body", "state", "labels": [..]}], "fail_list": false}.
An issue may also hold "comments" and "close_reason". The optional "prs" key is a list of
{"number", "title", "body", "state", "url", "baseRefName"}.
A missing store reads as empty. Every call appends its argv as one JSON line to <store>.log.
Supports `issue list|create|edit|reopen|view|comment|close`, `pr view|edit` and a read-only
`api repos/a-jay85/IBL5-backlog/issues/<n>/comments`, with `--jq` run through the real `jq`.
`issue list --search` matches loosely. Exits 1 on anything else.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys


def _flag(args: list[str], *names: str) -> str | None:
    for i, a in enumerate(args):
        if a in names and i + 1 < len(args):
            return args[i + 1]
        for name in names:
            if name.startswith("--") and a.startswith(name + "="):
                return a[len(name) + 1:]
    return None


def _label_flags(args: list[str], *names: str) -> list[str]:
    """Every label given: the flag repeats, and one value may hold a comma-separated list."""
    out: list[str] = []
    for i in range(len(args)):
        value = _flag(args[i:i + 2], *names) if args[i].split("=", 1)[0] in names else None
        out += [v.strip() for v in (value or "").split(",") if v.strip()]
    return list(dict.fromkeys(out))


def _num(args: list[str]) -> str:
    for a in args[2:]:
        m = re.fullmatch(r"(?:https://\S+/|#)?(\d+)", a)
        if m:
            return m.group(1)
    return ""


def _wants_help(args: list[str]) -> bool:
    """A help flag, unless it is the value of the flag before it."""
    return any(a in ("--help", "-h") and not re.fullmatch(r"-[^=]+", args[i - 1])
               for i, a in enumerate(args) if i)


def _text(args: list[str]) -> str | None:
    body = _flag(args, "--body", "-b")
    if body is not None:
        return body
    path = _flag(args, "--body-file", "-F")
    if path is None:
        return None
    if path == "-":
        return sys.stdin.read()
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        print(f"fake gh: cannot read {path}: {exc}", file=sys.stderr)
        return None


def _matches(issue: dict, search: str) -> bool:
    # Looser than GitHub on purpose: a case never fails because of an unlucky search word.
    words = [w.strip("\"'").lower() for w in search.split()]
    words = [w for w in words if ":" not in w and len(w) >= 4]
    text = f"{issue.get('title', '')}\n{issue.get('body', '')}".lower()
    return not words or any(w in text for w in words)


_CLOSE_RE = re.compile(r"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?):?\s+a-jay85/IBL5-backlog#(\d+)\b", re.I)  # verbatim


_CLOSE_URL_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?):?\s+https://github\.com/a-jay85/IBL5-backlog/issues/(\d+)\b", re.I)
_CODE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,}).*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z)|`[^`\n]+`", re.M | re.S)


def closing_refs(body: str) -> list[int]:
    """The issues GitHub would close. It ignores a keyword that sits inside code."""
    prose = _CODE_RE.sub(" code ", body)
    return sorted({int(n) for rx in (_CLOSE_RE, _CLOSE_URL_RE) for n in rx.findall(prose)})


def _emit(args: list[str], data) -> int:
    jq = _flag(args, "--jq", "-q")
    if jq is None:
        print(json.dumps(data))
        return 0
    try:
        proc = subprocess.run(["jq", "-rc", jq], input=json.dumps(data), text=True, capture_output=True)
    except FileNotFoundError:
        print("fake gh: jq is not installed", file=sys.stderr)
        return 1
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    return 1 if proc.returncode else 0  # verbatim


def _labels(issue: dict) -> list[dict]:
    return [{"name": n} for n in issue.get("labels", [])]


_COMMENTS_API_RE = re.compile(r"/?repos/a-jay85/IBL5-backlog/issues/(\d+)/comments")


def _writes(args: list[str]) -> bool:
    return any(
        a.startswith(("-X", "-f", "-F", "--method", "--field", "--raw-field", "--input"))
        for a in args
    )


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] != "--store":
        print("fake gh: usage: --store <path> <gh args>", file=sys.stderr)
        return 1
    store_path, args = argv[1], argv[2:]
    with open(store_path + ".log", "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\n")

    if os.path.exists(store_path):
        with open(store_path, encoding="utf-8") as fh:
            store = json.load(fh)
    else:
        store = {"issues": [], "fail_list": False}
    if _wants_help(args):
        print(f"USAGE\n  gh {' '.join(args[:2])} [flags]")
        return 0
    issues = store.setdefault("issues", [])

    def save() -> None:
        with open(store_path, "w", encoding="utf-8") as fh:
            json.dump(store, fh)

    def find(num: str) -> dict | None:
        return next((i for i in issues if str(i["number"]) == num), None)

    if args[:2] == ["issue", "list"]:
        if store.get("fail_list"):
            print("HTTP 502", file=sys.stderr)
            return 1
        rows = issues
        if _flag(args, "--state", "-s") == "open":
            rows = [i for i in issues if i.get("state", "OPEN") == "OPEN"]
        search = _flag(args, "--search", "-S")
        if search is not None:
            if _flag(args, "--state", "-s") is None:
                rows = [i for i in rows if i.get("state", "OPEN") == "OPEN"]
            rows = [i for i in rows if _matches(i, search)]
            if _flag(args, "--json") is None:
                for i in rows:
                    print("\t".join([
                        str(i["number"]), i.get("state", "OPEN"), i.get("title", ""),
                        ",".join(i.get("labels", [])),
                    ]))
                return 0
        return _emit(args, [{**i, "labels": _labels(i)} for i in rows])

    if args[:2] == ["issue", "create"]:
        title, body = _flag(args, "--title", "-t"), _text(args)
        if title is None or body is None:
            print("fake gh: a new issue needs --title and a readable --body or --body-file", file=sys.stderr)
            return 1
        num = max((i["number"] for i in issues), default=0) + 1
        issues.append({
            "number": num,
            "title": title,
            "body": body,
            "state": "OPEN",
            "labels": _label_flags(args, "--label", "-l"),
        })
        save()
        print(f"https://github.com/a-jay85/IBL5-backlog/issues/{num}")
        return 0

    if args[:2] == ["issue", "edit"] and len(args) > 2:
        issue = find(args[2])
        if issue is None:
            print(f"fake gh: no issue #{args[2]}", file=sys.stderr)
            return 1
        title, body = _flag(args, "--title", "-t"), _text(args)
        added = _label_flags(args, "--add-label")
        if (title is None and body is None and not added) or (
                body is None and _flag(args, "--body-file", "-F") is not None):
            print(f"fake gh: nothing to edit in {args}", file=sys.stderr)
            return 1
        if title is not None:
            issue["title"] = title
        if body is not None:
            issue["body"] = body
        labels = issue.setdefault("labels", [])
        labels += [n for n in added if n not in labels]
        save()
        return 0

    if args[:2] == ["issue", "reopen"] and len(args) > 2:
        issue = find(args[2])
        if issue is None:
            print(f"fake gh: no issue #{args[2]}", file=sys.stderr)
            return 1
        issue["state"] = "OPEN"
        save()
        return 0

    if args[:2] in (["issue", "view"], ["issue", "comment"], ["issue", "close"]):
        issue = find(_num(args))
        if issue is None:
            print(f"fake gh: no such issue in {args}", file=sys.stderr)
            return 1
        if args[1] == "view":
            data = {**issue, "labels": _labels(issue), "comments": issue.get("comments", [])}
            if _flag(args, "--json") is not None:
                return _emit(args, data)
            print(f"title:\t{data.get('title', '')}")
            print(f"state:\t{data.get('state', 'OPEN')}")
            print(f"number:\t{data['number']}")
            print("--")
            print(data.get("body", ""))
            for c in data["comments"]:
                print("--")
                print(c.get("body", ""))
            return 0
        if args[1] == "comment":
            text = _text(args)
            if text is None or not text.strip():
                print("fake gh: a comment needs a body", file=sys.stderr)
                return 1
            cid = 1 + max((c["id"] for i in issues for c in i.get("comments", [])), default=0)
            issue.setdefault("comments", []).append({
                "id": cid, "body": text, "author_association": "OWNER",
                "user": {"login": "a-jay85", "type": "User"},
            })
            save()
            print(f"https://github.com/a-jay85/IBL5-backlog/issues/{issue['number']}#issuecomment-{cid}")
            return 0
        issue["state"] = "CLOSED"
        issue["close_reason"] = _flag(args, "--comment", "-c") or ""
        save()
        return 0

    if args[:2] in (["pr", "view"], ["pr", "edit"]):
        num = _num(args)
        pr = next((p for p in store.get("prs", []) if str(p["number"]) == num), None)
        if pr is None:
            print(f"fake gh: no such PR in {args}", file=sys.stderr)
            return 1
        if args[1] == "edit":
            body = _text(args)
            if body is None:
                print(f"fake gh: unsupported {args}", file=sys.stderr)
                return 1
            pr["body"] = body
            pr["closing"] = closing_refs(body)
            save()
            print(pr.get("url", ""))
            return 0
        if _flag(args, "--json") is None:
            print(f"title:\t{pr.get('title', '')}")
            print("--")
            print(pr.get("body", ""))
            return 0
        data = {k: pr.get(k, "") for k in ("number", "title", "body", "state", "url", "baseRefName")}
        data["closingIssuesReferences"] = [
            {"number": n, "url": f"https://github.com/a-jay85/IBL5-backlog/issues/{n}"}
            for n in closing_refs(pr.get("body", ""))
        ]
        return _emit(args, data)

    if args[:1] == ["api"] and not _writes(args):
        for a in args[1:]:
            m = _COMMENTS_API_RE.fullmatch(a)
            if m:
                issue = find(m.group(1))
                if issue is None:
                    print(f"fake gh: no issue #{m.group(1)}", file=sys.stderr)
                    return 1
                return _emit(args, issue.get("comments", []))

    print(f"fake gh: unsupported {args}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
