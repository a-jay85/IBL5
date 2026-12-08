---
description: Before adding a new hook, CI gate, workflow, or bin/ script, first ask whether an existing one can be extended; quarterly cull retires dead meta-tooling.
last_verified: 2026-12-06
paths:
  - "bin/**"
  - ".github/workflows/**"
  - ".claude/**"
---

# Meta-Tooling Bar

The meta-tooling surface — `bin/` scripts, CI workflows, hooks, always-loaded rules — keeps growing, and every gate is itself code that needs upkeep and can carry its own bugs. This rule caps growth two ways: an **extend-before-add bar** checked at creation time, and a **quarterly cull** that retires dead tooling. Recount the surface any time:

```bash
ls bin/ | wc -l                    # bin total
ls bin/ | grep -c '^test-'         # test-*
ls bin/ | grep -c '^check-'        # check-*
ls .github/workflows/*.yml | wc -l # workflows
ls ~/.claude/hooks/*.sh | wc -l    # hooks
ls .claude/rules/*.md | wc -l      # rules
```

## The extend-before-add bar

Before adding a new hook, CI gate, workflow, or `bin/` script, first ask whether an existing one can be extended; extend by default.

**Add-new only when ALL hold:**
- **No host to extend** — no existing hook/gate/workflow/script owns this surface, and bolting a branch onto one would strain its single responsibility.
- **Distinct trigger** — a genuinely different event/surface, not a variant foldable in as a flag.
- **Earns its upkeep** — the surface it guards is live and recurring; the gate pays back the maintenance (and its own future bugs) it will cost.
- **No cheaper alternative** — the same protection can't come from a doc note, an extended config, or an always-loaded rule doc, which carries ZERO `test-*`/gate overhead and is the cheap enforcement lever: prefer a rule over a hook when a documented norm plus review suffices.

## Quarterly cull

A recurring review that retires meta-tooling no longer earning its keep. **First due 2026-10-06; RE-ARMS +1 quarter after each run** — after each cull, bump the dated memory reminder's `⏰` +1 quarter.

The teeth are documented hand-run greps, not a maintained script (a `bin/cull-audit` (example) would itself violate the bar). Run these at each cull:

- **Orphaned `test-*`** — a `test-*` whose target no longer exists: list `bin/`'s `test-*`, derive each target, confirm it still exists.
- **Unreferenced gate** — a `check-*` referenced by no `.github/workflows/*.yml`: grep the workflows dir for each `check-*` name; zero hits ⇒ candidate.
- **Unwired `test-*`.** The target still exists, but no workflow ever runs it: `. bin/lib/workflow-wiring.sh; for t in bin/test-*; do wiring_match "$PWD" "$t" || echo "UNWIRED $t"; done`. Check each hit for an invoking wrapper (a wrapper counts as wired). Such a test passes locally forever and protects nothing, which is how `bin/test-plan-now` went unrun until 2026-07-28. Disposition: **wire it or retire it**. A test that self-skips off-platform may stay unwired only when every one of its cases needs that platform, so a Linux runner would buy nothing but a SKIP line. When some cases are portable, run those everywhere, print a loud `SKIP:` line for the rest, and wire it: `bin/test-automouse-single` runs cases 4 and 6 on Linux and skips its macOS run-loop cases. This check is the inverse of the trap below. It never mandates a new `test-*` and only asks whether an existing one runs.
- **Buggy gate/hook** — bugs recorded in memory: still earning its keep, or has its cost outgrown its value?
- **Dead rule / silent hook.** A rule superseded by another, or a hook that never fires: confirm against recent logs/PRs. No hook logs its denies, but the session transcripts record each one as a `hook error: [$HOME/.claude/hooks/<name>.sh]` tool result. Count denies per hook over the last 60 days (slow: the transcripts run to several GB, so allow a few minutes):

  ```bash
  find ~/.claude/projects -name '*.jsonl' -mtime -60 -print0 | xargs -0 command grep -h -o -E 'tool_result","content":"[A-Za-z]+:[A-Za-z]+ hook error: \[[^]]*\]' | command grep -o -E '[A-Za-z0-9_.-]+\.sh' | sort | uniq -c | sort -rn
  ```

  Only denies whose message carries the bracketed script path are attributable, and many hooks print none (a sample showed most denies unnamed). For a hook missing from the output or near 0, also grep the transcripts for a distinctive phrase from its deny message; if that finds nothing too, it is a retirement CANDIDATE. Headless sessions are not filtered out, because no transcript field marks them reliably (`entrypoint` is `sdk-cli` for interactive and headless runs alike).

Each hit is a **CANDIDATE**, judgment-gated — the cull PROPOSES retirements; a human confirms.

**Trap to avoid:** the bar caps gate/hook/workflow proliferation; `test-*` is the SYMPTOM (a quarter of `bin/` tests the rest), not the enemy — do NOT mandate "every new gate needs a matching `test-*`", because that ADDS the very thing being capped. Test coverage for a gate is a separate per-gate call, never a blanket requirement this rule imposes.

## Calibration

Surface the extend-before-add question only when the change ADDS a governance mechanism (hook, gate, workflow, `bin/` script); skip it for editing an existing one or for a plain rule-doc/prose change (zero-overhead).

**Headless:** no-op under headless/automouse — no human to weigh the extend-vs-add call; governs interactive tooling-authoring only.
