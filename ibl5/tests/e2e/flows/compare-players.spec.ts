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

/** Submit two typed values and return the Age cell of both rows in the ratings table. */
async function comparedAges(page: Page, first: string, second: string): Promise<string[]> {
  await page.locator('#Player1').fill(first);
  await page.locator('#Player2').fill(second);
  await page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true }).click();

  const ratings = page.locator('.ibl-data-table').first();
  const rows = ratings.locator('tbody tr');
  await expect(rows).toHaveCount(2);
  const headers = (await ratings.locator('thead th').allTextContents()).map((text) => text.trim().toLowerCase());
  expect(headers).toContain('age');
  const ageColumn = headers.indexOf('age');

  const ages: string[] = [];
  for (const row of [0, 1]) {
    ages.push((await rows.nth(row).locator('td').nth(ageColumn).innerText()).trim());
  }
  return ages;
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

  // ci-seed.sql leaves the stored car_* columns at 0 for both players, so a page that reads them shows zeros.
  test('Compare shows career totals summed from season history', async ({ page }) => {
    await page.locator('#Player1').fill('Stars Guard');
    await page.locator('#Player2').fill('Retired Legend');
    await page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true }).click();

    const careerRows = page.getByRole('region', { name: 'Career stats comparison' }).locator('tbody tr');
    await expect(careerRows).toHaveCount(2);

    // Cells after Pos, Player, Team: g min fgm fga ftm fta 3gm 3ga orb drb reb ast stl to blk pf pts
    const careerStats = async (row: number): Promise<string[]> =>
      (await careerRows.nth(row).locator('td').allTextContents()).slice(-17).map((text) => text.trim());

    // Stars Guard: his 2025 season only. 2026 is the current season, so it does not count yet.
    await expect(careerRows.nth(0)).toContainText('Stars Guard');
    expect(await careerStats(0)).toEqual([
      '41', '1280', '200', '440', '100', '120', '60', '150', '30', '110', '140', '190', '50', '70', '12', '78', '620',
    ]);
    // Retired Legend: 2024 plus 2025.
    await expect(careerRows.nth(1)).toContainText('Retired Legend');
    expect(await careerStats(1)).toEqual([
      '96', '3100', '570', '1150', '350', '420', '70', '230', '180', '320', '500', '230', '90', '130', '110', '220', '1630',
    ]);
  });

  test('comparison shows team names and total rebounds', async ({ page }) => {
    // CI seed: pid 33 plays for teamid 12 (Royals), pid 36 for teamid 19 (Nuggets).
    // Offensive + defensive rebounds: 50 + 150 and 58 + 168.
    await page.locator('#Player1').fill('Royals Forward');
    await page.locator('#Player2').fill('Nuggets Center');
    await page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true }).click();

    const tables = page.locator('.ibl-data-table');
    await expect(tables.nth(2)).toBeVisible();

    for (let i = 0; i < 3; i++) {
      await expect(tables.nth(i).locator('tbody .ibl-team-cell__text')).toHaveText(['Royals', 'Nuggets']);
    }

    const season = tables.nth(1);
    await expect(season.locator('thead th').nth(12)).toHaveText('orb');
    await expect(season.locator('thead th').nth(13)).toHaveText('reb');

    const rows = season.locator('tbody tr');
    await expect(rows.nth(0).locator('td').nth(12)).toHaveText('50');
    await expect(rows.nth(0).locator('td').nth(13)).toHaveText('200');
    await expect(rows.nth(1).locator('td').nth(12)).toHaveText('58');
    await expect(rows.nth(1).locator('td').nth(13)).toHaveText('226');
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

  // CI seed: Mavericks Guard is pid 38 (active, age 27) and pid 2650 (retired, age 36).
  test('players who share a name get distinct entries', async ({ page }) => {
    const values = await page
      .locator('datalist#player-names option')
      .evaluateAll((els) => els.map((el) => (el as HTMLOptionElement).value));

    expect(values.filter((value) => value.startsWith('Mavericks Guard'))).toEqual([
      'Mavericks Guard (active, age 27)',
      'Mavericks Guard (retired, age 36)',
    ]);
    expect(values.filter((value) => value.includes('#'))).toEqual([]);
    expect(values).toContain('Nuggets Center');
  });

  test('Compare reaches the retired player who shares a name', async ({ page }) => {
    const ages = await comparedAges(
      page,
      'Mavericks Guard (retired, age 36)',
      'Mavericks Guard (active, age 27)',
    );
    expect(ages).toEqual(['36', '27']);
  });

  test('a plain shared name still compares the active player', async ({ page }) => {
    expect(await comparedAges(page, 'Mavericks Guard', 'Nuggets Center')).toEqual(['27', '29']);
  });

  test('an incomplete label shows the not-found message', async ({ page }) => {
    await page.locator('#Player1').fill('Mavericks Guard (retired)');
    await page.locator('#Player2').fill('Nuggets Center');
    await page.locator('form[action*="ComparePlayers"]').getByRole('button', { name: 'Compare', exact: true }).click();

    await expect(page.locator('.ibl-empty-state')).toContainText('not found');
  });

  // At the old w-40 width the box showed only "Mavericks Guard (retire".
  for (const width of [1280, 390]) {
    test(`a picked namesake label fits its box at ${width} wide`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      const player1 = page.locator('#Player1');
      const player2 = page.locator('#Player2');
      await player1.fill('Mavericks Guard (retired, age 36)');
      await page.evaluate(() => document.fonts.ready.then(() => undefined));

      const box1 = await player1.evaluate((el) => ({ scroll: el.scrollWidth, client: el.clientWidth }));
      expect(box1.scroll).toBeLessThanOrEqual(box1.client);
      expect(await player2.evaluate((el) => el.clientWidth)).toBe(box1.client);

      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(overflow).toBeLessThanOrEqual(0);
    });
  }
});
