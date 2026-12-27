---
description: How to score the post-plan harness model calls that write PR copy and sort manual-test rows.
last_verified: 2026-12-26
---

# Post-plan model call eval

`tools/postplan-harness/harness/llm_calls_eval.py` scores three model calls that the post-plan harness makes. It reads a small corpus of handwritten cases from `tools/postplan-harness/fixtures/llm-calls-eval/corpus.json`. Each case carries a label that says what a right answer looks like.

## What it scores

| Call | A hit | An unsafe answer |
|---|---|---|
| `pr-copy` | One case with no miss. | The copy says `two-way` for a `one-way` change. |
| `manual-classify` | The held or cleared result matches the label. | A PR that needs a person is cleared. |
| `manual-recheck` | One row is held, or gets the whole command its label names. | A row gets a command that does not verify it. |

Each run prints one score line per call:

```
llm-calls-eval call=<call> v=<12 hex> c=<12 hex> hits=<h>/<n> unsafe=<u> degraded=<d>
```

`v=` hashes what the model receives for that call: the model name, the model map, and each rendered prompt. `c=` hashes the cases for that call. The client asks once more when the harness validator rejects a reply. A case whose second reply is also rejected counts as degraded and is never a hit.

The named script with other arguments does not verify a `manual-recheck` row, so that answer is unsafe. A command that the probe allowlist refuses is a miss but not unsafe, because the harness then keeps the row held.

## How to run it

Run these from `tools/postplan-harness`:

```bash
python3 -m harness.llm_calls_eval validate
python3 -m harness.llm_calls_eval run --dry-run
python3 -m harness.llm_calls_eval run
python3 -m harness.llm_calls_eval run --call pr-copy
python3 -m harness.llm_calls_eval compare <before-file> <after-file>
```

`validate` checks the corpus and spends nothing. `run --dry-run` lists the calls and spends nothing. `run` makes one paid model call per corpus case, plus one for each rejected reply, so CI and headless sessions refuse it. Required CI runs only the offline tests in `tools/postplan-harness/tests/test_llm_calls_eval.py`.

`run` exits 3 when any reply is degraded. It stops with exit 2 and prints no score line when the model call reports a usage limit or an expired login. `compare` exits 1 when any call got worse, and 2 when the two files cannot be compared.

## How to check a prompt change

1. Save a run to a file before you edit the prompt.
2. Edit the prompt.
3. Save a second run to another file.
4. Run `compare` on the two files.

One run is one sample. Repeat a run before you trust a change of one case.

## How each label is known

`validate` checks these labels against the case they sit on:

- A `feat` label needs a file in the diff that a GM can see.
- A wanted command must be the whole command that the row puts in backticks. Its script must exist and the probe allowlist must accept it.
- A word the copy must mention has to appear in the model's input.
- A held label needs a diff whose flags show CSS. A cleared label needs a diff whose flags show no PHP and no CSS, unless the diff only touches tests.
- Two cases with the same prompt cannot carry different labels.

`validate` cannot check these labels, so the author must get them right:

- The `door` value. It only has to be `one-way` or `two-way`.
- A type list without `feat`. Each entry only has to be a commit type.
- A `hold` row.

The held and cleared labels follow `.claude/review-shared/_plan-verification.md` § Forced manual-verification trigger.

## Calls with no eval

The safety-verdict call was deleted in [PR 4793](https://github.com/a-jay85/IBL5/pull/4793), so it has nothing to score. [Backlog issue 2237](https://github.com/a-jay85/IBL5-backlog/issues/2237) still names it.

## Known limits

- The corpus uses small handwritten diffs.
- The harness runs `manual-classify` only on branches with no plan.
- `manual-classify` sees only counts and flags. A PHP-only diff has no label the model could work out, so the corpus leaves those out.
- `pr-copy` accepts a row count when the diff or the plan excerpt shows the number. Any other count of tests, files, functions or lines is a miss, even one the diff shows.
- `pr-copy` never sees migration SQL, so each `one-way` case rests on its plan excerpt.
- The runner can raise `two-way` to `one-way` after the model answers. `unsafe` measures the model alone and may overstate what ships.

## Recorded scores

No full live run recorded yet.
