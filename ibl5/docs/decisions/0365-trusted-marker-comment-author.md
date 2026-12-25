---
description: A CI gate rejects a jq program that reads an HTML marker from comments without first checking who wrote the comment.
last_verified: 2026-12-23
---

# ADR-0365: Check the comment author before trusting a marker

**Status:** Accepted
**Date:** 2026-12-21

## Context

Bots and scripts store state in HTML markers inside PR comments, such as `<!-- pr-ready-verdict -->`. `a-jay85/IBL5` is public, so any GitHub user can post a comment that carries the same marker. PR #3711 added a caller of `hp_pick_sticky` that passed it unfiltered comments, and PR #4699 added a skill step with the same gap. On the tree before this change, `hp_pick_sticky` printed a stranger's forged READY verdict over the owner's NOT READY one. The first run of the new gate found 14 unguarded reads in 11 files.

## Decision

Every jq program that reads a marker from comments selects on the comment author first, inside the same program. `bin/check-trusted-marker-comment-author-unchecked` enforces this in the `static-guards` job. It reads the jq programs under `bin/`, `.github/workflows/` and `.claude/review-shared/scripts/`, and in the shell fences of `.claude/skills/`.

GitHub returns comments in two JSON shapes, and each has its own author fields. Copy the predicate that fits the shape and the marker's writer:

| Shape | Marker written by the owner | Marker the bot may write |
|-------|-----------------------------|--------------------------|
| REST, from `gh api .../comments` | `.author_association` is `OWNER`, `MEMBER` or `COLLABORATOR` | the same, or `.user.login == "github-actions[bot]" and .user.type == "Bot"` |
| VIEW, from `gh pr view --json comments` | `.authorAssociation` is `OWNER`, `MEMBER` or `COLLABORATOR` | the same, or `.author.login == "github-actions"` |

A field name from the other shape is always null and silently drops every real marker, so the gate fails that too. It knows the shape only when the program reads `.comments`, or when the `gh api .../comments` call sits in the same statement. A wrong field on comments held in a variable or a file passes, so test each reader on a fixture in its own shape.

The author test counts only inside `select()`, `any()` or `all()` and ahead of the marker. The gate also accepts a `select()` on a projected author key that directly follows the marker select, and a call to a jq `def` that tests the author. It skips a top-level PR `.body`, the bodies from `gh issue list` and `gh pr list`, a bare `<!--` with no marker name, and a marker string that the program builds with `+`.

`hp_pick_sticky` and `bm_card_lines` hold the filter themselves, so a new caller cannot leave it out. `prf_review_threads` still lists a stranger's review thread, but reports no score and no agent for it. That reader uses the root-author rule `list_trusted_open_threads` already had. Readers of the private backlog repo use the same predicates, because the gate cannot tell which repo a call reads.

The gate has no escape marker. `pr_sticky_body` in `tools/postplan-harness/harness/adapters/ghad.py` is Python, so its filter ships with its own test.

## Alternatives Considered

- **An author rule inside `bin/check-unanchored-marker-regex`.** Rejected because that gate owns regex anchoring, and a second job would make its findings harder to read.
- **One shared jq module with the predicates.** Rejected because skill fences, workflow steps and the function copy in `bin/post-plan-now` cannot load a module path reliably.
- **A per-line escape marker.** Rejected because every current site could be fixed, and a bypass would let the next unchecked reader ship with one comment.

## Consequences

- Positive: a stranger's comment can no longer set or clear a verdict, capture a sticky update, or add a second sticky that forces a full review.
- Negative: a marker writer outside the trusted set is ignored without a message. A new bot that writes markers must be added to each predicate that reads them.
- Negative: the gate cannot see Python or TypeScript readers. `bin/vr-refresh-targets` reads comment bodies in TypeScript and is filed as [backlog#2598](https://github.com/a-jay85/IBL5-backlog/issues/2598).
- Negative: the gate judges each program alone, so a caller that filters first does not satisfy it.

## References

- `bin/check-trusted-marker-comment-author-unchecked`: the gate. Its header states the rule and its limits.
- `bin/test-check-trusted-marker-comment-author-unchecked`: failing and passing fixtures.
- `bin/test-trusted-marker-readers`: runs each reader's real code against owner, bot and stranger comments.
- `.github/workflows/tests.yml`: the `static-guards` step.
- `ibl5/docs/decisions/0318-anchored-marker-regex-gate.md`: the sibling rule for where a marker may sit in a body.

## Addendum: the TypeScript reader checks the author (2026-12-23)

The Consequences section names `bin/vr-refresh-targets` as an open gap. Its `fetchComments` now drops every comment that fails `isTrustedMarkerComment` in `ibl5/tests/e2e/vr-refresh.ts`, which is the REST predicate for a marker the bot may write. The keep, select and tidy modes all read comments through that function.

`ibl5/tests/ts-unit/vr-refresh-targets-authors.test.ts` runs the real script against owner, bot, stranger and deleted-account comments. The gate still reads jq only, so a new TypeScript or Python reader needs its own test.
