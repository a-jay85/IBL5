import { test as base } from '@playwright/test';
import type { Page } from '@playwright/test';
import { attachConsoleErrorWatchers } from '../helpers/console-errors';

const FONT_WAIT_MS = 5000;

export async function waitForWebFonts(page: Page): Promise<void> {
  const ready = page
    .evaluate(async () => {
      // Reading layout makes the browser request any web font the text needs.
      void document.body?.offsetHeight;
      await document.fonts.ready;
    })
    // A redirect or a second navigation replaced the document mid-wait.
    .catch(() => undefined);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const bound = new Promise<void>((resolve) => {
    timer = setTimeout(resolve, FONT_WAIT_MS);
  });
  await Promise.race([ready, bound]);
  clearTimeout(timer);
}

/**
 * Root e2e fixture. Wraps `@playwright/test` so every `page` in our suite
 * carries a console-error and pageerror watcher attached BEFORE the first
 * navigation. The watcher's asserter runs in teardown and fails the test if
 * any non-allowlisted error was captured.
 *
 * All spec files and downstream fixtures should import `test` / `expect`
 * from this module (or from `fixtures/auth.ts` / `fixtures/public.ts`, which
 * extend this one). Importing directly from `@playwright/test` inside
 * `tests/e2e/**` bypasses the watcher and is enforced-banned by
 * `eslint.config.js`.
 *
 * Exception: `tests/e2e/auth.setup.ts` runs before any fixture is established
 * and must keep its direct `@playwright/test` import.
 *
 * Every `page.goto` also waits (at most 5000 ms) for web fonts, so layout
 * measurements use Barlow metrics.
 */
export const test = base.extend({
  page: async ({ page }, use, testInfo) => {
    const watcher = attachConsoleErrorWatchers(page);
    const navigate = page.goto.bind(page);
    page.goto = (async (...args: Parameters<Page['goto']>) => {
      const response = await navigate(...args);
      await waitForWebFonts(page);
      return response;
    }) as Page['goto'];
    try {
      await use(page);
    } finally {
      // assertNoConsoleErrors no-ops when the test already failed — its
      // primary error is more useful than derived console-noise failure.
      watcher.assertNoConsoleErrors(testInfo);
    }
  },
});

export { expect } from '@playwright/test';
