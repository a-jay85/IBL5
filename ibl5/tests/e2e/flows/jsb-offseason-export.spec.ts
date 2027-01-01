import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { test, expect } from '../fixtures/auth';
import {
  plantOffseasonExport,
  restoreOffseasonExport,
} from '../helpers/offseason-export';

/**
 * Presses "Run Offseason Export" and reads the .plr it saved. A draft-class
 * player nobody drafted must be in that file as a free agent.
 */
test.describe.configure({ mode: 'serial', timeout: 90_000 });

interface PlrRow {
  ordinal: number;
  name: string;
  pid: number;
  teamid: number;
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
    }))
    .filter((row) => row.pid > 0);
}

/** The fields of one .plr row that come from a rookie and from his draft class row. */
function readRookieRatings(path: string, pid: number) {
  return readFileSync(path, 'latin1')
    .split('\r\n')
    .filter((line) => Number(line.slice(38, 44)) === pid)
    .map((line) => {
      const num = (offset: number, width: number) =>
        Number(line.slice(offset, offset + width));
      return {
        age: num(36, 2),
        // oo, od, drive, dd, po, pd, transition, td
        digits: [0, 1, 2, 3, 4, 5, 6, 7].map((i) => num(112 + i * 2, 2)),
        // talent, skill, intangibles
        tsi: [num(268, 2), num(270, 2), num(272, 2)],
        // The stat line the export works out from the class row's box ratings.
        fga: num(64, 4),
        fta: num(72, 4),
        tga: num(80, 4),
        orb: num(84, 4),
        ast: num(92, 4),
        blk: num(104, 4),
        height: num(550, 2),
        weight: num(552, 3),
      };
    });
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
    const exported = resolve(
      test.info().project.testDir,
      '../..',
      'IBL5_export.plr',
    );
    const rows = readPlrRows(exported);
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

    // Each namesake rookie has one row, with the ratings of his own class row.
    const [first, second] = planted.namesake_pids;
    expect(readRookieRatings(exported, first)).toEqual([
      {
        age: 19,
        digits: [5, 4, 3, 2, 1, 2, 3, 4],
        tsi: [3, 2, 1],
        fga: 797,
        fta: 173,
        tga: 81,
        orb: 127,
        ast: 108,
        blk: 32,
        height: 74,
        weight: 180,
      },
    ]);
    expect(readRookieRatings(exported, second)).toEqual([
      {
        age: 22,
        digits: [6, 7, 8, 9, 8, 7, 6, 5],
        tsi: [5, 4, 3],
        fga: 1694,
        fta: 585,
        tga: 453,
        orb: 445,
        ast: 503,
        blk: 221,
        height: 83,
        weight: 250,
      },
    ]);

    // A different player holds this prospect's name, so he gets no row and a warning.
    await expect(
      page.getByText(
        `WARNING: undrafted prospect ${planted.held_name} got no .plr row because a player already has that name; if they are two people, add the prospect by hand`,
      ),
    ).toBeVisible();
    expect(rows.map((row) => row.name)).not.toContain(planted.held_name);
  });
});
