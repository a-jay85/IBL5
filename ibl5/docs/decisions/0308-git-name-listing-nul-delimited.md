---
description: Script code that reads a git path listing passes -z and splits on NUL; bin/check-git-name-only-quoting enforces it on added and touched lines.
last_verified: 2026-12-26
---

# ADR-0308: Git name listings are NUL-delimited

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** Repo owner (backlog#1628)

## Context

Reviews found the same defect three times. PR 3363 had two: `conflict_fix.py` split a `git diff --name-only` result on whitespace, and `bin/postplan-fix` captured two name listings with no `-z`. PR 3449 had one: `bin/lib/pr-cycle-watch.sh` read `git merge-tree --name-only` output line by line.

Git quotes a path that holds non-ASCII bytes, a double quote or a backslash in name listings. On git 2.55 the default output prints `café.php` as `"caf\303\251.php"` and `q"u.sh` as `"q\"u.sh"`. Setting `core.quotepath=off` unquotes only the non-ASCII name. The quote and the backslash stay escaped, and a name with a space is never quoted, so a whitespace split breaks it. A whole-tree run of the gate on 2026-12-02 reports 132 hits. Each hit is one unsafe git call, and one statement can hold two.

## Decision

Script code that reads a git path listing passes `-z` and splits on NUL. `bin/check-git-name-only-quoting` enforces this on added and touched lines only. It scans `bin`, `ibl5/bin`, `.claude/review-shared/scripts`, `.github/workflows` and `tools`, in shell, workflow YAML `run:` steps and Python argv lists. The diff gate runs in `.github/workflows/pr-meta-checks.yml` and its harness runs in the `static-guards` job of `.github/workflows/tests.yml`.

The gate triggers on `--name-only`, `--name-status` and `ls-files`. It accepts `-c core.quotepath=off` as a partial fix because backlog#1628 asks for it, and its message names `-z` as the complete fix. A `-z` outside the git call's own arguments, such as `| sort -z` or `xargs -0`, does not count.

Exempt: comments, quoted text outside `$(...)`, `[ -n "$(git ...)" ]` emptiness tests, `| wc -l` counts, `--quiet`, `--exit-code`, `--error-unmatch`, output sent to `/dev/null`, and Python docstrings. A statement opts out with `# git-names-ok: <reason>`, and an empty reason is a hit. Test harnesses, `fixtures/` and `tests/` paths are excluded because they hold deliberate bad forms.

## Alternatives Considered

- **A whole-tree gate.** Rejected because it needs 132 call fixes at once, including two held Python files and files in four open PRs.
- **A committed baseline allowlist.** Rejected because its entries key on line positions that move on every edit, and two PRs merged together can turn master red.
- **Extend `bin/check-loop-stdin-consumed-by-child`.** Rejected because it would mix two unrelated rules in one file.

## Consequences

- Positive: a new unquoted name listing fails the PR with the file and line.
- Positive: the existing sites never block a PR that leaves their files in place.
- Negative: the wrapper diffs each file by its new path only. A renamed or copied file reads as new, so a plain `git mv` of a script turns every old site in it into a hit. Harness case `since_rename_reports_old_sites` pins this until the wrapper passes both paths to `git diff -M`.
- Negative: the existing sites stay until the follow-up sweep issue filed with this change lands.
- Negative: the matcher reads text. It misses heredoc bodies, `eval`, a git binary held in a variable (`$GIT diff`), git aliases and `git status --porcelain`.

## References

- `bin/check-git-name-only-quoting`
- `bin/lib/git-name-only-quoting.py`
- `bin/test-check-git-name-only-quoting`
- `bin/check-pipefail-assignment-guard`
- `bin/check-loop-stdin-consumed-by-child`
- `.github/workflows/tests.yml`
- `.github/workflows/pr-meta-checks.yml`

## Addendum 2026-12-26: renames are diffed against the old path

The third Consequences bullet no longer describes renames. It said the wrapper diffs each file by its new path only, so a plain `git mv` turns every old site into a hit.

The wrapper now passes both paths to `git diff -M` for a rename, so unchanged lines do not block. Harness case `since_rename_skips_old_sites` pins this. It replaces `since_rename_reports_old_sites`, which no longer exists.

Some files are still treated differently:

- A rename that changes how the file is scanned, such as `notes.txt` to `notes.sh`, is scanned whole.
- A copy is diffed by its new path only and scanned whole.
- A renamed symlink is skipped.

The Decision section also says the gate enforces on added and touched lines only. The `static-guards` job in `.github/workflows/tests.yml` now also runs `bin/check-git-name-only-quoting --all --stats` on the whole tree (backlog#2201). A site on an untouched line blocks too.
