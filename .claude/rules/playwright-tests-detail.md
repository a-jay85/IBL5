---
description: What bin/check-playwright-weak-assertions flags, what it skips, and how to keep a flagged line. Companion to playwright-tests.md.
last_verified: 2026-12-02
paths: "bin/check-playwright-weak-assertions"
---

# Playwright Tests: Weak-Assertion Gate

CI runs `bin/check-playwright-weak-assertions` on every pull request. It judges only what the PR adds, so older specs stay as they are until someone edits them. It flags three shapes:

- `uncounted-first`: a `toBeVisible` or `toBeAttached` check on a `.first()` or `.last()` locator, inline or through a `const`, when the same test never reads that selector's count with `toHaveCount(` or `.count()`. Pin the count, or assert on the element's content.
- `loose-min-bound`: `toBeGreaterThanOrEqual(N)` when a comment within 3 lines above says N plus something more. Assert the full number the comment describes.
- `no-content-assertion`: a test whose every matcher checks presence, absence, status 200, a loose count or header text. Add one assertion on page-specific data. The gate judges a test when the PR adds its `test(` line or one of its assertion lines. It skips a test that calls its own `assert*` or `expect*` helper. The PHP and console error checks do not count as such a helper.

A locator that names data counts as content unless it targets a header: `getByText`, `getByLabel`, a literal `getByRole` name or `hasText`, an `href` selector, or an attribute value holding a digit. The first and third shapes skip `ibl5/tests/e2e/smoke/` and `ibl5/tests/e2e/security/`.

To keep a flagged line, put `// e2e-hygiene-allow: <reason of 20+ chars>` on it or on the line above. Run `bin/check-playwright-weak-assertions --pr` before you push. With no arguments it lists every hit in the tree. Why: ADR-0317.
