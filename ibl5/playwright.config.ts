import { defineConfig, devices } from '@playwright/test';
import { readFileSync } from 'fs';
import { dirname, resolve } from 'path';
import { fileURLToPath } from 'url';

const __configDir = dirname(fileURLToPath(import.meta.url));

// Load .env.test if it exists (no external dependency needed)
try {
  const envFile = readFileSync(resolve(__configDir, '.env.test'), 'utf-8');
  for (const line of envFile.split('\n')) {
    const trimmed = line.trim();
    if (trimmed && !trimmed.startsWith('#')) {
      const eqIndex = trimmed.indexOf('=');
      if (eqIndex > 0) {
        const key = trimmed.slice(0, eqIndex).trim();
        const value = trimmed.slice(eqIndex + 1).trim();
        process.env[key] ??= value;
      }
    }
  }
} catch {
  // .env.test doesn't exist — env vars must be set externally
}

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 1,
  workers: 4,
  reporter: [['html', { open: 'never' }], ['list']],

  expect: {
    timeout: 5_000,
  },

  use: {
    baseURL: (process.env.BASE_URL || 'http://main.localhost/ibl5/').replace(/\/?$/, '/'),
    actionTimeout: 7_000,
    navigationTimeout: 15_000,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
  },

  projects: [
    {
      name: 'setup',
      // Matches both auth.setup.ts (admin) and auth-regular.setup.ts (non-admin).
      // The regular setup is skipped at runtime when IBL_TEST_USER_REGULAR is
      // unset (local devs can opt out) — see auth-regular.setup.ts.
      testMatch: /auth(-regular)?\.setup\.ts$/,
    },
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        storageState: 'playwright/.auth/user.json',
      },
      dependencies: ['setup'],
      testIgnore: [
        /auth\.setup\.ts/,
        /auth-regular\.setup\.ts/,
        /visual-regression/,
        /updater-awards\.spec\.ts$/,
        /league-control-panel\.spec\.ts$/,
        /engine-shadow-spawn-on-update\.spec\.ts$/,
        /admin-pages\.spec\.ts$/,
        /olympics-admin\.spec\.ts$/,
        /olympics-ibl-write-refusal\.spec\.ts$/,
        /olympics-standings-press\.spec\.ts$/,
        /contract-extension-submission\.spec\.ts$/,
        /rookie-option-submission\.spec\.ts$/,
        /api-v1-rest\.spec\.ts$/,
        /depth-chart-entry-mobile\.spec\.ts$/,
        /depth-chart-entry-submission\.spec\.ts$/,
        /faprep-xss-escape\.spec\.ts$/,
        /projected-draft-order-submission\.spec\.ts$/,
        /waivers-submission\.spec\.ts$/,
        /google-sheet-card\.spec\.ts$/,
        /google-sheets-oauth\.spec\.ts$/,
        /csp-inline-handlers\.spec\.ts$/,
        /trading-review-offers\.spec\.ts$/,
        /trading-submission\.spec\.ts$/,
        /trade-idor\.spec\.ts$/,
        /trade-cash-leg-accept\.spec\.ts$/,
        /trade-offer-ownership\.spec\.ts$/,
        /draft-class-upload\.spec\.ts$/,
        /updater-season-rollover\.spec\.ts$/,
        /updater-preseason-heat-snapshot\.spec\.ts$/,
        /updater-retired-players\.spec\.ts$/,
        /jsb-offseason-export\.spec\.ts$/,
        /updater-stat-leaders\.spec\.ts$/,
        /trading-auto-reject-note\.spec\.ts$/,
        /updater-college-namesakes\.spec\.ts$/,
        /champion-award-press\.spec\.ts$/,
        /pick-rollover-press\.spec\.ts$/, // runs in mutators only
      ],
    },
    {
      // Destructive full-season updater specs mutate GLOBAL DB rows (schedules,
      // standings, sims, awards, season phase) that other specs read. Isolated
      // into their own project so CI can run them in a dedicated, NON-sharded
      // job against a fresh DB — see ADR-0052. They are excluded from chromium's
      // testIgnore above so the sharded run never touches them.
      //
      // This testMatch is an ALLOWLIST, and the underlying rule is broader than
      // "fires the updater pipeline": ANY spec that durably mutates a shared seed
      // row another spec reads (a player contract, a global schedule/standings
      // row, etc. — see the `reset*`/`clear*` helpers in helpers/cleanup.ts for
      // the full set of shared rows specs mutate) MUST be listed here AND in
      // chromium's testIgnore, or it races a sharded worker reading the same row.
      // Sharding used to mask this (per-shard DBs isolated the mutation); the
      // 1-shard collapse (PR #1308) made every collision universal — that is how
      // engine-shadow-spawn / admin-pages / olympics-admin were caught here.
      //
      // The pid=30 "Extension Vet" negotiation fixture takes TWO independent
      // mutators, both surfaced by vr-anchors-discriminate's "negotiation" anchor:
      //   - contract-extension-submission — submits an extension → pid=30 becomes
      //     renegotiation-INELIGIBLE (the ExtensionOffer form stops rendering).
      //   - api-v1-rest — accepts trade offer 7, which moves pid=30 off the Metros
      //     (teamid=1) → "not on your team", form absent. This one is DURABLE (no
      //     cleanup), so it survived retries and outlived the first isolation pass.
      // Mutation via a trade/ownership change carries no "pid=30" literal, which is
      // exactly why a grep-for-pid audit misses it — hence the broader gate below.
      //
      // depth-chart-entry-mobile is here for the shared-seed-row half of the rule,
      // not the updater half: mid-test it submits the Monarchs (tid=8) depth chart,
      // reads it back to prove persistence, then restores the slot it changed. Two
      // other specs write those same rows (depth-chart-entry-submission,
      // depth-chart-saved-dc-api) via the auth-isolated fixture, and `mode: 'serial'`
      // is file-scoped so it does not order them against each other. The restore
      // closes the durable half of the exposure, but a sharded worker reading tid=8
      // inside the submit → read-back → restore window still sees a mutated roster.
      // --workers=1 against a dedicated DB removes that window.
      //
      // This move is NOT what fixed the spec's flake — that was a non-idempotency
      // bug in the spec itself (see the restore block at the end of the test). The
      // move stands on the shared-seed-row rule above, on its own.
      //
      // depth-chart-entry-submission is here for both halves. It writes tid=8 depth
      // rows and reads them back (the shared-seed-row rule). Its validation-failure
      // test also needs the single-use `_ibl_depth_chart_flash` to survive from the
      // submit POST to the redirect GET. All auth workers share one PHPSESSID, so in
      // chromium a parallel DepthChartEntry render (depth-chart-entry.spec and
      // others) could consume that flash first, and the error banner never rendered.
      // --workers=1 removes the concurrent render.
      //
      // projected-draft-order-submission is here for the shared-seed-row rule.
      // Its save_order POSTs set `Draft Order Finalized` = 'Yes' and rewrite the
      // 2026 ibl_draft rows, and resetDraftOrder deletes every 2026 ibl_draft row
      // (seed rows included). The public DraftInfo order tab reads both. A
      // [1..12] lottery save also puts any posted team projected at pick 13+ in
      // round 1 twice, which doubled the Metros notes toggle that
      // projected-draft-order.spec's notes test counts.
      // waivers-submission signs and waives pid 11, the seeded free agent that
      // free-agency.spec and free-agency-submission.spec read, and drops pid 200000031.
      // google-sheet-card and google-sheets-oauth both rewrite the E2E regular
      // user's ibl_google_sheet_connections row and assert which card state renders.
      // csp-inline-handlers writes a 2026 draft pick note (projected-draft-order.spec
      // counts those), sets the season phase row, and runs the updater.
      // trading-review-offers deletes and re-seeds trade offers 1-6.
      // trading-submission accepts and rejects them, and trade-idor re-seeds
      // them. In chromium they raced trading.spec's offer-card reads.
      // trade-cash-leg-accept seeds offer 9103 and accepts it, and trading-review-offers deletes it.
      // draft-class-upload presses Import, which replaces every
      // ibl_draft_class row that draft.spec and draft-history.spec read.
      // updater-season-rollover runs the updater, moves the season to the next year, then restores every table.
      // It also plants saves in both season folders, which would change what any other updater press imports.
      // updater-preseason-heat-snapshot runs the updater and changes the season phase row.
      // updater-retired-players does too, and plants a loose save that any other updater press would import.
      // jsb-offseason-export changes the season year row and swaps the loose IBL5 save files.
      // updater-stat-leaders runs the updater, and plants a champion, a player and award rows.
      // olympics-ibl-write-refusal reads the draft slot, pid=30, pid=200000032 and
      // the Metros vote stamps, which other specs write.
      // updater-college-namesakes runs the updater, changes the season phase row and plants a 2091 draft.
      // rookie-option-submission exercises the option on pid 200000032, which
      // player-subpages.spec and free-agency.spec read as still eligible.
      name: 'mutators',
      use: {
        ...devices['Desktop Chrome'],
        storageState: 'playwright/.auth/user.json',
      },
      dependencies: ['setup'],
      testMatch: [
        /updater-awards\.spec\.ts$/,
        /league-control-panel\.spec\.ts$/,
        /engine-shadow-spawn-on-update\.spec\.ts$/,
        /admin-pages\.spec\.ts$/,
        /olympics-admin\.spec\.ts$/,
        /olympics-ibl-write-refusal\.spec\.ts$/,
        /olympics-standings-press\.spec\.ts$/,
        /contract-extension-submission\.spec\.ts$/,
        /rookie-option-submission\.spec\.ts$/,
        /api-v1-rest\.spec\.ts$/,
        /depth-chart-entry-mobile\.spec\.ts$/,
        /depth-chart-entry-submission\.spec\.ts$/,
        /faprep-xss-escape\.spec\.ts$/,
        /projected-draft-order-submission\.spec\.ts$/,
        /waivers-submission\.spec\.ts$/,
        /google-sheet-card\.spec\.ts$/,
        /google-sheets-oauth\.spec\.ts$/,
        /csp-inline-handlers\.spec\.ts$/,
        /trading-review-offers\.spec\.ts$/,
        /trading-submission\.spec\.ts$/,
        /trade-idor\.spec\.ts$/,
        /trade-cash-leg-accept\.spec\.ts$/,
        /trade-offer-ownership\.spec\.ts$/,
        /draft-class-upload\.spec\.ts$/,
        /updater-season-rollover\.spec\.ts$/,
        /updater-preseason-heat-snapshot\.spec\.ts$/,
        /updater-retired-players\.spec\.ts$/,
        /jsb-offseason-export\.spec\.ts$/,
        /updater-stat-leaders\.spec\.ts$/,
        /trading-auto-reject-note\.spec\.ts$/,
        /updater-college-namesakes\.spec\.ts$/,
        /champion-award-press\.spec\.ts$/,
        /pick-rollover-press\.spec\.ts$/, // changes the season year and phase rows
      ],
    },
  ],
});
