---
description: Read-on-demand only (no auto-attach trigger). Explains why the harness arming check (tools/postplan-harness/harness/armable.py, formerly /post-plan Phase 6.5 condition (9)) may run below Opus (Haiku today). It is bounded hold-enumeration against a named trigger list, not open-ended diff-triage. Includes the tripwire for when to revisit. The always-loaded agent-tiering.md names this file in the Opus row, so it stays one Read away from every session.
last_verified: 2026-12-14
paths: ".claude/rules/agent-tiering-bounded-checklist.md"
---

Read-on-demand companion to `agent-tiering.md` § Tiers (Opus row, "open-ended diff-triage"). Nothing here auto-attaches, and nothing needs to: the always-loaded `agent-tiering.md` names this file directly in the Opus row, so the payload is one Read away from every session. The harness owns arming (`tools/postplan-harness/harness/armable.py`); the `/post-plan` skill never arms and carries no Phase 6.5. This file used to arrive via `agent-tiering-detail.md`, whose `.claude/skills/**/*.md` glob was removed 2026-09-17 on measured attach cost; the resident pointer is the reachability guarantee now, and `bin/check-rules-byte-budget` Check 4 enforces it.

## Bounded-checklist diff-triage (post-plan exception)

Condition (9) no longer exists. PR #4617 removed it from `evaluate` in `tools/postplan-harness/harness/armable.py`, and PR #4793 deleted its unused LLM call. This section records why that check ran below Opus. The same reasoning applies to any future bounded checklist.

The Opus row's "open-ended diff-triage" means: read a diff you have no checklist for, reason
from scratch about what could be wrong, and decide what matters. That stays Opus — the
failure mode is missing what you didn't know to look for (`feedback_sonnet_proving_negatives`, re-tested 2026-10-08 on Sonnet 5.5: INCONCLUSIVE).

**`/post-plan` Phase 6.5 condition (9) is not that.** It is *bounded* hold-enumeration: read
the realized diff plus the carried Phase-3 flags (`HAS_MIGRATION`, `GOLDEN_CHANGED`,
`COUNT_*`) and enumerate holds against a **named trigger list** — introduced or expanded
SQL / POST-form / auth-gated surfaces; destructive or FK-ordering migrations and
column-rename sweeps; new or redesigned user-visible UI/UX; any change whose blast radius
or reversibility you cannot bound. It is framed as enumerating holds, **never** as certifying safe, and it biases hard to HOLD on any doubt.

That asymmetry is what licenses a tier below Opus here (Haiku today). The harness stores the result in `llm_safety_holds` as an advisory note (ADR-0323). `_arm_open_pr` in `tools/postplan-harness/runner.py` arms on the slim review seat (ADR-0328) and never reads that note. So a run below Opus can only add a note that no PR waits on, or miss an item on a list it was handed. It cannot certify a diff safe, because it is never asked to. Open-ended triage has no such floor.

This is a **scope correction, not a capability argument**: bounded checklist enumeration was
never the diff-triage the Opus row meant. `/pr-review` and `/security-audit` do open-ended
triage and run on Sonnet 5.5 by deliberate def/frontmatter pin (`agent-tiering.md`
§ Sonnet 5.5 pins). Sanctioned pins, not exceptions this section carves out.

**Tripwire to revisit:** a *measured* miss where a shipped diff was unsafe for a reason
**not** on condition (9)'s trigger list (a listed trigger that a run simply failed to spot is
a prompt bug and leaves the tier alone). Raising the `safety-verdict` tier in `tools/postplan-harness/runner.py` from `haiku` to `opus` changes no arm or hold decision, because nothing in the arm path reads the verdict. A response to such a miss needs either a slim review seat change or a new ADR that makes the verdict hold the arm again.

