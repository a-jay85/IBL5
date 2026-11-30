---
description: Shell files under bin/ must compare a gh list row count to the call's limit, or mark the call with a reason.
last_verified: 2026-11-30
---

# ADR-0297: gh list calls compare the row count to the limit

**Status:** Accepted
**Date:** 2026-11-30

## Context

Review of PR #4278 found two threads on `bin/dev-inbox`. Each time, a `gh pr list` call returned a capped list and the script read it as the complete set. A call with no `--limit` is capped too, because gh then returns at most 30 rows. At the time of this decision `bin/` held 38 calls with an explicit limit and about 20 with the default.

## Decision

`bin/check-gh-list-limit` scans every shell file under `bin/` for a `gh pr list` or `gh issue list` call at a command position, and the `static-guards` job runs it through `bin/test-check-gh-list-limit`. A call passes when it filters by `--head`, uses `--limit 1`, or has a line within 40 lines that compares a count to the call's own limit. The call's own `--jq` filter counts as such a line. Any other call needs a `# gh-list-limit-ok:` comment with a reason of at least 15 characters. The comment sits in the comment block directly above the statement, or at the end of the statement's last line. Calls with no `--limit` are in scope and pass only by the comment. A `--jq` call that must fail closed raises `error()` inside the filter, so the caller's existing failure handler runs. A `--jq` call that must keep its rows prints a `TRUNCATED` line, which the script warns about and strips. Test harnesses, fixture directories, markdown files and files with no shell shebang or `.sh` suffix are skipped.

## Alternatives Considered

- **Flag explicit limits only.** Rejected because: deleting `--limit` would pass the gate and silently return 30 rows.
- **Accept any numeric comparison near the call.** Rejected because: a check against an unrelated number, such as a retry counter, would pass.
- **Search the whole enclosing function.** Rejected because: a line scanner has no reliable way to find where a bash function ends.
- **Add the rule to `bin/check-gh-pr-files-rename-old-path`.** Rejected because: that gate owns the file lists read by hold predicates, a separate concern.

## Consequences

- Positive: a new capped call with no check fails `static-guards` before merge.
- Positive: `--head` lookups and `--limit 1` calls need no extra lines.
- Negative: a person reviews each marker reason, and no check proves that the reason is true.
- Negative: two nearby calls with the same limit can share one check, because the gate does not bind a check to a call.
- Negative: a wrapper that takes an argument before `pr list` is not recognized.
- Negative: workflow files, prompt text and TypeScript callers are outside the scan.

## References

- `bin/check-gh-list-limit`
- `bin/test-check-gh-list-limit`
- `bin/fixtures/gh-list-limit/dev-inbox-ef3cc760.txt`
- `bin/fixtures/gh-list-limit/dev-inbox-01283eff.txt`
- `bin/check-gh-pr-files-rename-old-path`
- `.github/workflows/tests.yml`
