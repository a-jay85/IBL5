import { test, expect } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';

// Season Highs — public page.
// `.stat-table` is the module table class rendered by SeasonHighsView.php.
test.use({ storageState: publicStorageState() });

test.describe('Season Highs flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=Records&tab=thisseason');
  });

  test('page loads with title', async ({ page }) => {
    await expect(page.locator('.ibl-title')).toContainText(/Season Highs/i);
  });

  test('stat tables are displayed in grid layout', async ({ page }) => {
    // CI seed has box scores — grid should render
    const grid = page.locator('.ibl-grid');
    await expect(grid.first()).toBeVisible();

    const tables = page.locator('.stat-table');
    await expect(tables.first()).toBeVisible();
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('multiple stat category tables visible', async ({ page }) => {
    // CI seed box scores produce points, rebounds, assists categories at minimum
    const tables = page.locator('.stat-table');
    await expect.poll(() => tables.count()).toBeGreaterThanOrEqual(3);

    const firstTableRows = tables.first().locator('tbody tr');
    await expect(firstTableRows.first()).toBeVisible();
  });

  test('stat tables have header content', async ({ page }) => {
    const table = page.locator('.stat-table').first();
    await expect(table).toBeVisible();
    const headerText = await table.locator('thead').textContent();
    // [rendered] SeasonHighs first table thead: 'POINTS'. PHP-emitted static label — env-independent.
    expect(headerText).toContain('POINTS');
    await expect.poll(() => table.locator('thead th').count()).toBeGreaterThanOrEqual(1);
  });

  test('player links navigate to valid player pages', async ({ page }) => {
    const playerLinks = page.locator('.stat-table a[href*="pid="]');
    await expect(playerLinks.first()).toBeVisible();

    const href = await playerLinks.first().getAttribute('href');
    expect(href).toContain('name=Player');

    // Navigate to player page and verify
    await page.goto(href!);
    await assertNoPhpErrors(page, 'on player page from Season Highs');
    await expect(page.locator('.plr-nav').first()).toBeVisible();
  });

  test('stat values are numeric', async ({ page }) => {
    const valueCells = page.locator('.value-cell');
    await expect(valueCells.first()).toBeVisible();
    const text = await valueCells.first().textContent();
    expect(text?.trim()).toMatch(/^\d+(\.\d+)?$/);
  });

  test('no PHP errors', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Season Highs page');
  });

  test('playoffs phase renders playoff stat leaders', async ({ page }) => {
    await page.goto('modules.php?name=Records&tab=thisseason&seasonPhase=Playoffs');
    await expect(page.locator('.ibl-table-title', { hasText: 'Playoffs' }).first()).toBeVisible();
    await expect(page.locator('.value-cell').first()).toBeVisible();
    await assertNoPhpErrors(page, 'SeasonHighs Playoffs');
  });

  test('preseason phase reflects phase in section headings', async ({ page }) => {
    await page.goto('modules.php?name=Records&tab=thisseason&seasonPhase=Preseason');
    await expect(page.locator('.ibl-table-title', { hasText: 'Preseason' }).first()).toBeVisible();
    await assertNoPhpErrors(page, 'SeasonHighs Preseason');
  });
});
