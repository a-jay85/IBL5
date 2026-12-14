import { test, expect } from '../fixtures/base';
import type { Page } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';

// Compare Players — public, no authentication required.
test.use({ storageState: publicStorageState() });

/** Fill both player inputs from datalist and submit the comparison form. */
async function submitComparison(page: Page): Promise<void> {
  const [player1Name, player2Name] = await page
    .locator('datalist#player-names option')
    .evaluateAll((els) => els.slice(0, 2).map((el) => (el as HTMLOptionElement).value));

  await page.locator('#Player1').fill(player1Name);
  await page.locator('#Player2').fill(player2Name);
  await page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true }).click();
  await expect(page.locator('.ibl-data-table').first()).toBeVisible();
}

test.describe('Compare Players flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=ComparePlayers');
  });

  test('page loads with comparison form', async ({ page }) => {
    const form = page.locator('form[action*="ComparePlayers"]');
    await expect(form).toBeVisible();

    await expect(page.locator('#Player1')).toBeVisible();
    await expect(page.locator('#Player2')).toBeVisible();
  });

  test('player datalist is populated', async ({ page }) => {
    const datalist = page.locator('datalist#player-names option');
    await expect(datalist.first()).toBeAttached();
  });

  test('form has submit button with Compare text', async ({ page }) => {
    const submitBtn = page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true });
    await expect(submitBtn).toBeVisible();
    await expect(submitBtn).toContainText('Compare');
  });

  test('comparison shows ratings, season stats, and career stats tables', async ({ page }) => {
    await submitComparison(page);

    const allTitles = await page.locator('.ibl-title').allTextContents();
    expect(allTitles.some((t) => t.includes('Current Ratings'))).toBe(true);
    expect(allTitles.some((t) => t.includes('Current Season Stats'))).toBe(true);
    expect(allTitles.some((t) => t.includes('Career Stats'))).toBe(true);
  });

  test('each comparison table has exactly 2 player rows', async ({ page }) => {
    await submitComparison(page);

    const tables = page.locator('.ibl-data-table');
    await expect.poll(() => tables.count()).toBeGreaterThanOrEqual(3);
    const tableCount = await tables.count();
    // Should have 3 tables: ratings, season stats, career stats

    for (let i = 0; i < Math.min(tableCount, 3); i++) {
      const rows = tables.nth(i).locator('tbody tr');
      await expect(rows).toHaveCount(2);
    }
  });

  test('invalid player name shows error', async ({ page }) => {
    await page.locator('#Player1').fill('Nonexistent Player XYZ123');
    await page.locator('#Player2').fill('Another Fake Player ABC456');
    await page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true }).click();

    const emptyState = page.locator('.ibl-empty-state');
    await expect(emptyState).toBeVisible();
  });

  test('no PHP errors on compare players pages', async ({ page }) => {
    // Check form page
    await assertNoPhpErrors(page, 'on Compare Players form page');

    // Check results page with valid players
    await submitComparison(page);

    await assertNoPhpErrors(page, 'on Compare Players results page');
  });
});
