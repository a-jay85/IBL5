import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import {
  getRetirees,
  plantRetireeSave,
  removeRetireeSave,
} from '../helpers/retiree-save';
import {
  getCollegeFill,
  plantCollegeFill,
  removeCollegeFill,
  setChampion,
  setState,
} from '../helpers/test-state';
import { runUpdater } from '../helpers/updater';

// Presses "Update All The Things" with a made-up save that lists two retired
// players, then reads the saved ibl_jsb_retired_players rows.
//
// The save's .his file says which season it closed last. A save that closed this
// season holds this season's retirees, so the updater stores them. A save made
// before the close still lists last season's retirees, so the updater must wait.
//
// The updater reads ibl_settings straight from the DB, so this uses setState. The
// cookie-based appState fixture would have no effect.
test.describe.configure({ mode: 'serial', timeout: 120_000 });

const SEASON_YEAR = 2026;

test.describe('Updater retired players import', () => {
  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    // A killed worker never reaches afterEach, so clear its leftovers first.
    await removeRetireeSave(request, SEASON_YEAR);
    const result = await setState(request, {
      'Current Season Phase': 'Playoffs',
      'Current Season Ending Year': String(SEASON_YEAR),
    });
    previousSettings = result.previous;
    await setChampion(request, SEASON_YEAR, true);
  });

  test.afterEach(async ({ request }) => {
    await removeRetireeSave(request, SEASON_YEAR);
    await setChampion(request, SEASON_YEAR, false);
    await setState(request, previousSettings);
  });

  test('a save made after the season closed stores its retirees under that season', async ({
    page,
    request,
  }) => {
    await plantRetireeSave(request, SEASON_YEAR, SEASON_YEAR);
    const before = await getRetirees(request, SEASON_YEAR);
    expect(before.planted).toEqual([]);

    await runUpdater(page);

    await expect(page.getByText('RET: 2 inserted')).toBeVisible({
      timeout: 60_000,
    });
    await assertNoPhpErrors(page);
    const after = await getRetirees(request, SEASON_YEAR);
    expect(after.planted).toEqual([
      {
        jsb_pid: 990101,
        player_name: 'E2E Retiree One',
        retirement_year: SEASON_YEAR,
      },
      {
        jsb_pid: 990102,
        player_name: 'E2E Retiree Two',
        retirement_year: SEASON_YEAR,
      },
    ]);
    expect(after.year_total).toBe(before.year_total + 2);
  });

  test('a save made before the season closed stores no retirees and says why', async ({
    page,
    request,
  }) => {
    await plantRetireeSave(request, SEASON_YEAR, SEASON_YEAR - 1);
    const before = await getRetirees(request, SEASON_YEAR);
    expect(before.planted).toEqual([]);

    await runUpdater(page);

    await expect(
      page.getByText(
        `RET: waiting for a save made after the ${SEASON_YEAR} season closed (IBL5.his .his ends at season ${SEASON_YEAR - 1})`,
      ),
    ).toBeVisible({ timeout: 60_000 });
    await assertNoPhpErrors(page);
    expect(await getRetirees(request, SEASON_YEAR)).toEqual(before);
  });
});

// The same button also runs the college fill. A college is known by name, so a
// name two players of one draft year share must fill neither of them.
test.describe('Updater college fill', () => {
  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    const result = await setState(request, {
      'Current Season Phase': 'Playoffs',
      'Current Season Ending Year': String(SEASON_YEAR),
    });
    previousSettings = result.previous;
  });

  test.afterEach(async ({ request }) => {
    await removeCollegeFill(request);
    await setState(request, previousSettings);
  });

  test('Update All The Things fills a unique name and neither of two namesakes', async ({
    page,
    request,
  }) => {
    const planted = await plantCollegeFill(request);
    expect(planted.colleges).toEqual(['', '', '']);

    await runUpdater(page);
    await assertNoPhpErrors(page);

    // Pid order: the two namesakes, then the unique player. His fill proves the step ran.
    const after = await getCollegeFill(request);
    expect(after.colleges).toEqual(['', '', planted.approved_college]);
  });
});
