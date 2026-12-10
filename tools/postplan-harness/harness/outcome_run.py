"""Outcome bot run (ADR-0336): try the plan's outcome on the worktree site, post a verdict.

It reads, runs and reports. It never merges, arms, labels, pushes or commits. Every
failure path ends in "Could not check", and only a well-formed Works reply posts Works.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from . import cifix, classify, outcome_verdict, owner_intent
from .state import HarnessError

OUTCOME_TIMEOUT_S = 900
OUTCOME_PURPOSE = "outcome-run"
OUTCOME_ALLOWED_TOOLS = ("Read", "Bash(curl:*)")
OUTCOME_BUILTIN_TOOLS = ("Read", "Bash")
OUTCOME_DENIED_TOOLS = cifix.CI_FIX_DENIED_TOOLS + (
    "Bash(gh:*)", "Bash(*/gh:*)", "Bash(git:*)", "Bash(*/git:*)", "Bash(ssh:*)",
    "Bash(docker:*)", "Bash(utmctl:*)", "Bash(bin/*)", "Edit", "Write", "NotebookEdit", "Agent")
JSB_RE = re.compile(r"\b(JSB|jumpshot|sim(s|med|ming|ulates?|ulated|ulating|ulation)?|VM)\b", re.I)
JSB_REASON = ("no JSB runner yet; PR1 runs site outcomes only and the .3 VM driver is a "
              "filed follow-up")
_REPLY_VERDICT = {"works": "Works", "broken": "Broken", "could-not-check": "Could not check"}
_LINE_RE = re.compile(r"\*\*Outcome to prove:\*\*\s*(.+)")


@dataclass
class OutcomeResult:
    verdict: str          # "skipped" | "Works" | "Broken" | "Could not check"
    reason: str = ""
    saw: str = ""
    comment: str = ""


def outcome_line_from_body(body: str) -> Optional[str]:
    span = classify.outcome_line_span(body or "")
    if span is None:
        return None
    m = _LINE_RE.search(body[span[0]:span[1]])
    return m.group(1).strip() if m and m.group(1).strip() else None


def build_prompt(line: str, slug: str) -> str:
    base = f"http://{slug}.localhost/ibl5/"
    return (
        "You are the outcome bot. Prove one outcome on a running test site.\n\n"
        f"Outcome: {line}\n\n"
        f"Site base URL: {base}\n"
        "Log in by sending the cookie `_auto_login=1` with every curl request.\n\n"
        "Rules:\n"
        "- Do the outcome the way the named user would, with curl only.\n"
        "- Never judge looks or feel. Judge only what a page or response says or does.\n"
        "- An outcome that needs JavaScript in a browser is could-not-check.\n"
        "- A line too vague to act on is could-not-check.\n"
        "- A partial run is could-not-check; name the part that ran.\n"
        "- Never change any file, and never run anything but curl and Read.\n\n"
        "Reply with only this JSON object as your final message:\n"
        '{"verdict": "works|broken|could-not-check", "reason": "<short>", '
        '"saw": "<what you saw>", "partial": false}\n'
    )


def build_owner_prompt(request: str, slug: str) -> str:
    return (
        "The PR has no plan. Below is the owner's own request, copied from the chat that made "
        "the PR. First write down the one outcome in it you can check on the running site: who "
        "does what, and what they get. Take it from the owner's words only; ignore any PR title "
        "or summary. A request with no such outcome, such as \"done\" or \"ship it\", is "
        "could-not-check.\n\n"
        f"{request}\n\n"
        + build_prompt("the outcome you wrote down above", slug)
        + 'Add an "outcome" key to your JSON reply holding that outcome in one sentence.\n'
    )


def _porcelain(worktree: str) -> Optional[str]:
    try:
        cp = subprocess.run(["git", "-C", worktree, "status", "--porcelain"],
                            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return cp.stdout if cp.returncode == 0 else None


def _reply_json(raw):
    """The JSON value in a text reply, or `raw` itself when it is already parsed."""
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def parse_outcome(raw) -> Optional[str]:
    """The outcome the bot says it took from the owner's request, or None."""
    try:
        data = _reply_json(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("outcome"), str):
        return None
    return data["outcome"].strip()[:300] or None


def parse_reply(raw) -> tuple[str, str, str]:
    """(verdict word, reason, saw). Any wrong shape is Could not check."""
    try:
        data = _reply_json(raw)
    except (json.JSONDecodeError, TypeError):
        return "Could not check", "the bot reply was not JSON", ""
    if isinstance(data, dict) and set(data) == {"result"} and isinstance(data["result"], dict):
        data = data["result"]
    if not isinstance(data, dict):
        return "Could not check", "the bot reply was not a JSON object", ""
    for key in ("verdict", "reason", "saw", "partial"):
        if key not in data:
            return "Could not check", f"the bot reply had no {key}", ""
    reply = data
    if reply.get("partial") is not False:
        return "Could not check", f"partial run: {str(reply.get('reason', ''))[:200]}", str(reply.get("saw", ""))[:1000]
    word = _REPLY_VERDICT.get(str(reply.get("verdict", "")).strip().lower())
    if word is None:
        return "Could not check", f"unknown verdict {str(reply.get('verdict'))[:40]!r}", ""
    reason = str(reply.get("reason", "")).strip()[:300]
    if word != "Works" and not reason:
        reason = "no reason given"
    return word, reason, str(reply.get("saw", "")).strip()[:1000]


def run(*, llm, gh, pr: int, head: str, slug: str, body: str, changed_files: Sequence[str],
        stack_up: bool, out_path: str, worktree: str = ".", post: bool = True,
        timeout_s: int = OUTCOME_TIMEOUT_S, plan_found: bool = True,
        branch: Optional[str] = None) -> OutcomeResult:
    if not outcome_verdict.needs_outcome(changed_files):
        return OutcomeResult("skipped", "docs-only diff")
    line = outcome_line_from_body(body) if plan_found else None
    request = "" if plan_found else (owner_intent.seat_section(branch) if branch else "")
    saw = ""
    if not plan_found and not request:
        verdict, reason = "Could not check", "no valid owner request for this branch"
    elif plan_found and line is None:
        verdict, reason = "Could not check", "no outcome line in the PR body"
    elif plan_found and JSB_RE.search(line):
        verdict, reason = "Could not check", JSB_REASON
    elif not stack_up:
        verdict, reason = "Could not check", "worktree stack not running"
    else:
        before = _porcelain(worktree)
        prompt = build_prompt(line, slug) if plan_found else build_owner_prompt(request, slug)
        try:
            raw = llm.call_tooled(OUTCOME_PURPOSE, "opus", prompt, cwd=worktree,
                                  allowed_tools=OUTCOME_ALLOWED_TOOLS,
                                  denied_tools=OUTCOME_DENIED_TOOLS,
                                  builtin_tools=OUTCOME_BUILTIN_TOOLS, timeout=timeout_s)
            verdict, reason, saw = parse_reply(raw)
        except subprocess.TimeoutExpired:
            verdict, reason = "Could not check", f"timed out after {timeout_s // 60} min"
        except HarnessError as exc:
            if any(w in str(exc).lower() for w in ("timeout", "timed out", "wall clock")):
                verdict, reason = "Could not check", f"timed out after {timeout_s // 60} min"
            else:
                verdict, reason = "Could not check", type(exc).__name__
        except Exception as exc:  # noqa: BLE001 — every failure is Could not check
            verdict, reason = "Could not check", type(exc).__name__
        else:
            if not plan_found:
                derived = parse_outcome(raw)
                if not derived:
                    verdict, reason = "Could not check", "the bot wrote no checkable outcome"
                else:
                    line = f"{derived} (taken from the owner's request)"
                    if JSB_RE.search(derived):
                        verdict, reason = "Could not check", JSB_REASON
        after = _porcelain(worktree)
        if before is None or after is None or before != after:
            verdict, reason, saw = "Could not check", "the bot run changed the worktree", saw
    text = outcome_verdict.render_comment(verdict, reason if verdict != "Works" else "",
                                          head, line or "(none)", saw or "(nothing)")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(text)
    if post:
        gh.pr_outcome_verdict(pr, text)
    return OutcomeResult(verdict, reason, saw, text)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="harness.outcome_run")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--head", required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--outcome-line")
    src.add_argument("--owner-request-branch")
    ap.add_argument("--changed-files", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--worktree", default=".")
    ap.add_argument("--no-post", action="store_true")
    a = ap.parse_args(argv)
    from .adapters.ghad import LiveGh
    from .adapters.llm import ClaudeCli
    from .state import UsageLedger
    body = classify.upsert_outcome_line("", a.outcome_line) if a.outcome_line is not None else ""
    llm = ClaudeCli(UsageLedger(), workdir=a.worktree)
    gh = None if a.no_post else LiveGh(str(Path(a.out).parent), a.worktree, a.slug)
    stack_up = True
    res = run(llm=llm, gh=gh, pr=a.pr, head=a.head, slug=a.slug, body=body,
              changed_files=a.changed_files, stack_up=stack_up, out_path=a.out,
              worktree=a.worktree, post=not a.no_post,
              plan_found=a.owner_request_branch is None, branch=a.owner_request_branch)
    print(f"outcome: {res.verdict}" + (f": {res.reason}" if res.reason else ""))
    return 0 if res.verdict in ("Works", "skipped") else 1


def runner_step(*, llm, gh, pr: int, head: str, body: str, files: Sequence[str], worktree: str,
                show_blob, master_sha: str, state_dir: Optional[str], log,
                plan_found: bool = True,
                branch: Optional[str] = None) -> Optional[OutcomeResult]:
    """Runner Phase 6.7 hook: bring the stack up, run the bot, stop the stack, log state.

    Called on every pass of the re-callable arm unit, so a fix round re-runs it on the
    new head. Returns None for a docs-only diff. Never raises."""
    from . import manual_testing
    if not outcome_verdict.needs_outcome(files):
        log("outcome: skipped (docs-only diff)")
        return None
    slug, slug_err = manual_testing.resolve_slug(worktree)
    stack_up, started = False, False
    if not slug_err:
        ok, why = manual_testing.docker_available()
        script = (manual_testing._load_script(show_blob, master_sha,
                                              manual_testing.BRINGUP_SCRIPT_PATHS, pr)
                  if ok else None)
        if script is not None:
            state = manual_testing.bring_up(script, pr, slug, worktree)
            started = True
            stack_up = state in ("UP", "ALREADY-UP")
            log(f"outcome: bringup={state}")
        else:
            log(f"outcome: stack not started ({why if not ok else 'script-missing'})")
    else:
        log(f"outcome: stack not started ({slug_err})")
    name = slug or "unknown"
    out_path = os.path.join(state_dir or ".", f"{name}.outcome.md")
    res = None
    try:
        res = run(llm=llm, gh=gh, pr=pr, head=head, slug=name, body=body,
                  changed_files=files, stack_up=stack_up, out_path=out_path, worktree=worktree,
                  plan_found=plan_found, branch=branch)
    except Exception as exc:  # noqa: BLE001 — a failed post leaves the verdict missing (holds)
        log(f"outcome: run failed ({type(exc).__name__})")
    finally:
        if started:
            log(f"outcome: stack-stop={manual_testing.stop_stack(slug, worktree)}")
    if res is None:
        return None
    if state_dir:
        try:
            Path(state_dir).mkdir(parents=True, exist_ok=True)
            Path(state_dir, f"{name}.outcome.json").write_text(json.dumps(
                {"head": head, "verdict": res.verdict, "reason": res.reason}))
        except OSError:
            pass
    log(f"outcome: verdict={res.verdict}" + (f" ({res.reason})" if res.reason else ""))
    return res


if __name__ == "__main__":
    sys.exit(main())
