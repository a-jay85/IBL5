import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import {
  getAwards,
  setChampion,
  setState,
  setStatLeaderFiles,
} from '../helpers/test-state';
import type { AwardRow, PlantedStatLeader } from '../helpers/test-state';
import { runUpdater } from '../helpers/updater';

/**
 * Presses "Update All The Things" after a champion is known, with a made-up IBL5.awa
 * and IBL5.car in place, then reads the saved stat leader rows (backlog#2484).
 *
 * No save archive exists for 2026, so JsbSourceResolver falls back to the loose files
 * that set-stat-leader-files plants. The .car file cuts names at 16 characters.
 */
test.describe.configure({ mode: 'serial', timeout: 180_000 });

const SEASON_YEAR = 2026;
const SCORING = 'Scoring Leader (1st)';
const REBOUNDING = 'Rebounding Leader (1st)';

async function pressUpdate(page: Page): Promise<void> {
  await runUpdater(page);
  await expect(
    page.getByText(/\d+\s+(steps?\s+completed|succeeded)/i),
  ).toBeVisible({ timeout: 60_000 });
}

test.describe('Updater stat leader import', () => {
  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    const result = await setState(request, {
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': String(SEASON_YEAR),
    });
    previousSettings = result.previous;
    await setChampion(request, SEASON_YEAR, true);
  });

  test.afterEach(async ({ request }) => {
    await setChampion(request, SEASON_YEAR, false);
    await setState(request, previousSettings);
    await setStatLeaderFiles(request, SEASON_YEAR, false);
  });

  test('saves the full player name once per spot, also on a second press', async ({
    page,
    request,
  }) => {
    const planted: PlantedStatLeader = await setStatLeaderFiles(
      request,
      SEASON_YEAR,
      true,
    );
    const plantedRows = async (): Promise<AwardRow[]> => {
      const { awards } = await getAwards(request, SEASON_YEAR);
      return awards.filter(
        (r) => r.name === planted.full_name || r.name === planted.car_name,
      );
    };

    expect(planted.car_name).not.toBe(planted.full_name);
    const before = await plantedRows();
    expect(before.map((r) => [r.award, r.name])).toEqual([
      [REBOUNDING, planted.car_name],
    ]);

    await pressUpdate(page);
    await expect(
      page.getByText('AWA: 1 inserted, 1 updated', { exact: true }),
    ).toBeVisible();

    // The empty scoring spot gets the full name. The rebounding spot already holds
    // the player under the cut-off name, so that row gets the pid and no second row is added.
    const first = await plantedRows();
    expect(first.map((r) => [r.award, r.name])).toEqual([
      [REBOUNDING, planted.car_name],
      [SCORING, planted.full_name],
    ]);
    const scoringPid = first.find((r) => r.award === SCORING)?.pid;
    expect(scoringPid).toEqual(expect.any(Number));
    expect(first.find((r) => r.award === REBOUNDING)?.pid).toBe(scoringPid);

    await pressUpdate(page);
    await expect(
      page.getByText('AWA: 2 skipped', { exact: true }),
    ).toBeVisible();
    expect(await plantedRows()).toEqual(first);
  });
});
