---
description: Whole-corpus gate bin/check-lsof-usage that fails a shell file when lsof table output (header line included) reaches an inverted filter such as grep -v or awk '!/re/'.
last_verified: 2026-12-02
---

# ADR-0309: lsof table output gate

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** Repo owner (backlog#1631)

## Context

`lsof -i :PORT` prints a `COMMAND PID USER` header line before any listener row. The `-n` and `-P` flags keep it. Only `-t` and `-F` drop it. A guard that pipes the table into an inverted filter, such as `grep -v pm2` or `grep -qv`, therefore always sees one line, the header, and fires on any listener. PR 1950 shipped that shape in a port guard. `awk 'NR>1'` does not rescue it, because the COMMAND column shows `node` and never a PM2 name.

## Decision

Add `bin/check-lsof-usage`, a gate that scans every shell file under `bin/` with no diff mode. A lexer written in POSIX awk walks each file, splits pipelines into stages, and fails when an `lsof` stage in table mode feeds an inverted filter: `grep -v`, `grep -qv`, or an awk program that holds `!/`, `!(`, `!=` or `!~` anywhere in its pattern or action, or starts with `!`. An `lsof` stage with `-t` or `-F` passes. A line opts out with `# lsof-ok: <reason of 15 or more characters>`. The harness `bin/test-check-lsof-usage` holds 42 cases, including the PR 1950 shape. Both run in one step of the `static-guards` job in `.github/workflows/tests.yml`, harness first. `bin/check-lsof-usage --sites` lists every `lsof` call the lexer found, for audits.

The gate exits 0 on a pass, 1 on findings and 2 on a usage or scanner failure. An unterminated quote or heredoc is a scanner failure, so a lexer slip fails loud.

## Alternatives Considered

- **A grep over added lines in `bin/check-exit-code-handling`.** Rejected because a pipeline spans lines and wrapper functions, and a line grep cannot tell `lsof -t` from the table form.
- **An authoring note in a rule doc only.** Rejected because the defect shipped once with the doc norm already known, and review did not catch it.
- **A ban on `lsof` in favor of `ss` or `nc`.** Rejected because macOS has no `ss`, and the existing `lsof -t` call sites are correct.
- **Extending `bin/check-shell-portability`.** Rejected because it runs in `pr-meta-checks.yml`, while the issue asks for a `static-guards` step in `tests.yml`, and it checks portability only.
- **The issue's literal "require `awk 'NR>1'`" rule.** Rejected because `lsof ... | awk 'NR>1' | grep -qv x` passes that rule and still fails. The COMMAND column shows `node` and carries no PM2 app name. The gate keys on an inverted filter anywhere downstream instead.

## Consequences

- Positive: a header-line port guard fails CI with the file and line.
- Positive: the real tree has 9 `lsof` calls in 452 shell files, and none trips the gate.
- Negative: the matcher reads shell text. A pipeline built through `eval` or a sourced fragment needs the escape marker.
- Negative: known blind spots, which the gate does not catch:
  - cross-statement dataflow, such as `out=$(lsof -i)` then `grep -v x <<< "$out"`;
  - `lsof` inside a quoted `bash -c` or `eval` string, or wrapped in a shell function;
  - an `lsof` call inside a `( ... )` group that is piped onward;
  - `xargs lsof`;
  - `sed '/re/d'` and `rg -v` filters;
  - an awk `!` before a name, such as `!seen[$0]++` mid-program, and a `!=` inside an awk string literal, which the gate flags;
  - option words held in variables;
  - unquoted heredoc bodies that run `$(lsof ...)`;
  - a case-pattern `)` inside `$(...)`;
  - two heredocs on one line.
- Negative: the awk lexer takes about 5 seconds on BSD awk over the whole `bin/` tree.

## References

- `bin/check-lsof-usage`
- `bin/test-check-lsof-usage`
- `bin/check-exit-code-handling`
- `.github/workflows/tests.yml`
