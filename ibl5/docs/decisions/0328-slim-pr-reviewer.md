---
description: One read-only Opus seat reviews each post-plan PR once. It replaces the Phase 4 review fan-out, the second reviewer, the nit round and the Phase 6.5 fix round. The Phase 5.5 fidelity review and its remediation still run. An important finding or a degraded seat leaves the PR unarmed with one DM.
last_verified: 2026-12-27
---

# ADR-0328: One slim read-only PR reviewer

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** Owner

## Context

[ADR-0323](0323-ci-decides-merges.md) made every post-plan review advisory, but post-plan still ran all of it. Each run fanned out review agents A and D, a security audit and two verifiers (Phase 4), ran a plan-fidelity review (Phase 5.5), a nit round and a Phase 6.5 fix round, listed unplanned scope, and asked for a reason for each removed guard. A dormant second reviewer sat behind the fidelity verdicts. On 2026-12-06 an audit of 50 NOT READY verdicts found that the scope and paperwork holds caught no bugs, and the fan-out plus the fix rounds took most of each run's time.

## Decision

One read-only Opus seat, `pr-slim-reviewer`, reviews each PR once. `tools/postplan-harness/harness/slim_review.py` runs it. The seat reads the diff, the plan and the owner request. It answers two questions: does the PR do what was asked, and would anything in it break production?

- **Read-only.** The agent def and the `call_tooled` call both deny Bash, Write, Edit, NotebookEdit, Agent and Skill. The seat may Read, Grep and Glob. It never touches git.
- **Security audit as a checklist.** The seat prompt carries `SECURITY_CHECKLIST`: SQL binding, CSRF, authz and escaped output. A checklist hit counts as an important finding.
- **One comment.** The findings render into the existing sticky `<!-- pr-ready-verdict -->` comment. Important findings sit above the merge digest. Nits sit in a collapsed `<details>`. Every item is collapsed to one line and escaped, so the marker stays the last line.
- **One backlog issue.** Important findings go to one backlog issue through `_file_unfixed_findings`. Nits never reach it.
- **One hold, beside the verdict gate.** Every arm site goes through `_arm_open_pr`. It holds on an important finding or a degraded seat, and on a plan-fidelity verdict that is not READY or READY WITH NOTES (ADR-0323 addendum). A hold turns off auto-merge on a PR that was armed. On a later run it reads the audit-trail line `<!-- slim-review: v1 important=N degraded=0|1 -->` from the sticky. A commit pushed after the seat ran gets a delta review before any arm. A held run sends one DM, from the Phase 6.5 site.
- **A degraded seat fails closed.** A seat that errors, times out or returns output the parser cannot read leaves the PR unarmed with one DM and files no issue.
- **A sticky read error fails closed.** When `_slim_hold` cannot read the sticky on a later run, it holds.

Scope, paperwork and removed-guard reasons hold nothing. Arming conditions 2, 9, 20 and 21 are deleted. No surviving condition is renumbered.

Deleted: the nit round, the Phase 6.5 fix round, the unplanned-scope list, the removed-guards reason demand, the Phase 4 fan-out (`review.py`) with its tier and verifier tools, the reviewer-eval CLI and CI check, the second reviewer and its eval corpus. `reviewcache.py` and `reviewer_eval.py` stay, because the pre-fire record and the outcome log still import them. `pr-ready-phase6` stays, because `/pr-ready` uses it.

## Not yet removed

The Phase 5.5 plan-fidelity review still runs after the slim seat, with its remediation rounds, which commit and push. Its verdict still gates arming. `fidelity.py`, `fidelity_delta.py`, `fidelity_filefix.py` and `fidelity_evidence.py` stay until a follow-up removes the runner block and condition 12 together.

## Lineage

This ADR supersedes [ADR-0206](0206-must-preserve-removed-guards-hold.md) (removed-guards hold), [ADR-0231](0231-second-reviewer-clears-holds.md) (second reviewer clears holds) and [ADR-0247](0247-second-reviewer-eval-corpus.md) (second-reviewer eval corpus) as far as they describe post-plan behavior. Their text stays as written. This change tags the file paths it deletes as `(example)` in ADRs 0201, 0202, 0206, 0231, 0232, 0240, 0245 and 0247, so `bin/check-docs` finds no dead paths. It also adds a dated Addendum to ADR-0323. The plan gate `[MP]` and `bin/lib/deleted-guards` are unchanged.

## Consequences

- A post-plan run makes one slim review call in place of the Phase 4 fan-out. The Phase 5.5 review and its remediation rounds still add calls.
- A wrong important finding holds a PR until the owner arms it by hand. A missed bug merges on green CI, as under ADR-0323.
- The security audit is now four prompt lines read by the same seat, with no verifier behind it.

## Addendum 2026-12-07: the plan-fidelity review is removed

The Decision section above says the Phase 5.5 plan-fidelity review still runs after the slim seat, its verdict still gates arming, and `fidelity_delta.py`, `fidelity_filefix.py` and `fidelity_evidence.py` stay. The follow-up it names has landed. Post-plan no longer runs Phase 5.5 or its remediation rounds, and arming condition 12 is gone. `harness/fidelity.py` stays, cut down to the verdict parsing that other code still imports. The other three files are deleted. Post-plan now arms only when the slim seat ran on the head and does not hold the PR. The other hold conditions on the sticky are advisory. The Decision section also says `pr-ready-phase6` stays. That agent is now deleted too.

## Addendum 2026-12-08: an over-cap diff goes to a file the seat reads

The seat used to see only the first 40,000 bytes of a large diff, plus a note telling it to Read the changed files in the worktree. It never saw the removed lines or the hunks past the cut. Now `run()` in `tools/postplan-harness/harness/slim_review.py` writes the full diff to `pr.diff` in a fresh `slim-review-diff-` temp dir outside the worktree. It passes that dir to the seat with `--add-dir`. The prompt keeps the first 40,000 bytes inline and names the file, the line to start from, and a range of 800 lines per Read. The seat stays read-only and still has no Bash.

The file never reaches git. The dir is mode 0700 and the file 0600. Both sit outside the worktree, so `git status` cannot see them. A `finally` removes the dir after the seat returns, after a degraded seat, and after a usage-limit or expired-login error. A SIGKILL during the seat skips the `finally` and leaves the dir in the temp area, where it still cannot be committed or show as a dirty tree.

Two new paths fail closed and hold the PR with one DM. A diff over 250,000 bytes (`DIFF_FILE_CAP`) gets the degraded reason `diff over 250000 bytes` and no seat call. A failed write gets `diff file write failed: <error>`.

The ceiling assumes a 200,000-token context window for the seat model. The prompt takes up to about 35,000 tokens, the system prompt and tools about 15,000, and the reply and worktree Reads about 30,000. Another 30,000 stay free before auto-compaction. That leaves about 90,000 tokens for the file. Diffs run about 3.2 bytes per token and the Read tool's line numbers add about 15%, so 90,000 tokens hold about 250,000 bytes. In the last 150 commits on master, no diff fell between 200 KB and 400 KB, so any ceiling in that band holds the same 3 commits. A 250,000-byte diff takes about 9 Reads of 800 lines, inside the 60-turn and 2,400-second limits, which stay as they were.

The hold rule is unchanged. A PR over the ceiling used to get the cut note and could arm. It is now always held. That is the only new hold, and no PR that was held before can now arm. The seat reads the file because the prompt tells it to. No check proves it read every range.

## Addendum 2026-12-08: arm waits for /pr-review

A clean slim seat no longer arms the PR on its own. [ADR-0332](0332-arm-waits-for-pr-review.md) makes `_arm_open_pr` wait until /pr-review writes a trusted `pr-review-done` marker for the PR's current tree. The /pr-review runner then arms the PR. A marker with an unanchored important finding or a degraded review holds it, the same way an important slim finding does.

## Amendment (2026-12-09): the slim seat writes the merge digest

PR #4621 removed the fidelity reviewer, the digest's only producer, and every PR merged after it posted no `### Merge digest`. The slim seat now writes What changed, Why and Watch in its one Opus call, between `MERGE DIGEST:` and `END MERGE DIGEST`. The harness writes Touches from the reviewed diff and Machine-authored fixes from the local-gate and Phase 5.0 fixer records. `harness.slim_review.split_digest` lifts the block out before the unchanged verdict parse, so a missing or malformed digest prints `unavailable` rows and never changes the verdict, the hold or arming. The PR-body `## Merge digest` upsert runs before arming and only logs on failure.

## Addendum 2026-12-15: the required status enforces the slim hold

The required `All checks settled` status now enforces the slim hold. A PR whose sticky holds stays pending with a `REVIEW-HOLD:` description, so arming it by hand does not merge it. See [ADR-0332](0332-arm-waits-for-pr-review.md) addendum 2026-12-15. The only overrule is `gh pr merge --admin`. `--admin` skips every other required check too, so look at CI first. The owner declined an override label and a hook on `--admin` (2026-12-15).

## Addendum 2026-12-26: the seat loads no MCP connectors

The slim seat now passes `minimal_context`, so its session starts with `--strict-mcp-config` and `--disable-slash-commands`. Before this, every seat session could load 114 claude.ai connector tools, about 130k tokens in a 200k window, and it never called one. Of 394 eval sessions, 173 carried the connector definitions and 3 of those died with "Autocompact is thrashing". None of the other 221 did (a-jay85/IBL5-backlog#2714).

The seat's tools, prompt, verdict parsing and hold rules are unchanged. The scores below come from one full corpus run per side.

Reviewer eval after: reviewer-eval v=4285cc07717e c=9bb7ecc56b82 recall=2/15 false_alarms=0 clean_flagged=0/14 degraded=0

<!-- reviewer-eval-skip: the before run on master degraded from the backlog 2714 crash, so no valid before score exists -->

## Addendum 2026-12-26: Same inputs, one review

A later run of the same PR used to call the seat again even when nothing had changed. In 940 reviewed heads, 5 were reviewed in two runs, and 3 of those had identical anchors (a-jay85/IBL5-backlog#2239).

The harness now stores the seat's clean record in the per-slug state file. A later run skips the seat when the PR number, the reviewed tree, the diff ID, the own-change ID and the plan hash are all present and equal. The seat's source, its agent definition, the owner request and the jsb section must match too. Any mismatch, unreadable value or malformed entry runs the seat.

- A held or degraded review is never stored, so a re-run can still clear a false finding.
- A PR with no plan has an empty plan hash and is always reviewed again.
- The jsb proof hold is applied on every run, on top of a reused record.
- The PR title and body are not compared, because the harness rewrites the body between runs.
- A reused record names its source run in `reused_from`.

## Addendum 2026-12-26: malformed and stale merge digests

Most of a malformed digest block no longer reaches the verdict parse. `split_digest` drops the marker lines, the label lines and the paragraph under each label. Prose before the first label, or after a blank line that ends a label's paragraph, still reaches the parse, because nothing proves it is digest text. Such prose can hold the PR. It keeps every verdict line, list header and bullet, so a reply with two verdict lines still holds the PR.

Delta and rebase-overlap reviews discard the digest, so their prompt now tells the seat to skip it.

When the seat returns no usable digest, or the after-merge prose gate rejects it, the runner removes the block an earlier run left in the PR body. The block does not record its head, so a failed re-run on the same head removes that run's block too. The sticky comment says why the seat's digest is missing. When the prose gate rejects a usable digest, only the run log says so.
