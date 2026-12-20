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

// Presses "Update All The Things" through a season rollover that works. The save
// that starts it sits in the CURRENT season's backups folder.
//
// The button renders only in Preseason, HEAT, Regular Season and Playoffs, and a
// rollover is allowed only from Free Agency, Preseason and HEAT. Preseason is in
// both lists, and a rollover from Preseason stays in Preseason.
//
// The updater reads ibl_settings straight from the DB, so this uses setState. The
// cookie-based appState fixture would have no effect.
test.describe.configure({ mode: 'serial', timeout: 180_000 });

const OLD_YEAR = 2026;
const NEW_YEAR = OLD_YEAR + 1;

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
});
