---
description: Hold CI workflow and composite action changes for the owner's label, count a human-approved label only when the owner added it, and add readback modes for the dedicated-App transition.
last_verified: 2026-12-03
---

# ADR-0321: human-signoff trusted status identity

**Status:** Accepted
**Date:** 2026-12-03

## Context

Branch protection pins the `human-signoff` and `All checks settled` contexts to app 15368. Every GITHUB_TOKEN in the repo posts as that app, so any job with a write-scoped token can post a passing status on either context. ADR-0282 (`ibl5/docs/decisions/0282-human-signoff-trigger-stub-workflow.md`) moved the gate's trigger into a stub workflow. It left the pin on app 15368. A PR can also add a workflow that posts the status, and any token holder could add the `human-approved` label that clears the UI hold. Backlog issue 1958 asked to close both gaps.

## Decision

The gate and every arming reader hold a PR that changes a file under `.github/workflows/` ending in `.yml` or `.yaml`, or any file under `.github/actions/`. `bin/lib/ui-change-classifier.sh --ci-paths` owns the path rule. The gate prints the verdict `ci-workflow`, the shell readers print `ci-awaiting-signoff`, and the post-plan harness gives the reason `CI workflow change awaiting human-signoff`. A `human-approved` label counts only when its newest `labeled` event has actor login `a-jay85`, actor type `User`, and a null `performed_via_github_app`. `hs_owner_label_ok` in `bin/lib/human-signoff-classifier.sh` holds that check. The gate's evaluate job, its post-status job, `bin/pr-triage`, `bin/text-hold-recheck` and the harness all call it, and an unreadable events list drops the label. Arming readers re-derive the hold and never read the posted status. `bin/check-composite-contracts` gains `--repin-readback`, `--environment-readback` and `--workflow-permissions-readback`, so the owner can prove each settings step of the move to a dedicated GitHub App. The App wiring itself waits for the owner steps in [backlog issue 2242](https://github.com/a-jay85/IBL5-backlog/issues/2242).

## Alternatives Considered

- **Parsed workflows.** The gate would parse each workflow and hold only jobs that PR code can run with write power. Rejected because it needs PyYAML under every caller, and the owner's Homebrew Python lacks it. A parser that misses one YAML shape clears a bypass silently.
- **App wiring now.** This PR would mint an App token in the gate jobs. Rejected because naming an environment makes GitHub create it with no branch policy on first use. An unattended run also has no App key to test with.
- **Owner login from the API.** Rejected because the repo has one approver, and the lookup adds a network call to every run.

## Bypass inventory

| # | Vector | Status after this decision | Closed by, or tracked in |
|---|--------|----------------------------|--------------------------|
| V1 | PR job posts a `success` state on the `human-signoff` context with a write-scoped GITHUB_TOKEN | The workflow edit holds for the owner. The post still lands and branch protection accepts it | Open until the re-pin (follow-up step 6) |
| V2 | Same for `All checks settled` | Same | Open until follow-up steps 4 and 6 |
| V3 | Check run named `human-signoff` through `checks: write` | Workflow edit holds | Open until follow-up step 6 |
| V4 | `gh workflow run` on a branch copy | Edited workflow holds. An unedited `human-signoff.yml` keeps its master-ref guard | Existing guard kept |
| V5 | New or edited `pull_request_target` workflow | Held | This decision |
| V6 | Label applied with GITHUB_TOKEN or an App token | Closed by the owner check | This decision |
| V7 | Label applied with `CI_PAT` from PR code | Open; it passes the owner check | Follow-up residual |
| V8 | Forged fingerprint record comment from a write-token job | Open. Adding such a job in CI files holds | Open until follow-up step 7 |
| V9 | Later forged success replaces a trusted failure | Arming readers ignore the status. A PR whose auto-merge is already armed can still merge | Open until follow-up step 6 |
| V10 | PR edits a repo script that a privileged PR job runs | Open; the path rule covers `.github/` only | Follow-up residual |
| V11 | PR edits a local composite action | Held | This decision |
| V12 | Environment created unprotected on first use | Avoided; the environment readback fails that shape | Follow-up step 2 |
| V13 | Repo default workflow permissions are write | Open; readback added | Follow-up step 8 |
| V14 | Quoting or `--input` tricks that hide the context name | No effect on the path rule | This decision |
| V15 | Gate evaluate job reading PR head while holding `statuses: write` | Not re-audited | Follow-up residual |
| V16 | Dependabot bump pulls new action code | Held for the label. A malicious upstream release stays a supply-chain risk | Follow-up residual |
| V17 | `.claude/review-shared/scripts/holds.sh` reports the old UI verdict | Report only; it arms nothing | Out of scope |

## Transition sequence

[Backlog issue 2242](https://github.com/a-jay85/IBL5-backlog/issues/2242) orders the steps. The owner creates the App and the `human-signoff-gate` environment, with only `master` allowed to deploy. The owner then adds the key as an environment secret. An automouse PR posts every gate status with both tokens. The owner confirms the App's statuses on a live PR and re-pins both contexts to the new App id. A second automouse PR drops the GITHUB_TOKEN posts and makes the fingerprint readers require the App's slug. The owner sets default workflow permissions to read. Last, the owner decides whether to retire or narrow the CI path hold.

## Measurements

- The path rule held 16 of the 300 first-parent master commits from `23ed702577` to `23208f2caa`. Of those, 6 already carried the label, 2 were already held and 1 was a Dependabot PR. That is about 8 extra owner approvals in 9 days.
- The owner check accepted all 40 of the newest merged PRs with the `human-approved` label (`prs=40 bad=0`).
- The live default workflow permissions read back as `WFPERM FAIL: default_workflow_permissions is not read` and `WFPERM FAIL: can_approve_pull_request_reviews is not false` on 2026-12-03.

## Consequences

- Positive: a PR that adds a status-posting workflow waits for the owner, and a bot cannot clear a hold by adding the label.
- Positive: each owner settings step has a readback that prints OK or FAIL.
- Negative: about 8 extra owner approvals per 9 days, including Dependabot github-actions bumps.
- Negative: a write-token job can still post a passing status until the owner re-pins both contexts (V1, V2, V3, V9).
- Negative: a label added through a GitHub App client is ignored with a warning. The owner removes it and adds it again.

## References

- `bin/lib/ui-change-classifier.sh`
- `bin/lib/human-signoff-classifier.sh`
- `bin/lib/pr-armable.sh`
- `bin/check-composite-contracts`
- `.github/workflows/human-signoff.yml`
- `tools/postplan-harness/harness/armable.py`
- `ibl5/docs/decisions/0282-human-signoff-trigger-stub-workflow.md`
