import type { Page, PlaywrightTestOptions } from '@playwright/test';
import { test, expect } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';

// Content-Security-Policy checks. script-src has no 'unsafe-eval', and htmx runs
// with allowEval off.

interface CspViolationRecord {
  effectiveDirective: string;
  blockedURI: string;
  violatedDirective: string;
  sourceFile: string;
}

interface CspProbeWindow {
  __cspViolations: CspViolationRecord[];
  __htmxSwaps: number;
  __evalDisallowed: number;
  __hxOnRan?: boolean;
  htmx: {
    config: { allowEval: boolean };
    process: (element: Element) => void;
  };
}

/**
 * Collect CSP violations and htmx events in the page. Call before `goto`.
 * Boosted swaps keep the document, so the counters survive them. A full
 * navigation resets them.
 */
async function installRecorder(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const w = window as unknown as CspProbeWindow;
    w.__cspViolations = [];
    w.__htmxSwaps = 0;
    w.__evalDisallowed = 0;
    document.addEventListener('securitypolicyviolation', (event) => {
      w.__cspViolations.push({
        effectiveDirective: event.effectiveDirective,
        blockedURI: event.blockedURI,
        violatedDirective: event.violatedDirective,
        sourceFile: event.sourceFile,
      });
    });
    document.addEventListener('htmx:afterSwap', () => {
      w.__htmxSwaps += 1;
    });
    document.addEventListener('htmx:evalDisallowedError', () => {
      w.__evalDisallowed += 1;
    });
  });
}

/**
 * The one tolerated violation: connect-src blocking a Google Fonts host (see
 * the connect-src entry in helpers/console-errors.ts).
 */
function isKnownGoogleFontsConnect(violation: CspViolationRecord): boolean {
  if (violation.effectiveDirective !== 'connect-src') {
    return false;
  }
  try {
    const { hostname } = new URL(violation.blockedURI);
    return hostname === 'fonts.googleapis.com' || hostname === 'fonts.gstatic.com';
  } catch {
    return false;
  }
}

function recordedViolations(page: Page): Promise<CspViolationRecord[]> {
  return page.evaluate(() => (window as unknown as CspProbeWindow).__cspViolations);
}

async function unexpectedViolations(page: Page): Promise<CspViolationRecord[]> {
  const violations = await recordedViolations(page);
  return violations.filter((violation) => !isKnownGoogleFontsConnect(violation));
}

function swapCount(page: Page): Promise<number> {
  return page.evaluate(() => (window as unknown as CspProbeWindow).__htmxSwaps);
}

async function markNav(page: Page): Promise<void> {
  await expect(page.locator('nav.fixed').first()).toBeVisible();
  await page.evaluate(() => {
    document.querySelector('nav.fixed')?.setAttribute('data-htmx-marker', '1');
  });
}

test.describe('public pages', () => {
  test.use({ storageState: publicStorageState() as PlaywrightTestOptions['storageState'] });
  test.use({ actionTimeout: 15_000, navigationTimeout: 20_000 });

  test.beforeEach(async ({ page }) => {
    await installRecorder(page);
  });

  test('htmx eval is disabled', async ({ page }) => {
    await page.goto('index.php');
    await assertNoPhpErrors(page, 'on index.php');

    const allowEval = await page.evaluate(
      () => (window as unknown as CspProbeWindow).htmx.config.allowEval,
    );
    expect(allowEval).toBe(false);
  });

  test('hx-on handler is blocked and raises evalDisallowedError', async ({ page }) => {
    await page.goto('index.php');
    await assertNoPhpErrors(page, 'on index.php');

    await page.evaluate(() => {
      // htmx logs the blocked eval through console.error, which the base
      // fixture's watcher would fail on. Swallow that one message, in this
      // page only.
      const originalError = console.error.bind(console);
      console.error = (...args: unknown[]): void => {
        if (String(args[0]).includes('evalDisallowedError')) {
          return;
        }
        originalError(...args);
      };

      const button = document.createElement('button');
      button.type = 'button';
      button.id = 'csp-probe-hx-on';
      button.textContent = 'probe';
      button.setAttribute('hx-on:click', 'window.__hxOnRan = true');
      document.body.appendChild(button);
      (window as unknown as CspProbeWindow).htmx.process(button);
    });

    // A real input event: the handler runs outside page.evaluate, so
    // Playwright's own-evaluation CSP bypass does not cover it.
    await page.locator('#csp-probe-hx-on').click();

    await expect
      .poll(() => page.evaluate(() => (window as unknown as CspProbeWindow).__evalDisallowed))
      .toBe(1);
    const handlerRan = await page.evaluate(
      () => (window as unknown as CspProbeWindow).__hxOnRan === true,
    );
    expect(handlerRan).toBe(false);
  });

  test('boosted link swaps with no unexpected CSP violations', async ({ page }) => {
    await page.goto('index.php');
    await assertNoPhpErrors(page, 'on index.php');
    await markNav(page);

    const contentLink = page
      .locator('#site-content a[href*="modules.php"]:not(.news-article__topic-icon-link)')
      .first();
    await expect(contentLink).toBeVisible();
    await contentLink.click();
    await page.waitForURL(/modules\.php/);

    await expect.poll(() => swapCount(page)).toBeGreaterThanOrEqual(1);
    await expect(page.locator('nav.fixed').first()).toHaveAttribute('data-htmx-marker', '1');
    expect(await unexpectedViolations(page)).toEqual([]);
  });

  test('boosted Search form swaps with no unexpected CSP violations', async ({ page }) => {
    await page.goto('modules.php?name=Search');
    await assertNoPhpErrors(page, 'on modules.php?name=Search');
    await markNav(page);

    const searchInput = page.locator('input[name="query"]').first();
    await expect(searchInput).toBeVisible();
    await searchInput.fill('basketball');

    const submitButton = page.locator('.ibl-search__btn').first();
    await expect(submitButton).toBeVisible();
    await submitButton.click();

    await expect.poll(() => swapCount(page)).toBeGreaterThanOrEqual(1);
    await expect(page.locator('nav.fixed').first()).toHaveAttribute('data-htmx-marker', '1');
    expect(await unexpectedViolations(page)).toEqual([]);
  });

  test('view dropdown swaps with no unexpected CSP violations', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    await assertNoPhpErrors(page, 'on the Team page');

    const dropdown = page.locator('.ibl-view-select').first();
    await expect(dropdown).toBeVisible();
    const currentValue = await dropdown.inputValue();
    const optionValues = await dropdown
      .locator('option')
      .evaluateAll((options) => options.map((option) => (option as HTMLOptionElement).value));
    const otherValues = optionValues.filter((value) => value !== currentValue);
    expect(otherValues.length).toBeGreaterThan(0);
    await dropdown.selectOption(otherValues[0]);

    await expect.poll(() => swapCount(page)).toBeGreaterThanOrEqual(1);
    expect(await unexpectedViolations(page)).toEqual([]);
  });

  test('login page loads with no unexpected CSP violations', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount');
    await assertNoPhpErrors(page, 'on the login page');

    // By id: the nav bar renders its own hidden password input.
    await expect(page.locator('#login-password')).toBeVisible();
    expect(await unexpectedViolations(page)).toEqual([]);
  });

  test('registration page loads with no unexpected CSP violations', async ({ page }) => {
    await page.goto('modules.php?name=YourAccount&op=new_user');
    await assertNoPhpErrors(page, 'on the registration page');

    await expect(page.locator('#register-password')).toBeVisible();
    expect(await unexpectedViolations(page)).toEqual([]);
  });

  test('recorder sees a real browser violation and excludes the Google Fonts one', async ({
    context,
  }) => {
    // A second page: the console watcher covers only the `page` fixture, so the
    // deliberate violation cannot fail the test through its console line.
    const probe = await context.newPage();
    await installRecorder(probe);
    await probe.goto('index.php');

    await probe.evaluate(() => {
      setTimeout(() => {
        navigator.sendBeacon('https://fonts.googleapis.com/csp-probe');
      }, 0);
    });

    await expect
      .poll(async () => {
        const violations = await recordedViolations(probe);
        return violations.some(
          (violation) =>
            violation.effectiveDirective === 'connect-src' &&
            violation.blockedURI.startsWith('https://fonts.googleapis.com/'),
        );
      })
      .toBe(true);
    expect(await unexpectedViolations(probe)).toEqual([]);
    await probe.close();
  });

  test('exclusion matches only the exact Google Fonts connect-src shape', async ({ page }) => {
    await page.goto('index.php');
    await assertNoPhpErrors(page, 'on index.php');

    // A loose blockedURI.includes('fonts.googleapis.com') check would drop this
    // record too. The assert below keeps the near-miss host able to prove that.
    const nearMissHost = 'https://fonts.googleapis.com.example.invalid/';
    expect(nearMissHost).toContain('fonts.googleapis.com');

    await page.evaluate((nearMiss) => {
      const cases = [
        { directive: 'connect-src', blockedURI: 'https://fonts.googleapis.com/css2' },
        { directive: 'connect-src', blockedURI: nearMiss },
        { directive: 'script-src-elem', blockedURI: 'https://fonts.googleapis.com/x.js' },
      ];
      for (const { directive, blockedURI } of cases) {
        document.dispatchEvent(
          new SecurityPolicyViolationEvent('securitypolicyviolation', {
            documentURI: document.documentURI,
            violatedDirective: directive,
            effectiveDirective: directive,
            originalPolicy: '',
            disposition: 'enforce',
            statusCode: 200,
            blockedURI,
          }),
        );
      }
    }, nearMissHost);

    expect(await unexpectedViolations(page)).toEqual([
      {
        effectiveDirective: 'connect-src',
        blockedURI: nearMissHost,
        violatedDirective: 'connect-src',
        sourceFile: '',
      },
      {
        effectiveDirective: 'script-src-elem',
        blockedURI: 'https://fonts.googleapis.com/x.js',
        violatedDirective: 'script-src-elem',
        sourceFile: '',
      },
    ]);
  });
});
