import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { getSavedRows } from '../helpers/test-state';

test.describe('import-demands.php — admin upload flow', () => {
  test.describe.configure({ mode: 'serial' });

  test('page loads, no PHP errors, form renders', async ({ page }) => {
    const response = await page.goto('import-demands.php');
    expect(response?.status()).toBe(200);
    await assertNoPhpErrors(page, 'on import-demands.php');
    await expect(
      page.getByRole('heading', { name: 'Import Free Agent Demands' }),
    ).toBeVisible();
    await expect(
      page.locator('input[type="file"][name="demands_csv"]'),
    ).toBeAttached();
    await expect(
      page.getByRole('button', { name: /import demands/i }),
    ).toBeVisible();
    await expect(page.locator('.csv-import')).toBeAttached();
  });

  test('uploading a 2-row CSV truncates and reloads ibl_demands', async ({
    page,
    request,
  }) => {
    // Before: FA Guard still holds the seeded first-year demand.
    const seeded = await getSavedRows(request, 'demands');
    expect(seeded.find((row) => row.name === 'FA Guard')?.dem1).toBe(800);

    // Upload a 2-row CSV (only FA Guard + FA Center)
    await page.goto('import-demands.php');
    const csv = Buffer.from(
      'name,dem1,dem2,dem3,dem4,dem5,dem6\nFA Guard,900,990,1080,0,0,0\nFA Center,600,660,720,0,0,0\n',
    );

    await page
      .locator('input[type="file"][name="demands_csv"]')
      .setInputFiles({
        name: 'demands.csv',
        mimeType: 'text/csv',
        buffer: csv,
      });
    await page.getByRole('button', { name: /import demands/i }).click();
    await assertNoPhpErrors(page, 'after import-demands submission');

    await expect(page.locator('.alert-success')).toContainText(
      'Successfully imported 2 player demand',
    );

    // Read-back: verify DB row count is exactly 2 (table was truncated from 3 seed rows)
    const countResponse = await request.get(
      'test-state.php?action=count-demands',
    );
    const countBody =
      (await countResponse.json()) as Record<string, unknown>;
    expect(countBody.count).toBe(2);

    // The two rows carry the uploaded numbers, matched to the right players.
    expect(await getSavedRows(request, 'demands')).toEqual([
      { name: 'FA Guard', pid: 10, dem1: 900, dem2: 990, dem3: 1080, dem4: 0, dem5: 0, dem6: 0 },
      { name: 'FA Center', pid: 11, dem1: 600, dem2: 660, dem3: 720, dem4: 0, dem5: 0, dem6: 0 },
    ]);
  });

  test.afterAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-demands');
  });
});
