---
name: backlog
description: "Backlog findings live as GitHub Issues in a-jay85/IBL5-backlog, not in repo markdown. Use when filing, searching, closing, or attaching a research report to a tracked finding — search before filing so a duplicate Issue is not opened."
last_verified: 2026-12-03
---

# Backlog

Findings live as GitHub Issues in the private repo `a-jay85/IBL5-backlog` (ADR-0121).
There is no in-repo markdown backlog and no mirror of Issue state. Do not create one.

**Search before filing.** A finding that already has an Issue gets a comment.

| Do | Command |
|---|---|
| Search | `bin/backlog search "<term>"` |
| List open in an area | `bin/backlog open <label>` |
| List issues filed from one PR | `bin/backlog for-pr <pr-url>` |
| File | `bin/backlog new <label> "<title>" "<body>"` |
| Close | `bin/backlog close <n> "<what closed it>"` |
| Attach a report | `bin/backlog attach <n> <report file>` |

**Attach every research report to its issue.** A report in `~/claude-plans/_reports/` exists only on this Mac, so a future fixer reading the issue cannot open a path to it. `bin/backlog attach` posts the report text as a comment. A re-run edits that comment, so run it again after you change the report. `~/.claude/hooks/report-attach-gate.py` blocks the turn's end while a report written this session names a backlog issue (in the lines before its first `## ` heading, or as `backlog-<n>` in its file name) and that issue lacks the current copy.

The body's first line is the origin PR URL, it cites a `file:line`, and it states
a failure scenario in over 100 characters total. The path in the `file:line` holds
a `/` or ends in a file extension, as in `bin/backlog:83` or `Foo.php:12`. A host
and port such as `localhost:8080` or a time such as `UTC-05:00` does not count.
`bin/backlog new` exits 2 and
names the failed rule otherwise. When filing from a PR, run `bin/backlog for-pr`
before `bin/backlog search`.

`bin/backlog new` caps each origin PR at 3 follow-up issues. The count reads GitHub with `--state all`, so closed follow-ups count too. The fourth filing converts the third issue into a roll-up checklist, and every later filing appends to it. Re-filing a title the PR already has prints that issue and files nothing. `bin/backlog --dry-run new` reads GitHub and prints the decision (`would-create`, `would-convert`, `would-append`, `would-exists`, or `would-create-rollup`) without filing.

A plan-driven PR closes its issues on merge through a `Closes a-jay85/IBL5-backlog#N` line in the
PR body, generated from the plan's `## Backlog issues` section. Use `bin/backlog close` for an
issue resolved outside a plan-driven PR.

Labels are the areas: `ci`, `dev-efficiency`, `e2e`, `maintenance`, `token-spend`,
`a11y`, `a11y-contrast`, `jsb-native`, `security`, `loop-engineering`. Legacy markdown IDs survive as
title prefixes.
