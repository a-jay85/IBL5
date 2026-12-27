---
description: ADR-0188. Ban env.* and string-typed inputs.* expressions inside workflow run bodies, and every expression in a pull_request_target workflow's run bodies, enforced by bin/check-workflow-run-interpolation in Static guards.
last_verified: 2026-12-27
---

# ADR-0188: Ban env and string-input expressions inside workflow run: bodies

**Status:** Accepted
**Date:** 2026-10-08

## Context

GitHub Actions expands `${{ }}` into a `run:` script's text before the shell parses it, so any value with shell metacharacters becomes code. Backlog#1387 flagged one such site in an open PR. Master carried the same pattern at 7 sites in `.github/workflows/e2e-tests.yml`, all `${{ env.VRCTX_* }}` values derived from `workflow_call` inputs. The repo already follows the safe form in `.github/workflows/vr-refresh.yml` ("Select PRs to refresh": `env: INPUT_PR: ${{ inputs.pr }}` then `"$INPUT_PR"`). Nothing enforced it. Actionlint has no rule for `env.` or `inputs.` interpolation, so a regression would merge silently.

## Decision

`bin/check-workflow-run-interpolation` runs in the unconditional `Static guards` job of `.github/workflows/tests.yml`. It fails any `${{ }}` inside a `run:` body that references `env.<NAME>` or an `inputs.<NAME>` not declared `type: boolean` or `type: number` in the same file. Values reach the shell through a step- or job-level `env:` entry and a quoted `"$NAME"` reference. `bin/test-check-workflow-run-interpolation` pins the rule's boundaries.

## Alternatives Considered

- **Extend `bin/lint-workflows`.** Rejected because it needs Go-built actionlint plus shellcheck and runs only behind the `workflows:` path filter.
- **Fold into `bin/check-workflow-checkout`.** Rejected because that script owns checkout ordering and a second rule would need a second awk program anyway.
- **A name allowlist for boolean inputs.** Rejected in favor of reading the declared `type:`, which needs no upkeep when inputs are added.

## Consequences

- Positive: a workflow author who interpolates an env or string input into a script gets a red `Static guards` check naming the file and line.
- Positive: boolean and number inputs stay allowed because their values cannot carry shell syntax.
- Negative: open PRs that add such a line (PR #2950's `--head-sha` argument) must adopt the env form on rebase.
- Negative: `github.*`, `steps.*`, `needs.*`, and `matrix.*` expressions are outside the rule.

## References

- `bin/check-workflow-run-interpolation`
- `bin/test-check-workflow-run-interpolation`
- `.github/workflows/vr-refresh.yml`
- `.github/workflows/tests.yml`

## Addendum: pull_request_target strict mode

**Date:** 2026-11-08

The Consequences above leave `github.*`, `steps.*`, `needs.*`, and `matrix.*` outside the rule. That holds for workflows that run on trusted events. A workflow triggered by `pull_request_target` runs with a write token on event data the PR author controls, such as the title, body, head ref, and labels. In such a file, `${{ github.event.pull_request.title }}` pasted into a run body is shell injection with a write token. PR #3652 planned a check for that shape against `.github/workflows/hotfix-dispatch.yml` (its matrix row 29), and the mutation passed this gate.

The checker now has a strict mode. When a workflow's top-level `on:` block names `pull_request_target`, any `${{ }}` expression inside a `run:` body fails, whatever its context. The trigger is read only from the `on:` block before `jobs:`, in scalar, flow-list, and block form. Comments are stripped first, so a file that mentions `pull_request_target` only in a comment stays on the default rule. Values reach the shell through `env:` and a quoted `"$NAME"`, as before.

A deny-list of untrusted event fields was considered and left for a later change. It would still pass `steps.*.outputs.*` and `needs.*.outputs.*`, which can carry attacker data forward from an earlier step. Every other workflow keeps the original env and string-input rule unchanged. `bin/test-check-workflow-run-interpolation` covers the trigger forms and the comment cases, and case W7b in `bin/test-merge-line-select` runs the checker on the real dispatcher and on a copy carrying the row-29 mutation.

## Addendum: strict mode unreachable on the real tree (2026-11-09)

The dispatcher moved to `pull_request` (ADR-0223 addendum of 2026-11-09). The checker now fails any workflow whose `on:` block names `pull_request_target`, so no file in the tree can reach strict mode. Strict mode stays as defence in depth, and its fixtures in `bin/test-check-workflow-run-interpolation` still run. Case W7b in `bin/test-merge-line-select` no longer runs the row-29 mutation. It now proves the trigger deny on a copy of the dispatcher with its trigger reverted. Case W7 still pins that no run line carries an expression.

## Addendum 2026-12-02: untrusted-context deny-list

The first addendum left a deny-list of untrusted event fields for a later change. This addendum adds it (backlog issue 1809).

`bin/check-workflow-run-interpolation` now fails any `github.*` reference in a `run:` or `script:` body that reads untrusted event data. This applies to every workflow and every composite action. The list lives in the `BEGIN` block of the gate's awk program, and that block is its only copy. It starts from actionlint 1.7.12's `BuiltinUntrustedInputs` and adds fields actionlint does not flag: `workflow_run` head fields, the `check_suite`, `check_run` and `workflow_job` head branches, `client_payload`, `github.event.inputs`, ref names, labels, release text, commit committers, `github.event.changes`, discussion answers and the fork repository's description and homepage.

Each entry also denies its descendants. Reading an ancestor as a whole object, such as `toJSON(github.event)`, fails too. Before matching, the gate lower-cases each expression, drops blanks around `.` and `[`, rewrites `['name']` to `.name` and `[0]` to `.*`, and blanks string literals. A backslash inside an expression fails, because a YAML escape can spell any field. A `run:` value that is a YAML alias fails, because the gate cannot read the anchored text. The gate also reads `script:` bodies, quoted and wide-dash `run` keys, flow-style steps, multi-line plain values and expressions split across lines.

`contains()`, `startsWith()` and `endsWith()` get no exemption, unlike in actionlint. Their result is a boolean, but the `env:` route costs one line and keeps the gate simple.

actionlint in `bin/lint-workflows` already flags its own list in workflow files. This gate adds the fields actionlint misses, the composite actions actionlint cannot lint, and `actions/github-script` bodies.

`steps.*.outputs.*` and `needs.*.outputs.*` still pass. Expressions outside `run:` and `script:` bodies stay out of scope.

This addendum first left one gap: a double-quoted YAML value can spell the `${{` opener with an escape, which YAML decodes before GitHub reads expressions. The gate now rejects a YAML escape for `$` or `{`, and the decoded-body pass below reads the decoded text.

## Addendum 2026-12-27: decoded-body pass

The gate read `run:` keys only at the start of a line. Aliases, explicit keys, anchors, tags, folded quoted values and unusual line breaks could each hide a body (backlog issue 2393).

`bin/lib/workflow-run-bodies.py` now composes each file with PyYAML, and the same awk `check()` judges the decoded text. The line rules still run, and a report from either pass fails the file.

The gate rejects these shapes outright:

- an explicit YAML tag
- a lone carriage return, U+0085, U+2028, U+2029 or a byte-order mark
- text that is not UTF-8
- an expression in a mapping key
- a local action outside `.github/`

The gate also reads `pull_request_target` and typed inputs from the parsed tree. A name counts as typed when every trigger that declares it types it boolean or number.

A parse error fails the file with exit 1. That includes an escape past U+10FFFF, which PyYAML reports as a plain Python error. The other files are still judged. A missing PyYAML or a decoder crash exits 2.

Nobody measured GitHub's own YAML parser. The rejected shapes are the ones where parsers are known or likely to differ.
