import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import {
  deleteAwardsAfter,
  getAwards,
  getSavedRows,
  plantTradition,
  restoreTradition,
  setAward,
  setEoyVotes,
  setLeadersHtm,
  setLeadersHtmWithAwardTeams,
  setState,
} from '../helpers/test-state';
import type { AwardRow, TraditionAverages } from '../helpers/test-state';
import type { Locator, Page } from '@playwright/test';
import { publicStorageState } from '../helpers/public-storage-state';

// Finals MVP flow — sets Finals MVP for the current season year.
// Uses auth fixture (admin access required for modules.php?name=LeagueControlPanel).
// The LCP reads settings from DB directly (not cookie overrides), so
// the test uses the LCP's own Set Season Phase form to switch to Playoffs.
// This flow INSERTS a real 'IBL Finals MVP' award row for SEASON_YEAR; the
// afterAll below deletes it so it cannot leak into concurrent workers. Without
// cleanup it persisted in the shared DB and flipped updater-awards' hasFinalsMvp
// (which reads ibl_awards directly, not via cookie override) — #906 follow-up.

const SEASON_YEAR = 2026; // CI seed 'Current Season Ending Year'

// File-level serial: every describe below submits the LCP "Set Season Phase"
// form, which writes the GLOBAL `Current Season Phase` DB row (the LCP reads
// phase from the DB, not a per-request cookie override). Under fullyParallel the
// three describes land on different workers and stomp each other's phase — e.g.
// "Update Tradition" sets Free Agency while "Generate Season Awards" expects
// Playoffs, surfacing "Season awards can only be generated during Playoffs or
// Draft phase." instead of the asserted Leaders.htm error. Serializing the whole
// file pins them to one worker so the phase row is single-owner within this spec.
// (The remaining cross-file race with updater-awards.spec.ts — also a DB-phase
// mutator — needs the dedicated non-sharded updater job tracked in #910.)
test.describe.configure({ mode: 'serial' });

test.describe('LeagueControlPanel — Finals MVP flow', () => {
  test.describe.configure({ mode: 'serial' });

  // A failed run can leave the phase on Playoffs. The panel reads the phase from the
  // database, so the cookie override cannot set it.
  test.beforeEach(async ({ request }) => {
    await setState(request, { 'Current Season Phase': 'Free Agency' });
  });

  test.afterEach(async ({ request }) => {
    // Remove the Finals MVP award this flow inserts so it cannot contaminate
    // updater-awards (which requires the 2026 'IBL Finals MVP' row to be absent).
    // afterEach (not afterAll) keeps the cross-worker contamination window to the
    // single test that creates the award, rather than the whole serial describe.
    await setAward(request, SEASON_YEAR, 'IBL Finals MVP', false);
  });

  test('page loads without PHP errors', async ({ page }) => {
    await page.goto('modules.php?name=LeagueControlPanel');
    await assertNoPhpErrors(page, 'on LeagueControlPanel page');

    await expect(page.locator('form')).toBeVisible();
  });

  test('submits Finals MVP and hides input on reload', async ({ page, request }) => {
    const finalsMvpRows = async (): Promise<string[]> =>
      (await getAwards(request, SEASON_YEAR)).awards
        .filter((row) => row.award === 'IBL Finals MVP')
        .map((row) => row.name);
    // Step 1: Set phase to Playoffs so awards controls appear
    await page.goto('modules.php?name=LeagueControlPanel');
    await assertNoPhpErrors(page, 'before phase change');

    const phaseSelect = page.locator('select[name="SeasonPhase"]');
    await expect(phaseSelect).toHaveValue('Free Agency');
    await expect(page.locator('input[name="finals_mvp_name"]')).toHaveCount(0);
    expect(await finalsMvpRows(), 'no Finals MVP is saved before the press').toEqual([]);
    await phaseSelect.selectOption('Playoffs');
    const phaseButton = page.locator('button[value="set_season_phase"]');
    await Promise.all([
      page.waitForURL(/success=/),
      phaseButton.click(),
    ]);
    await assertNoPhpErrors(page, 'after setting phase to Playoffs');
    await page.goto('modules.php?name=LeagueControlPanel');
    await expect(phaseSelect, 'the phase was saved').toHaveValue('Playoffs');

    // Step 2: Assert Finals MVP input is visible
    const mvpInput = page.locator('input[name="finals_mvp_name"]');
    await expect(mvpInput).toBeVisible();

    const mvpButton = page.locator('button[value="set_finals_mvp"]');
    await expect(mvpButton).toBeVisible();

    // Step 3: Fill and submit Finals MVP.
    // Use the '__e2e_test' sentinel name so the afterEach cleanup (which deletes
    // ibl_awards rows WHERE name='__e2e_test', matching test-state.php's
    // set-award handler) actually removes this real, form-inserted award row.
    // A human-readable name would slip past that name-scoped delete and leak the
    // 2026 'IBL Finals MVP' award into updater-awards (which reads it by year+award).
    await mvpInput.fill('__e2e_test');
    await Promise.all([
      page.waitForURL(/success=/),
      mvpButton.click(),
    ]);

    // Step 4: Assert success flash message
    await assertNoPhpErrors(page, 'after Finals MVP submission');
    await expect(page.locator('.ibl-alert--success')).toBeVisible();
    const body = await page.locator('body').textContent();
    expect(body).toContain('__e2e_test');

    // Step 5: Reload and verify input is hidden (hasFinalsMvp is now true)
    await page.reload();
    await assertNoPhpErrors(page, 'after reload');
    await expect(page.locator('input[name="finals_mvp_name"]')).toHaveCount(0);
    expect(await finalsMvpRows()).toEqual(['__e2e_test']);

    // Step 6: Restore phase to Free Agency (CI seed default)
    const restoreSelect = page.locator('select[name="SeasonPhase"]');
    await restoreSelect.selectOption('Free Agency');
    const restoreButton = page.locator('button[value="set_season_phase"]');
    await Promise.all([
      page.waitForURL(/success=/),
      restoreButton.click(),
    ]);
  });
});

// Update Tradition — the migrated tradition.php flow. The button lives in the
// Free Agency controls section, so the test sets Free Agency phase first (CI
// seed default, but set explicitly to stay self-sufficient), clicks the new
// guarded POST button, and asserts the PRG success flash. The asserted text
// comes from the Processor return string, so it is engine-/seed-independent.

test.describe('LeagueControlPanel — Update Tradition', () => {
  // The planted seasons are visible to the whole database. CI runs the `mutators`
  // project with one worker, so no other spec sees them there.
  let previous: TraditionAverages[] | null = null;

  test.afterEach(async ({ request }) => {
    if (previous !== null) {
      await restoreTradition(request, previous);
      previous = null;
    }
  });

  /** Put the panel in Free Agency, where the Update Tradition button renders. */
  const openTraditionButton = async (page: Page): Promise<Locator> => {
    await page.goto('modules.php?name=LeagueControlPanel');
    await page.locator('select[name="SeasonPhase"]').selectOption('Free Agency');
    await Promise.all([
      page.waitForURL(/success=/),
      page.locator('button[value="set_season_phase"]').click(),
    ]);
    await assertNoPhpErrors(page, 'after setting phase to Free Agency');

    const traditionButton = page.locator('button[value="update_tradition"]');
    await expect(traditionButton).toBeVisible();
    return traditionButton;
  };

  test('update_tradition button submits and shows success flash', async ({
    page,
    request,
  }) => {
    previous = await plantTradition(request, 82);
    const traditionButton = await openTraditionButton(page);
    const before = await getSavedRows(request, 'tradition');
    // (45 + 50) / 2 = 47.5 wins and (37 + 32) / 2 = 34.5 losses, rounded half up.
    const expected: Record<number, { contract_avg_w: number; contract_avg_l: number }> = {
      1: { contract_avg_w: 48, contract_avg_l: 35 },
      2: { contract_avg_w: 35, contract_avg_l: 48 },
    };
    for (const [teamid, averages] of Object.entries(expected)) {
      const row = before.find((saved) => Number(saved.teamid) === Number(teamid));
      expect(row?.contract_avg_w, `team ${teamid} wins before`).not.toBe(averages.contract_avg_w);
      expect(row?.contract_avg_l, `team ${teamid} losses before`).not.toBe(averages.contract_avg_l);
    }

    await traditionButton.click();

    // Only the two planted teams have a complete season.
    await expect(page.locator('.ibl-alert--success')).toContainText(
      'tradition factors updated for 2 team(s)',
    );
    await assertNoPhpErrors(page, 'after update_tradition click');

    const after = await getSavedRows(request, 'tradition');
    expect(after).toEqual(
      before.map((row) => ({ ...row, ...(expected[Number(row.teamid)] ?? {}) })),
    );
  });

  test('update_tradition refuses an incomplete season and saves nothing', async ({
    page,
    request,
  }) => {
    previous = await plantTradition(request, 81);
    const traditionButton = await openTraditionButton(page);
    const before = await getSavedRows(request, 'tradition');

    await Promise.all([
      page.waitForURL(/error=/),
      traditionButton.click(),
    ]);

    await expect(page.locator('body')).toContainText('Tradition update aborted');
    await assertNoPhpErrors(page, 'after a refused update_tradition click');
    expect(await getSavedRows(request, 'tradition')).toEqual(before);
  });
});

// Active Players CSV Export — tests the POST export handler and GET download handler.
// The export handler checks 'Current Season Phase' via repository->getSetting(),
// which reads from ibl_settings in the DB (not the cookie override), so phase
// must be changed via the LCP form, exactly like the Finals MVP tests above.
// The phase check runs before the CSRF check, so the 409 case needs no token.
// The download handler is phase-agnostic; it only requires valid admin auth.

test.describe('LeagueControlPanel — Active Players CSV Export endpoints', () => {
  test.describe.configure({ mode: 'serial' });

  let exportedFilename = '';

  test('export endpoint returns 409 outside Preseason and Free Agency', async ({ page }) => {
    await page.goto('modules.php?name=LeagueControlPanel');
    await assertNoPhpErrors(page, 'on LCP before export-phase test');
    await page.locator('select[name="SeasonPhase"]').selectOption('Playoffs');
    await Promise.all([
      page.waitForURL(/success=/),
      page.locator('button[value="set_season_phase"]').click(),
    ]);

    const response = await page.request.post('modules.php?name=LeagueControlPanel', {
      form: { export: 'active_players' },
    });
    expect(response.status()).toBe(409);
    const json = (await response.json()) as { error?: string };
    expect(json.error).toContain('Free Agency');

    await page.goto('modules.php?name=LeagueControlPanel');
    await page.locator('select[name="SeasonPhase"]').selectOption('Free Agency');
    await Promise.all([
      page.waitForURL(/success=/),
      page.locator('button[value="set_season_phase"]').click(),
    ]);
  });

  test('export endpoint returns 403 without a CSRF token and issues a fresh one', async ({ page }) => {
    const response = await page.request.post('modules.php?name=LeagueControlPanel', {
      form: { export: 'active_players' },
    });
    expect(response.status()).toBe(403);
    const json = (await response.json()) as { error?: string; csrfToken?: string };
    expect(json.error).toContain('Invalid or expired');
    // The reply must carry a session-bound replacement so the admin can retry
    // without reloading the page (backlog #789).
    expect(typeof json.csrfToken).toBe('string');
    expect((json.csrfToken ?? '').length).toBeGreaterThan(0);

    // page.request shares the page context's cookie jar, so the token issued to
    // this session validates on the very next POST from the same context.
    const retry = await page.request.post('modules.php?name=LeagueControlPanel', {
      form: { export: 'active_players', _csrf_token: json.csrfToken ?? '' },
    });
    expect(retry.status()).toBe(200);
    const retryJson = (await retry.json()) as { url?: string; csrfToken?: string };
    expect(retryJson.url).toContain('download=');
    expect(typeof retryJson.csrfToken).toBe('string');
  });

  test('unauthenticated export POST is refused and never receives a CSRF token', async ({ browser }) => {
    const anon = await browser.newContext({ storageState: publicStorageState() });
    const response = await anon.request.post('modules.php?name=LeagueControlPanel', {
      form: { export: 'active_players' },
      maxRedirects: 0,
    });
    // is_user() fails first: the auth guard redirects to the login page before
    // any export or CSRF code runs, so nothing JSON-shaped comes back.
    expect(response.status()).toBeGreaterThanOrEqual(300);
    expect(response.status()).toBeLessThan(400);
    expect(response.headers()['content-type'] ?? '').not.toContain('application/json');
    expect(await response.text()).not.toContain('csrfToken');
    await anon.close();
  });

  test('a stale button token yields a 403 whose fresh token lets the next click succeed without a reload', async ({ page }) => {
    await page.goto('modules.php?name=LeagueControlPanel');
    await assertNoPhpErrors(page, 'on LCP before stale-token retry');
    const button = page.locator('#lcp-active-players-export button');
    await expect(button).toBeEnabled();

    // Mark the live document; a full reload would drop this attribute.
    await page.evaluate(() => {
      document.body.dataset.lcpNoReloadMarker = '1';
      const b = document.querySelector<HTMLButtonElement>('#lcp-active-players-export button');
      b!.dataset.csrfToken = 'stale-token-from-an-old-tab';
    });

    const [first] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes('modules.php?name=LeagueControlPanel') && r.request().method() === 'POST',
      ),
      button.click(),
    ]);
    expect(first.status()).toBe(403);
    const firstJson = (await first.json()) as { error?: string; csrfToken?: string };
    expect((firstJson.csrfToken ?? '').length).toBeGreaterThan(0);

    // The inline script stores data.csrfToken from every response, error or not.
    await expect(button).toHaveAttribute('data-csrf-token', firstJson.csrfToken ?? '');
    await expect(page.locator('#lcp-active-players-export .lcp-export-result')).toContainText('Invalid or expired');
    await expect(button).toBeEnabled();

    const [second] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes('modules.php?name=LeagueControlPanel') && r.request().method() === 'POST',
      ),
      button.click(),
    ]);
    expect(second.status()).toBe(200);
    const secondJson = (await second.json()) as { url?: string };
    expect(secondJson.url).toContain('download=');

    expect(await page.evaluate(() => document.body.dataset.lcpNoReloadMarker)).toBe('1');
  });

  test('export endpoint rejects GET', async ({ page }) => {
    const response = await page.request.get('modules.php?name=LeagueControlPanel&export=active_players');
    expect(response.headers()['content-type'] ?? '').not.toContain('application/json');
  });

  test('export button returns JSON download URL during Free Agency', async ({ page }) => {
    await page.goto('modules.php?name=LeagueControlPanel');
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes('modules.php?name=LeagueControlPanel') && r.request().method() === 'POST',
      ),
      page.locator('#lcp-active-players-export button').click(),
    ]);
    expect(response.status()).toBe(200);
    const json = (await response.json()) as { filename?: string; url?: string };
    expect(typeof json.filename).toBe('string');
    expect(json.url).toContain('download=');
    exportedFilename = json.filename ?? '';

    // Tokens are single-use: a second click only works if the reply's fresh token was stored.
    const button = page.locator('#lcp-active-players-export button');
    await expect(button).toBeEnabled();
    const [second] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes('modules.php?name=LeagueControlPanel') && r.request().method() === 'POST',
      ),
      button.click(),
    ]);
    expect(second.status()).toBe(200);
  });

  test('download endpoint streams CSV for a valid export filename', async ({
    page,
  }) => {
    expect(exportedFilename).not.toBe('');
    const dlResponse = await page.request.get(
      `modules.php?name=LeagueControlPanel&download=${encodeURIComponent(exportedFilename)}`,
    );
    expect(dlResponse.status()).toBe(200);
    expect(dlResponse.headers()['content-type']).toContain('text/csv');
  });

  test('download endpoint returns 404 for a path-traversal filename', async ({
    page,
  }) => {
    const response = await page.goto('modules.php?name=LeagueControlPanel&download=..%2Fetc%2Fpasswd');
    expect(response?.status()).toBe(404);
  });
});

// Generate Season Awards — tests the button visibility and error path.
// The LCP reads phase from the DB directly (not cookie overrides), so
// phase must be set via form submission. CI uses a fresh DB per run;
// local re-runs may need: UPDATE ibl_settings SET setting_value='Free Agency' WHERE setting_key='Current Season Phase';
// Settings rows come from the ibl_settings inserts in ci-seed.sql and are written by the test-state.php upsert endpoint.

test.describe('LeagueControlPanel — Generate Season Awards', () => {
  test.describe.configure({ mode: 'serial' });

  test('generate_awards button visible in Playoffs', async ({ page }) => {
    // Set phase to Playoffs via the LCP form
    await page.goto('modules.php?name=LeagueControlPanel');
    await assertNoPhpErrors(page, 'before phase change');

    const phaseSelect = page.locator('select[name="SeasonPhase"]');
    await phaseSelect.selectOption('Playoffs');
    const phaseButton = page.locator('button[value="set_season_phase"]');
    await Promise.all([
      page.waitForURL(/success=/),
      phaseButton.click(),
    ]);
    await assertNoPhpErrors(page, 'after setting phase to Playoffs');

    await expect(
      page.locator('button[value="generate_awards"]'),
    ).toBeVisible();
  });

  test('generate_awards shows error when Leaders.htm absent', async ({
    page,
  }) => {
    // Explicitly set Playoffs phase (self-sufficient — no reliance on prior test)
    await page.goto('modules.php?name=LeagueControlPanel');
    const phaseSelect = page.locator('select[name="SeasonPhase"]');
    await phaseSelect.selectOption('Playoffs');
    const phaseButton = page.locator('button[value="set_season_phase"]');
    await Promise.all([
      page.waitForURL(/success=/),
      phaseButton.click(),
    ]);
    await assertNoPhpErrors(page, 'before clicking generate awards');

    const generateButton = page.locator('button[value="generate_awards"]');
    await expect(generateButton).toBeVisible();

    await Promise.all([
      page.waitForURL(/error=/),
      generateButton.click(),
    ]);

    await assertNoPhpErrors(page, 'after generate awards click');
    await expect(page.locator('.ibl-alert--error')).toBeVisible();

    const body = await page.locator('body').textContent();
    expect(body).toContain('Leaders.htm');
  });

  test.describe('success press', () => {
    // Highest row ids before the press. The button writes real player names, so
    // cleanup deletes by row id and leaves rows that were already there.
    let snapshot: { awardId: number; gmId: number } | null = null;
    let previousYear: Record<string, string> = {};

    // The button writes to the season in the database. A local copy may sit on
    // another season than the CI seed, and cleanup only covers SEASON_YEAR.
    test.beforeEach(async ({ request }) => {
      const result = await setState(request, {
        'Current Season Ending Year': String(SEASON_YEAR),
      });
      previousYear = result.previous;
    });

    test.afterEach(async ({ request }) => {
      if (snapshot !== null) {
        await deleteAwardsAfter(request, SEASON_YEAR, snapshot.awardId, snapshot.gmId);
      }
      snapshot = null;
      await setLeadersHtm(request, false);
      await setEoyVotes(request, 0);
      await setState(request, { ...previousYear, 'Current Season Phase': 'Free Agency' });
    });

    test('Generate Season Awards succeeds and a second press adds nothing', async ({
      page,
      request,
    }) => {
      await setEoyVotes(request, 21);
      await setLeadersHtm(request, true);
      const before = await getAwards(request, SEASON_YEAR);
      snapshot = {
        awardId: Math.max(0, ...before.awards.map((r) => r.table_id)),
        gmId: Math.max(0, ...before.gm_awards.map((r) => r.table_id)),
      };

      await page.goto('modules.php?name=LeagueControlPanel');
      const phaseSelect = page.locator('select[name="SeasonPhase"]');
      await phaseSelect.selectOption('Playoffs');
      const phaseButton = page.locator('button[value="set_season_phase"]');
      await Promise.all([
        page.waitForURL(/success=/),
        phaseButton.click(),
      ]);

      const generateButton = page.locator('button[value="generate_awards"]');
      const alert = page.locator('.ibl-alert--success');
      // The page is already on a success= URL, so wait for the next document.
      await Promise.all([
        page.waitForEvent('load'),
        generateButton.click(),
      ]);
      await expect(alert).toHaveText(/Season awards generated: [1-9]\d* inserted/);
      await assertNoPhpErrors(page, 'after the first awards press');

      await Promise.all([
        page.waitForEvent('load'),
        generateButton.click(),
      ]);
      await expect(alert).toHaveText(/Season awards generated: 0 inserted/);
      await assertNoPhpErrors(page, 'after the second awards press');
    });

    test('a voted player that Leaders.htm lists without their apostrophe gets one spot per team type', async ({
      page,
      request,
    }) => {
      const player = "E2E O'Leader";
      await setLeadersHtmWithAwardTeams(request);
      const before = await getAwards(request, SEASON_YEAR);
      snapshot = {
        awardId: Math.max(0, ...before.awards.map((r) => r.table_id)),
        gmId: Math.max(0, ...before.gm_awards.map((r) => r.table_id)),
      };
      const teamRows = (rows: AwardRow[]) => rows.filter((r) => /^All-.* Team/.test(r.award));
      expect(teamRows(before.awards)).toEqual([]);

      await setState(request, { 'Current Season Phase': 'Playoffs' });
      await page.goto('modules.php?name=LeagueControlPanel');
      const generateButton = page.locator('button[value="generate_awards"]');
      const alert = page.locator('.ibl-alert--success');
      await Promise.all([page.waitForURL(/success=/), generateButton.click()]);
      await expect(alert).toHaveText(/Season awards generated: [1-9]\d* inserted/);
      await assertNoPhpErrors(page, 'after the first awards press');

      const { awards } = await getAwards(request, SEASON_YEAR);
      expect(awards.filter((r) => r.name === 'E2E OLeader')).toEqual([]);
      expect(
        awards.filter((r) => r.award === 'Defensive Player of the Year (1st)').map((r) => r.name),
      ).toEqual([player]);

      const perTeam: Record<string, number> = {};
      for (const row of teamRows(awards)) {
        perTeam[row.award] = (perTeam[row.award] ?? 0) + 1;
      }
      expect(perTeam).toEqual({
        'All-League First Team': 5,
        'All-League Second Team': 5,
        'All-League Third Team': 5,
        'All-Defensive Team (1st)': 5,
        'All-Defensive Team (2nd)': 5,
        'All-Defensive Team (3rd)': 5,
        'All-Rookie Team (1st)': 5,
        'All-Rookie Team (2nd)': 5,
        'All-Rookie Team (3rd)': 5,
      });
      for (const type of ['All-League', 'All-Defensive', 'All-Rookie']) {
        const spots = teamRows(awards).filter(
          (r) => r.award.startsWith(type) && r.name === player,
        );
        expect(spots, `${type} spots`).toHaveLength(1);
      }

      await Promise.all([page.waitForEvent('load'), generateButton.click()]);
      await expect(alert).toHaveText(/Season awards generated: 0 inserted/);
      await assertNoPhpErrors(page, 'after the second awards press');
      expect((await getAwards(request, SEASON_YEAR)).awards).toEqual(awards);
    });

    test('a rerun deletes the misspelled rows of a player saved under both spellings', async ({
      page,
      request,
    }) => {
      const player = "E2E O'Leader";
      const misspelled = 'E2E OLeader';
      const before = await getAwards(request, SEASON_YEAR);
      snapshot = {
        awardId: Math.max(0, ...before.awards.map((r) => r.table_id)),
        gmId: Math.max(0, ...before.gm_awards.map((r) => r.table_id)),
      };
      // Real MVP ballots in a local copy can fill every All-League spot, so check the rookie teams.
      const spots = (rows: AwardRow[], name: string) =>
        rows.filter((r) => r.name === name && r.award.startsWith('All-Rookie ')).map((r) => r.award);

      // An earlier press saved both spellings, before the name matching.
      await setLeadersHtmWithAwardTeams(request, SEASON_YEAR);
      const old = (await getAwards(request, SEASON_YEAR)).awards;
      expect(spots(old, player)).toHaveLength(1);
      expect(spots(old, misspelled)).toHaveLength(1);
      expect(spots(old, misspelled)).not.toEqual(spots(old, player));

      await setState(request, { 'Current Season Phase': 'Playoffs' });
      await page.goto('modules.php?name=LeagueControlPanel');
      const generateButton = page.locator('button[value="generate_awards"]');
      const alert = page.locator('.ibl-alert--success');

      await Promise.all([page.waitForURL(/success=/), generateButton.click()]);
      await expect(alert).toHaveText(/Season awards generated: [1-9]\d* inserted/);
      await assertNoPhpErrors(page, 'after the rerun');
      const { awards } = await getAwards(request, SEASON_YEAR);
      expect(awards.filter((r) => r.name === misspelled)).toEqual([]);
      expect(spots(awards, player)).toEqual(spots(old, player));
    });
  });

  test('generate_awards button absent in Regular Season', async ({
    page,
  }) => {
    // Set phase to Regular Season
    await page.goto('modules.php?name=LeagueControlPanel');
    const phaseSelect = page.locator('select[name="SeasonPhase"]');
    await phaseSelect.selectOption('Regular Season');
    const phaseButton = page.locator('button[value="set_season_phase"]');
    await Promise.all([
      page.waitForURL(/success=/),
      phaseButton.click(),
    ]);

    await expect(
      page.locator('button[value="generate_awards"]'),
    ).toHaveCount(0);

    // Restore phase to Free Agency (CI seed default)
    await page.goto('modules.php?name=LeagueControlPanel');
    const restoreSelect = page.locator('select[name="SeasonPhase"]');
    await restoreSelect.selectOption('Free Agency');
    const restoreButton = page.locator('button[value="set_season_phase"]');
    await Promise.all([
      page.waitForURL(/success=/),
      restoreButton.click(),
    ]);
  });
});
