import { test, expect } from '../fixtures/public';
import { assertNoPhpErrors } from '../helpers/php-errors';

test.describe('Team Stats flow', () => {
  test.describe('phase rendering', () => {
    for (const phase of ['Regular Season', 'Playoffs', 'Preseason']) {
      test(`page renders tables during ${phase}`, async ({ appState, page }) => {
        await appState({
          'Current Season Phase': phase,
          'Current Season Ending Year': '2026',
        });
        await page.goto('modules.php?name=TeamOffDefStats');
        // Preseason may have no data — tables still render with empty rows
        const title = page.locator('.ibl-title').first();
        await expect(title).toBeVisible();
        await expect(page.locator('.ibl-data-table').first()).toBeVisible();
      });
    }
  });

  test.describe('Regular Season content', () => {
    test.beforeEach(async ({ appState, page }) => {
      await appState({
        'Current Season Phase': 'Regular Season',
        'Current Season Ending Year': '2026',
      });
      await page.goto('modules.php?name=TeamOffDefStats');
    });

    test('all 5 section headings visible', async ({ page }) => {
      const body = await page.locator('body').textContent();
      const expectedSections = [
        'Team Offense Totals',
        'Team Defense Totals',
        'Team Offense Averages',
        'Team Defense Averages',
        'Differentials',
      ];
      for (const section of expectedSections) {
        expect(body, `Section "${section}" should be visible`).toContain(section);
      }
    });

    test('each section has a data table with rows', async ({ page }) => {
      const tables = page.locator('.ibl-data-table');
      await expect.poll(() => tables.count()).toBeGreaterThanOrEqual(5);
      for (let i = 0; i < 5; i++) {
        const rows = tables.nth(i).locator('tbody tr');
        await expect.poll(() => rows.count(), { message: `Table ${i} should have at least one row` }).toBeGreaterThan(0);
      }
    });

    test('tables have team rows matching expected count', async ({ page }) => {
      const firstTable = page.locator('.ibl-data-table').first();
      await expect(firstTable).toBeVisible();
      const rows = firstTable.locator('tbody tr');
      await expect.poll(() => rows.count()).toBeGreaterThanOrEqual(20);
    });

    test('no PHP errors', async ({ page }) => {
      await assertNoPhpErrors(page, 'on Team Stats page');
    });
  });
});
