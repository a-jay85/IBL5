---
description: Shared review rubric and false-positive filter used by /pr-review and /security-audit.
last_verified: 2026-12-24
---

# Review Rubric and False-Positive Filter (shared)

Source of truth for confidence scoring. Used by `/pr-review` Step 4, `/security-audit` Step 4, `bin/code-slice-review`, `bin/automouse/prompt-judge` and `bin/automouse/prompt-impl`. Do not edit without checking each caller.

## Thresholds

| Review type | Drop findings scored below |
|---|---|
| Code review | **80** |
| Security audit | **75** |

## Scoring scale (0-100)

Used by every caller except `/pr-review`, which has its own guide below. When the parent command passes issues to the Haiku scoring agent, pass **this section and the Thresholds table above**. Leave out the full Automatic Zero and false-positive lists below. Review agents have already filtered those categories; the scoring agent only needs the scale.

Score each finding 0-100 using the rubric below:

- **0**: False positive that doesn't survive light scrutiny, or caught by the **Automatic Zero** list below. A pre-existing defect is scored on its merit as a defect; its age is reported only through the `preexisting` flag.
- **25**: Suspicious but likely mitigated. Variable constrained elsewhere; pattern present but unexploitable in context.
- **50**: Moderately confident. Pattern present but exploitation requires specific conditions that may not apply. Stylistic issue not explicitly called out in a project rule (`.claude/rules/*.md`).
- **75**: Highly confident. Double-checked and verified as a real issue that will happen in practice. Directly stated in a project rule (`.claude/rules/*.md`) or clearly present with no visible mitigation.
- **100**: Absolutely certain. Direct user input flows to SQL / HTML / file / state-change with zero sanitization or validation.

For rule-cited issues: **verify the rule is actually stated in the cited `.claude/rules/*.md` file**. Do not invent rules.

Return ONLY valid JSON: `[{"n": 1, "score": 75, "preexisting": false}, {"n": 2, "score": 0, "preexisting": false}, ...]`

## Code-review scoring guide

`/pr-review` Step 4 only. Every other caller of this file uses the Scoring scale above. `/pr-review` passes the scorer this section and the Thresholds table, and never the Scoring scale.

Judge each finding on two separate questions. Do not run tools.

**score (0-100)**: how sure are you that the finding describes a real defect?

- Give 80 or more when the finding names a concrete input or state, and the code as described would then do the wrong thing with nothing shown to stop it. The input may be rare.
- How rare the input is, how small the harm is, and whether the defect is older than the PR do not lower the score.
- Give 50 when it is unclear whether the bad state can occur or whether something else stops it.
- Give 25 or less when the finding itself says something stops it, or no failing input is named.
- For `kind: "other"`, score how sure you are that what the finding says is true. Give 80 or more when it quotes the wrong text and names the code, file or rule that proves it wrong.

**kind**: `"behavior"` when a program, page, script, check or agent instruction does or causes the wrong thing. `"other"` for comments, docs, test wording, naming, code layout, type notes, and future risks where no input fails today.

**preexisting**: `true` only when the defect clearly existed before the PR. Code the PR moved or copied unchanged counts as existing before.

Return ONLY valid JSON: `[{"n": 1, "score": 85, "kind": "behavior", "preexisting": false}, {"n": 2, "score": 50, "kind": "other", "preexisting": false}, ...]`

## Pre-existing defects and labels

The scorer returns `[{"n": 1, "score": 75, "preexisting": false}, ...]`. `preexisting` is `true` only when the defect clearly existed before the PR (unchanged line, bug not introduced by the diff). A missing or non-boolean value reads as `false`.

Every finding that survives gets exactly one label. A `behavior` finding that cleared the threshold is never lowered to `Nit`, except one that only Agent B reported and called `nit`. A missing or unknown `kind` reads as `behavior`, and a missing `severity` reads as `important`:

| Label | Rule | Holds auto-merge |
|---|---|---|
| `Important` | score at or above the threshold, unless all three pre-existing conditions hold or the second or third `Nit` case applies | yes, as before |
| `Pre-existing` | score at or above the threshold AND reviewer said `pre-existing: yes` AND scorer said `"preexisting": true` AND the anchor is not a `+` line of the PR diff and not in a file the PR adds (the posting helper enforces this; an off-diff or line-0 anchor on an existing file keeps the label) | no |
| `Nit` | `/pr-review` only; reviewer said `severity: nit` AND either 60 <= score < 80, or score >= 80 with scorer `"kind": "other"`, or score >= 80 and only Agent B reported it | no |

Agent B's own `nit` is trusted because its job is to report small bugs too. In a replay of 13 past PRs, none of the 22 `behavior` findings it called `nit` was worth holding a merge. A finding that Agent A or E also reported follows the rule for theirs.

A merged entry (one defect that two or more agents reported) never does worse than its best single report:

- `severity` is `important` if any of them said `important`. When that entry scores 60 to 79 and any of them said `nit`, label it `Nit`, because that agent's report alone would have posted.
- `pre-existing` is `no` if any of them said `no`.
- `other instances` is the union of every merged report's list. It is `none` only when all of them said `none`.

`/pr-review` Step 4 lists how the remaining fields merge.

Any disagreement among the three pre-existing conditions falls back to `Important`. Security findings are never `Nit`. Below 60, or below threshold without a `nit` hint, a finding is dropped as before. At most 5 nits post per PR (highest score first), except that `/pr-review` posts every nit scored 80 or more (its Step 7 raises `PRF_NIT_CAP`). Posted findings sort `Important`, `Nit`, `Pre-existing`. The posting helper writes a `<!-- label: <label> -->` line on every finding. Arming condition (11) skips `nit` and `pre-existing`.

---

## Automatic Zero (apply before any other scoring)

If the finding would be caught by any of the rules listed below, score 0 immediately. These rules run in PostToolUse and CI — a merged PR cannot violate them, so by definition every "finding" in these categories is a false positive.

**PHPStan level max + strict-rules + bleedingEdge:**
Catches type errors, loose comparisons (`==`/`!=`), unused imports, unreachable code, PHPDoc/return type mismatches, missing declarations, structural errors.

**IBL5 custom PHPStan rules:**

| Rule identifier | What it catches |
|---|---|
| `ibl.missingStrictTypes` | Missing `declare(strict_types=1)` |
| `ibl.bannedNumberFormat` | `number_format()` calls outside `StatsFormatter` |
| `ibl.bannedNukeGlobal` | Direct `is_user`/`is_admin`/`cookiedecode`/etc. outside `NukeCompat`/`LegacyFunctions`/`PageLayout` |
| `ibl.bannedBeginTransaction` | Direct `begin_transaction()` in repository subclasses (use `$this->transactional()`) |
| `ibl.unescapedOutput` | `echo`/`<?=` in Views without `HtmlSanitizer::e()` wrapping |
| `ibl.rawSuperglobal` | `$_GET`/`$_POST`/`$_REQUEST`/`$_COOKIE` outside `*Controller.php`, `*ApiHandler.php`, `Security/CsrfGuard.php` |
| `ibl.inlineCss` | `<style>` blocks or `style="..."` attributes in PHP string literals (except `style="--` CSS custom properties) |
| `ibl.deprecatedHtmlTag` | `<b>`, `<i>`, `<center>`, `<font>`, `<u>` in PHP string literals |
| `ibl.requireOnce` | `require_once`/`require`/`include_once`/`include` in `classes/**` |
| `ibl.meaninglessAssertion` | Empty test bodies, `assertTrue(true)`, mocks without `->expects()`/`->method()` |
| `ibl.cookieBeforeHeader` | `$cookie[...]` access before `PageLayout::header()` in the same function |

---

## E2E spec patterns to flag (Agent D)

No runner starts Agent D. A reviewer applies this list by hand, and anchors on these named anti-patterns when scoring an E2E finding:

| Anti-pattern | Detection signal | Section |
|---|---|---|
| Same-page-success-only | Happy-path `*-submission.spec.ts` test asserts on `.alert--success`/`.voting-submission-success`/etc. without a cross-page navigation, API read-back, or `submitFormAndAssertEffect` call | 1 |
| Generic-fallback assertion | `expect(loc).toBeVisible()` on `body`, `.ibl-content`, `#main`, or selectors present on every error template | 2 |
| Header-text assertion | `toContain('IBL')`, `toHaveTitle(/IBL/i)` as the only discrimination in a non-smoke test | 2 |
| Uncounted `.first()` | `.first()` used where the test name implies multiple items, with no `toHaveCount` or count check | 2 |
| New UI branch w/o spec | Production diff adds a new phase-gated state / admin-only module / HTMX-swapped tab / conditional `<details>`/modal, spec diff has no matching `test(...)` block setting that state | 3 |

---

## IBL5-specific false positives (score 0-25)

Apply after the Automatic Zero list. Agent B applies neither list itself. `/pr-review` Step 4 applies both to Agent B's findings before it merges and scores them.

- `BaseMysqliRepository` variables — already parameterized via prepared statements
- Test files (`tests/` directory) — not production attack surface
- Integers in `strict_types=1` files with typed parameters — PHP enforces the type
- `echo` in CLI scripts — no web context, no XSS
- `$db->sql_query()` with fully hardcoded strings (no variables)
- API handlers already using `ApiKeyAuthenticator` — CSRF exempt
- GET-only read handlers — CSRF exempt
- Changes in functionality that are likely intentional or directly related to the broader change
- Issues called out in a project rule but silenced by explicit opt-out comments (e.g. `// phpcs:ignore`, `@phpstan-ignore-next-line`)
- `tests/e2e/smoke/**/*.ts` flagged for Section 2 generic-visibility assertions — smoke tests legitimately assert "page loads" via generic selectors; Agent D should already exempt these, but if one slips through it scores 0
- Error-path tests (`test('...invalid...'/'...too few...'/'...duplicate...')`) flagged for missing POST-effect — they intentionally verify absence of effect
- Helpers returning null/empty arrays as legitimate sentinels (`getOptional…`, `findIf…`) flagged for "missing assertion" — sentinel returns are by design
