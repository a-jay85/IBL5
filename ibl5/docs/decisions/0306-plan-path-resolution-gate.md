---
description: Whole-corpus gate bin/check-plan-path-resolution with three rules (branch-path, unset-plan-var, placeholder-fallback) for plan paths in skill files and automouse prompts.
last_verified: 2026-12-01
---

# ADR-0306: Plan path resolution gate

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** Repo owner (backlog#1635)

## Context

Six review threads on PR 3382 found the same defect in skill files and automouse prompts. Code built a plan path from the branch name, read `$PLAN_PATH` or `$PLAN_FILE` in a bash block that never set it, or fell back to a `<placeholder>` that became the path when nobody substituted it. Each skill fence and each prompt fence runs in a fresh shell, so a variable set in an earlier block is empty. In `bin/automouse/prompt-impl` that put the wt-fail sentinel at `queue/.wt-fail`. A branch name with a slash also nests the path.

## Decision

Add `bin/check-plan-path-resolution`, a gate that scans the whole skill and prompt corpus with no diff mode. It has three rules: `branch-path`, `unset-plan-var` and `placeholder-fallback`. A line opts out with `plan-path-ok: <reason of 15 or more characters>`. The harness `bin/test-check-plan-path-resolution` holds the six PR 3382 occurrences as fixtures. Both run in the `static-guards` job of `.github/workflows/tests.yml`.

The placeholder rule fires only on the `${<plan var>:-<...>}` form. Plain `PLAN_FILE="<...>"` lines in the prompts are deliberate templates that the agent fills in. The unset rule covers `PLAN_PATH`, `PLAN_FILE` and `PLAN` in bash, sh, shell and zsh fences, plus inline prose commands that hold whitespace. The fix for every hit calls `resolve_plan_file` from `bin/lib/plan-resolve.sh` under `bash -c`, or re-derives the variable inside the fence.

## Alternatives Considered

- **Extend `bin/check-exit-code-handling`.** Rejected because that gate reads only added lines in `--since` mode, and this one needs the whole fence and the whole file to see an assignment.
- **A wide placeholder rule.** Rejected because it would rewrite 16 deliberate template lines in the two prompts for no observed defect.
- **Persist `PLAN_PATH` to a state file.** Rejected because a queue lookup re-derives it in one call, and a state file adds a write, a read and a cleanup to every run.
- **A `no-adr:` marker and no gate.** Rejected because a rule doc already existed for plan paths and the defect recurred.

## Consequences

- Positive: a guessed or unset plan path fails CI with the file and line.
- Positive: the escape marker keeps its reason on the flagged line.
- Negative: the matcher reads text. A plan variable set through `eval` or a sourced file looks unset and needs the escape marker.
- Negative: the unset rule covers three variable names. Another name for the plan path passes unchecked.

## References

- `bin/check-plan-path-resolution`
- `bin/test-check-plan-path-resolution`
- `bin/check-exit-code-handling`
- `bin/lib/plan-resolve.sh`
- `.github/workflows/tests.yml`
- `ibl5/docs/decisions/0189-plans-dir-single-resolver.md`
- `ibl5/docs/decisions/0258-exit-code-handling-gate.md`
