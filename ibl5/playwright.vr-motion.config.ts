import { defineConfig, devices } from '@playwright/test';

/**
 * Delayed-font fixture check for the manual-row video capture (vr-media.ts).
 *
 * Self-served inside the Playwright image: no app, database, setup project or
 * storage state. The spec ends in `.check.ts` so the main playwright.config.ts
 * never collects it; it needs /usr/bin/ffmpeg, which only $PW_IMAGE ships.
 */
export default defineConfig({
  testDir: './tests/e2e',
  testMatch: /vr-motion-fixture\.check\.ts$/,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  reporter: [['list']],
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 900 } },
    },
  ],
});
