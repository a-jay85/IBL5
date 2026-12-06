"""The slim reviewer: one read-only Opus seat that reviews a PR once per post-plan run.

It answers two questions. Does the PR do what the owner asked, and would anything in it
break production? Important findings hold auto-merge. Nits never do.

Fail-closed: a seat error, a timeout or a reply the parser cannot read gives a degraded
record, and the runner leaves the PR unarmed. The seat never touches git.
"""
from __future__ import annotations

import re

from . import owner_intent

AGENT = "pr-slim-reviewer"
STAGE = "slim-review"
ALLOWED_TOOLS = ("Read", "Grep", "Glob")
DENIED_TOOLS = ("Bash", "Write", "Edit", "NotebookEdit", "Agent", "Skill")

# Same inline cap the second reviewer used (fidelity.REMEDIATION_DIFF_INLINE_CAP).
DIFF_INLINE_CAP = 40_000

SECURITY_CHECKLIST = (
    "SQL built without `?` placeholders and `bind_param` (SQL binding).",
    "A new POST or form endpoint without `CsrfGuard` validation (CSRF).",
    "A state-changing route without an auth or authz guard (authz).",
    "Output rendered without escaping (escaped output).",
)

HOLD_LINE_RE = re.compile(r"^<!-- slim-review: v1 important=(\d+) degraded=([01]) -->$", re.M)

_VERDICT_RE = re.compile(r"^VERDICT:\s*(READY|NOT READY)\s*$")
_HEADER_RE = re.compile(r"^(IMPORTANT|NITS):\s*(.*)$")


def hold_line(rec: dict) -> str:
    """The machine-readable audit-trail line the hold predicate reads back."""
    important = len(rec.get("important") or ())
    degraded = 1 if rec.get("degraded") else 0
    return f"<!-- slim-review: v1 important={important} degraded={degraded} -->"


def _fence(text: str) -> str:
    runs = re.findall(r"`+", text)
    return "`" * max(3, max((len(r) for r in runs), default=0) + 1)


def build_prompt(diff: str, plan_text: str, intent_section: str, pr_title: str,
                 pr_body: str, worktree: str, master_context: str = "") -> str:
    """PR title and body, owner request, plan, security checklist, and the fenced diff.

    `master_context` is master's change to the shared files after a rebase. Empty context
    leaves the prompt byte-identical.
    """
    cut = ""
    if len(diff.encode()) > DIFF_INLINE_CAP:
        diff = diff.encode()[:DIFF_INLINE_CAP].decode(errors="ignore")
        cut = (f"\n\nThe diff above was cut at {DIFF_INLINE_CAP} bytes. "
               f"Read files under `{worktree}` for the rest.")
    body_fence = _fence(pr_body or "")
    parts = [f"## PR\n\nTitle: {pr_title}\n\n{body_fence}text\n{pr_body or ''}\n{body_fence}"]
    if intent_section:
        parts.append(intent_section)
    if plan_text:
        plan_fence = _fence(plan_text)
        parts.append(f"## Plan\n\n{plan_fence}markdown\n{plan_text}\n{plan_fence}")
    parts.append("## Security checklist\n\nA hit on any line is an important finding.\n\n"
                 + "\n".join(f"- {item}" for item in SECURITY_CHECKLIST))
    if master_context:
        master_fence = _fence(master_context)
        parts.append("## Master changes pulled in by a rebase\n\nContext only: these lines are "
                     "already on master and are not part of this PR. Report a finding only on a "
                     "line the diff below adds, and only when it clashes with these changes.\n\n"
                     f"{master_fence}diff\n{master_context}\n{master_fence}")
    diff_fence = _fence(diff)
    parts.append(f"## Diff\n\nRead files under `{worktree}` for context.\n\n"
                 f"{diff_fence}diff\n{diff}\n{diff_fence}{cut}")
    return "\n\n".join(parts) + "\n"


def _degraded(reason: str) -> dict:
    return {"verdict": "NOT READY", "important": [], "nits": [], "degraded": reason}


def parse(stdout: str) -> dict:
    """Split the seat's reply into verdict, important and nits; degraded on any doubt."""
    text = (stdout or "").strip()
    if not text:
        return _degraded("empty reply")
    if text[0] in "{[":
        return _degraded("JSON envelope")
    verdicts: list[str] = []
    lists: dict[str, list[str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        vm = _VERDICT_RE.match(line)
        if vm:
            verdicts.append(vm.group(1))
            current = None
            continue
        hm = _HEADER_RE.match(line)
        if hm:
            name, rest = hm.group(1), hm.group(2).strip()
            if name in lists:
                return _degraded(f"duplicate {name} header")
            if rest and rest.lower() != "none":
                return _degraded(f"{name} header followed by prose")
            lists[name] = []
            current = None if rest else name
            continue
        if current and line.startswith("- "):
            item = " ".join(line[2:].split())
            if item:
                lists[current].append(item)
        elif current and line and not line.startswith("```"):
            # A continuation of the last bullet joins it on one line.
            if lists[current]:
                lists[current][-1] = " ".join((lists[current][-1] + " " + line).split())
            else:
                return _degraded(f"{current} header followed by prose")
    if len(verdicts) != 1:
        return _degraded("missing or duplicated VERDICT line")
    if "IMPORTANT" not in lists or "NITS" not in lists:
        return _degraded("missing IMPORTANT or NITS header")
    verdict, important = verdicts[0], lists["IMPORTANT"]
    if verdict == "NOT READY" and not important:
        return _degraded("NOT READY with no important findings")
    if verdict == "READY" and important:
        return _degraded("READY with important findings")
    return {"verdict": verdict, "important": important, "nits": lists["NITS"], "degraded": ""}


def run(llm, worktree, diff, plan, pr, pr_title, pr_body, branch, log,
        master_context: str = "") -> dict:
    """Run the seat once. Never touches git; returns a degraded record on any failure."""
    try:
        intent = owner_intent.seat_section(branch) if branch else ""
        prompt = build_prompt(diff or "", plan or "", intent, pr_title or "", pr_body or "",
                              worktree, master_context=master_context or "")
        reply = llm.call_tooled(STAGE, "opus", prompt, cwd=worktree, agent=AGENT,
                                allowed_tools=ALLOWED_TOOLS,
                                denied_tools=DENIED_TOOLS, advisor=False)
    except Exception as e:  # noqa: BLE001 - any seat failure is a degraded verdict
        reason = getattr(e, "kind", "") or type(e).__name__
        if log is not None:
            try:
                log(f"slim-review: seat failed on PR #{pr}: {reason}")
            except Exception:  # noqa: BLE001
                pass
        return _degraded(f"seat error: {reason}")
    return parse(reply if isinstance(reply, str) else "")


def dm_text(rec: dict, pr: int) -> str:
    url = f"https://github.com/a-jay85/IBL5/pull/{pr}"
    if rec.get("degraded"):
        return (f"slim review did not complete on PR #{pr} ({rec['degraded']}). "
                f"Auto-merge is not armed: {url}")
    n = len(rec.get("important") or ())
    return (f"slim review held PR #{pr}: {n} important finding(s). Auto-merge is not armed. "
            "Read the review comment, then arm GitHub auto-merge by hand if it is safe: "
            f"{url}")
