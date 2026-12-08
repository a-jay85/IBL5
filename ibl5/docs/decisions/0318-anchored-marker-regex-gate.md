---
description: A CI gate rejects bot-comment marker regexes that are not anchored to body start, and each anchor is built from the marker's writer.
last_verified: 2026-12-07
---

# ADR-0318: Anchor bot-comment marker regexes and gate them

**Status:** Accepted
**Date:** 2026-12-03

## Context

Bots read markers such as `<!-- score: N -->` back out of comment bodies. A regex with no body-start anchor trusts a copy of the marker quoted anywhere in the body. PR #3346 hit this with the human-signoff fingerprint marker, and backlog#1651 asked for a class fix. The first run of the new gate found four unanchored live readers in `bin/lib/burndown.sh`, `bin/lib/post-review-findings.sh` (two) and `bin/lib/pr-armable.sh`.

## Decision

`bin/check-unanchored-marker-regex` scans every file under `bin/lib/` and `.github/workflows/`, plus `bin/after-merge-checklist`, for `capture()` string patterns that hold `<!--` and for `*_MARKER_RE=` definitions. A literal `contains()` call on a string that holds `<!--` always fails, because `contains()` cannot be anchored. Readers use `startswith()` or an anchored regex instead. Each top-level branch must start with `^` or `\A`. The gate rejects an inline `(?m)` flag and an anchor followed by a run that skips anything. Authors build each anchor from the text the marker's writer emits. Review comments carry label, score and agent on header lines 1 to 3. Readers treat a legacy footer marker as null. CI runs the gate and its harness as a step of the `static-guards` job.

## Alternatives Considered

- **A reader that accepts a header marker or a footer marker.** Rejected because a finding body that ends with quoted marker text matches the footer branch.
- **A diff-scoped scan.** Rejected because it would never re-flag an old reader after a later edit moves it.
- **A per-line escape marker or an allowlist file.** Rejected because every current site can be anchored, and a bypass would let the next unanchored reader ship with one comment.

## Consequences

- Positive: a marker quoted in the middle of a comment body can no longer set a score, an agent or a blocker number.
- Negative: legacy footer scores show as `-`. A measurement on 2026-11-30 found 141 such comments.
- Negative: legacy footer agents read as null. The same measurement found 18 comments. `tools/postplan-harness/harness/fix_round.py` skips security-agent threads by reading that agent, so the skip relies on the header marker. All 11 `security` markers measured on that date were in header form.
- Negative: the gate scans `bin/lib/`, `.github/workflows/` and `bin/after-merge-checklist` only. A marker reader added to another top-level `bin/` script goes unchecked. So does a `contains()` call that takes the marker from a variable such as `$m`.
- Negative: a new reader of a marker at the end of a body must first move its writer into the header, or anchor on the writer's whole body.

## References

- `bin/check-unanchored-marker-regex`: the gate. Its header comment states the rule.
- `bin/test-check-unanchored-marker-regex`: failing and passing fixtures.
- `bin/lib/post-review-findings.sh`: writes and reads the review comment header.
- `.github/workflows/tests.yml`: the `static-guards` step.
