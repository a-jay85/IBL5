---
description: Operative rules for the frontmatter schema (including `paths:` residency semantics, repo-relative only, never glob an always-loaded rule, paths coverage and its opt-out), 60-day staleness policy, on-touch verification rule, dead-reference rule, and retired-figure rule, the engine lint-pin rule, and required-status claims enforced by bin/check-docs. Rationale, history, and gate mechanics live in doc-freshness-detail.md (Read on demand). Decision-record append-only rule moved to .claude/rules/adr-append-only.md.
last_verified: 2026-12-27
paths:
  - "**/README.md"
  - ".claude/rules/*.md"
  - ".claude/skills/**/*.md"
  - ".claude/agents/*.md"
  - ".claude/review-shared/*.md"
  - ".github/*.md"
  - "ibl5/docs/**/*.md"
  - "engine/**/*.md"
  - "bin/check-rules-byte-budget"
---

# Doc Freshness Rule

## Frontmatter Schema

Every in-scope `.md` file (README.md, `.claude/rules/`, `.claude/skills/**/SKILL.md`, `ibl5/docs/`, `ibl5/docs/decisions/`) must open with:

```yaml
---
description: One-line hook describing what this doc teaches.
last_verified: 2026-04-11
owner: optional-team-or-person
paths: "glob-or-list"  # only meaningful for .claude/rules/*
---
```

`description` and `last_verified` are required. `owner` and `paths` are optional.

The vendored Chrome skill at `.claude/skills/modern-web-guidance/` is exempt from this frontmatter rule, because an added `last_verified` would break the hash pinned in `skills-lock.json`.

### `paths:` residency semantics (`.claude/rules/*` only)

`paths:` is the residency selector. **No `paths:` ⇒ always-loaded** into every system prompt; **with `paths:` ⇒ lazy**, attaching only when a matching file is touched. Two constraints:

- **Repo-relative only.** A `~/`- or `/`-prefixed entry does not match, so it is not a trigger at all.
- **Never glob an always-loaded rule's own path.** Point the glob at the **source surface** the doc explains instead. A deliberately broad glob aimed at a real surface (this doc's list of doc directories) is fine.

A companion with no live trigger is **Read-on-demand only**. That is legitimate when the always-loaded parent cites it by name at each decision point. Say so in its `description`. Rationale and evidence: `doc-freshness-detail.md` § `paths:` residency rationale.

### Paths coverage (`.claude/rules/*` only)

Check 3b in `bin/check-rules-byte-budget` fails a change that edits a source file and newly names that file in a path-scoped rule whose globs miss it. Such a rule never loads for the file it describes. The check reads the words inside backticks in the rule body and skips fenced blocks. It ignores markdown targets, always-loaded rules, files that the base version of the rule already names, and files named on a line that the change removes from a rule, such as a moved section.

To fix a hit, add the file or its directory to `paths:`. For a passing mention, end the line with `<!-- paths-ok: <reason, 15+ characters> -->`. One marker covers that file for the whole rule.

## On-Touch Rule

When editing any in-scope `.md` file, verify its content still matches reality, confirm the `description` still reflects the content, and bump `last_verified` to today, all in the same edit. A `last_verified` over **60 days** old is stale (the PR gate runs `--no-staleness`; the nightly audit owns repo-wide staleness).

Enforced in CI by `bin/check-docs --since=<base-ref>`, which fails any PR that changes an in-scope `.md` body without bumping `last_verified`. The comparison is base-vs-head, never date-equality-to-today.

Never set a future date. The local `date +%F` (never `date -u`) is always the right value, even when master already carries it. A strictly-newer value is rejected as `` `last_verified` in the future ``. Run `bin/check-docs --since=master --no-staleness` on the dirty tree before shipping. `--since` sees uncommitted edits (base...HEAD, unstaged, and staged); untracked files are excluded. Detail: `doc-freshness-detail.md` § On-touch gate mechanics.

**Date-only merge conflicts.** Two branches that each bump `last_verified` on one doc conflict on that line. `.gitattributes` routes these docs through `bin/lib/merge-last-verified`, which keeps the newer date when that line is the only conflict and leaves standard markers for anything else. `bin/install-git-hooks` and `bin/wt-new` register it in the common `.git/config`. A clone without the registration gets git's plain conflict. Decision: `ibl5/docs/decisions/0203-last-verified-merge-driver.md`.

## Dead-Reference Rule

`bin/check-docs` scans doc bodies for repo-path tokens (`bin/<name>`, `ibl5/<path>`, `.claude/<path>`, `.github/<path>`) and fails on any token that does not resolve to an existing file or directory. Shell variables like `$FOO/bar` and paths with glob characters (`*`, `?`, `[`, `]`) are skipped. For intentional non-resolving literal paths, append `(example)` immediately after the closing backtick, e.g. `` `bin/some-path` (example) ``, and the reference is skipped.

Source-file comments under `bin/`, `bin/lib/`, `ibl5/classes/`, `ibl5/phpstan-rules/`, and `ibl5/migrations/` are in scope too (full-scan only, never `--since`); test harnesses are excluded. Detail: `doc-freshness-detail.md` § Source-comment scanning.

The full scan also reads `.claude/review-shared/*.md` and `bin/lib/README.md` for dead paths. Those files need no frontmatter. It also checks section pointers written as `<file> § <section>`. When the cited file exists in the repo, up to two words after the `§` must match the start of a heading, a bold lead-in, or a bold table cell there. The check compares as many words as the shorter side has, and it also reads a numbered heading without its number. A leading number such as `4.5` must appear in the file as a whole token, which also covers non-markdown files. Pointers to files outside the repo, pointers inside fenced code, and ADRs under `ibl5/docs/decisions/` are skipped. A line that only describes the syntax keeps the whole pointer inside one code span. Prose that contradicts code stays a review concern, because no static check can read it.

## Decision Records Are Append-Only

Moved to `.claude/rules/adr-append-only.md` (lazy, attaches on `ibl5/docs/decisions/**`).

## Retired-Figure Rule

When a dated correction retires a *figure*, the correction must propagate to every doc that cites it. `bin/check-docs`'s full scan fails on any in-scope doc line matching a `RETIRED_FIGURES` pattern with no correction marker nearby.

- **Markers:** `[CORRECTED …]`, `[SUPERSEDED …]`, `**Superseded by:**`, or `RETIRED-OK` (usually in an HTML comment, for a line that *is* the correction).
- **Scope of an exemption:** the marker must be on the line or within 3 lines of it. A heading whose text names a correction (`## Addendum …`, `## Correction …`) exempts its whole section, up to the next heading. Frontmatter is exempt wholesale.
- **`⚠` is not a marker.**

Adding an entry is a high bar: only when the retired form is distinctive enough that a legitimate live use is implausible. When a figure fails the bar, correct the docs and skip the gate. Run `bin/check-docs --self-test` to exercise the exemption logic. Rationale and scope limit: `doc-freshness-detail.md` § Retired-figure rationale.

## Engine Lint-Pin Rule

`.github/workflows/engine.yml` is the source of truth for the two golangci-lint pins: the action ref (`golangci-lint-action@<sha> # vX.Y.Z`) and the linter binary (`with: version:`). The full scan of `bin/check-docs` fails with `FAIL engine lint pin drift` when a doc listed in its `ENGINE_LINT_PIN_DOCS` constant restates a different value. A doc's abbreviated SHA must be a prefix of the workflow SHA and its action tag must match. Every other three-part `v` semver in the doc must equal the binary version. A pin bump edits the workflow and every tracked doc in one PR. A tracked doc that no longer restates the pins also fails, so drop it from the constant when its prose changes.

## Required-Status Claims Rule

Branch-protection contexts are live GitHub state, so a rule doc must not restate the list. Cite the readback command `gh api repos/a-jay85/IBL5/branches/master/protection --jq '.required_status_checks.contexts'` and point at `.claude/rules/ci-gotchas.md`, which explains each context. The full scan of `bin/check-docs` fails with `FAIL required-status claims drift` when a doc listed in its `REQUIRED_CLAIMS_DOCS` constant names two or more required contexts or drops the readback command. The same scan checks the offline facts behind `.claude/rules/engine-go.md`: the `Engine` check and its lint job must stay out of the `--ignore=` list in `.github/workflows/all-checks-settled.yml`, and `Engine` must stay out of `--anchor=`. The live list itself is never checked here, because a `gh api` call would tie the `Meta checks` job to a token and the network.

When a PR body, commit message, or merge digest describes what a rule file now says, copy the wording from `git diff origin/master -- <file>`. Never write it from memory. No gate checks this half, because PR bodies have no tracked source to compare against.
