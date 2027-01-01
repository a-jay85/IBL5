---
description: Conventional-commit type rubric for PR titles — when a change is feat: vs. fix/refactor/chore/docs/etc. The type does not decide the human-signoff hold. The post-plan harness does not read this file; its title prompt inlines a short copy of the test from auto-commit.md. Read-on-demand at title time (the one-line decision test is mirrored in auto-commit.md); auto-loads only when editing the gate definitions.
last_verified: 2026-12-26
paths:
  - ".github/workflows/human-signoff.yml"
  - ".claude/skills/post-plan/SKILL.md"
---

# Commit-Type Rubric (PR titles)

This file is the full rubric for choosing a conventional-commit type when you
title a PR or commit. The post-plan harness does not read it. Its title prompt
(`pr_copy_prompt` in `tools/postplan-harness/harness/llm_calls.py`) inlines a
short copy of the decision test from `.claude/rules/auto-commit.md`, so a change to
the test goes into all three files. The type describes the change. The required `human-signoff` check
(`.github/workflows/human-signoff.yml`) ignores the title. A PR holds for a human
when its diff touches a UI path or its VR gallery has a changed or new gating cell,
as decided by `bin/lib/ui-change-classifier.sh` (ADR-0233).

## The decision test

> **"Would a league GM notice a new ability they didn't have before?"**

- **Yes** → `feat:`
- **Invisible to a GM** (dev tooling, a new slash command, an internal refactor,
  a doc, a dependency bump) → **not** `feat:` (`chore:` / `refactor:` / `docs:` / …).

## `feat:` definition

`feat:` is a **NEW user-facing capability a league GM or admin can notice and
use that did not exist before** — a new page, a new endpoint, a command they
invoke in the app, a new in-app ability. A genuine new GM-facing page, endpoint,
or in-app command is `feat:`.

## NOT `feat:`

| Type | Use for |
|------|---------|
| `fix:` | A bug — the same intended behavior is restored. |
| `refactor:` / `perf:` | Same behavior, internal change only. |
| `test:` | Test-only changes. |
| `docs:` | Documentation. |
| `build:` / `ci:` | Build system, CI config. |
| `chore:` | Dependencies, internal/dev-workflow tooling, repo housekeeping. |

## Standing convention (a written rule, not per-PR judgment)

**Dev-workflow tooling and new slash commands are `chore:`, not `feat:`.**

Canonical example: the `/ship` slash command. A league GM never invokes `/ship`,
so the decision test makes it `chore:`.

## Anti-gaming clause

Classify by what the diff **IS**. Pick the type the change earns. The hold reads
the diff, so retitling a PR cannot move it in or out of the hold.

## Where the hold lives

`bin/lib/ui-change-classifier.sh` decides the hold from the changed paths and the
VR gallery JSON. `.github/workflows/human-signoff.yml` and `/post-plan` Phase 6.5
condition (8) `ui-review-floor` both call it. The `human-approved` label clears it.
