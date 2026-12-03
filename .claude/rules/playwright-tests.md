---
description: Playwright E2E testing rules, Docker requirements, and actionability pitfalls.
paths: ibl5/tests/e2e/**/*.ts
last_verified: 2026-12-02
---

# Playwright E2E Testing Rules

Production-learned pitfalls (CSRF/session isolation, hx-boost waits, PRG `waitForURL` races, selector clashes, seed traps) live in the companion `playwright-gotchas.md`.

## Commands

```bash
cd ibl5 && bun run test:e2e          # all tests
cd ibl5 && bun run test:e2e:headed   # visible browser
cd ibl5 && bun run test:e2e:ui       # interactive UI mode
cd ibl5 && bunx playwright test tests/e2e/smoke/public-pages.spec.ts   # one file
cd ibl5 && bun run test:e2e:serial   # --workers=1 --retries=2, to isolate flakes
```

Use `test:e2e:serial` to decide whether an intermittent failure is a genuine bug or a parallelism artifact **before** investigating further.

## Prerequisites (before any E2E work)

1. **Docker running:** `docker compose ps` — if down, `docker compose up -d`.
2. **`.env.test` exists** with valid credentials — copy from `.env.test.example` if missing.
3. **CSS is rebuilt automatically.** The watcher covers saves and git hooks cover checkout, rebase, and merge. Run a manual build only as a fallback when both are unavailable; the command is in `.claude/rules/css-auto-rebuild.md`.

## Test Categories

| Category | Directory | Purpose | When |
|----------|-----------|---------|------|
| Smoke | `smoke/` | Pages load, key elements render, no PHP errors | New page, View refactor, post-change error check |
| Flow | `flows/` | Multi-step interactions (auth) | Trading, depth chart, free-agency bidding |

## File Structure Templates

```typescript
// PUBLIC SMOKE — no auth
import { test, expect } from '@playwright/test';
import { publicStorageState } from '../helpers/public-storage-state';
test.use({ storageState: publicStorageState() });   // prevents DevAutoLogin

test('page loads', async ({ page }) => {
  await page.goto('modules.php?name=ModuleName');
  await expect(page.locator('.ibl-title').first()).toBeVisible();
});

// AUTHENTICATED SMOKE — stored auth state
import { test, expect } from '../fixtures/auth';
test('protected page loads', async ({ page }) => {
  await page.goto('modules.php?name=ProtectedModule');
  await expect(page.getByText('Sign In')).not.toBeVisible();
  await expect(page.locator('.ibl-data-table').first()).toBeVisible();
});

// FLOW with state control — appState auto-restores after each test
import { test, expect } from '../fixtures/auth';        // or '../fixtures/public' for public+cookie state
test.beforeEach(async ({ appState, page }) => {
  await appState({ 'Allow Trades': 'Yes' });
  await page.goto('modules.php?name=Module');
});
```

## Auth Patterns

| Scenario | Import from | Extra setup |
|----------|-------------|-------------|
| Public, no state control | `@playwright/test` | `test.use({ storageState: publicStorageState() })` (from `../helpers/public-storage-state`) |
| Public, with state control | `../fixtures/public` | None (cookie-based `appState`) |
| Authenticated | `../fixtures/auth` | None (stored auth state + cookie `appState`) |

**Never** call the login flow inside a test, and never import from `@playwright/test` for an authenticated test; use the auth fixture. `auth.setup.ts` runs first and saves state to `playwright/.auth/user.json`.

### Shared server session — never mutate it; test the isolation invariant

All authenticated workers share ONE server-side PHP session (the pinned PHPSESSID in `playwright/.auth/user.json`). Per-context cookie jars are isolated; **the server session is not — anything an authenticated test writes into `$_SESSION` leaks into every other concurrent authenticated test.** This is why the auth fixture forbids logout tests, and what broke PR #878 (a test switching `?league=olympics` wrote `$_SESSION['current_league']`, flipping every parallel test into Olympics context).

For any **global mode/context switch** (league, impersonation, admin-mode, feature flag) read by shared infrastructure:

1. **Production code** persists the switch per-request (cookie + in-memory), never in `$_SESSION`. See `League\LeagueContext::setLeague()`.
2. **Tests** cover the *negative invariant*: open a second context sharing the same storageState and assert the switch in context A does NOT change what context B resolves. Canonical: `tests/e2e/flows/league-context-isolation.spec.ts`. Assert against the RAW server response (`context.request.get(...)`) when the signal lives in markup Alpine/HTMX strips from the live DOM.

## PHP Error Detection (Mandatory)

Every smoke test **must** check for PHP errors on the pages it visits:

```typescript
const PHP_ERROR_PATTERNS = ['Fatal error', 'Warning:', 'Parse error', 'Uncaught', 'Stack trace:'];
const body = await page.locator('body').textContent();
for (const pattern of PHP_ERROR_PATTERNS) {
  expect(body, `PHP error "${pattern}" found on ${url}`).not.toContain(pattern);
}
```

A dedicated "no PHP errors" test that loops over all the file's URLs (like `public-pages.spec.ts`) is preferred.

## Locator Best Practices

**Preference order** (stable → fragile): `getByRole` → `getByText` → `getByLabel` → `getByTestId` → semantic CSS class (`.ibl-data-table`) → structural selectors (avoid).

**Stable IBL5 classes:** `.ibl-title`, `.ibl-data-table`, `.ibl-card`, `.trading-team-select`, `.trading-roster`, `.trade-offer-card`, `.player-stats-card`.

**Avoid:** fragile structural selectors (`table:nth-child(3) tr:first-child td`), layout-dependent selectors that break on responsive changes, PHP-Nuke legacy table-layout wrappers.

## Assertion Patterns

**Prefer web-first assertions.** They retry until the condition holds or times out. `bin/check-e2e-hygiene` blocks every `expect(await loc.count())` read, split lines and `expect.soft` included. Use `toHaveCount(N)` for an exact count. For other matchers use `expect.poll(() => loc.count())` and move a message into `{ message }`. Inside `toPass`, add `// e2e-hygiene-allow: <reason>`. The gate misses a count stored in a variable first, so avoid that by hand.

```typescript
await expect(page).toHaveTitle(/IBL/i);
await expect(page.locator('.ibl-data-table').first()).toBeVisible();
await expect(page.locator('select option').first()).toBeAttached();   // DOM-only: <option>, <datalist>, hidden inputs
await expect(page.locator('.ibl-title')).toContainText(/standings/i);
await expect(page.getByText('Sign In')).not.toBeVisible();
await expect(page.locator('.trading-roster')).toHaveCount(2);
await expect.poll(() => page.locator('option').count()).toBeGreaterThanOrEqual(28);   // "at least N": poll so it retries
```

**Anti-patterns:**
```typescript
expect(await loc.count()).toBeGreaterThan(0);   // ❌ no retry; use await expect.poll(() => loc.count()).toBeGreaterThan(0)
expect(await loc.count()).toBe(1);              // ❌ use await expect(loc).toHaveCount(1)
await expect(sel.locator('option').first()).toBeVisible();   // ❌ <option> never "visible"; use .toBeAttached()
```

## State Control for Phase-Dependent Tests

Tests depending on app state (season phase, trading open, trivia mode…) **set the state they need** rather than detecting-and-skipping, via the `test-state.php` endpoint (gated by `E2E_TESTING=1`). Authenticated → `appState` from `../fixtures/auth`; public → `appState` from `../fixtures/public` (cookie-based, no DB races). Both auto-restore: the cookie is BrowserContext-scoped, so no teardown hook exists.

**WARNING:** Never use `setState()` from `helpers/test-state` in a test. It writes the DB directly and races with parallel workers. Use the `appState` fixture. The one exception is code that reads `ibl_settings` through a repository and so never sees the `appState` cookie; see `playwright-gotchas.md` § Auth & state.

**Allowlisted settings:** `Current Season Phase`, `Current Season Ending Year`, `Allow Trades`, `Allow Waiver Moves`, `Show Draft Link`, `Trivia Mode`, `ASG Voting`, `EOY Voting`, `Free Agency Notifications`. Always include `'Current Season Ending Year': '2026'` when tests depend on CI seed data.

### Running one spec across several phases

`withPhases` (`ibl5/tests/e2e/fixtures/phase.ts`) makes one `describe` per phase, set in `beforeEach` via `appState` with `'Current Season Ending Year': '2026'`. Options: `{ test: publicTest }` for the public fixture, `{ extraState: {...} }` for extra settings. It multiplies its tests by `phases.length`; prefer `CONTRACT_BOUNDARY_PHASES` or single-phase blocks. Assert phase-sensitive content; module gates are unprovable here. Example: `ibl5/tests/e2e/smoke/phase-helper.spec.ts`.

**Serial mode:** Prefer splitting a spec into read-only (`smoke/`/`flows/`) and submission (`flows/*-submission.spec.ts`) files over file-level `test.describe.configure({ mode: 'serial' })`. Use serial only within one `describe` where tests genuinely share state. Canonical: `voting.spec.ts` / `voting-submission.spec.ts`. When asserting AJAX-updated DOM values inside a serial suite, capture the pre-action value first and assert the *change*, not an absolute value — earlier specs in a serial suite mutate shared state, so an absolute expectation is order-dependent and will flake.

## DO

1. Check PHP errors on every page a smoke test visits; add new pages to the error-check loop.
2. Keep smoke tests fast: one assertion per test, no complex interactions.
3. Register `page.route()` mocks **before** `page.goto()`/any navigation. Routes only intercept requests made after registration.

## DON'T

1. **Don't** skip tests due to season phase. Use `appState` (see the `setState()` warning above).
2. **Don't** use fragile structural selectors. Use roles, text, or stable classes.
3. **Don't** mutate production data (trades, form submits) without cleanup. Use `appState` for reversible settings, or `afterEach`/`afterAll` for created data.
4. **Don't** use `toBeVisible()`/`toHaveText()` on locators matching multiple elements, because strict mode throws. Use `.first()`, `.nth(n)`, or `.count()`.
5. **Don't** use `boundingBox()` to verify CSS like `width: fit-content`, because parent layout skews it. Use `page.evaluate(() => getComputedStyle(el).property)`.
6. **Don't** import `Page` from `../fixtures/auth` (it exports only `test`/`expect`). Use `import type { Page } from '@playwright/test'`.
7. **Don't** use `link.click()` for page-to-page navigation, because the managed nav-wait times out under parallel load. Extract `getAttribute('href')` and `page.goto(href)`.

## Mandatory: No Skips, No Silent Passes

These anti-patterns are mechanically enforced by `bin/check-e2e-hygiene` (CI: the `e2e-hygiene` check in `.github/workflows/pr-meta-checks.yml`, consolidated from the former `e2e-hygiene.yml`). Exceptions go in `.e2e-hygiene-skip-allowlist` (file-level) or inline `// e2e-hygiene-allow: <reason >= 20 chars>`. The skip ban matches any aliased test object (e.g. `nonAdminTest.skip(`, `setup.skip(`) as well as the literal `test.skip(`, so renaming the import is not an escape hatch. The only `.catch(() => false)` exception is `phase-gating-public.spec.ts`, where absence IS the test. `test.fail()` stays allowed: Playwright fails it once it starts passing. Banned forms:

```typescript
if (count === 0) { test.skip(true, 'No data'); return; }      // BANNED — hides failures
if (!(await form.isVisible().catch(() => false))) return;     // BANNED — swallows errors
if (count === 0) return;                                       // BANNED — bare return
if (count > 0) { assertA(); } else { assertB(); }             // BANNED — dual-path
if (count > 0) { await expect(el).toBeVisible(); }            // BANNED — true-only guard
await expect(page.locator('.a, .b').first()).toBeVisible();  // BANNED: comma fallback; anchor on the one selector the page always renders
expect(await loc.count()).toBe(3);  // BANNED: never retries
```

CI also runs `bin/check-playwright-weak-assertions` on PR lines. Rules and escape marker: `.claude/rules/playwright-tests-detail.md`.

## Shared Helpers

- **`helpers/navigation.ts`** `gotoWithRetry(page, url)` — retries up to 5× with back-off when PHP's built-in server returns blank pages under parallel load. Use instead of bare `page.goto()` in load-sensitive tests (e.g. mobile).
- **`smoke/htmx.spec.ts`** nav-marker pattern — set `data-htmx-marker` on `nav.fixed` before an action, check it persists to verify an HTMX swap (no full reload). Only works for inline-rendering forms (search, depth chart), not `HX-Redirect` forms.

## CI Workflow Notes

E2E runs in `.github/workflows/e2e-tests.yml`:

- **PHP built-in server** with `ibl5/router.php` replaces Apache (handles the single `api/v1/*` rewrite; returns `false` otherwise).
- **Seed data** in `ibl5/tests/e2e/fixtures/ci-seed.sql` — update when new tests need new tables/rows.
- **Bcrypt hashes contain `$`** that bash expands in unquoted heredocs. Use single-quoted heredocs (`<<'EOF'`) with `getenv()` in PHP, or pipe from PHP directly.
- **Secrets:** `IBL_TEST_USER`, `IBL_TEST_PASS` as repo secrets.

## Worktree & Environment Gotchas

- **`bin/test e2e`** is the front door. Inside a worktree it runs `bin/e2e-wt <slug>` with the slug derived for you; on the main checkout it runs `ibl5/bin/e2e-local`. Run `bin/wt-stack start <slug> --seed` first in a worktree, and stop it per `.claude/rules/workflow-continuity.md` § Worktree Setup.
- **`bin/e2e-wt <name>`** runs Playwright from the worktree's `ibl5/`. Test files and `BASE_URL` both resolve to the worktree, so TS changes are picked up with no extra steps. Call it directly for agent and background runs: `bash-guard` allows `run_in_background` only for a command matching `e2e-wt`.
- **Login/registration tests can trip auth throttling** (`auth_users_throttling` accumulates failures). If `auth.setup.ts` fails with "Too many login attempts": `DELETE FROM auth_users_throttling WHERE 1=1;`. CI is unaffected (fresh DB per run).

## Completion Criteria

1. Run the full suite: `cd ibl5 && bun run test:e2e`.
2. All pass — no skips, no silent passes, no `.only`.
3. Every smoke file includes PHP error-pattern checks.
4. Public tests use empty storageState; authenticated tests import from `fixtures/auth`.

## Visual Regression Manifest

`ibl5/tests/e2e/vr-manifest.ts` is the single source of truth for VR coverage; `visual-regression.spec.ts` consumes it — never add rows to the spec directly.

**Filenames** are derived mechanically by `snapshotFilename()` (desktop suffix and `default` state are elided):
```
{name}.png · {name}-mobile.png · {name}-{state}.png · {name}-tab-{tab.key}.png
{name}-{state}-mobile.png · {name}-tab-{tab.key}-mobile.png
```

**Add a module:** one `VrRow` in `VR_MANIFEST` (set `viewports`/`states`/`htmxTabs`), then run with `--update-snapshots` to generate the baseline PNG.

**Running VR locally needs its own config.** `playwright.config.ts` excludes the spec (`testIgnore: [… /visual-regression/ …]`), so a plain `bunx playwright test` never runs it. Use `cd ibl5 && bunx playwright test --config=playwright.visual.config.ts`, against a stack from `bin/wt-stack start <name> --seed` (stop it per `.claude/rules/workflow-continuity.md` § Worktree Setup). Baselines built from dev data mismatch CI wholesale.

**Coverage:** CI runs `bin/vr-changed-coverage` (`e2e-tests.yml`) to report VR rows missing for changed files.

**Baseline regen via the `update-baselines` label — add the label AFTER creating the PR.** `.github/workflows/e2e-tests.yml` bypasses its path filter only when `github.event.action == 'labeled'`. A PR created *with* the label fires `opened`, the path filter finds no source change, Visual Regression is skipped entirely, and the regen never runs. So never `gh pr create --label update-baselines` — create the PR, then add the label as a separate action (or remove and re-add it). Prefer this CI flow over local `--update-snapshots`; baselines must come from the CI seed.
