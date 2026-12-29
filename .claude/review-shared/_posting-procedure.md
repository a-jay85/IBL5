---
description: Shared posting procedure — re-check eligibility, the never-hand-write rule, dispositioning open threads, remediating trusted threads, and link format rules — used by /pr-review and /security-audit.
last_verified: 2026-12-28
---

# Review Posting Procedure (shared)

Source of truth for the posting mechanics that surround `post_review_findings`. Used by `/pr-review` Steps 6–7 and `/security-audit` Steps 6–7. Do not edit without updating both callers.

Each bash block here runs in its own shell. Run it from the repo root and write the real PR number in place of `<PR_NUMBER>`. The compiled harness does not run this procedure. It writes its findings into its sticky verdict comment (`compose_sticky` in `tools/postplan-harness/harness/fidelity.py`) and sources `bin/lib/post-review-findings.sh` only to read, answer and resolve review threads (`tools/postplan-harness/harness/adapters/ghad.py`).

## Re-check eligibility

Run this command directly (no agent needed):

```bash
gh pr view --json state --jq '.state'
```

If the result is not `"OPEN"`, do not post a comment. Tell the user the PR is no longer open.

## Never compose a review comment by hand

Every review artifact is emitted by `post_review_findings` or `post_review_summary` — never by a
freehand `gh pr comment`. The helper's envelope (`### Code review` / `### Security audit` heading,
`<details>` wrapper, `<!-- score: N -->` markers, `PRF_FOOTER`) is **machine-parsed downstream** by
`.claude/review-shared/scripts/4b-probe.sh` (matches `^#{1,6} +Code review` to set
`PHASE_4B_RAN`), by the dispositioning calls below, and by the `unresolved-findings-hold` gate.

A hand-written comment performs a real review whose artifact is invisible to all three: `/pr-ready`
reports "structured code review never ran" and recommends a redundant re-review, and the findings
can never be dispositioned. Observed on PRs #1956 and #2001. If neither helper call fits the
situation, stop and say so — do not improvise a comment.

`post_review_findings` renders the label itself: line 1 `<!-- label: X -->`, line 2 `<!-- score: N -->`, line 3 `<!-- agent: X -->` when the finding names an agent, then a bold `Important` / `Nit` / `Pre-existing` line with the bug class and other instances. Readers take score and agent from those header lines only. It sorts findings Important, Nit, Pre-existing and keeps at most `PRF_NIT_CAP` (5) nits. `/pr-review` Step 7 raises that cap when more than 5 nits score 80 or more. Pass `label`, `bug_class`, `other_instances` on each finding; a missing or unknown label posts as Important.

## Dispositioning open threads

A finding posted as an inline thread stays open until something replies *in-thread* and resolves it. Never use `gh pr comment` to announce that a finding is fixed or to close a thread — a top-level comment cannot associate with a review thread. To disposition a finding:

```bash
source bin/lib/post-review-findings.sh
list_open_review_findings "<PR_NUMBER>"                     # TSV: COMMENT_ID, score, path:line, excerpt
resolve_review_finding "<PR_NUMBER>" <COMMENT_ID> "Fixed in <sha> — <what changed>"
```

The same call applies when declining a finding — the body says why, and the thread still closes. A finding is dispositioned when it is fixed *or* explicitly declined; silence is not a disposition.

Open the reply for a fixed finding with `Fixed in <sha>`, and for a deferred one with `Deferred to a-jay85/IBL5-backlog#N`, then say what the change covers and what it leaves out. `prf_review_history` reads only those two openings, and a later review can roll up a repeat only by quoting that text. Open the reply for a declined finding with `Declined: <reason>`. Never give a declined finding either of the other openings, because nothing was fixed or deferred.

`post_review_findings` opens an inline thread only for an `important` finding on a diff line. It posts every `nit` and `pre-existing` finding in the one plain PR comment with its `path:line`, so those findings leave no thread for conversation resolution to block on. Post-plan Phase 4.5 and `bin/finding-class-scan` read review threads only, so neither one picks up a `/pr-review` nit posted in the plain comment.

Threads from older runs still carry their label. Threads whose first comment carries `<!-- label: nit -->` or `<!-- label: pre-existing -->` never hold condition (11) and are left open; do not resolve them to clear a hold, since there is none.

## Remediating trusted threads

A run that posts findings also inherits the threads already open on the PR. `list_trusted_open_threads "$PR_NUMBER"` lists the subset a run may act on: still open, still anchored to a live diff hunk, root comment authored by `a-jay85`, a GitHub `Bot`, or a `[bot]` login. Snapshot `prf_review_threads` ids before posting. Ids in the snapshot are pre-existing threads. The compiled harness opens no review thread for its own findings, so it has no same-run pass. Each candidate is fixed (commit, push, then `resolve_review_finding` with `Fixed in <sha> — <what changed>`) or declined (`resolve_review_finding` with `Declined: <reason>`). A decline with no reason leaves the thread open. Nit and pre-existing threads are candidates too. Their decline closes the thread only for a category in `WONT_FIX_CATEGORIES` (`wrong`, `intentional`, `already-fixed`, `not-worth-it`); any other category leaves it open. Threads outside the trusted subset are never touched; the Phase 6.5 unresolved-thread hold keeps them for a human. The runnable blocks live in `tools/postplan-harness/harness/thread_ingestion.py`.

The compiled harness's Phase 4.5 pass also lists outdated trusted threads (`list_trusted_open_threads "$PR_NUMBER" --include-outdated`) and fixes or declines at most 12 of them per run, oldest first, with `already-fixed` as the usual decline; the skill path keeps the live-hunk rule.

Each verdict line also carries a `category` for a DECLINE: `wrong`, `intentional`, `already-fixed` or `not-worth-it`. A FIX ignores it. Each resolved thread's outcome is appended to the main checkout's `tools/postplan-harness/out/state/review-outcomes.jsonl`. A deterministic sweep also logs findings that went outdated or were resolved without a reply. A logging failure never fails the run. Each event also records `origin`, which is `pre-existing` for every thread the harness handles now. `same-run` came from a pass that was removed. `bin/review-outcomes report` does not group by it yet. The event's `agent` is read from the `<!-- agent: X -->` marker on the thread's first comment. A comment without the marker logs `unknown`.

"Pre-existing" in this section means a thread posted before the current run. It is unrelated to the `Pre-existing` severity label.

## Link format rules

- Must use the full git SHA (from Step 2a's `headRefOid`)
- Format: `https://github.com/a-jay85/IBL5/blob/{FULL_SHA}/path/to/file#L{start}-L{end}`
- Provide at least 1 line of context before and after the line you are commenting about
- Do NOT use `$(git rev-parse HEAD)` or any bash interpolation in the body string — expand the SHA beforehand
