---
description: Blocks CI on a new CSS class selector with no source token, using a committed baseline of today's candidates
last_verified: 2026-12-18
---

# ADR-0325: Orphan-CSS Baseline Gate

**Status:** Accepted
**Date:** 2026-12-06

## Context

ADR-0050 added `bin/check-orphan-css` as an advisory tool. It exits 0 and posts a PR comment. ADR-0050 rejected blocking PRs on candidates, because a class composed at run time (`txn-badge--14`) has no literal in source and would fail a correct PR. Nobody acts on the comment, and CSS selectors that no view renders keep landing (backlog#1714). Master carries 9 source-token candidates today. Each is composed from a prefix in a view, or is a comment artefact.

## Decision

`bin/check-orphan-css --strict` becomes a blocking mode. It compares the candidate list with the committed baseline `bin/orphan-css-baseline.txt`. It exits 1 on a NEW candidate (not listed) or a STALE entry (listed, no longer a candidate), and 2 when the baseline file is missing. The `static-guards` job in `.github/workflows/tests.yml` runs `--self-test` and then `--strict`. The baseline holds the 9 current candidates, each with a reason, so master passes and only new rot fails. A new composed class takes a baseline line with a reason, after the emitting view is opened. The default run keeps its advisory output and exit 0, so `.github/workflows/pr-meta-checks.yml` is unchanged. This reverses ADR-0050's exit policy for `--strict` only. ADR-0050's rejection still holds for a blocking mode with no baseline.

## Alternatives Considered

- **Delete the 9 candidates.** Rejected because removing a rule is UI-touching, and proving each one dead needs a `--crawl` against a prod-seeded app.
- **A new check script.** `bin/check-dead-css-selectors` (example) was rejected because `bin/check-orphan-css` already owns this surface.
- **Warn on STALE.** Rejected because a stale line is a hole: a later dead selector reusing the name would pass silently.
- **A separate `--baseline` flag.** Rejected because no caller passes `--strict` and its old meaning can never pass on master, so a second flag would leave a mode nobody can use.
- **Strip comments from the corpus.** Rejected because it changes the candidate set and breaks the corpus-diff constraint.

## Consequences

- Positive: a PR that adds a CSS class selector no view renders fails CI.
- Positive: the baseline can only shrink, because STALE lines fail.
- Negative: a legitimately composed new class needs a baseline line with a reason.
- Negative: the candidate set on the CI runner is assumed equal to the local one. A difference fails the PR loudly with NEW or STALE lines that name each class.

## References

- `ibl5/docs/decisions/0050-orphan-css-detection.md` is the advisory decision this builds on.
- `bin/check-orphan-css` holds the script and its `--self-test`.
- `bin/orphan-css-baseline.txt` is the committed baseline.
- `.github/workflows/tests.yml` runs the `static-guards` step.
- `.claude/rules/css-architecture-detail.md` holds the Orphan-CSS Audit worklist steps.

## Addendum 2026-12-18: the PR comment is removed

`.github/workflows/pr-meta-checks.yml` no longer runs the default mode or posts the orphan-CSS comment, and `bin/run-meta-checks-local` drops the matching step. The comment listed the same baseline candidates on every PR, and the owner rarely acted on it. The blocking `--strict` step in the `static-guards` job of `.github/workflows/tests.yml` is unchanged. The default mode stays as a local tool. `bin/pr-burndown-read` still filters the comment, because open PRs can carry an old one.
