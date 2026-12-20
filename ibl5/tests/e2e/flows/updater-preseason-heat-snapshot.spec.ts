import { existsSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { buildPlrFile } from '../helpers/plr-file';
import {
  deletePlantedPlayer,
  getPlrSnapshots,
  setState,
} from '../helpers/test-state';
import { runUpdater } from '../helpers/updater';

/**
 * Presses "Update All The Things" in Preseason, HEAT and Regular Season, then
 * reads the saved ibl_plr_snapshots rows. Preseason and HEAT stats are
 * exhibition games, so neither press may save a season line ('mid-season' or
 * 'end-of-season').
 *
 * CI has no save archive for 2026, so JsbSourceResolver falls back to a loose
 * ibl5/IBL5.plr. This spec plants one with a single made-up player. The Regular
 * Season test proves that the updater reads the planted file.
 *
 * The tests are serial and build on each other: the HEAT test checks that the
 * rows left by the Preseason press do not change. A retry reruns the whole file,
 * and beforeAll deletes any rows the failed try left.
 */
test.describe.configure({ mode: 'serial', timeout: 120_000 });

const SEASON_YEAR = 2026;
/** test-state.php deletes players only in 990000-999999. No seed player is there. */
const PLANTED_PID = 990001;

/** The folder the web server reads IBL5.plr from. testDir is ibl5/tests/e2e. */
function plrPath(fileName: string): string {
  return resolve(test.info().project.testDir, '../..', fileName);
}

async function pressUpdate(page: Page): Promise<void> {
  await runUpdater(page);
  await expect(
    page.getByText(/\d+\s+(steps?\s+completed|succeeded)/i),
  ).toBeVisible({ timeout: 60_000 });
}

test.describe('Updater player snapshot by season phase', () => {
  let previousSettings: Record<string, string> = {};

  test.beforeAll(async ({ request }) => {
    const planted = plrPath('IBL5.plr');
    const saved = plrPath('IBL5.e2e-saved.plr');
    // A saved copy that is already there came from a run that was killed before
    // afterAll. It is the original, so keep it.
    if (existsSync(planted) && !existsSync(saved)) {
      renameSync(planted, saved);
    }
    writeFileSync(
      planted,
      buildPlrFile(PLANTED_PID, 'E2E Snapshot Player'),
      { mode: 0o644 },
    );

    await deletePlantedPlayer(request, PLANTED_PID);
    const result = await setState(request, {
      'Current Season Phase': 'Preseason',
      'Current Season Ending Year': String(SEASON_YEAR),
    });
    previousSettings = result.previous;
  });

  test.afterAll(async ({ browser, request, baseURL, storageState }) => {
    rmSync(plrPath('IBL5.plr'), { force: true });
    const context = await browser.newContext({ baseURL, storageState });
    try {
      // Preseason and HEAT presses cut ibl_schedule down to their own months.
      // A Regular Season press puts every game back, also after a failed test.
      await setState(request, { 'Current Season Phase': 'Regular Season' });
      await pressUpdate(await context.newPage());
    } finally {
      await context.close();
      await deletePlantedPlayer(request, PLANTED_PID);
      await setState(request, previousSettings);
      const saved = plrPath('IBL5.e2e-saved.plr');
      if (existsSync(saved)) {
        renameSync(saved, plrPath('IBL5.plr'));
      }
    }
  });

  test('Preseason press saves a preseason row and no season line', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Preseason' });
    const before = await getPlrSnapshots(request, PLANTED_PID, SEASON_YEAR);
    expect(before.phases).toEqual([]);

    await pressUpdate(page);

    await expect(page.getByText('preseason: 1 players upserted')).toBeVisible();
    const after = await getPlrSnapshots(request, PLANTED_PID, SEASON_YEAR);
    expect(after.phases).toEqual(['preseason']);
    expect(after.year_total).toBe(before.year_total + 1);
  });

  test('HEAT press saves no snapshot row and shows the step as skipped', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'HEAT' });
    const before = await getPlrSnapshots(request, PLANTED_PID, SEASON_YEAR);

    await pressUpdate(page);

    await expect(
      page.getByText('HEAT games are not season stats'),
    ).toBeVisible();
    const after = await getPlrSnapshots(request, PLANTED_PID, SEASON_YEAR);
    expect(after).toEqual(before);
    expect(after.phases).toEqual(['preseason']);
  });

  test('Regular Season press saves a mid-season row', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Regular Season' });
    const before = await getPlrSnapshots(request, PLANTED_PID, SEASON_YEAR);

    await pressUpdate(page);

    const after = await getPlrSnapshots(request, PLANTED_PID, SEASON_YEAR);
    expect(after.phases).toEqual(['mid-season', 'preseason']);
    expect(after.year_total).toBe(before.year_total + 1);
  });
});
