---
description: The /pr-burndown skill reads saved PR text and earlier job results through bin/pr-burndown-read, which shortens them, marks its cuts, and keeps an entry for every review finding.
last_verified: 2026-12-16
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0358: Read burndown PR text through a digest script

**Status:** Accepted
**Date:** 2026-12-16
**Deciders:** post-plan harness (auto-draft)

## Context

The `/pr-burndown` skill saves one `gh pr view --json` file per open PR, then builds a decision card for each PR from the body and comments. On 2026-12-16 raw PR text and job results filled the session, and it compacted before it built a card. Much of that text repeats or is machine-only: the encoded plan-checks block, picture links, audit trails, routine GitHub Actions comments and old reviews. The skill's Step 1 loop also printed the `.result` files from the last five runs, including results for closed PRs.

The fix adds two scripts of at least 50 lines, `bin/pr-burndown-read` and `bin/test-pr-burndown-read`. `bin/adr-check` flags each one as a new developer tool, so this record explains why they exist.

## Decision

The skill reads PR text only through `bin/pr-burndown-read`, and it never prints `.body` or `.comments` from a saved file with `jq`. The script reads local files and makes no API call. It has three modes:

- **Digest (default).** It drops the machine-only blocks, routine GitHub Actions comments and repeated review-finished lines. It shrinks each older review to one entry per finding and prints the newest review without a length cut. When an older review's findings do not add up to its stated count, it prints that review whole. It cuts other long sections and comments at a fixed length and marks the cut with the number of characters removed.
- **`--full N`.** It prints the whole body and every comment of one PR, for when a cut hides something the card needs.
- **`--results`.** It prints the newest job result and every earlier picture path for each open PR, across all runs. It counts the results it leaves out.

The script labels every author other than the owner and `github-actions` as an outside author, and it never drops an outside author's comment as routine. `bin/test-pr-burndown-read` checks what the digest keeps and drops, and `.github/workflows/harness-legs.txt` lists it as a CI harness. The rule against raw `jq` output lives in the skill text, and no hook enforces it.

## Alternatives Considered

- **Inline shell and `jq`.** Keep the old commands in the skill and tell the session to print less. Rejected because: the parsing and cut rules would sit in the skill text, where no test covers them.
- **A mode in `bin/pr-triage`.** Rejected because: that script sorts PRs into merge buckets and can arm auto-merge. Text trimming is a separate job, and it needs only the files the skill already saved.
- **A helper agent.** Send it the raw text and read its summary. Rejected because: a summary can drop or reword an owner comment or a finding without a mark. Fixed rules give the same output for the same input, and a test can check them.
- **One flat length cut.** Cut every body and comment at the same length. Rejected because: a flat cut can remove the later findings of a long review. The script parses older reviews so that each finding keeps its file and the start of its text.

## Consequences

- Positive: a session can read many PRs with less text in its context, and it can name only the PRs it needs.
- Positive: the digest shows every owner comment except repeated review-finished lines, so a pick or a hold request stays visible.
- Positive: the script names an unreadable PR file on stderr and exits 1, and it still prints the other PRs.
- Negative: the digest cuts a long owner comment or body section, so the session must notice the mark and run `--full N`.
- Negative: the patterns match today's comment formats. When a format changes, the digest can print more text than it should until someone updates the pattern.
- Negative: the repo gains two more scripts to maintain.

## References

- `bin/pr-burndown-read`
- `bin/test-pr-burndown-read`
- `.claude/skills/pr-burndown/SKILL.md`
- `.github/workflows/harness-legs.txt`
- `bin/lib/burndown-memory.sh`
- `bin/pr-triage`
