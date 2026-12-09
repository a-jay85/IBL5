---
description: Playwright E2E CI workflow notes (router, seed rows, bcrypt heredocs, secrets), the visual-regression manifest rules (filenames, adding a module, local runs, coverage) and the auth-throttling reset. Companion to playwright-tests.md, split out under ADR-0275.
paths:
  - "ibl5/tests/e2e/vr-manifest.ts"
  - "ibl5/tests/e2e/smoke/visual-regression.spec.ts"
  - ".github/workflows/e2e-tests.yml"
  - "ibl5/tests/e2e/fixtures/ci-seed.sql"
  - "ibl5/tests/e2e/auth.setup.ts"
last_verified: 2026-12-09
---

# Playwright: CI Workflow and Visual Regression

Companion to `playwright-tests.md`, which keeps the `update-baselines` label rule. This file loads on the VR manifest, the VR spec, the E2E workflow, the CI seed and `auth.setup.ts`.

## Visual Regression Manifest

`ibl5/tests/e2e/vr-manifest.ts` is the single source of truth for VR coverage; `visual-regression.spec.ts` consumes it. Never add rows to the spec directly.

**Filenames** are derived mechanically by `snapshotFilename()` (desktop suffix and `default` state are elided):
```
{name}.png · {name}-mobile.png · {name}-{state}.png · {name}-tab-{tab.key}.png
{name}-{state}-mobile.png · {name}-tab-{tab.key}-mobile.png
```

**Add a module:** one `VrRow` in `VR_MANIFEST` (set `viewports`/`states`/`htmxTabs`), then run with `--update-snapshots` to generate the baseline PNG.

**Running VR locally needs its own config.** `playwright.config.ts` excludes the spec (`testIgnore: [… /visual-regression/ …]`), so a plain `bunx playwright test` never runs it. Use `cd ibl5 && bunx playwright test --config=playwright.visual.config.ts`, against a stack from `bin/wt-stack start <name> --seed` (stop it per `.claude/rules/workflow-continuity.md` § Worktree Setup). Baselines built from dev data mismatch CI wholesale.

**Coverage:** CI runs `bin/vr-changed-coverage` (`e2e-tests.yml`) to report VR rows missing for changed files.

## CI Workflow Notes

E2E runs in `.github/workflows/e2e-tests.yml`:

- **PHP built-in server** with `ibl5/router.php` replaces Apache (handles the single `api/v1/*` rewrite; returns `false` otherwise).
- **Seed data** in `ibl5/tests/e2e/fixtures/ci-seed.sql`. Update it when new tests need new tables/rows.
- **Bcrypt hashes contain `$`** that bash expands in unquoted heredocs. Use single-quoted heredocs (`<<'EOF'`) with `getenv()` in PHP, or pipe from PHP directly.
- **Secrets:** `IBL_TEST_USER`, `IBL_TEST_PASS` as repo secrets.

## Auth Throttling

- **Login/registration tests can trip auth throttling** (`auth_users_throttling` accumulates failures). If `auth.setup.ts` fails with "Too many login attempts": `DELETE FROM auth_users_throttling WHERE 1=1;`. CI is unaffected (fresh DB per run).
