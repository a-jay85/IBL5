---
description: Whole-tree CI gate that fails when a tracked doc cites a method or function name that no tracked code uses outside comments.
last_verified: 2026-12-13
---

# ADR-0313: Docs symbol-reference gate

**Status:** Accepted
**Date:** 2026-12-02

## Context

Backlog issue 1621 collected review occurrences where a doc named a method or helper that no longer existed. Readers and agents followed the doc to a dead API. `bin/check-docs` already checks dead paths in docs. It does not check names inside code spans or PHP examples. One occurrence, `setQueryResult`, survived only in a docblock, so a plain word search over the code would still have found it.

## Decision

`bin/check-docs-symbol-refs` runs in the `static-guards` job of `.github/workflows/tests.yml`, right after its self-test `bin/test-check-docs-symbol-refs`. It pulls two shapes from tracked docs. The first is a member or call shape inside an inline code span. The second is a `->name(` or `::name(` call inside a php fence. It looks each name up, ignoring case, in the words of every tracked non-markdown file after comments are stripped. A name found only in a comment counts as unknown. A doc marks an intentional placeholder with `<!-- symref-ok: <reason, 15+ chars> -->` on the line, or on the line directly above a php fence. ADRs, archives, fixtures, migration notes and history or audit docs are out of scope.

## Alternatives Considered

- **Look names up by definition (`function name`, `def name`).** Rejected because a measured pass gave 278 live-doc hits, and 269 of them were real names: SQL functions, PHP builtins and PHPUnit methods.
- **Extend `bin/check-docs`.** Rejected because that gate is a 2669-line PHP script in a different workflow, and its scope lists skip `engine/docs/`. A code-corpus lookup would give it a second job.
- **An allowlist file for exemptions.** Rejected because it drifts from the docs. The per-line marker sits beside the name it excuses and goes away with that line.
- **PHP `token_get_all` for comment stripping.** Rejected because it only covers PHP and needs PHP on the runner. The gate is Python 3 stdlib with one hand-written stripper for PHP, C-style and hash-comment languages.

## Consequences

- Positive: a doc that cites a dead method or function fails CI before review.
- Positive: the gate catches a name that lives on only in a comment.
- Negative: a stale name that is still a plain code word, such as a string or a variable, passes.
- Negative: four of the five backlog occurrences cannot fail any name-existence check: unbackticked prose (occurrence 1), prose column names, wrong arity of a real helper, and a real function that only tests call. The fixtures pin all four as known passes, with the reason beside each in `bin/fixtures/docs-symbol-refs/occurrences/SOURCES.txt`.
- Positive: the PHP stripper copies inline HTML outside `<?php`, and heredoc and nowdoc bodies, as is. An apostrophe there cannot open a fake string that turns a later real string into a comment opener and hides real code.
- Negative: the stripper is still a hand-written scanner. A PHP construct it does not model can keep extra words, which only lets a stale name pass.

## References

- `bin/check-docs-symbol-refs`
- `bin/test-check-docs-symbol-refs`
- `bin/fixtures/docs-symbol-refs/occurrences/SOURCES.txt`
- `.github/workflows/tests.yml`
- `bin/check-docs`

## Addendum 2026-12-13: SQL, C, HTML comments and Python docstrings

Backlog issue 2289 found two gaps from the first version. Files ending in `.sql`, `.c`, `.h` and `.html` had no comment style, so their comments vouched for names. Python used the hash style, so docstrings vouched for names too.

The gate now strips SQL `-- ` (only with whitespace after it, as MySQL and MariaDB read it), `#` and `/* */` comments outside quoted strings and backtick identifiers. A `/*!` versioned comment stays code because MariaDB runs it. `.c` and `.h` use the C-style stripper. `.html` and `.htm` drop `<!-- -->` comments. Python files, by extension or by a python shebang, get their own style: the gate blanks each triple-quoted string that stands alone as a statement, found with the stdlib `ast` module, then strips `#` comments. A file `ast` cannot parse keeps its docstrings and the gate prints a note naming it.

The gate now uses three tools to strip comments. Python docstrings come from `ast`, HTML comments from one regex, and the rest from the hand-written scanner. Inline `<script>` and `<style>` comments stay in the corpus.

On the tree on 2026-12-13, the old and new gate both reported 0 findings. The set of known words went from 104568 to 103879.
