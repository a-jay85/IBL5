import { test, expect } from '../fixtures/base';
import type { Page } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { assertHtmxSwap } from '../helpers/htmx-swap';
import { publicStorageState } from '../helpers/public-storage-state';

// Seeded draftyear discriminators (ci-seed.sql): 2026 has exactly one pick
// ("Draft Rookie 2026"); 2021 has "Test Player" (and others). Switching to
// 2026 must surface the 2026 pick and exclude the 2021 pick.
const YEAR_WITH_ONE_PICK = '2026';
const PICK_IN_2026 = 'Draft Rookie 2026';
const PICK_IN_2021 = 'Test Player';

// Draft History — public page.
test.use({ storageState: publicStorageState() });

/** Extract the first numeric year value from the draft year dropdown. */
async function getFirstDraftYear(page: Page): Promise<string> {
  const options = page.locator('#draft-year-select option');
  const optionCount = await options.count();
  for (let i = 0; i < optionCount; i++) {
    const val = await options.nth(i).getAttribute('value');
    if (val && /^\d{4}$/.test(val)) {
      return val;
    }
  }
  return '';
}


test.describe('Draft History flow', () => {
  let dataYear: string = '';

  test.beforeAll(async ({ request }) => {
    const res = await request.get('modules.php?name=DraftInfo&tab=history');
    const html = await res.text();
    const optionPattern = /<option[^>]+value="(\d{4})"[^>]*>/g;
    let match;
    while ((match = optionPattern.exec(html)) !== null) {
      const year = match[1];
      const yearRes = await request.get(`modules.php?name=DraftInfo&tab=history&year=${year}`);
      const yearHtml = await yearRes.text();
      if (yearHtml.includes('draft-history-table')) {
        dataYear = year;
        break;
      }
    }
    if (!dataYear) {
      throw new Error(
        'draft-history beforeAll: no draft year with data found — check ci-seed.sql'
      );
    }
  });

  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=DraftInfo&tab=history');
  });

  test('page loads with title containing Draft', async ({ page }) => {
    await expect(page.locator('.ibl-title')).toContainText(/Draft/i);
  });

  test('year selector dropdown is present', async ({ page }) => {
    await expect(page.locator('#draft-year-select')).toBeVisible();
  });

  test('year dropdown has multiple options', async ({ page }) => {
    const options = page.locator('#draft-year-select option');
    await expect.poll(() => options.count()).toBeGreaterThanOrEqual(2);
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('default page shows no-data message or draft table', async ({ page }) => {
    const noData = page.locator('.draft-no-data');
    const table = page.locator('.draft-history-table');
    await expect.poll(async () => (await noData.count()) + (await table.count())).toBeGreaterThan(0);
  });

  test('selecting a year with data shows draft picks table', async ({ page }) => {
    await page.goto(`modules.php?name=DraftInfo&tab=history&year=${dataYear}`);
    await assertNoPhpErrors(page, 'on DraftHistory with data');

    const table = page.locator('.draft-history-table');
    await expect(table.first()).toBeVisible();
    const rows = table.first().locator('tbody tr');
    await expect(rows.first()).toBeVisible();
  });

  test('draft table has responsive-table class', async ({ page }) => {
    await page.goto(`modules.php?name=DraftInfo&tab=history&year=${dataYear}`);

    const table = page.locator('.draft-history-table.responsive-table');
    await expect(table.first()).toBeVisible();
  });

  test('draft picks table has expected column headers', async ({ page }) => {
    await page.goto(`modules.php?name=DraftInfo&tab=history&year=${dataYear}`);

    const table = page.locator('.draft-history-table').first();
    const headerText = await table.locator('thead').textContent();
    expect(headerText).toContain('Rd');
    expect(headerText).toContain('Pick');
    expect(headerText).toContain('Player');
    expect(headerText).toContain('Team');
  });

  test('team history page loads without errors', async ({ page }) => {
    await page.goto('modules.php?name=DraftInfo&tab=history&op=team&teamid=1');
    await assertNoPhpErrors(page, 'on DraftHistory team view');
    await expect(page.locator('.team-logo-banner').first()).toBeVisible();
  });

  test('player links exist in draft table', async ({ page }) => {
    await page.goto(`modules.php?name=DraftInfo&tab=history&year=${dataYear}`);

    const playerLinks = page.locator('.draft-history-table a[href*="pid="]');
    await expect(playerLinks.first()).toBeVisible();

    const href = await playerLinks.first().getAttribute('href');
    expect(href).toContain('name=Player');
  });

  test('player link navigates to player page', async ({ page }) => {
    await page.goto(`modules.php?name=DraftInfo&tab=history&year=${dataYear}`);

    const playerLink = page.locator('.draft-history-table a[href*="pid="]').first();
    const href = await playerLink.getAttribute('href');
    expect(href).toBeTruthy();

    await page.goto(href!);
    await assertNoPhpErrors(page, 'on player page from Draft History link');
  });

  test('year dropdown navigates correctly', async ({ page }) => {
    const yearValue = await getFirstDraftYear(page);
    expect(yearValue).toBeTruthy();

    await page.goto(`modules.php?name=DraftInfo&tab=history&year=${yearValue}`);
    await assertNoPhpErrors(page, `on DraftHistory year=${yearValue}`);
  });

  test('no PHP errors', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Draft History page');
  });
});

test.describe('HTMX year switching', () => {
  test.use({ actionTimeout: 15_000, navigationTimeout: 20_000 });

  test('year dropdown swaps to the selected year-specific picks', async ({
    page,
  }) => {
    await page.goto('modules.php?name=DraftInfo&tab=history');

    await assertHtmxSwap(page, {
      trigger: () =>
        page.locator('#draft-year-select').selectOption(YEAR_WITH_ONE_PICK),
      apiUrlPattern: (url) => url.includes('name=DraftInfo') && url.includes('op=api'),
      expectedUrl: new RegExp('year=' + YEAR_WITH_ONE_PICK),
      contentSelector: '#draft-history-content',
    });

    // Content delta: the swapped table shows only the 2026 pick, never the
    // 2021 pick — proving the year param actually filtered the result set.
    const table = page.locator('.draft-history-table');
    await expect(table.first()).toBeVisible();
    await expect(table).toContainText(PICK_IN_2026);
    await expect(table).not.toContainText(PICK_IN_2021);
  });

  test('year change updates URL', async ({ page }) => {
    await page.goto('modules.php?name=DraftInfo&tab=history');

    // Register before the swap so the op=api response is not missed.
    const apiResponsePromise = page.waitForResponse(
      (r) =>
        r.url().includes('name=DraftInfo') &&
        r.url().includes('op=api') &&
        r.status() === 200,
    );

    await assertHtmxSwap(page, {
      trigger: () =>
        page.locator('#draft-year-select').selectOption(YEAR_WITH_ONE_PICK),
      apiUrlPattern: (url) => url.includes('name=DraftInfo') && url.includes('op=api'),
      expectedUrl: new RegExp('year=' + YEAR_WITH_ONE_PICK),
      contentSelector: '#draft-history-content',
    });

    // The pushed URL must come from the HX-Push-Url response header and keep
    // tab=history; fails if DraftHistoryApiHandler drops or rewrites it.
    const apiResponse = await apiResponsePromise;
    const pushUrl = apiResponse.headers()['hx-push-url'] ?? '';
    expect(pushUrl).toContain('tab=history');
    expect(pushUrl).toContain('year=' + YEAR_WITH_ONE_PICK);
  });
});

test.describe('browser back/forward after HTMX year switch', () => {
  test.use({ actionTimeout: 15_000, navigationTimeout: 20_000 });

  test('back/forward works after year switch', async ({ page }) => {
    await page.goto('modules.php?name=DraftInfo&tab=history');

    const yearValue = YEAR_WITH_ONE_PICK;

    await assertHtmxSwap(page, {
      trigger: () =>
        page.locator('#draft-year-select').selectOption(yearValue),
      apiUrlPattern: (url) => url.includes('name=DraftInfo') && url.includes('op=api'),
      expectedUrl: new RegExp('tab=history&year=' + yearValue),
      contentSelector: '#draft-history-content',
    });

    await page.goBack();
    // goBack() returns to the initial load URL which has no year param
    await page.waitForURL(/name=DraftInfo.*tab=history/, { timeout: 10000 });
    expect(page.url()).not.toContain('year=' + yearValue);

    await page.goForward();
    await page.waitForURL(new RegExp('year=' + yearValue), { timeout: 10000 });
    expect(page.url()).toContain('year=' + yearValue);
  });
});

test.describe('no-JS fallback', () => {
  test.use({ javaScriptEnabled: false });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('page renders correctly with JavaScript disabled', async ({ page }) => {
    // With JS disabled, onchange can't fire — verify server-side rendering path
    await page.goto('modules.php?name=DraftInfo&tab=history');
    const noData = page.locator('.draft-no-data');
    const table = page.locator('.draft-history-table');
    await expect.poll(async () => (await noData.count()) + (await table.count())).toBeGreaterThan(0);
    await assertNoPhpErrors(page, 'on DraftHistory with JS disabled');

    // Direct URL with year param also works
    await page.goto('modules.php?name=DraftInfo&tab=history&year=9999');
    await assertNoPhpErrors(page, 'on DraftHistory year=9999 with JS disabled');
  });
});
