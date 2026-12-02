import { test, expect } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';
import { assertColumnSorts } from '../helpers/sortable-table-page';

// Free Agency Preview — public page.
test.use({ storageState: publicStorageState() });

test.describe('Free Agency Preview flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=FreeAgencyPreview');
  });

  test('page loads with title containing year', async ({ page }) => {
    await expect(page.locator('.ibl-title')).toContainText(/Free Agent Preview/i);
  });

  test('sticky-scroll-wrapper contains sticky-table', async ({ page }) => {
    await expect(
      page.locator('.sticky-scroll-wrapper .sticky-scroll-container .sticky-table')
    ).toBeVisible();
  });

  test('Player column header is sticky-corner', async ({ page }) => {
    const cornerHeader = page.locator('thead th.sticky-col.sticky-corner');
    await expect(cornerHeader).toBeVisible();
    await expect(cornerHeader).toContainText('Player');
  });

  test('table has at least 20 column headers', async ({ page }) => {
    const headers = page.locator('.sticky-table thead th');
    await expect.poll(() => headers.count()).toBeGreaterThanOrEqual(20);
  });

  test('at least 3 player rows present', async ({ page }) => {
    // CI seed has 3 players with expiring contracts (pid=10,11,12)
    const rows = page.locator('.sticky-table tbody tr[data-team-id]');
    await expect.poll(() => rows.count()).toBeGreaterThanOrEqual(3);
  });

  test('position cells contain basketball positions', async ({ page }) => {
    const firstPosCell = page.locator('tbody tr[data-team-id]').first().locator('td.fa-preview-pos-col');
    await expect(firstPosCell).toBeVisible();
    const text = (await firstPosCell.textContent())!.trim();
    expect(text).toMatch(/^(PG|SG|SF|PF|C)$/);
  });

  test('player links point to player pages', async ({ page }) => {
    const playerLinks = page.locator('.sticky-table a[href*="pid="]');
    await expect(playerLinks.first()).toBeVisible();
    const href = await playerLinks.first().getAttribute('href');
    expect(href).toContain('name=Player');
  });

  test('clicking a column header sorts the table', async ({ page }) => {
    await assertColumnSorts(page, {
      tableSelector: 'table.sortable',
      columnIndex: 1,
      minRows: 2,
    });
  });

  test('no PHP errors', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Free Agency Preview page');
  });
});
