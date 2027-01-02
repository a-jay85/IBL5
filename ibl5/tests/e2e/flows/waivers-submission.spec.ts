import type { APIRequestContext } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { submitFormAndAssertEffect } from '../helpers/submit-form';
import { resetWaiverPlayer } from '../helpers/cleanup';
import { getSavedRows } from '../helpers/test-state';

// Waivers submission flow — tests that actually submit waiver moves.
// Serial: add/waive mutate roster state. Runs in the `mutators` project
// (playwright.config.ts), because other specs read the players changed here.
test.describe.configure({ mode: 'serial' });

// Seeded players this file changes, named by pid. Picking "the first option" would
// change whichever player the add list happens to show first.
const FREE_AGENT_PID = '11'; // FA Center: no team, no contract
const WAIVE_TARGET_PID = '200000031'; // Waive Target: on the Metros

const OFFSEASON_STATE = {
  'Current Season Phase': 'Free Agency',
  'Allow Waiver Moves': 'Yes',
  'Current Season Ending Year': '2026',
};

// Every test starts and ends on the seed rows, also when a test fails.
async function resetWaiverPlayers(request: APIRequestContext): Promise<void> {
  await resetWaiverPlayer(request, Number(FREE_AGENT_PID));
  await resetWaiverPlayer(request, Number(WAIVE_TARGET_PID));
}

test.beforeAll(async ({ request }) => {
  await resetWaiverPlayers(request);
});

test.afterEach(async ({ request }) => {
  await resetWaiverPlayers(request);
});

// ============================================================
// Add player from waivers
// ============================================================

test.describe('Waivers: add player', () => {
  test('add form renders with free agent options', async ({
    appState,
    page,
  }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers');

    await expect(page.locator('form[name="Waiver_Move"]')).toBeVisible();
    const playerSelect = page.locator('select[name="Player_ID"]');
    await expect(playerSelect).toBeVisible();

    // Excludes the empty-value placeholder, so only real free agents count
    const playerOptions = playerSelect.locator('option[value]:not([value=""])');
    await expect.poll(() => playerOptions.count()).toBeGreaterThan(0);
  });

  test('submit add: sign free agent', async ({ appState, page, request }) => {
    await appState(OFFSEASON_STATE);
    const savedTeam = async (): Promise<number[]> =>
      (await getSavedRows(request, 'player', { pid: FREE_AGENT_PID })).map((row) =>
        Number(row.teamid),
      );
    expect(await savedTeam(), 'the free agent has no team before the press').toEqual([0]);
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();

    const actionInput = form.locator('input[name="Action"]');
    expect(await actionInput.inputValue(), 'Waivers must default to add form').toBe('add');

    const playerSelect = form.locator('select[name="Player_ID"]');
    const playerOption = playerSelect.locator(`option[value="${FREE_AGENT_PID}"]`);
    await expect(playerOption).toBeAttached({ timeout: 5000 });
    const optionLabel = (await playerOption.textContent())?.trim() ?? '';
    expect(optionLabel, 'Expected player option to carry a display label').toBeTruthy();
    await playerSelect.selectOption(FREE_AGENT_PID);

    const responsePromise = page.waitForResponse(
      resp => resp.url().includes('modules.php') && resp.request().method() === 'POST',
    );

    // Strip onclick handler — it disables button + calls form.submit() which
    // races with Playwright's navigation tracking
    const submitBtn = form.locator('button[type="submit"]').first();
    await submitBtn.evaluate(btn => (btn as HTMLElement).removeAttribute('onclick'));

    const playerNameOnly = optionLabel.replace(/\s+\d.*$/, '').trim();

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await submitBtn.click();
        const response = await responsePromise;
        const postStatus = response.status();
        const postBody = await response.text().catch(() => '');
        await expect(page).toHaveURL(/result=player_added/, { timeout: 15000 });
        const url = page.url();
        const bodySnippet = postBody.substring(0, 500).replace(/\s+/g, ' ').trim();
        expect(url, `POST status=${postStatus} body=${bodySnippet}`).toContain('result=player_added');
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await assertNoPhpErrors(page, 'after waiver add');
      },
      readBack: async () => {
        expect(await savedTeam()).toEqual([1]);
        await page.goto('modules.php?name=Team&op=team&teamid=1');
        await expect(page.locator('body')).toContainText(playerNameOnly, { timeout: 5000 });
      },
    });
  });

});

// ============================================================
// Offseason add (Draft / Free Agency): no rostered players (backlog#2240)
// ============================================================

const ROSTERED_EXPIRING_PID = '200000033';

test.describe('Waivers: offseason add player', () => {
  test('submit offseason add: claim waived player', async ({ appState, page }) => {
    await appState(OFFSEASON_STATE);

    await page.goto('modules.php?name=Waivers&action=waive');
    const waiveToken = await page
      .locator('form[name="Waiver_Move"] input[name="_csrf_token"]')
      .inputValue();
    const waiveResponse = await page.request.post('modules.php?name=Waivers', {
      form: { Action: 'waive', Player_ID: WAIVE_TARGET_PID, Team_Name: 'Metros', _csrf_token: waiveToken },
      maxRedirects: 0,
    });
    expect(waiveResponse.headers()['location'] ?? '', 'setup waive must succeed').toContain(
      'result=player_dropped',
    );

    await page.goto('modules.php?name=Waivers');
    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form.locator('input[name="Action"]')).toHaveValue('add');
    await form.locator('select[name="Player_ID"]').selectOption(WAIVE_TARGET_PID);

    const responsePromise = page.waitForResponse(
      resp => resp.url().includes('modules.php') && resp.request().method() === 'POST',
    );

    // Strip onclick handler — it disables button + calls form.submit() which
    // races with Playwright's navigation tracking
    const submitBtn = form.locator('button[type="submit"]').first();
    await submitBtn.evaluate(btn => (btn as HTMLElement).removeAttribute('onclick'));

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await submitBtn.click();
        const response = await responsePromise;
        const postStatus = response.status();
        const postBody = await response.text().catch(() => '');
        await expect(page).toHaveURL(/result=player_added/, { timeout: 15000 });
        const url = page.url();
        const bodySnippet = postBody.substring(0, 500).replace(/\s+/g, ' ').trim();
        expect(url, `POST status=${postStatus} body=${bodySnippet}`).toContain('result=player_added');
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await assertNoPhpErrors(page, 'after offseason waiver add');
      },
      readBack: async () => {
        // Back on the active roster, so the waive form lists him again.
        await page.goto('modules.php?name=Waivers&action=waive');
        await expect(
          page.locator(`select[name="Player_ID"] option[value="${WAIVE_TARGET_PID}"]`),
        ).toHaveCount(1);
      },
    });
  });

  test('offseason add refuses a rostered player whose contract is ending', async ({
    appState,
    page,
  }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();
    const select = form.locator('select[name="Player_ID"]');
    // A non-empty list first, so an empty list cannot pass the absence check.
    await expect.poll(() => select.locator('option[value]:not([value=""])').count()).toBeGreaterThan(0);
    await expect(select.locator(`option[value="${ROSTERED_EXPIRING_PID}"]`)).toHaveCount(0);

    const csrfToken = await form.locator('input[name="_csrf_token"]').inputValue();
    const response = await page.request.post('modules.php?name=Waivers', {
      form: { Action: 'add', Player_ID: ROSTERED_EXPIRING_PID, Team_Name: 'Metros', _csrf_token: csrfToken },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `rostered player must not be signed; got ${location}`).not.toContain('result=player_added');
    expect(location, `expected the not-signable refusal; got ${location}`).toContain('error=That%20player%20is%20not%20available%20to%20sign.');
  });
});

// ============================================================
// Waive (drop) player
// ============================================================

test.describe('Waivers: waive player', () => {
  test('submit waive: drop player to waivers', async ({ appState, page }) => {
    await appState({
      'Current Season Phase': 'Free Agency',
      'Allow Waiver Moves': 'Yes',
      'Current Season Ending Year': '2026',
    });
    await page.goto('modules.php?name=Waivers&action=waive');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();

    const playerSelect = form.locator('select[name="Player_ID"]');
    await playerSelect.selectOption(WAIVE_TARGET_PID);

    const responsePromise = page.waitForResponse(
      resp => resp.url().includes('modules.php') && resp.request().method() === 'POST',
    );

    // Strip onclick handler — it disables button + calls form.submit() which
    // races with Playwright's navigation tracking
    const submitBtn = form.locator('button[type="submit"]').first();
    await submitBtn.evaluate(btn => (btn as HTMLElement).removeAttribute('onclick'));

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await submitBtn.click();
        const response = await responsePromise;
        const postStatus = response.status();
        const postBody = await response.text().catch(() => '');
        await expect(page).toHaveURL(/result=player_dropped/, { timeout: 15000 });
        const url = page.url();
        const bodySnippet = postBody.substring(0, 500).replace(/\s+/g, ' ').trim();
        expect(url, `POST status=${postStatus} body=${bodySnippet}`).toContain('result=player_dropped');
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await expect(page.locator('.ibl-alert--success')).toContainText(
          'Player successfully dropped to waivers.',
        );
        await assertNoPhpErrors(page, 'after waiver drop');
      },
      readBack: async () => {
        // dropPlayerToWaivers sets ordinal=1000; getHealthyAndInjuredPlayersOrderedByName
        // filters to ordinal <= JsbConstants::WAIVERS_ORDINAL, so a waived player disappears
        // from the waive-form select. This proves the drop persisted.
        await page.goto('modules.php?name=Waivers&action=waive');
        await expect(
          page.locator(`select[name="Player_ID"] option[value="${WAIVE_TARGET_PID}"]`),
        ).toHaveCount(0);
      },
    });
  });

  test('submit waive rejection: invalid player returns error', async ({
    appState,
    page,
  }) => {
    await appState({
      'Current Season Phase': 'Free Agency',
      'Allow Waiver Moves': 'Yes',
      'Current Season Ending Year': '2026',
    });

    // Read the CSRF token from the rendered waive form
    await page.goto('modules.php?name=Waivers&action=waive');
    const csrfToken = await page
      .locator('form[name="Waiver_Move"] input[name="_csrf_token"]')
      .inputValue();

    // page.request shares the PHPSESSID with the page context, so the CSRF token obtained
    // above is valid for this POST.
    const response = await page.request.post('/ibl5/modules.php?name=Waivers', {
      form: {
        Action: 'waive',
        Player_ID: '999999',
        _csrf_token: csrfToken,
      },
      maxRedirects: 0,
    });

    const location = response.headers()['location'] ?? '';
    expect(location, 'Expected error redirect').toContain('error=');
    expect(location, 'Expected action=waive in redirect').toContain('action=waive');

    await page.goto(location);
    await expect(page.locator('.ibl-alert--error')).toBeVisible();
  });
});

// ============================================================
// IDOR (D-08): acting team bound to session, not POST Team_Name
// ============================================================
//
// The waiver add path assigns the picked free agent to getTeamByName(Team_Name),
// so a tampered hidden Team_Name is the observable IDOR: unfixed, a logged-in user
// can sign a free agent onto ANY team. (The waive/drop path now refuses a player who
// is not on the session team's waive list; this block exercises the add path.)
//
// This lives in this serial waiver-mutation owner file (not a standalone security/
// spec) to avoid a fullyParallel cross-worker race on shared roster state. The forged
// POST is a legitimate add (the server recounts the roster from ibl_plr, so no roster
// slot fields are posted) and tampers ONLY Team_Name.
test.describe('Waivers: IDOR — add binds to session team', () => {
  test('add with tampered Team_Name signs to the session team (Metros), not the victim (Stars)', async ({
    appState,
    page,
  }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();

    const playerOption = form.locator(`select[name="Player_ID"] option[value="${FREE_AGENT_PID}"]`);
    await expect(playerOption).toBeAttached({ timeout: 5000 });
    const optionLabel = (await playerOption.textContent())?.trim() ?? '';
    const playerNameOnly = optionLabel.replace(/\s+\d.*$/, '').trim();
    expect(playerNameOnly, 'expected a player display label').toBeTruthy();

    // Post the legitimate add payload, then tamper Team_Name. Roster counts are recomputed server-side (backlog#1538).
    const csrfToken = await form.locator('input[name="_csrf_token"]').inputValue();
    expect(csrfToken).toBeTruthy();

    const response = await page.request.post('modules.php?name=Waivers', {
      form: {
        Action: 'add',
        Player_ID: FREE_AGENT_PID,
        Team_Name: 'Stars', // tampered — server must ignore and use the session team
        _csrf_token: csrfToken,
      },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `add should succeed on the session team; got ${location}`).toContain('result=player_added');

    // The free agent lands on Metros (session team, teamid=1), NOT Stars (teamid=2).
    // (Unfixed: getTeamByName('Stars') signs the player to Stars and the Metros assertion fails.)
    await page.goto('modules.php?name=Team&op=team&teamid=1');
    await expect(page.locator('body'), 'player must join the session team (Metros)').toContainText(
      playerNameOnly,
      { timeout: 5000 },
    );
    await page.goto('modules.php?name=Team&op=team&teamid=2');
    await expect(page.locator('body'), 'victim team (Stars) must be untouched').not.toContainText(
      playerNameOnly,
    );
  });
});

// ============================================================
// Server-side roster recount (backlog#1538)
// ============================================================
//
// The roster-slot counts are recomputed from ibl_plr on the server. A client that
// posts any rosterslots/healthyrosterslots values must not change the outcome, and the
// form no longer ships those fields.
test.describe('Waivers: server-side roster recount (backlog#1538)', () => {
  test('add succeeds when the client posts rosterslots=0 and healthyrosterslots=0', async ({
    appState,
    page,
  }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();

    const playerOption = form.locator(`select[name="Player_ID"] option[value="${FREE_AGENT_PID}"]`);
    await expect(playerOption).toBeAttached({ timeout: 5000 });
    const optionLabel = (await playerOption.textContent())?.trim() ?? '';
    const playerNameOnly = optionLabel.replace(/\s+\d.*$/, '').trim();
    expect(playerNameOnly, 'expected a player display label').toBeTruthy();

    const csrfToken = await form.locator('input[name="_csrf_token"]').inputValue();
    expect(csrfToken).toBeTruthy();

    const response = await page.request.post('modules.php?name=Waivers', {
      form: {
        Action: 'add',
        Player_ID: FREE_AGENT_PID,
        Team_Name: 'Metros',
        rosterslots: '0', // tampered: would fail validateAdd (< 1 open) if trusted
        healthyrosterslots: '0', // tampered: would trip the hard-cap branch if trusted
        _csrf_token: csrfToken,
      },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `server must recount from ibl_plr; got ${location}`).toContain('result=player_added');

    await page.goto('modules.php?name=Team&op=team&teamid=1');
    await expect(page.locator('body'), 'player must join the session team (Metros)').toContainText(
      playerNameOnly,
      { timeout: 5000 },
    );
  });

  test('drop succeeds when the client posts rosterslots=14', async ({ appState, page }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers&action=waive');

    const csrfToken = await page
      .locator('form[name="Waiver_Move"] input[name="_csrf_token"]')
      .inputValue();
    expect(csrfToken).toBeTruthy();

    const response = await page.request.post('/ibl5/modules.php?name=Waivers', {
      form: {
        Action: 'waive',
        Player_ID: WAIVE_TARGET_PID,
        Team_Name: 'Metros',
        rosterslots: '14', // tampered: validateDrop rejects > 2 open slots if trusted
        healthyrosterslots: '14',
        _csrf_token: csrfToken,
      },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `drop must ignore posted rosterslots; got ${location}`).toContain('result=player_dropped');

    // A waived player (ordinal=1000) disappears from the waive-form select.
    await page.goto('modules.php?name=Waivers&action=waive');
    await expect(
      page.locator(`select[name="Player_ID"] option[value="${WAIVE_TARGET_PID}"]`),
    ).toHaveCount(0);
  });

  test('waiver form carries no roster-slot hidden inputs and still shows the counts header', async ({
    appState,
    page,
  }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();
    await expect(form.locator('input[name="rosterslots"]')).toHaveCount(0);
    await expect(form.locator('input[name="healthyrosterslots"]')).toHaveCount(0);
    await expect(page.locator('h2.ibl-card__title')).toHaveText(
      /\d+ OPEN SPOTS \/ \d+ HEALTHY SPOTS/,
    );
    await assertNoPhpErrors(page);
  });

  test('add without a CSRF token is refused and the player is not added', async ({
    appState,
    page,
  }) => {
    await appState(OFFSEASON_STATE);
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();

    const playerOption = form.locator(`select[name="Player_ID"] option[value="${FREE_AGENT_PID}"]`);
    await expect(playerOption).toBeAttached({ timeout: 5000 });
    const optionLabel = (await playerOption.textContent())?.trim() ?? '';
    const playerNameOnly = optionLabel.replace(/\s+\d.*$/, '').trim();
    expect(playerNameOnly, 'expected a player display label').toBeTruthy();

    const response = await page.request.post('modules.php?name=Waivers', {
      form: { Action: 'add', Player_ID: FREE_AGENT_PID, Team_Name: 'Metros' },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `missing CSRF token must be refused; got ${location}`).toContain('error=');
    expect(location).not.toContain('result=player_added');

    // A waived player keeps teamid=1 (ordinal 1000), so the Team page cannot prove absence.
    // The waive form lists only active Metros players (ordinal <= JsbConstants::WAIVERS_ORDINAL): a landed add would
    // make the picked player appear there.
    await page.goto('modules.php?name=Waivers&action=waive');
    await expect(
      page.locator(`form[name="Waiver_Move"] select[name="Player_ID"] option[value="${FREE_AGENT_PID}"]`),
      'refused add must not put the player on the active Metros roster',
    ).toHaveCount(0);
  });
});

// ============================================================
// Closed state
// ============================================================

test.describe('Waivers: closed state', () => {
  test('no form elements when moves disabled', async ({
    appState,
    page,
  }) => {
    // Phase must be Free Agency or Preseason for the toggle to matter —
    // during HEAT/Regular Season/Playoffs, waivers are always open.
    await appState({ 'Current Season Phase': 'Free Agency', 'Allow Waiver Moves': 'No' });
    await page.goto('modules.php?name=Waivers');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toHaveCount(0);
  });

  test('no PHP errors on closed waivers page', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Allow Waiver Moves': 'No' });
    await page.goto('modules.php?name=Waivers');

    await assertNoPhpErrors(page, 'on Waivers page (closed)');
  });
});

// ============================================================
// Waive form and result banner
// ============================================================

test.describe('Waivers: waive form and result banner', () => {
  test('waive form has Action=waive hidden field', async ({
    appState,
    page,
  }) => {
    await appState({ 'Allow Waiver Moves': 'Yes' });
    await page.goto('modules.php?name=Waivers&action=waive');

    const form = page.locator('form[name="Waiver_Move"]');
    await expect(form).toBeVisible();

    const actionInput = form.locator('input[name="Action"]');
    await expect(actionInput).toHaveValue('waive');
  });
});

// ============================================================
// backlog#2671: waiver moves are refused in Olympics context
// ============================================================
//
// The E2E user is an admin, so modules.php lets the POST through even though Waivers
// is off for the Olympics. The service refuses it before any lock, read or write.
test.describe('Waivers: Olympics context refusal', () => {
  test('olympics context: waive and add are refused and the IBL roster is unchanged', async ({
    appState,
    page,
  }) => {
    await appState({
      'Current Season Phase': 'Free Agency',
      'Allow Waiver Moves': 'Yes',
      'Current Season Ending Year': '2026',
    });
    const refusal = 'Waiver moves are not available in the Olympics.';
    let rosterPlayerID = '';

    for (const action of ['waive', 'add']) {
      // CSRF tokens are single-use, so each POST takes its own from a page loaded in IBL context.
      await page.goto(`modules.php?name=Waivers&action=${action}`);
      const form = page.locator('form[name="Waiver_Move"]');
      const playerOption = form.locator('select[name="Player_ID"] option[value]:not([value=""])').first();
      await expect(playerOption).toBeAttached();
      const playerID = (await playerOption.getAttribute('value')) ?? '';
      expect(playerID, `expected a player option on the ${action} form`).toBeTruthy();
      if (action === 'waive') {
        rosterPlayerID = playerID;
      }
      const csrfToken = await form.locator('input[name="_csrf_token"]').inputValue();

      await page.context().addCookies([{ name: 'ibl_league', value: 'olympics', url: page.url() }]);
      const response = await page.request.post('modules.php?name=Waivers', {
        form: { Action: action, Player_ID: playerID, _csrf_token: csrfToken },
        maxRedirects: 0,
      });
      const rawLocation = response.headers()['location'] ?? '';
      expect(
        decodeURIComponent(rawLocation),
        `${action} must be refused in Olympics context`,
      ).toContain(refusal);

      // backlog#2689: the redirected page must show the refusal. A direct visit, with no
      // error or a made-up error in the URL, must show the same page.
      const direct = `modules.php?name=Waivers&action=${action}`;
      for (const url of [rawLocation, direct, `${direct}&error=not-the-refusal`]) {
        const landing = await page.goto(url);
        expect(landing?.status(), `${url} must load in Olympics context`).toBe(200);
        await expect(page.locator('.waivers-page .ibl-alert--error')).toHaveText(refusal);
        await expect(page.locator('form[name="Waiver_Move"]')).toHaveCount(0);
      }
      await page.context().clearCookies({ name: 'ibl_league' });
    }

    await page.goto('modules.php?name=Waivers&action=waive');
    await expect(
      page.locator(`select[name="Player_ID"] option[value="${rosterPlayerID}"]`),
    ).toHaveCount(1);
  });

  test('waive POST without a CSRF token is rejected', async ({ appState, page }) => {
    await appState({
      'Current Season Phase': 'Free Agency',
      'Allow Waiver Moves': 'Yes',
      'Current Season Ending Year': '2026',
    });
    await page.goto('modules.php?name=Waivers&action=waive');
    const playerOption = page
      .locator('form[name="Waiver_Move"] select[name="Player_ID"] option[value]:not([value=""])')
      .first();
    await expect(playerOption).toBeAttached();
    const playerID = (await playerOption.getAttribute('value')) ?? '';
    expect(playerID, 'expected a player option on the waive form').toBeTruthy();

    const response = await page.request.post('modules.php?name=Waivers', {
      form: { Action: 'waive', Player_ID: playerID },
      maxRedirects: 0,
    });

    const location = decodeURIComponent(response.headers()['location'] ?? '');
    expect(location).toContain('Invalid or expired form submission.');
  });
});
