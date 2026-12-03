---
description: ADR-0301. A CI gate, bin/check-adr-index-duplicates, fails when one ADR number is the first-cell id of more than one row in the decisions index. A fixture harness runs before the gate in the tests workflow.
last_verified: 2026-12-01
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0301: CI gate for duplicate ADR numbers in the decisions index

**Status:** Accepted
**Date:** 2026-12-01
**Deciders:** post-plan harness (auto-draft)

## Context

The decisions index at `ibl5/docs/decisions/README.md` holds one table row per ADR. Each row opens with a cell such as `[0001](0001-....md)`. When two open PRs both run `bin/next-adr`, each one claims the same next free number and adds its own row near the end of the table. Git merges both rows without a text conflict, so the index ends up listing one number twice. Backlog issue [backlog#1713](https://github.com/a-jay85/IBL5-backlog/issues/1713) reported that the index listed the same row twice, and asked for a check.

`bin/adr-check` flagged this PR because it adds two new `bin/` scripts of 50 or more lines: the gate `bin/check-adr-index-duplicates` and its harness `bin/test-check-adr-index-duplicates`.

## Decision

`bin/check-adr-index-duplicates` reads the index, by default `ibl5/docs/decisions/README.md` under the git toplevel, or a path given as its one argument. It counts a line as an index row only when the line starts with a pipe, optional blanks, and a bracketed number of four or more digits. It reads only that first cell. Later cells hold cross-references such as `Superseded by [0236]`, and the gate never counts them. When one number opens more than one row, the gate prints each duplicate number with its line numbers and the fix: renumber the later ADR to the next free number. It exits 0 when clean, 1 on a duplicate, and 2 on a usage error or a missing index file. The scanner is POSIX awk, so it runs the same on mawk in Ubuntu CI and on BSD awk in macOS.

`bin/test-check-adr-index-duplicates` writes small index files in a temp directory and checks the exit code and output of each case. Its cases cover a clean index, duplicate rows, line numbers in the report, cross-references in the status and summary cells, prose mentions outside the table, a row with no blank after the pipe, two duplicate numbers at once, the usage errors, and the live index. The `tests.yml` workflow runs the harness first and the gate on the live index second, next to `bin/test-check-adr-append-only`.

## Alternatives Considered

- **Reserve numbers in `bin/next-adr`.** Make the number picker check open PRs or a shared lock before it hands out a number. Rejected because a branch made offline or from a stale master can still pick a taken number, and the merge still keeps both rows. A check on the merged index catches every source of a clash.
- **Check file names.** Fail when two files in the decisions directory share a number prefix. Rejected because the backlog issue is about the index rows, and a file name check does not catch a row that a merge copied twice for one file.
- **Rely on review.** Ask reviewers to spot a repeated row. Rejected because the merge that creates the duplicate shows no conflict, and the two rows can sit far apart in a long table.

## Consequences

- Positive: a PR whose merge result lists one ADR number twice now fails CI with the number and both line numbers.
- Positive: cross-references inside later cells do not trip the gate, so a supersede link to another ADR stays legal.
- Negative: the gate fails after the clash exists. The author of the later PR still renumbers the ADR by hand.
- Negative: the gate knows the current row shape. A change to the index table layout needs a matching change to the awk pattern and new fixtures.

## References

- `bin/check-adr-index-duplicates`
- `bin/test-check-adr-index-duplicates`
- `bin/next-adr`
- `bin/adr-check`
- `bin/test-check-adr-append-only`
- `ibl5/docs/decisions/README.md`
- `.github/workflows/tests.yml`
- Backlog issue [backlog#1713](https://github.com/a-jay85/IBL5-backlog/issues/1713)
