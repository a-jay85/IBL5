import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { triggerUpdater } from '../helpers/updater';

// A press reloads the schedule from the tracked Olympics.sch, then recomputes
// standings. The records below are the played games among teams 1 to 4 in it.
test.describe('Olympics standings press', () => {
  test('updater press imports and counts the Olympics games', async ({ page, request }) => {
    const output = await triggerUpdater(request, { league: 'olympics' });
    expect(output).toContain('The Olympics standings table has been updated.');

    await page.goto('modules.php?name=Standings&league=olympics');

    const records: Array<[string, string]> = [
      ['Eagles', '4-0'],
      ['Maple', '2-2'],
      ['Bulls', '0-3'],
      ['Coqs', '1-2'],
    ];
    for (const [team, record] of records) {
      const row = page.locator('table.ibl-data-table tbody tr').filter({
        has: page.getByRole('cell', { name: team, exact: true }),
      });
      // Third column is the league W-L, not the home or away record.
      await expect(row.locator('td').nth(2)).toHaveText(record);
    }

    await assertNoPhpErrors(page, 'on Olympics standings after a press');
  });
});
