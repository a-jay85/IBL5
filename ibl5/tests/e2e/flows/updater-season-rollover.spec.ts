import { test, expect } from '../fixtures/auth';
import { getState, setState } from '../helpers/test-state';
import { assertNoPhpErrors } from '../helpers/php-errors';
import {
  PLANTED_TEAM,
  canWriteBackups,
  getRolloverStatus,
  plantNextSeasonSave,
  restoreRollover,
  snapshotRollover,
} from '../helpers/season-rollover';
import { runUpdater } from '../helpers/updater';

// Presses "Update All The Things" with made-up saves in the season folders:
//   - a rollover that works, started by a save in the CURRENT season's folder;
//   - a run that must stop, and one that must finish, while the NEXT season's folder
//     holds an archive with no league file;
//   - a run that must stop because the current folder's save is two seasons ahead.
//
// The button renders only in Preseason, HEAT, Regular Season and Playoffs, and a
// rollover is allowed only from Free Agency, Preseason and HEAT. Preseason is in
// both lists, and a rollover from Preseason stays in Preseason. Playoffs shows the
// button and refuses a rollover.
//
// The updater reads ibl_settings straight from the DB, so this uses setState. The
// cookie-based appState fixture would have no effect.
test.describe.configure({ mode: 'serial', timeout: 180_000 });

const OLD_YEAR = 2026;
const NEW_YEAR = OLD_YEAR + 1;
const CURRENT_LABEL = '25-26';
const NEXT_LABEL = '26-27';

test.describe('Updater season rollover', () => {
  // afterEach also runs after a skip, so it must know whether setup began.
  let setupStarted = false;

  test.beforeEach(async ({ request, baseURL }) => {
    setupStarted = false;
    const writable = await canWriteBackups(request, OLD_YEAR);
    // Only a local *.localhost stack may skip. The CI job runs Playwright in a
    // container that does not get the CI variable, so the host is checked too.
    const maySkip =
      !process.env.CI &&
      new URL(baseURL ?? '').hostname.endsWith('.localhost');
    const reason =
      'ibl5/backups is not writable (worktree stacks mount it read-only), so no save can be planted';
    test.skip(!writable && maySkip, reason); // e2e-hygiene-allow: local read-only backups mount only; CI fails on the next line
    expect(writable, reason).toBe(true);

    setupStarted = true;
    await restoreRollover(request, OLD_YEAR);
    await snapshotRollover(request);
  });

  test.afterEach(async ({ request }) => {
    if (setupStarted) await restoreRollover(request, OLD_YEAR);
  });

  test('an older odd-named next-season save moves with the one that starts the season', async ({
    page,
    request,
  }) => {
    await setState(request, {
      'Current Season Ending Year': String(OLD_YEAR),
      'Current Season Phase': 'Preseason',
    });
    const older = await plantNextSeasonSave(request, OLD_YEAR, { oddOlder: true });
    const save = await plantNextSeasonSave(request, OLD_YEAR);

    await runUpdater(page);

    const output = page.locator('body');
    await expect(output).toContainText(
      `Archive season ${NEW_YEAR} is one ahead of ${OLD_YEAR}; advancing to ${NEW_YEAR} / Preseason.`,
    );
    await expect(output).toContainText(`files from ${save}`);
    await assertNoPhpErrors(page);

    const state = await getState(request);
    expect(state['Current Season Ending Year']).toBe(String(NEW_YEAR));
    const status = await getRolloverStatus(request, OLD_YEAR);
    expect(status.current_folder).toEqual([]);
    expect([...status.next_folder].sort()).toEqual([save, older].sort());
  });

  test('a next-season save in the current folder starts the new season', async ({
    page,
    request,
  }) => {
    await setState(request, {
      'Current Season Ending Year': String(OLD_YEAR),
      'Current Season Phase': 'Preseason',
    });
    const save = await plantNextSeasonSave(request, OLD_YEAR);
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual({
      current_folder: [save],
      next_folder: [],
      next_season_config_teams: [],
    });

    await runUpdater(page);

    const output = page.locator('body');
    await expect(output).toContainText(
      `Archive season ${NEW_YEAR} is one ahead of ${OLD_YEAR}; advancing to ${NEW_YEAR} / Preseason.`,
    );
    await expect(output).toContainText(`files from ${save}`);
    await assertNoPhpErrors(page);

    const state = await getState(request);
    expect(state['Current Season Ending Year']).toBe(String(NEW_YEAR));
    expect(state['Current Season Phase']).toBe('Preseason');
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual({
      current_folder: [],
      next_folder: [save],
      next_season_config_teams: [PLANTED_TEAM],
    });

    // The next press must find the same save in the new season's folder.
    await runUpdater(page);

    await expect(output).toContainText(
      `Archive season ${NEW_YEAR} matches the current season; no rollover needed.`,
    );
    await expect(output).toContainText(`files from ${save}`);
    await assertNoPhpErrors(page);

    const after = await getState(request);
    expect(after['Current Season Ending Year']).toBe(String(NEW_YEAR));
    const afterFiles = await getRolloverStatus(request, OLD_YEAR);
    expect(afterFiles.next_folder).toEqual([save]);
  });

  test('a next-season save in the current folder stops the run when the next folder holds an odd archive', async ({
    page,
    request,
  }) => {
    await setState(request, {
      'Current Season Ending Year': String(OLD_YEAR),
      'Current Season Phase': 'Playoffs',
    });
    const oddSave = await plantNextSeasonSave(request, OLD_YEAR, {
      folder: 'next',
      withLge: false,
    });
    const save = await plantNextSeasonSave(request, OLD_YEAR);
    const planted = {
      current_folder: [save],
      next_folder: [oddSave],
      next_season_config_teams: [],
    };
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual(planted);

    await runUpdater(page);

    const output = page.locator('body');
    await expect(output).toContainText('Season rollover refused');
    // Both planted files have the same name, so the folders tell them apart.
    await expect(output).toContainText(
      `Save ${save} in backups/${CURRENT_LABEL}/ is next season's data, so the run stopped before importing it. Move it to backups/${NEXT_LABEL}/`,
    );
    await expect(output).toContainText('0 succeeded');
    await expect(output).not.toContainText('Season initialized');
    await expect(output).not.toContainText('files from');
    await assertNoPhpErrors(page);

    const state = await getState(request);
    expect(state['Current Season Ending Year']).toBe(String(OLD_YEAR));
    expect(state['Current Season Phase']).toBe('Playoffs');
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual(planted);
  });

  test('a save two seasons ahead in the current folder stops the run', async ({
    page,
    request,
  }) => {
    // Preseason allows a rollover, so only the save's season can stop this run.
    await setState(request, {
      'Current Season Ending Year': String(OLD_YEAR),
      'Current Season Phase': 'Preseason',
    });
    // Called here because plantNextSeasonSave only plants the season right after a year.
    const response = await request.delete(
      `test-state.php?action=rollover-plant-save&year=${OLD_YEAR}&folder=current&lge=1&ahead=2`,
    );
    expect(response.ok(), await response.text()).toBe(true);
    const { file: save } = (await response.json()) as { file: string };
    const planted = {
      current_folder: [save],
      next_folder: [],
      next_season_config_teams: [],
    };
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual(planted);

    await runUpdater(page);

    const output = page.locator('body');
    const refusal = page.locator('.updater-step--error');
    await expect(refusal).toHaveCount(1);
    await expect(refusal).toContainText('Season rollover refused');
    await expect(refusal).toContainText(
      `Archive season ${OLD_YEAR + 2} is not exactly one ahead of the current season ${OLD_YEAR}.`,
    );
    await expect(refusal).toContainText(
      `Save ${save} in backups/${CURRENT_LABEL}/ is not this season's data, so the run stopped before importing it and changed no settings. Remove it from backups/${CURRENT_LABEL}/`,
    );
    await expect(output).toContainText('0 succeeded');
    await expect(output).not.toContainText('Season initialized');
    await expect(output).not.toContainText('files from');
    await assertNoPhpErrors(page);

    const state = await getState(request);
    expect(state['Current Season Ending Year']).toBe(String(OLD_YEAR));
    expect(state['Current Season Phase']).toBe('Preseason');
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual(planted);
  });

  test("this season's save is imported when the next folder holds an odd archive", async ({
    page,
    request,
  }) => {
    await setState(request, {
      'Current Season Ending Year': String(OLD_YEAR),
      'Current Season Phase': 'Playoffs',
    });
    const oddSave = await plantNextSeasonSave(request, OLD_YEAR, {
      folder: 'next',
      withLge: false,
    });
    // The helpers count from the year before a rollover. Seen from last season, the
    // "next" save, folder and league config are the ones for OLD_YEAR.
    const save = await plantNextSeasonSave(request, OLD_YEAR - 1, {
      folder: 'next',
    });
    const before = await getRolloverStatus(request, OLD_YEAR - 1);
    expect(before.next_folder).toEqual([save]);
    expect(before.next_season_config_teams).toEqual([]);

    await runUpdater(page);

    const output = page.locator('body');
    await expect(output).toContainText(
      `Archive ${oddSave} contains no IBL5.lge; skipping rollover detection.`,
    );
    await expect(output).not.toContainText('Season rollover refused');
    await expect(output).toContainText(`files from ${save}`);
    await expect(output).toContainText(/\d+ succeeded/);
    await assertNoPhpErrors(page);

    const state = await getState(request);
    expect(state['Current Season Ending Year']).toBe(String(OLD_YEAR));
    expect(state['Current Season Phase']).toBe('Playoffs');
    const after = await getRolloverStatus(request, OLD_YEAR - 1);
    expect(after.next_folder).toEqual([save]);
    expect(after.next_season_config_teams).toEqual([PLANTED_TEAM]);
    expect(await getRolloverStatus(request, OLD_YEAR)).toEqual({
      current_folder: [save],
      next_folder: [oddSave],
      next_season_config_teams: [],
    });
  });
});
