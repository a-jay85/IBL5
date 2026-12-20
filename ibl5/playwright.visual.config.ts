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
  testMatch: /visual-regression\.spec\.ts/,
  // Every cell is a read-only screenshot: appState is a per-context cookie override
  // (no DB writes) and storageState is written once by the `setup` project. So cells
  // are order-independent. Serial (workers: 1) was the original default (#357), not a
  // documented requirement. Both VR docker run steps pass -e CI=true, so workers
  // resolves to 3 on CI. Flake risk:
  // screenshot timing under CPU load (mitigated by gotoWithRetry + re-sampling in
  // captureSnapshot). If pixel-diff flakes appear, drop back to 2, then 1.
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: process.env.CI ? 3 : 1,
  // vr-expected-views.ts writes vr-actuals/expected-views.json so
  // bin/vr-build-gallery can list a view that never wrote render A (backlog#2364).
  reporter: [['html', { open: 'never' }], ['json', { outputFile: 'test-results.json' }], ['list'], ['./tests/e2e/vr-expected-views.ts']],

  expect: {
    timeout: 10_000,
    toHaveScreenshot: {
      maxDiffPixelRatio: 0.005,
    },
  },

  // Strip OS and browser from snapshot file names — baselines are OS-agnostic
  // via Docker. Result: "standings-table.png" instead of "standings-table-chromium-linux.png"
  snapshotPathTemplate: '{testDir}/{testFileDir}/{testFileName}-snapshots/{arg}{ext}',

  use: {
    baseURL: process.env.BASE_URL || 'http://main.localhost/ibl5/',
    actionTimeout: 10_000,
    navigationTimeout: 20_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    viewport: { width: 1280, height: 900 },
    reducedMotion: 'reduce',
  },

  projects: [
    {
      name: 'setup',
      // Matches both auth.setup.ts (admin) and auth-regular.setup.ts (non-admin).
      // auth-regular.setup.ts skips when IBL_TEST_PASS_REGULAR is unset.
      testMatch: /auth(-regular)?\.setup\.ts$/,
    },
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 1280, height: 900 },
        storageState: 'playwright/.auth/user.json',
        // One raster thread makes downscaled images resample the same way on
        // every load. With Chromium's default thread pool, each small logo
        // (e.g. head-to-head row headers, 250px source drawn at 24px) picked
        // one of two resample looks per page load, and no in-page wait
        // changed it: the look is locked when the tiles first raster.
        launchOptions: { args: ['--num-raster-threads=1'] },
      },
      dependencies: ['setup'],
      testIgnore: /auth(-regular)?\.setup\.ts$/,
    },
  ],
});
