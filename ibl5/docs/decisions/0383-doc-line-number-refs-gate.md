---
description: ADR-0383. A CI gate, bin/check-doc-line-number-refs, fails a PR that adds a line-number citation of a bin/ script to a doc or a bin/ comment. It is on-touch only, and a built-in self-test runs in the static-guards job.
last_verified: 2027-01-01
---

# ADR-0383: CI gate for line-number citations of bin/ scripts

**Status:** Accepted
**Date:** 2027-01-01
**Deciders:** owner

## Context

A citation of the shape `<script>:N` goes stale on the next edit above that line, and nothing checked it. Backlog issue [backlog#2402](https://github.com/a-jay85/IBL5-backlog/issues/2402) lists three occurrences: the post-plan skill doc `.claude/skills/post-plan/_phase-2-conflict-resolution.md` (example) (removed since), a comment in `bin/automouse/skip-classify`, and ADR `0111`. The regex the issue proposed reads markdown only and catches just the first. A run of the gate over the whole tree on 2027-01-01 found `34` citations in markdown (`26` with a colon, `7` in the form `lines N`, `1` in the form `line N of`) and `32` in script comments.

## Decision

Add `bin/check-doc-line-number-refs`, a Python 3 script that uses only the standard library. It reads three shapes: `<script>:N`, `<script> lines N` and `line N of <script>`, with ranges and lists, for paths under `bin/` and `ibl5/bin/`. It reads markdown under `.claude/` and `ibl5/docs/`, ADRs included, and the full-line `#` comments of `bin/` files outside fixture directories. Inside a markdown code fence it reads only `#` comment lines, because the rest is commands or captured output. A citation that also sits on a line the diff removes is carried over, pooled over the whole diff, so a moved paragraph passes. Changing the number makes the citation new. A line can opt out with `line-ref-ok: <reason>`, where the reason has `15` or more characters. The scan is on-touch with no baseline file. It loads the added-line logic from `bin/check-doc-counts`.

CI placement has two parts. `--self-test` runs in the `static-guards` job of `.github/workflows/tests.yml`. `--since=HEAD^1` runs in `.github/workflows/pr-meta-checks.yml`, because `static-guards` has no PR base. `bin/run-meta-checks-local` runs the same scan before a push.

## Alternatives Considered

- **Extend `bin/check-doc-counts`.** Add a rule to the count gate. Rejected because that gate skips ADRs and passes a claim that is true today, while this gate must read ADRs and rejects a citation even when it is correct.
- **Whole-tree scan with a baseline file.** Check every doc on every run. Rejected because ADRs are append-only, so their old citations would sit in the baseline for good.
- **Text match on the cited line.** Check that the line still holds the same text. Rejected because the number alone does not say what the author meant to point at.
- **Markdown-only scan.** Skip script comments. Rejected because it misses the `32` citations found there.

## Consequences

- Positive: a PR that adds a citation fails with the file, the line and a message that says what to write instead.
- Positive: a replay with `--since` over `60` days of master, run on 2026-12-26 with a prototype, reported `25` citations (`11` in docs, `14` in script comments). Authors still write them.
- Negative: old citations stay until someone adds them again or changes the number.
- Negative: the gate does not read trailing comments on a code line, docstrings, citations of files outside `bin/`, or workflow comments.
- Negative: the gate depends on four private names in `bin/check-doc-counts`. A rename there turns this gate's self-test red.

## References

- `bin/check-doc-line-number-refs`
- `bin/check-doc-counts`
- `bin/run-meta-checks-local`
- `.github/workflows/tests.yml`
- `.github/workflows/pr-meta-checks.yml`
- Backlog issue [backlog#2402](https://github.com/a-jay85/IBL5-backlog/issues/2402)
