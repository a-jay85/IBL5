---
description: One sourced helper, bin/lib/workflow-wiring.sh, decides whether a workflow runs a repo script, and bin/check-workflow-wiring-match rejects a fixed-string or slash-class grep over the workflows.
last_verified: 2026-12-06
---

# ADR-0324: Workflow wiring match gate

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** Repo owner (backlog#1657)

## Context

Three `bin/` scripts asked the same question, "does a workflow run this script?", and each had its own matcher. PR #3374 drew two review threads on that question. Gate [AB] in `bin/check-plan` was fixed in place to a whole-token match. Gate [G] in the same file still used a fixed-string grep, so `bin/check-boxscore-schedule` counted as wired because the workflows run `ibl5/bin/check-boxscore-schedule-run`. The coverage check in `bin/run-shell-harnesses --check-coverage` listed `/` in its left boundary class, so `./bin/x` and `$GITHUB_WORKSPACE/bin/x` read as unwired, and it left the dot in a path unescaped.

## Decision

`bin/lib/workflow-wiring.sh` holds the one matcher. `wiring_match` accepts a script path as a whole token with no prefix, a `./` or `../` prefix, or a prefix ending in a variable (`$GITHUB_WORKSPACE/`, `"$VAR"/`, `${{ github.workspace }}/`). A longer name or a plain directory prefix such as `ibl5/` does not count. `wiring_match_matrix_token` adds gate [G]'s `ibl5/` fallback, which fires only when no root file has the name. Gates [AB] and [G] and the coverage check call the helper.

`bin/check-workflow-wiring-match` scans every text file under `bin/` for a line that greps the workflows with `-F` or with a bracket class that lists `/`. A line can opt out with `# wiring-match-ok: <reason>`. Its `--self-test` mode holds the fixtures for the helper and the scanner. The `static-guards` job in `.github/workflows/tests.yml` runs both modes in one step.

## Alternatives Considered

- Copy gate [AB]'s any-prefix regex into the other two callers. Rejected because that regex lets `ibl5/bin/x` (example) wire a root `bin/x` (example).
- Add a separate harness for the scanner. Rejected because `.claude/rules/meta-tooling-bar.md` asks to extend before adding, and `--self-test` runs in the same CI step.
- Parse shell instead of scanning lines. Rejected because a per-line regex catches every occurrence in the issue.

## Consequences

- Positive: one place decides wiring, so the three callers cannot drift again.
- Positive: gate [G] now flags `bin/check-boxscore-schedule`, which no workflow runs.
- Negative: gate [AB] stops counting `ibl5/bin/x` (example) as wiring `bin/x` (example), so a plan that relied on it fails [AB].
- Negative: the scanner reads one physical line at a time, so a grep split across backslash continuations escapes it.
- Negative: the scanner only sees a grep that spells `.github/workflows` or a `GH_WF` variable on the same line. A grep through another variable name, such as `"$WORKFLOW"`, escapes it. Widening the target to `WORKFLOW` names flagged 18 lines, and every one checks workflow content.

## References

- `bin/lib/workflow-wiring.sh`
- `bin/check-workflow-wiring-match`
- `bin/check-plan`
- `bin/run-shell-harnesses`
- `bin/test-check-plan`
- `.github/workflows/tests.yml`
