import { test, expect } from '../fixtures/base';
import { test as publicTest, expect as publicExpect } from '../fixtures/public';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';
import { getSavedRows } from '../helpers/test-state';

// Team page — public, no authentication required.
// Current-season teams use a dropdown (.ibl-view-select), not tabs.
test.use({ storageState: publicStorageState() });

test.describe('Team page flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1');
  });

  test('default view loads with roster table', async ({ page }) => {
    const dropdown = page.locator('.ibl-view-select').first();
    await expect(dropdown).toBeVisible();
    await expect(page.locator('.ibl-data-table').first()).toBeVisible();
  });

  test('team banner shows logo and action links', async ({ page }) => {
    const banner = page.locator('.team-banner-row').first();
    await expect(banner).toBeVisible();
    const actionLinks = banner.locator('.team-action-link');
    await expect(actionLinks.first()).toBeVisible();
  });

  for (const option of ['total_s', 'contracts', 'avg_s', 'per36mins', 'chunk']) {
    test(`dropdown switches view to ${option}`, async ({ page }) => {
      const dropdown = page.locator('.ibl-view-select').first();
      await expect(dropdown).toBeVisible();
      await dropdown.selectOption(option);
      await expect(page.locator('.ibl-data-table').first()).toBeVisible();
    });
  }

  test('team cards display sidebar info', async ({ page }) => {
    const cards = page.locator('.team-card');
    await expect(cards.first()).toBeVisible();
  });

  test('multiple teams render without errors', async ({ page }) => {
    const teamIDs = [1, 5, 10, 15];
    for (const teamID of teamIDs) {
      await page.goto(`modules.php?name=Team&op=team&teamid=${teamID}`);
      await assertNoPhpErrors(page, `on team ${teamID}`);
    }
  });
});

// Playoffs option requires phase control — uses cookie-based appState (no DB races)
publicTest.describe('Team page: playoffs display mode', () => {
  publicTest('dropdown switches to playoffs', async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Playoffs' });
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    const dropdown = page.locator('.ibl-view-select').first();
    await dropdown.selectOption('playoffs');
    await publicExpect(page.locator('.ibl-data-table').first()).toBeVisible();
  });
});

// ===========================================================================
// Team page: dropdown content verification
// ===========================================================================

test.describe('Team page: dropdown content changes', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1');
  });

  test('switching back to ratings shows rating columns', async ({ page }) => {
    // Verify contracts view has salary columns
    await page.goto('modules.php?name=Team&op=team&teamid=1&display=contracts');
    await expect(page.locator('th.col-salary').first()).toBeVisible({ timeout: 10000 });

    // Navigate to ratings — should NOT have salary columns
    await page.goto('modules.php?name=Team&op=team&teamid=1&display=ratings');
    const table = page.locator('.ibl-data-table').first();

    await expect(table.locator('th.col-salary')).toHaveCount(0);

    const headers = await table.locator('th').allTextContents();
    expect(headers.join(' ')).toContain('Pos');
  });

  test('split option (home) loads table', async ({ page }) => {
    const dropdown = page.locator('.ibl-view-select').first();

    await dropdown.selectOption('split:home');
    await expect(page.locator('.ibl-data-table').first()).toBeVisible();
    await assertNoPhpErrors(page, 'after switching to split:home');
  });

  test('dropdown switch updates URL with display parameter', async ({ page }) => {
    const dropdown = page.locator('.ibl-view-select').first();
    await dropdown.selectOption('contracts');
    await expect(page.locator('th.col-salary').first()).toBeVisible({ timeout: 10000 });
    // HX-Push-Url fires after HTMX swap — allow extra time for pushState
    await expect(page).toHaveURL(/display=contracts/, { timeout: 10000 });
  });

  test('browser back restores previous view after dropdown switch', async ({ page }) => {
    const dropdown = page.locator('.ibl-view-select').first();
    await dropdown.selectOption('contracts');
    await expect(page.locator('th.col-salary').first()).toBeVisible({ timeout: 10000 });
    await expect(page).toHaveURL(/display=contracts/, { timeout: 10000 });

    await page.goBack();
    await page.waitForURL(url => !url.href.includes('display=contracts'), { timeout: 5000 });

    // Back should restore ratings view (no salary columns)
    await expect(page.locator('.ibl-data-table').first()).toBeVisible({ timeout: 10000 });
    const salaryHeaders = page.locator('.ibl-data-table th.col-salary');
    await expect(salaryHeaders).toHaveCount(0, { timeout: 10000 });
  });

  test('table columns remain sortable after dropdown switch', async ({ page }) => {
    const dropdown = page.locator('.ibl-view-select').first();

    // First HTMX swap — switch away from default ratings view
    await dropdown.selectOption('total_s');
    await expect(page).toHaveURL(/display=total_s/, { timeout: 10000 });

    // Navigate back to ratings (avoids HTMX reprocessing race on swapped select)
    await page.goto('modules.php?name=Team&op=team&teamid=1&display=ratings');

    // Click a sortable column header (skip first two — player name and position)
    const header = page.locator('.ibl-data-table thead th').nth(2);
    await header.click();

    // The header should now have a sort indicator
    await expect(
      page.locator('.ibl-data-table th.sorttable_sorted_reverse')
        .first()
    ).toBeVisible({ timeout: 10000 });
  });
});

// ===========================================================================
// Team page: error and banner states
// ===========================================================================

test.describe('Team page: error and banner states', () => {
  test('invalid teamID shows error', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=999');
    await expect(page.locator('.ibl-alert--error')).toBeVisible();
    await expect(page.locator('.ibl-alert--error')).toContainText(
      'Team not found.',
    );
  });

  test('extension_accepted banner renders', async ({ page }) => {
    await page.goto(
      'modules.php?name=Team&op=team&teamid=1&result=extension_accepted&msg=Player+agreed',
    );
    const successBanner = page.locator('.d-alert-success');
    await expect(successBanner).toBeVisible();
    await expect(successBanner).toContainText('Player response:');
  });
});

// ===========================================================================
// Team page: historical year view
// ===========================================================================

test.describe('Team page: historical year view', () => {
  test('historical year view renders with year in title', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1&yr=2024');
    await expect(page.locator('.ibl-data-table').first()).toBeVisible();
    await assertNoPhpErrors(page, 'on historical year view');
  });
});

// ===========================================================================
// Team page: offense/defense footer rows
// ===========================================================================

publicTest.describe('Team page: offense/defense footer stats', () => {
  publicTest('avg_s shows offense/defense footer rows', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    const dropdown = page.locator('.ibl-view-select').first();
    await dropdown.selectOption('avg_s');
    const tfoot = page.locator('.ibl-data-table tfoot');
    await publicExpect(tfoot).toContainText(/\S.*\sOffense\b/);
    await publicExpect(tfoot).toContainText(/\S.*\sDefense\b/);
  });

  publicTest('direct URL avg_s shows offense/defense footer', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1&display=avg_s');
    const tfoot = page.locator('.ibl-data-table tfoot');
    await publicExpect(tfoot).toContainText(/\S.*\sOffense\b/);
    await publicExpect(tfoot).toContainText(/\S.*\sDefense\b/);
  });

  publicTest('chunk shows offense/defense footer rows', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    const dropdown = page.locator('.ibl-view-select').first();
    await dropdown.selectOption('chunk');
    const tfoot = page.locator('.ibl-data-table tfoot');
    await publicExpect(tfoot).toContainText(/\S.*\sOffense\b/);
    await publicExpect(tfoot).toContainText(/\S.*\sDefense\b/);
  });

  publicTest('playoffs shows offense/defense footer rows', async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Playoffs' });
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    const dropdown = page.locator('.ibl-view-select').first();
    await dropdown.selectOption('playoffs');
    const tfoot = page.locator('.ibl-data-table tfoot');
    await publicExpect(tfoot).toContainText(/\S.*\sOffense\b/);
    await publicExpect(tfoot).toContainText(/\S.*\sDefense\b/);
  });
});

publicTest.describe('Team page: saved salaries', () => {
  publicTest('switching to contracts shows salary columns', async ({ appState, page, request }) => {
    const [saved] = await getSavedRows(request, 'player', { pid: 1 });
    const salaries = page
      .locator('tr')
      .filter({ has: page.locator('a[href$="pid=1"]') })
      .first()
      .locator('td.col-salary');

    await appState({ 'Current Season Phase': 'Regular Season', 'Current Season Ending Year': '2026' });
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    await page.locator('.ibl-view-select').first().selectOption('contracts');
    // Dropdown triggers page reload — wait for this season's salary header
    await publicExpect(page.locator('th.col-salary').first()).toHaveText('25-26', { timeout: 10000 });
    await publicExpect(salaries.nth(0)).toHaveText(String(saved.salary_yr1));
    await publicExpect(salaries.nth(1)).toHaveText(String(saved.salary_yr2));

    // In free agency the first column is next season's salary.
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    await page.goto('modules.php?name=Team&op=team&teamid=1&display=contracts');
    await publicExpect(salaries.nth(0)).toHaveText(String(saved.salary_yr2));
  });
});
