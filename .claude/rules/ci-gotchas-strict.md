---
description: Turning branch protection's strict setting on or off: the owner's flip and rollback commands, the contexts readback, and what the merge line does while strict is off.
last_verified: 2026-12-22
paths: ".github/workflows/update-behind-prs.yml"
no-adr: lazy companion holding text split from ci-gotchas.md for byte headroom (ADR-0275); no new decision surface
---

# CI gotchas: turning strict on or off

Branch protection's `strict` setting ("require branches to be up to date before merging") decides whether GitHub reports a PR as BEHIND. The tooling reads that live state and works in both modes. Read the live value:

```bash
gh api repos/a-jay85/IBL5/branches/master/protection \
  --jq '.required_status_checks.strict'
```

The owner flips it with a PATCH on the status-check endpoint. Never use the protection `PUT`, which replaces every protection setting. Save the contexts list first, flip, then compare:

```bash
gh api repos/a-jay85/IBL5/branches/master/protection \
  --jq '.required_status_checks.contexts' > /tmp/ctx-before.json
gh api -X PATCH \
  repos/a-jay85/IBL5/branches/master/protection/required_status_checks \
  -F strict=false
gh api repos/a-jay85/IBL5/branches/master/protection \
  --jq '.required_status_checks.contexts' | diff /tmp/ctx-before.json -
```

To roll back, run the same PATCH with `-F strict=true`, then the same compare. GitHub's docs mark `strict`, `contexts` and `checks` as optional on this PATCH and do not say what an omitted `contexts` does. An empty diff means the flip kept every required context. Any diff output means roll back and re-add the missing contexts.

While `strict` is off, `bin/merge-line-select` finds no BEHIND PR and the merge-line pass idles. `update-behind-prs.yml` keeps its triggers, so turning `strict` back on restores the merge line with no other change. `bin/check-composite-contracts --protection-readback` accepts either value and prints the live one. `.github/workflows/dependabot-auto-merge.yml` still arms with `CI_PAT`, because a merge made under `GITHUB_TOKEN` starts no master-push workflow.

## An `OVERLAP:` pending status

`All checks settled` pending with `OVERLAP: master <sha> changed <file>` means a merged PR touched a file this PR also changes, after this PR's CI base. Leave it alone. A workflow merges master into the branch and CI runs again. Pull before your next push to that branch. If the merge conflicts, the update cannot run, so merge master in by hand.

`OVERLAP-RELEASED:` on a green status means the hold gave up, after 90 minutes or 3 updates in 24 hours. The PR was not retested against that commit.

Setting the repo variable `OVERLAP_RETEST` to `0` turns the hold off. Rule, limits and the races it misses: [ADR-0371](../../ibl5/docs/decisions/0371-overlap-retest-before-merge.md).
