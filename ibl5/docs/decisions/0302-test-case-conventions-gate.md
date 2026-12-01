---
description: ADR-0302. A whole-tree CI gate, bin/check-test-case-conventions, flags unpaired begin_case/end_case, assertions outside a case, and cwd-dependent bare paths in bin/test-* harnesses
last_verified: 2026-12-01
---

# ADR-0302: Gate case wrappers and bare paths in bin/test-* harnesses

**Status:** Accepted
**Date:** 2026-12-01

## Context

Review of PR #2000 caught two mistakes in one harness case. The case had no `begin_case` or `end_case` wrapper, so a failing assertion never counted against it. Its assertions also used bare paths such as `.claude/skills/pr-ready/SKILL.md` (example), which resolve against the caller's cwd instead of the harness directory. Backlog issue 1611 asked for a gate so review stops finding this by hand.

A scan at plan time found the path class still live. Eleven cwd-dependent bare paths sat in three harnesses. One in `bin/test-check-plan` passed silently when the harness ran from another directory. The pairing class has no live instance. Seven `end_case` blocks in `bin/test-pr-cycle-tick` look unopened to a line grep, but a helper function opens each one. The pairing rule is preventive.

## Decision

`bin/check-test-case-conventions` scans every tracked `bin/test-*` file and applies four rules:

- **Pairing.** A file that defines both `begin_case` and `end_case` must pair them on a depth stack. A helper function that begins a case counts as the opener, and a helper that wraps a whole case nets to zero. Nesting is legal and names are never compared.
- **Assertion outside a case.** In the same files, `fail`, `h_fail`, `h_eq` or `h_contains` at depth 0 after the first case opened is a finding. A begin/end count alone passes a case with no wrapper at all, so this rule is the one that catches the PR #2000 shape.
- **Bare path.** In every file, a word that starts with `.claude/` or `bin/` is a finding when the script executes it, reads it with a common reader (`grep`, `cat`, `sed`, `source` and similar), or file-tests it. A `cd` covers only its own paren scope or function.
- **Opt-out.** A trailing `# case-ok: <reason>` comment exempts its statement. A marker with no reason exempts nothing and is reported.

The scanner is Python because the rules need quote, heredoc and function state across physical lines. A heredoc or quote that never closes exits 2, so a lexer desync turns CI red instead of hiding a file. CI runs the gate and its harness `bin/test-check-test-case-conventions` in the `static-guards` job of `.github/workflows/tests.yml`. The same PR fixes or opts out every hit, so master stays green.

Blind spots, accepted: assignments, `for` lists, commands outside the read list such as `cp` and `git`, double-quoted command substitutions, helpers that call helpers, and the cwd after a top-level `cd`.

## Alternatives Considered

- **Extend `bin/check-relative-path-used-after-cd`.** Rejected because that gate arms only after a repo-root `cd`, which is the opposite condition, and it has no notion of a test case.
- **Flag every bare path word.** Rejected because a plan-time prototype reported about 204 hits, mostly labels, temp-repo arguments, array items and case patterns. The narrow rule reports 14 and each is real.
- **A `--since` added-lines mode.** Rejected because a pairing defect is not line-local. A deleted `begin_case` leaves no added line to scan.
- **A begin/end count only.** Rejected because it passes the case 21 shape from PR #2000, which had neither call.

## Consequences

- Positive: a case with no wrapper, an unpaired wrapper, or a cwd-dependent path fails CI before review.
- Positive: the whole-tree scan needs no base ref, and a lexer failure is loud.
- Negative: one more Python gate among the `bin/check-*` scripts, and a lexer to maintain.
- Negative: the blind spots above pass, so a bare path passed through a variable is not caught.

## References

- `bin/check-test-case-conventions`
- `bin/test-check-test-case-conventions`
- `bin/check-relative-path-used-after-cd`
- `ibl5/docs/decisions/0270-relative-path-used-after-cd-gate.md`
