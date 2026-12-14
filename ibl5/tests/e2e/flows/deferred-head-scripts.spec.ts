import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/base';
import { publicStorageState } from '../helpers/public-storage-state';
import { gotoWithRetry } from '../helpers/navigation';

// The nine head scripts carry `defer` (PageLayout::renderScriptTags). These tests prove the
// deferred globals still initialise on a fully parsed DOM. The base fixture also fails any test
// that raises a pageerror or console.error, such as "htmx is not defined".
test.use({ storageState: publicStorageState() });

interface FontProbe {
  loadedFaces: number;
  visibility: string;
  htmlClass: string;
}

test.describe('Deferred head scripts', () => {
  test('head jslib scripts are all deferred and keep their order', async ({ page }) => {
    await gotoWithRetry(page, 'modules.php?name=PlayerSearch');

    const scripts = await page.evaluate(() =>
      Array.from(document.querySelectorAll<HTMLScriptElement>('head script[src*="jslib/"]')).map((el) => ({
        name: (el.getAttribute('src') ?? '').split('/').pop()!.split('?')[0]!.replace(/\.js$/, ''),
        defer: el.defer,
      })),
    );

    expect(scripts.map((s) => s.name)).toEqual([
      'htmx.min',
      'sorttable',
      'responsive-tables',
      'name-abbreviation',
      'user-team-highlighter',
      'sticky-page-header',
      'htmx-init',
      'local-time',
      'ui-actions',
    ]);
    for (const script of scripts) {
      expect(script.defer, `${script.name} must be deferred`).toBe(true);
    }
  });

  test('local-time rewrites the server UTC text after deferred load', async ({ page }) => {
    // Seed row nuke_stories "Welcome to the new IBL season" (ci-seed.sql). The server fallback
    // text is "Tuesday, March 10 @ 10:00 GMT"; the converted text never contains "@".
    await gotoWithRetry(page, 'modules.php?name=Search&query=Welcome');

    const time = page.locator('time.local-time').first();
    await expect(time).toHaveAttribute('datetime', '2026-03-10T10:00:00+00:00');
    await expect(time).not.toContainText('@');
  });

  test.describe('sticky page header', () => {
    // The seed table is short (page height ~485 px), so a short viewport guarantees scroll room.
    test.use({ viewport: { width: 1280, height: 250 } });

    test('sticky page header clone appears after scrolling past the table head', async ({ page }) => {
      await gotoWithRetry(page, 'modules.php?name=HeadToHeadRecords');

      // The script appends the clone only from its window scroll listener.
      await expect(page.locator('.page-sticky-header-clone')).toHaveCount(0);

      await page.evaluate(() => {
        const thead = document.querySelector('.sticky-scroll-wrapper thead');
        if (!thead) {
          throw new Error('no thead inside .sticky-scroll-wrapper');
        }
        window.scrollTo(0, thead.getBoundingClientRect().top + window.scrollY - 10);
      });

      await expect(page.locator('.page-sticky-header-clone')).toHaveCount(1);
    });
  });
});

test.describe('font loading', () => {
  const FONT_DELAY_MS = 3000;
  const FONT_FILE_PATTERN = '**/themes/IBL/fonts/**';

  const delayFontFiles = async (page: Page): Promise<void> => {
    await page.route(FONT_FILE_PATTERN, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, FONT_DELAY_MS));
      await route.continue();
    });
  };

  test('text is visible on the first frame while web fonts are still loading', async ({ page }) => {
    // Hold the fonts until the probe has sampled. A fixed delay can end first when the server is slow.
    const domReady = page.waitForEvent('domcontentloaded');
    await page.route(FONT_FILE_PATTERN, async (route) => {
      await domReady;
      await route.continue();
    });
    await page.addInitScript(() => {
      document.addEventListener(
        'DOMContentLoaded',
        () => {
          (window as unknown as { __fontProbe: FontProbe }).__fontProbe = {
            loadedFaces: Array.from(document.fonts).filter((face) => face.status === 'loaded').length,
            visibility: getComputedStyle(document.body).visibility,
            htmlClass: document.documentElement.className,
          };
        },
        { once: true },
      );
    });

    await page.goto('index.php');

    const probe = await page.evaluate(() => (window as unknown as { __fontProbe: FontProbe }).__fontProbe);
    expect(probe.loadedFaces, 'the sample must come before any web font arrives').toBe(0);
    expect(probe.visibility).toBe('visible');
    expect(probe.htmlClass).not.toMatch(/fonts-load/);
  });

  test('the homepage loads seven preloaded font files once each and calls no Google font host', async ({ page }) => {
    // No page.route here: the requests must reach the real server.
    const requests: string[] = [];
    const statuses = new Map<string, number>();
    page.on('request', (request) => {
      requests.push(request.url());
    });
    page.on('response', (response) => {
      statuses.set(response.url(), response.status());
    });

    await page.goto('index.php');
    await page.evaluate(() => document.fonts.ready);

    const googleFontRequests = requests.filter((url) => {
      const { hostname } = new URL(url);
      return hostname === 'fonts.googleapis.com' || hostname === 'fonts.gstatic.com';
    });
    expect(googleFontRequests).toEqual([]);

    const preloadHrefs = await page.$$eval('link[rel=preload][as=font]', (links) =>
      links.map((link) => (link as HTMLLinkElement).href),
    );
    expect(preloadHrefs).toHaveLength(7);
    for (const href of preloadHrefs) {
      expect(requests.filter((url) => url === href), `${href} request count`).toHaveLength(1);
      expect(statuses.get(href), `${href} status`).toBe(200);
    }
  });

  test('page.goto waits for delayed web fonts', async ({ page }) => {
    await delayFontFiles(page);

    const startedAt = Date.now();
    // domcontentloaded keeps the browser's own load event out of the measurement.
    await page.goto('index.php', { waitUntil: 'domcontentloaded' });
    const elapsed = Date.now() - startedAt;

    expect(elapsed).toBeGreaterThanOrEqual(2500);
    expect(await page.evaluate(() => document.fonts.status)).toBe('loaded');
  });

  test('the web font wait is bounded when fonts never arrive', async ({ page }) => {
    await page.route(FONT_FILE_PATTERN, () => {
      // Never continue, so the font requests stay pending.
    });

    const startedAt = Date.now();
    await page.goto('index.php', { waitUntil: 'domcontentloaded' });
    const elapsed = Date.now() - startedAt;

    expect(elapsed).toBeGreaterThanOrEqual(4500);
    expect(elapsed).toBeLessThan(15_000);

    // Drop the pending routes so teardown does not hang.
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });
});
