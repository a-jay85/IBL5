"""List the bug classes /pr-review tagged on one PR.

Usage: python3 -I bin/lib/repeat-bug-classes.py <PR number>

Prints one tab-separated line per class, most findings first:
  class, distinct review rounds that tagged it, findings, rounds with any tagged finding on the PR, stop|ok
"stop" means MIN_FINDINGS or more important findings of the class, on a PR whose tagged findings span
MIN_ROUNDS or more rounds. Counts only important findings posted by the current gh login. A round is the
number of own pr-review-done markers created before the finding. When GitHub cannot be read it prints
nothing, writes one stderr line and exits 0. Exit 2 is a usage error. Caller: bin/pr-fix-job-prompt.
"""
import collections
import json
import re
import subprocess
import sys

REPO = "a-jay85/IBL5"
MIN_FINDINGS = 3
MIN_ROUNDS = 3
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
LOGIN = re.compile(r"[A-Za-z0-9-]+")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
MARKER = re.compile(r"<!-- pr-review-done: v1 tree=[0-9a-f]{40} important=[0-9]+ unanchored=[0-9]+ "
                    r"degraded=[01](?: fp=[0-9a-f]{40})? -->")
# The footer the gh shim appends below a posted comment.
FOOTER = re.compile(r"<!-- claude-attribution --><sub>.*</sub>\s*")
HEADER = (r"<!-- label: important -->\n<!-- score: [^\n]* -->\n"
          r"(?:<!-- agent: [A-Za-z0-9_-]{1,32} -->\n)?"
          r"\*\*Important\*\*(?: \u00b7 bug class: `([^\n]*?)`(?= \u00b7 other instances: |\n|$))?")
INLINE = re.compile(HEADER)
LISTED = re.compile(r"^[0-9]+\. [^\n]* \u2014 " + HEADER, re.MULTILINE)
FILTER = ('.[] | {login: (.user.login // ""), reply: (.in_reply_to_id != null), '
          'at: .created_at, body: (.body // "")} | @json')


def gh(*args):
    return subprocess.run(["gh", "api", *args], capture_output=True, encoding="utf-8",
                          timeout=60, check=True).stdout


def fetch(path):
    out = gh("--paginate", "repos/%s/%s?per_page=100" % (REPO, path), "--jq", FILTER)
    return [json.loads(line) for line in out.split("\n") if line]


def is_marker(body):
    lines = [line for line in body.split("\n") if line.strip()]
    if lines and FOOTER.fullmatch(lines[-1]):
        lines.pop()
    return bool(lines) and MARKER.fullmatch(lines[-1]) is not None


def classes(pr):
    me = gh("user", "--jq", ".login").strip()
    if not LOGIN.fullmatch(me):
        raise ValueError("login")
    inline = [c for c in fetch("pulls/%s/comments" % pr) if c["login"] == me and not c["reply"]]
    issue = [c for c in fetch("issues/%s/comments" % pr) if c["login"] == me]
    for c in inline + issue:
        if not STAMP.fullmatch(c["at"]):
            raise ValueError("timestamp")
        c["body"] = c["body"].replace("\r", "")
    markers = [c["at"] for c in issue if is_marker(c["body"])]
    tags = []
    for c in inline:
        m = INLINE.match(c["body"])
        if m:
            tags.append((m.group(1), c["at"]))
    for c in issue:
        if c["body"].startswith("### Code review\n"):
            tags.extend((m.group(1), c["at"]) for m in LISTED.finditer(c["body"]))
    rounds, count, bad = collections.defaultdict(set), collections.Counter(), 0
    for slug, at in tags:
        if slug is None:
            continue
        if not SLUG.fullmatch(slug):
            bad += 1
            continue
        rounds[slug].add(sum(1 for t in markers if t < at))
        count[slug] += 1
    total = len(set().union(*rounds.values()))
    rows = []
    for slug in sorted(count, key=lambda s: (-count[s], s)):
        stop = count[slug] >= MIN_FINDINGS and total >= MIN_ROUNDS
        rows.append("%s\t%d\t%d\t%d\t%s" % (slug, len(rounds[slug]), count[slug], total, "stop" if stop else "ok"))
    return rows, bad


def main():
    if len(sys.argv) != 2 or not re.fullmatch(r"[0-9]+", sys.argv[1]):
        print("usage: repeat-bug-classes.py <PR number>", file=sys.stderr)
        return 2
    pr = sys.argv[1]
    try:
        rows, bad = classes(pr)
    except Exception as err:
        print("repeat-bug-classes: could not read the review classes on PR #%s (%s). No stop rule added."
              % (pr, type(err).__name__), file=sys.stderr)
        return 0
    if bad:
        print("repeat-bug-classes: dropped %d unreadable bug class tag(s) on PR #%s." % (bad, pr), file=sys.stderr)
    for row in rows:
        print(row)
    return 0


sys.exit(main())
