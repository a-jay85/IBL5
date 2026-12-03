---
name: plan-prompt
description: "Draft a /plan prompt distilled from the current conversation — ground-truth pointers, already-measured evidence, scope, constraints, verification, and the Step-3 architect tier — then, unless the Step-1.5 size triage says the work clears the ad-hoc bar, fire it as a detached headless Sonnet 5.5 run via bin/plan-now. Use after a design discussion when the planning run should be offloaded off the expensive session."
last_verified: 2026-12-02
---

# Draft a `/plan` handoff prompt and fire it headless

Compose a prompt that a **fresh Sonnet session** runs as `/plan`, carrying everything
this conversation figured out — then hand it to `bin/plan-now`, which runs it in a
detached headless Sonnet 5.5 session (Step 5). The clipboard copy stays, as the
fallback for running it by hand.

**Why this exists.** A `/plan` run costs mostly orchestration, not design: the design
happens in one `plan-architect` sub-agent spawn (`.claude/rules/agent-tiering.md`
§ Tiers). A Sonnet orchestrator driving an Opus architect costs far less than an Opus
orchestrator doing the same, and a fresh session survives a mid-plan network failure
that would otherwise cost this whole context. The handoff prompt is the only thing
carrying design context across that boundary — everything the prompt omits, Sonnet
either re-derives (expensive) or gets wrong.

## Step 0 — Draft from this conversation only

**Spawn no agents. Re-read no source files. Run no scans.** The skill exists to
*offload* context, so growing this one defeats it.

If a fact isn't already established here, do not resolve it now — emit it as a
**Read first** pointer for Sonnet to resolve, or as an open question outside the
block. "Sonnet, go read `X`" is cheap; Opus reading `X` right now is the exact cost
this skill removes.

## Step 1 — Decide what to plan

The user's invocation text is quoted once below, between the `<user_request>` markers; these instructions call it **the request**. It has three shapes:

<user_request>
$ARGUMENTS
</user_request>

| Argument | Meaning |
|---|---|
| *(empty)* — the common case | Plan the thing this conversation converged on. If the conversation covered several things, pick the one most recently discussed and say which you picked outside the block. |
| A selector — `items 1-3`, `just the migration part` | Narrow to that slice; state what you dropped as out-of-scope. |
| A fresh description | Plan that, using this conversation only as background. |

## Step 1.5 — Size triage: does this even want a `/plan`?

Firing spends a full `/plan` run and an implementation run behind it. Work that clears
the ad-hoc bar needs neither. Make the call **before** composing — Step 3 is where the
tokens go.

`.claude/rules/work-triage.md` is always loaded and already owns this decision: apply
§ The ad-hoc bar and § Ad-hoc safety mirror as written — downgrade only when every
clause of the bar holds, never when a mirror trigger fires. Four things are specific to
triaging from *here*:

- **You cannot resolve the empirical unknowns.** Step 0 forbids scans and re-reads, so
  the bar's "resolve empirical unknowns first" inverts: an unknown that would change the
  design (how many call sites? does the pattern generalize?) is itself a
  **not-ad-hoc** verdict. Never go measure now in order to reach an ad-hoc answer.
- **Triage runs before Step 2, so make the PR-count call here** — a multi-PR split is a
  not-ad-hoc signal in its own right.
- **Borderline is not ad-hoc.** An over-planned small change costs one `/plan` run; an
  under-planned large one ships a wrong PR through a pipeline with no human in it.
- **The bar's verification clause binds harder here** — one obvious check, not a matrix
  worth designing, because nobody reviews the result before it ships.

**On an ad-hoc verdict: stop here.** Do not compose a block, do not fire, do not start
implementing. Say what the work is, that it clears the bar, and which clause carried the
call. Execution still routes per `work-triage.md` § Execution routing. A `sonnet-5-5`
delegate, not inline on this session. The verdict retracts the `/plan` run, never the
offload; offloading is why you invoked this skill.

## Step 2 — Split by PR before composing

**One plan = one PR** (`.claude/skills/plan/SKILL.md`). If the work spans multiple
PRs, emit **one prompt block per PR**. Do not hand Sonnet a bundle and expect Step 2.5
to untangle it — you already know the split; encode it.

**Every block bases on `master`. De-stacking is the default, not the exception.**
Step 5 fires every block you emit, in one invocation, so a block whose base branch does
not exist yet is unfireable — and an unfireable block is a to-do handed to the user.
Before writing `--base <sibling>` into any block's Sequencing section, run this
discriminator:

| What you see | A dependency? | What to do |
|---|---|---|
| Two blocks edit the **same file** | **No** — that is a rebase | Base both on `master`. In each block name the *region* it touches, say a sibling is in flight on that file, anchor every edit on surrounding **text, never a line number** (the sibling shifts them), and say plainly: do not re-implement the sibling's work, do not depend on it, do not name its branch. |
| Block N wants to **reuse a pattern** block N-1 introduces | **No** | Block N-1 is itself copying that pattern from somewhere. Point block N at *that* source on `master` with a `path:line` pointer, so it never needs the sibling. |
| Block N's code **calls a symbol** block N-1 creates, with no `master`-side equivalent | **Yes** — and the split is wrong | Do not emit two blocks. Re-cut the boundary so each half stands alone on `master`, or fold both into one block. |

The first two rows are the common case; the third is rare. The observed failure was
reading a shared-file overlap as a dependency and holding block 2 for a human to fire
later. "Dependency order" is not a licence to stack — a genuine dependency means the
split is not finished.

## Step 3 — Compose each block

The block opens with `/plan <one-sentence task statement>` and then carries the
sections below. Include a section only when it has real content — an empty heading is
padding. The block is written to a file, not printed (Step 5), so it needs no
enclosing fence; add one (` ```markdown `, four backticks if the body itself contains
fences) only in the draft-only case where you do print it.

1. **`## Exploration pointers`** — explicit `path:line` pointers — repo files, ADRs,
   backlog entries, prior `~/claude-plans/*.md` — each with the *one load-bearing fact*
   it establishes. Cite at whatever precision this conversation already established
   (Step 0) — a bare path is fine; do not open files now to sharpen a pointer into a
   `path:line`. This is the load-bearing section: it is what lets a cheap orchestrator
   reach the same understanding this conversation did. When a fresh `/plan` session sees
   this section in the prompt you draft, it treats the pointers as trusted. Cheap
   confirmation only, no re-exploration (`.claude/skills/plan/SKILL.md` § Step 2 trusted-context
   detection). Emit the heading **verbatim**: that exact string is the detection trigger.

2. **`## Resolved design decisions`** — the conclusions this conversation produced:
   counts, `path:line` anchors, traced call paths, ruled-out hypotheses. Include the
   **anti-patterns** explicitly ("do not 'fix' the auth attribution — it's intentional";
   "ignore the stale InnoDB `table_rows` estimate"). Anything omitted here gets re-derived or re-litigated.
   This section alone does **not** trip `/plan`'s trusted-
   context detection — item 1's heading is the trigger — but `/plan` transcribes it into
   the context artifact it seeds, so its contents bind the plan as fixed constraints.

3. **Scope** — numbered parts, plus an explicit **out of scope** list.

4. **Hard constraints** — ADR references, invariants and orderings to preserve, PII
   boundaries, `auto_merge: false` only when a `/plan` Step 4 gate 14 trigger (a) to (g) applies, whether
   a resolved GitHub Issue should be closed in this PR (via a `## Backlog issues` section in the
   plan, which post-plan turns into `Closes a-jay85/IBL5-backlog#N` in the PR body).

5. **Blocking questions to resolve inside the plan** — unknowns that *change the
   design*. Mark them "resolve inside the plan"; don't leave them implicit and don't
   burn this session resolving them.

6. **Verification** — what the plan's matrix must actually run and prove, not just
   "add tests".

7. **Step 3 architect tier** — see Step 4 below. State it as a directive:
   `Step 3 MUST route to plan-architect-xhigh`.

8. **Sequencing** — intended branch slug, base branch, rebase expectation, and any
   peer session that owns the same files (the SessionStart hook already told you).
   Naming the slug makes `~/claude-plans/<slug>.md` predictable for the later
   `/post-plan`.

Facts that may move by the time Sonnet runs (next migration number, current `master`
tip) — tell it to **resolve at plan time**, don't hardcode.

## Step 4 — Name the architect tier

The tier directive is the highest-leverage line in the prompt: it is the mechanism by
which a Sonnet orchestrator still gets Opus-grade design. Abbreviated below;
`.claude/rules/agent-tiering.md` § Tiers is authoritative — read it when the call
isn't obvious:

- The tier is an Opus judgment. `bin/plan-tier-hint` makes it with the Fable
  test from `.claude/rules/agent-tiering-fable.md`: is Opus likely to get this
  plan wrong, and would a wrong plan be expensive? A security surface, a trust
  boundary, a destructive migration, or a change to what a gate rejects is a
  thing to weigh. So are the mitigations the task carries (`auto_merge: false`,
  a fail-closed hard constraint, characterization pins, a design the brief already resolves). When both halves hold
  → **`plan-architect-xhigh`**.
- explicit recipe **plus** a named existing pattern to copy →
  **`plan-architect-sonnet`**
- otherwise → **`plan-architect`**

Write the tier directive, then let the hint check it. Step 5 item 1 runs
`bin/plan-tier-hint` on the written block file with `--brief`, the way `bin/plan-now`
will. The hint drops every `MUST route to` and `plan-architect` line before the judge
reads the brief, so your directive cannot sway it. When the returned tier differs from
your call, change the directive to match the hint. You may keep `plan-architect`
over an `xhigh` hint and pass --tier-ok with the reason. You may keep
`plan-architect-xhigh` over a lower hint only when the owner approved Fable in chat;
cite that approval in --tier-ok. `bin/plan-now`
cross-checks the declared tier against this hint and exits 4 on a mismatch involving xhigh.
The hint is one open Opus 5.5 judge call with no trigger list. When its reason starts with
judge-failsafe:, the judge failed and the hint printed default. Keep `plan-architect`
unless the owner approves Fable.

Also pick the orchestrator model — a single item → **Sonnet**; several items decomposed
in one pass → **Opus** (`agent-tiering.md` § `/plan` orchestrator model) — and pass
`--model opus` at Step 5 when the answer is Opus. **Report it only when it is Opus**
(Step 5.3): Sonnet is this skill's default, so naming it tells the user nothing.

## Step 4.5 — Pre-resolve the user-facing forks (gate)

The run this skill fires has **no human in it**, so `/plan` Step 3.5 — which surfaces
each `needs-user-input` fork with `AskUserQuestion` — has nobody to ask. That
resolution has to happen *here*, where a human is present.

Re-read the block you just composed and ask: does anything in it turn on a
**preference the codebase cannot reveal** — which of two UXes, how aggressive a
default, whether a behavior change is acceptable? If yes, **ask it now** with
`AskUserQuestion` (2–4 options, your recommendation first) and bake the answer into
the block as a hard constraint (section 4), not as an open question.

Keep the distinction sharp:

| Fork | Where it goes |
|---|---|
| The architect can settle it by reading the code | Block section 5 — "resolve inside the plan" |
| Only the user can settle it | **Ask now**, then block section 4 as a fixed constraint |

Do not ask conventional or irreducible forks (`/plan` Step 3.5 rule) — asking about
things with an obvious answer is the failure mode on the other side.

`bin/plan-now` appends a coda telling the run to never ask, and to record + hold
(`auto_merge: false`, gate 14g) any fork that survives anyway. That coda is the backstop.
Resolve forks here instead: a fork you could have resolved here costs a held PR. And a fork you *did*
resolve, but with low confidence, means you have not finished this step. Reopen it
with `AskUserQuestion` now, while the human is still in the room to answer.

## Step 5 — Fire, then report

**Do not print the block in the conversation.** It exists to reach a headless Sonnet
session, and a long printed artifact reads as if the fire happened when it did not.
The block goes to a file and to `bin/plan-now`; the conversation gets the report in
step 3.

1. Write each block to its own temp file:

   ```bash
   f=$(mktemp -t plan-prompt); : > "$f"   # write the block into "$f" first
   bin/plan-tier-hint --explain --brief "$f" \
       --desc "$(grep -m1 '^/plan' "$f")"  # Step 4 check; add --signals implement for --implement
   pbcopy < "$f"
   ```

   Use `mktemp`, not a fixed `/tmp` name — several sessions run this repo at once.
   Keep the `pbcopy` even though step 2 fires the run: if the fire fails, the block
   is still on the clipboard and you have degraded to the old manual paste, not lost
   the draft.
   With multiple blocks the clipboard holds only one, and nothing is special about
   block 1 — step 2 consumes the temp files, not the clipboard. So the clipboard
   belongs to whichever block **failed** to fire: copy that one after step 2, and say
   which it is. If every block fired, the clipboard is irrelevant.
2. Fire it — the file from step 1 is the argument:

   ```bash
   bin/plan-now --kick "$f"             # default: queue for automouse and start its run at once
   bin/plan-now --implement "$f"        # write the plan but leave it unqueued for review
   bin/plan-now --kick --model opus "$f"  # when Step 4 said the ORCHESTRATOR wants Opus
   ```

   Only this skill passes `--kick`, so its plan starts implementing as soon as it queues unless a kick guard skips it. Automated callers such as `/reset-ready`, `/burndown` and the parity loop must not pass it. JSB parity port plans still kick by slug name without the flag. A `--kick` plan starts even while another automouse runner is live. Each run claims a plan through its own lock, so two runs never take the same plan. Each `--kick` plan queues ahead of every waiting plan, so the last block to finish planning runs first among the waiting ones.

   This runs `/plan` in a **detached headless Sonnet 5.5 session** (launchd; it
   survives closing Claude Code), then runs `bin/check-plan` on the produced plan and
   logs the verdict. Report the log path it prints; don't poll it.

   **Default disposition is `--queue`.** It matches `/plan`'s own default. The fired
   run goes design → plan → implementation → PR without a human in the loop, so the
   block you just composed is the last human-authored input to a shipped PR. The gate
   belongs to `bin/plan-now` itself: it queues only when the run **exits clean** *and*
   the plan is **identified by its `PLAN_FILE:` line** *and* **`bin/check-plan`
   passes**. A degraded run lands on disk for a human instead.

   Pass `--implement` only when the user asked, in this conversation, to read the plan
   before it implements. Nothing about the work itself selects it. The Step 4 tier
   triggers route the architect and have no bearing on disposition. Everything else
   queues safely because `/post-plan` always opens the PR, Phase 6.5's arming
   conditions only ever *hold*, and a `feat:` title stays held by the commit-type floor
   and the `human-signoff` required check regardless. A wrong queue call costs a PR you
   read at review time.

   Because the plan will be *executed*, not skimmed: Step 4.5's fork pre-resolution and
   the Step-3 tier directive are what stand between this block and a wrong PR.

   **With multiple blocks, fire every one of them in this same invocation** — one
   `bin/plan-now` call per block, back to back. Step 2 already guaranteed every block
   bases on `master`, so none of them waits on a branch that does not exist:

   ```bash
   for f in "$f1" "$f2" "$f3"; do bin/plan-now --kick "$f"; done
   ```

   No spacing between the calls is needed: each `bin/plan-now` launchd label carries
   its own process's PID, so same-second fires cannot collide. Then confirm the count
   (one live label per block) and report the log path each call printed:

   ```bash
   launchctl list | grep -c 'com\.ibl5\.plan-now-'
   ```

   **Never end a multi-block draft with something for the user to do later.** "Write
   block 2 out and fire it once block 1's PR merges" is a to-do handed to a human, and
   a to-do is a thing to forget — this is a standing user constraint, not a preference.
   Every block you emit is fired now, or it is not emitted at all. If a block truly
   cannot fire yet, that is Step 2's third row: the split was wrong, so go re-cut it
   instead of deferring it.

   Skip the fire (draft only) when the user asked for the prompt itself, or when
   Step 4.5 left a fork you could not resolve. Say which happened — and only in the
   first case print the block, since there the prompt *is* the deliverable.
3. **Report — unique information only.** The user built this pipeline and reads every
   report. Mechanism they already know carries zero information, so emitting it is pure
   output cost. When the run fired, emit these, and nothing else:

   - **The log path and launchd label, pasted from `bin/plan-now`'s own stdout — never
     composed.** If that output is not in front of you, you have not fired it: say so
     plainly and fire it. A path you wrote instead of read is a fabricated one, and it
     reads exactly like a real report.
   - **Where the plan lands** — `~/claude-plans/<slug>.md`.
   - **Judgment calls you made for the user** — scope picked, split chosen, a gap you
     caught and folded into the block, a fork you resolved at Step 4.5. This is the
     part only this run can tell them.
   - **Non-defaults, and only non-defaults.** Architect tier: name it **only when
     `plan-architect-xhigh`**. Orchestrator: name it **only when Opus**. Disposition:
     name it **only when `--implement`**, and then only because it means the plan is
     waiting on them to read it.

   Report only what differs from the default path. The user designed this pipeline,
   so a sentence that is true on every run tells them nothing. When there is nothing
   for the user to do, say that in one line and stop.

Then stop. The plan is being written in another process; do not wait on it, tail its
log on a loop, or start implementing. The user picks it up from
`~/claude-plans/<slug>.md` when the run finishes.

If a network failure kills the architect mid-run, **re-spawn the same tier**. `/plan`
Step 3 already delivers the plan section-by-section with each section appended to disk
before the next turn, so a stall costs one section, not the plan — the prompt doesn't
need to ask for piecewise delivery, and a stall is never a reason to downgrade the tier.

When the finish DM says `RESULT failed` and prints a `resume:` line, run that line
(`bin/plan-now --resume <TS>`) instead of re-firing the prompt. It continues the same
claude session under a new launchd job, inherits the run's model and disposition,
skips the dup and tier gates, and still queues only when the resumed run exits clean
and passes `bin/check-plan` plus `bin/check-plan-staleness`. It refuses when the run
is still loaded or when its log ends in anything other than a failed verdict.
