import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from '../fixtures/auth';
import {
  plantOffseasonExport,
  restoreOffseasonExport,
} from '../helpers/offseason-export';

/**
 * Presses "Run Offseason Export" and reads the .plr it saved. A draft-class
 * player nobody drafted must be in that file as a free agent, and prospects who
 * share a name must each get one record with their own ratings.
 */
test.describe.configure({ mode: 'serial', timeout: 90_000 });

interface PlrRow {
  ordinal: number;
  name: string;
  pid: number;
  teamid: number;
  /** The first ratings digit, which tells the planted namesakes apart. */
  oo: number;
}

/** Read the filled player rows. A .plr line is fixed width. */
function readPlrRows(path: string): PlrRow[] {
  return readFileSync(path, 'latin1')
    .split('\r\n')
    .map((line) => ({
      ordinal: Number(line.slice(0, 4)),
      name: line.slice(4, 36).trim(),
      pid: Number(line.slice(38, 44)),
      teamid: Number(line.slice(44, 46)),
      oo: Number(line.slice(112, 114)),
    }))
    .filter((row) => row.pid > 0);
}

test.describe('JSB offseason export', () => {
  test.beforeEach(async ({ request }) => {
    await restoreOffseasonExport(request);
  });

  test.afterEach(async ({ request }) => {
    await restoreOffseasonExport(request);
  });

  test('Run Offseason Export button: an undrafted player is saved as a free agent', async ({
    page,
    request,
  }) => {
    const planted = await plantOffseasonExport(request);

    await page.goto('scripts/jsbExport.php');
    await page.getByRole('button', { name: 'Run Offseason Export' }).click();

    await expect(page.getByText('Wrote IBL5_export.lge (pre-camp)')).toBeVisible({
      timeout: 60_000,
    });
    await expect(
      page.getByText(
        /Undrafted draft-class players written as free agents: [1-9]\d*/,
      ),
    ).toBeVisible();
    // The page prints its own WARNING lines, so look only for fatal markers.
    await expect(page.locator('body')).not.toContainText('Fatal error');
    await expect(page.locator('body')).not.toContainText('Stack trace:');

    // testDir is ibl5/tests/e2e, and the export writes into ibl5/.
    const rows = readPlrRows(
      resolve(test.info().project.testDir, '../..', 'IBL5_export.plr'),
    );
    const undrafted = rows.filter((row) => row.name === planted.undrafted_name);
    expect(undrafted).toHaveLength(1);
    expect(undrafted[0].teamid).toBe(0);
    // Slots 961-1440 are JSB's free-agent area.
    expect(undrafted[0].ordinal).toBeGreaterThanOrEqual(961);
    expect(undrafted[0].ordinal).toBeLessThanOrEqual(1440);
    expect(undrafted[0].pid).toBeGreaterThanOrEqual(90000);

    // The player already in the save keeps the slot, and the drafted player is not a free agent.
    expect(rows.find((row) => row.pid === planted.veteran_pid)?.ordinal).toBe(
      961,
    );
    expect(rows.map((row) => row.name)).not.toContain('E2E Drafted Pick');

    // One record per namesake, each with the ratings of his own draft-class row.
    const namesakes = rows.filter((row) => row.name === planted.namesake_name);
    const drafted = namesakes
      .filter((row) => row.teamid === 1)
      .sort((a, b) => a.pid - b.pid);
    expect(drafted.map((row) => [row.pid, row.oo])).toEqual([
      [89778, 3],
      [89779, 7],
    ]);
    const passedOver = namesakes.filter((row) => row.teamid === 0);
    expect(passedOver.map((row) => row.oo)).toEqual([9]);
    expect(namesakes).toHaveLength(3);
  });
});
