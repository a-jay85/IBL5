---
description: ADR-0350. A pr-ready-verdict sticky is a comment whose first or last line is the marker. Readers anchor on that line, bin/check-unanchored-marker-regex parses marker regexes, bin/test-pr-sticky guards pr_sticky_find, and the git name-listing gate now also runs whole-tree.
last_verified: 2026-12-13
---
> This ADR was drafted by the post-plan harness for this PR. A human must review and approve it before merging.

# ADR-0350: Anchor sticky-marker readers on a whole line and add a harness for pr_sticky_find

**Status:** Accepted
**Date:** 2026-12-13
**Deciders:** post-plan harness (auto-draft)

## Context

`bin/adr-check` flagged one new script, `bin/test-pr-sticky`, a harness of more than 50 lines. It tests `bin/lib/pr-sticky.sh`, which finds, edits and deletes the bot's sticky comment on a PR.

Before this PR, `pr_sticky_find` matched any comment whose body contained the marker anywhere. [backlog#2249](https://github.com/a-jay85/IBL5-backlog/issues/2249) records the risk. A reviewer who quotes `<!-- pr-ready-verdict -->` in a comment makes that comment look like the sticky. The library could then overwrite or delete the reviewer's comment. The same `contains()` read sat in `.claude/review-shared/scripts/skip-review.sh`, `.claude/review-shared/scripts/review-owed.sh`, `bin/lib/held-prs.sh` and `.github/workflows/merge-digest-notify.yml`, so a quoted copy could also feed a false verdict to the review-skip logic and the merge digest.

`bin/check-unanchored-marker-regex` already caught unanchored `capture()` patterns and literal `contains()` calls. It did not read `.claude/review-shared/scripts`. It also missed a marker passed through `--arg` or a shell variable, and a run such as `[^x]*` or a lazy group that crosses a newline before the marker.

The same branch finishes [backlog#2201](https://github.com/a-jay85/IBL5-backlog/issues/2201). It moves the remaining git name listings to `-z` and turns on the whole-tree run of `bin/check-git-name-only-quoting` that ADR-0308 deferred.

## Decision

1. A verdict sticky is a comment whose last line is `<!-- pr-ready-verdict -->`, with optional trailing whitespace. Every reader of the verdict selects comments with `test("(\\A|\\n)<!-- pr-ready-verdict -->\\s*\\z")`.
2. `pr_sticky_find` in `bin/lib/pr-sticky.sh` matches a comment when its whole first or last line equals the marker, after it trims trailing whitespace and a CR on each line. The marker reaches jq through `env.PR_STICKY_MARKER`, so the shell never splices it into the filter text.
3. `bin/test-pr-sticky` runs `pr_sticky_find`, `pr_sticky_upsert` and `pr_sticky_delete` against a stub `gh`. The stub applies the library's real `--jq` filter to a fixture page, so the harness tests the shipped filter. It covers a quoted marker, a blockquoted marker, first-line and last-line stickies, a CRLF body, and a quoted copy beside a real sticky. It also checks that upsert and delete never touch the quoted copy. `.github/workflows/harness-legs.txt` runs it in CI.
4. `bin/check-unanchored-marker-regex` gains a second stage. It parses each marker regex with the CPython regex parser and flags a skip-anything run after the anchor or a newline-crossing run before the marker. It reads `test`, `match`, `scan`, `splits`, `index`, `rindex`, `indices` and `split` calls, and it resolves markers bound through `--arg`, shell variables and YAML `env:` entries. The gate now also scans `.claude/review-shared/scripts` and `bin/pr-cycle`. A `test()` pattern that ends in the marker and `\z` passes.
5. `bin/check-git-name-only-quoting` gains `--all`, which scans every tracked file in its directories. `.github/workflows/tests.yml` runs it in the `static-guards` job, so any unquoted git name listing in the scanned tree now blocks. `git_name_status_z_to_tsv` in `bin/lib/git-helpers.sh` turns `-z --name-status` output back into tab lines, so existing parsers keep their shape.

## Alternatives Considered

- **Anchor at body start.** Match with `startswith()`, the anchor the score-marker bots use. Rejected because `/pr-ready` writes the verdict marker as the last line, so every real sticky would stop matching.
- **Keep `contains()`, pick the last.** The merge digest already did this. Rejected because a reviewer comment posted after the sticky would then win the pick.
- **Fold into `bin/test-pr-triage`.** That harness already covers `bin/lib/held-prs.sh`. Rejected because `pr-sticky.sh` writes through `gh` and needs a call-logging stub, which `bin/test-pr-triage` does not have. A separate harness keeps each one about a single library.
- **More plain regexes in the gate.** Rejected because grouped, negated, bounded and lazy runs each need their own pattern, and a parse tree covers all of them at once.

## Consequences

- Positive: a comment that quotes the verdict marker can no longer be edited, deleted or read as the verdict.
- Positive: the regex gate now catches marker reads that pass the marker through a variable.
- Positive: the git name-listing gate blocks any unquoted listing in its tree, so the old sites can no longer drift back.
- Negative: a sticky that carries text after its marker line stops matching. Every writer in the tree puts the marker last today, and a new writer must too.
- Negative: the AST stage depends on CPython's private `re._parser` module. A Python release that renames it breaks the gate until the import is updated.
- Negative: `bin/test-pr-sticky` adds one more `test-*` script to `bin/`.

## References

- `bin/test-pr-sticky`
- `bin/lib/pr-sticky.sh`
- `bin/lib/held-prs.sh`
- `bin/test-pr-triage`
- `bin/lib/harness.sh`
- `bin/check-unanchored-marker-regex`
- `bin/test-check-unanchored-marker-regex`
- `bin/check-git-name-only-quoting`
- `bin/lib/git-helpers.sh`
- `.claude/review-shared/scripts/skip-review.sh`
- `.claude/review-shared/scripts/review-owed.sh`
- `.github/workflows/merge-digest-notify.yml`
- `.github/workflows/harness-legs.txt`
- `.github/workflows/tests.yml`
- `ibl5/docs/decisions/0308-git-name-listing-nul-delimited.md`
