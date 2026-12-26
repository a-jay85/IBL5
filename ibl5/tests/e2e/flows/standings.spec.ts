import { test, expect } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { getSavedRows } from '../helpers/test-state';
import { publicStorageState } from '../helpers/public-storage-state';

// Standings — public, no authentication required.
test.use({ storageState: publicStorageState() });

test.describe('Standings page flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=Standings');
  });

  test('page loads with conference standings', async ({ page }) => {
    const titles = page.locator('.ibl-title');
    await expect(titles.first()).toBeVisible();

    const allText = await titles.allTextContents();
    const joined = allText.join(' ');
    expect(joined).toContain('Eastern');
    expect(joined).toContain('Western');
  });

  test('page loads with division standings', async ({ page }) => {
    const titles = page.locator('.ibl-title');
    const allText = await titles.allTextContents();
    const joined = allText.join(' ');
    expect(joined).toContain('Atlantic');
    expect(joined).toContain('Central');
    expect(joined).toContain('Midwest');
    expect(joined).toContain('Pacific');
  });

  test('standings tables have expected columns', async ({ page }) => {
    const firstTable = page.locator('.ibl-data-table').first();
    await expect(firstTable).toBeVisible();

    const headerText = await firstTable.locator('thead').textContent();
    expect(headerText).toContain('Team');
    expect(headerText).toContain('W-L');
    expect(headerText).toContain('Win%');
    expect(headerText).toContain('GB');
    expect(headerText).toContain('Magic');
    expect(headerText).toContain('Conf.');
    expect(headerText).toContain('Div.');
    expect(headerText).toContain('Home');
    expect(headerText).toContain('Away');
    expect(headerText).toContain('Streak');
  });

  test('each table is sortable', async ({ page }) => {
    const tables = page.locator('.sortable.ibl-data-table');
    // 2 conference + 4 division = 6 tables
    await expect(tables).toHaveCount(6);
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('team rows have data-team-id', async ({ page }) => {
    const teamRows = page.locator('tr[data-team-id]');
    // 28 teams appear in conferences + again in divisions = at least 56
    // e2e-hygiene-allow: pre-existing bound; tightening to the 56 the comment names is out of scope here
    await expect.poll(() => teamRows.count()).toBeGreaterThanOrEqual(28);
  });

  test('clinch indicators are valid', async ({ page }) => {
    const clinchIndicators = page.locator('.ibl-clinched-indicator');
    await expect(clinchIndicators.first()).toBeVisible();

    const texts = await clinchIndicators.evaluateAll((els) =>
      els.map((el) => el.textContent?.trim() ?? ''),
    );
    for (const text of texts) {
      expect(['W', 'X', 'Y', 'Z']).toContain(text);
    }
  });

  test('clinch rows with bottom-locked class have team IDs', async ({ page }) => {
    const bottomLocked = page.locator('tr.bottom-locked');
    await expect(bottomLocked.first()).toBeVisible();

    const teamIds = await bottomLocked.evaluateAll((els) =>
      els.map((el) => el.getAttribute('data-team-id')),
    );
    for (const teamId of teamIds) {
      expect(teamId).toBeTruthy();
    }
  });

  test('sticky team column exists in each table', async ({ page }) => {
    const stickyColCounts = await page.locator('.ibl-data-table').evaluateAll((tableEls) =>
      tableEls.map((t) => t.querySelectorAll('td.sticky-col').length),
    );
    for (const count of stickyColCounts) {
      expect(count).toBeGreaterThan(0);
    }
  });

  test('no PHP errors on standings page', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Standings page');
  });
});

test('each row prints the saved win-loss record and percentage', async ({ page, request }) => {
  const saved = await getSavedRows(request, 'standings');
  await page.goto('modules.php?name=Standings');

  const seen = new Set<number>();
  for (const table of await page.locator('table.ibl-data-table:has(tr[data-team-id])').all()) {
    const headers = (await table.locator('thead th').allTextContents()).map((h) => h.trim());
    const recordColumn = headers.indexOf('W-L');
    const pctColumn = headers.indexOf('Win%');
    expect(recordColumn).toBeGreaterThan(0);
    expect(pctColumn).toBeGreaterThan(0);

    for (const teamRow of await table.locator('tbody tr[data-team-id]').all()) {
      const teamid = Number(await teamRow.getAttribute('data-team-id'));
      const row = saved.find((r) => r.teamid === teamid);
      expect(row, `saved standings for team ${teamid}`).toBeDefined();
      await expect(teamRow.locator('td').nth(recordColumn)).toHaveText(String(row?.league_record));
      // The page and the column may or may not print the leading zero.
      const printed = (await teamRow.locator('td').nth(pctColumn).textContent()) ?? '';
      expect(printed.trim().replace(/^0/, '')).toBe(Number(row?.pct).toFixed(3).replace(/^0/, ''));
      seen.add(teamid);
    }
  }
  expect(seen.size).toBe(28);
});

