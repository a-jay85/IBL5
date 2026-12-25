import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { resetDraftPick } from '../helpers/cleanup';
import { withPhases } from '../fixtures/phase';

// Draft flow — authenticated tests with state control.
// Serial: describe blocks share ibl_settings state and must not run in parallel.
test.describe.configure({ mode: 'serial' });

test.describe('Draft board: renders', () => {
  withPhases(['Draft'], () => {
    test.beforeEach(async ({ page }) => {
      await page.goto('modules.php?name=Draft');
    });

  test('draft board loads with player table', async ({ page }) => {
    // Draft table should be visible with sortable class
    const table = page.locator('table.draft-table');
    await expect(table).toBeVisible();
  });

  test('draft class table has expected columns', async ({ page }) => {
    const table = page.locator('table.draft-table');
    await expect(table).toBeVisible();

    // Key columns: Name, Pos, Age
    const headers = table.locator('thead th');
    const headerTexts = await headers.allTextContents();
    const joined = headerTexts.join(' ');
    expect(joined).toContain('Name');
    expect(joined).toContain('Pos');
    expect(joined).toContain('Age');
  });

  test('current pick indicator shows team on the clock', async ({ page }) => {
    // The draft page should show which team is picking.
    // ci-seed pick 1 = 'Metros'; wtdb pick 1 = 'Aces' — disagree per §1.2 rule 3.
    // Using structural invariant: on-clock indicator names one of the known teams.
    const board = page.locator('#site-content').first();
    const allTeamNames = [
      'Free Agents', 'Celtics', 'Heat', 'Knicks', 'Nets', 'Magic', 'Bucks', 'Bulls',
      'Pelicans', 'Hawks', 'Sting', 'Pacers', 'Raptors', 'Jazz', 'Timberwolves', 'Nuggets',
      'Aces', 'Rockets', 'Trailblazers', 'Clippers', 'Grizzlies', 'Lakers', 'Braves',
      'Suns', 'Warriors', 'Pistons', 'Kings', 'Bullets', 'Mavericks', 'Metros',
      'Rookies', 'Sophomores',
    ];
    await expect(board).toBeVisible();
    // The draft form encodes the picking team in a hidden input — no visible "on the clock" text.
    const teamInput = board.locator('input[name="teamname"]');
    await expect(teamInput).toHaveCount(1);
    const teamValue = (await teamInput.getAttribute('value')) ?? '';
    expect(allTeamNames.includes(teamValue.trim()), `teamname "${teamValue}" not in known teams`).toBe(true);
    // Round is also encoded — confirms draft form rendered, not an empty shell.
    await expect(board.locator('input[name="draft_round"]')).toHaveCount(1);
  });

  test('undrafted players listed with radio buttons', async ({ page }) => {
    // CI seed: Metros own pick 1, so radio buttons render.
    const radios = page.locator('input[type="radio"][name="player"]');
    await expect(radios.first()).toBeVisible();
  });

  test('drafted players have drafted class', async ({ page }) => {
    // Already Drafted PG and PF should have .drafted class
    const draftedRows = page.locator('tr.drafted');
    await expect.poll(() => draftedRows.count()).toBeGreaterThanOrEqual(2);
  });

  test('submit button visible when user owns current pick', async ({
    page,
  }) => {
    // CI seed: Metros own pick 1.
    const submitBtn = page.locator('form[name="draft_form"] button[type="submit"]').filter({
      hasText: /draft player/i,
    });
    await expect(submitBtn.first()).toBeVisible();
  });

  test('submit button is fixed to bottom of viewport', async ({ page }) => {
    const container = page.locator('.draft-submit-container');
    await expect(container).toBeVisible();
    await expect(container).toHaveCSS('position', 'fixed');
  });

  test('submit button remains visible after scrolling', async ({ page }) => {
    const submitBtn = page.locator('.draft-submit-container .ibl-btn');
    await expect(submitBtn).toBeVisible();

    // Scroll to the bottom of the draft table
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));

    await expect(submitBtn).toBeVisible();
    await expect(submitBtn).toBeInViewport();
  });

  test('no PHP errors on draft board', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Draft board');
  });
  }, { extraState: { 'Show Draft Link': 'On' } });
});

test.describe('Draft selection: submission', () => {
  withPhases(['Draft'], () => {
  // Class row id the success press drafts. Null until that test reads it.
  let pickedClassId: string | null = null;

  test.afterAll(async ({ request }) => {
    if (pickedClassId !== null) {
      await resetDraftPick(request, 1, 1, 2026, pickedClassId);
    }
    await request.delete('test-state.php?action=draft-prospect-remove');
  });

  test('stale prospect id is rejected without a pick', async ({ page }) => {
    await page.goto('modules.php?name=Draft');

    const firstRadio = page.locator('input[type="radio"][name="player"]').first();
    await expect(firstRadio).toBeVisible();
    const playerName = (
      await firstRadio.locator('xpath=ancestor::tr[1]').locator('td.sticky-col-2').innerText()
    ).trim();
    expect(playerName).not.toBe('');

    // Simulate a page left open across a class re-import: the id it posts is gone.
    await firstRadio.evaluate((el) => {
      (el as HTMLInputElement).value = '999999999';
    });
    await firstRadio.check();
    await page
      .locator('form[name="draft_form"] button[type="submit"]')
      .filter({ hasText: /draft player/i })
      .first()
      .click();

    await expect(page.locator('body')).toContainText('That prospect is no longer in the draft class', {
      timeout: 10000,
    });

    await page.goto('modules.php?name=Draft');
    await expect(page.locator('table.draft-table')).toBeVisible();
    await expect(page.locator('tr.drafted').filter({ hasText: playerName })).toHaveCount(0);
  });

  test('successful draft selection', async ({ page, request }) => {
    // A 32-character name ending in a two-byte letter: the longest the column holds.
    const planted = await request.delete(
      'test-state.php?action=draft-prospect-plant',
    );
    expect(planted.ok(), await planted.text()).toBe(true);
    const playerName = ((await planted.json()) as { name: string }).name;

    await page.goto('modules.php?name=Draft');

    // CI seed: Metros own pick 1
    const radio = page
      .locator('input[type="radio"][name="player"]')
      .and(page.getByLabel(playerName, { exact: true }));
    await expect(radio).toBeVisible();
    const prospectId = await radio.getAttribute('value');
    expect(prospectId, 'Radio must carry the draft class row id').toMatch(/^[1-9]\d*$/);
    pickedClassId = prospectId;
    await radio.check();

    // Submit the form — HTMX hx-boost intercepts the POST so waitForNavigation
    // doesn't reliably capture the op=select navigation. Just click and wait
    // for the success message to appear in the swapped body.
    const submitBtn = page.locator('form[name="draft_form"] button[type="submit"]').filter({
      hasText: /draft player/i,
    });
    await submitBtn.first().click();

    const escapedName = playerName.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    await expect(page.locator('body')).toContainText(
      new RegExp(`select\\s*\\*\\*${escapedName}!\\*\\*`),
      { timeout: 10000 },
    );
    await expect(page.locator('.draft-error')).toHaveCount(0);

    // The announcement only echoes the form, so read the saved player row.
    const saved = await request.get('test-state.php?action=draft-prospect-read');
    expect(saved.ok(), await saved.text()).toBe(true);
    expect(((await saved.json()) as { names: string[] }).names).toEqual([
      playerName,
    ]);

    // The saved class row must show as drafted on a fresh load.
    await page.goto('modules.php?name=Draft');
    await expect(page.locator('tr.drafted').filter({ hasText: playerName })).toHaveCount(1);
  });

  test('validation: no player selected', async ({ page }) => {
    await page.goto('modules.php?name=Draft');

    // Submit without selecting a player — CI seed: Metros own pick 1
    const form = page.locator('form[name="draft_form"]');
    await expect(form).toBeVisible();

    // Submit via JS to bypass client-side validation; web-first assertion
    // waits through the navigation so page.content() race is eliminated.
    await page.evaluate(() => {
      const f = document.querySelector(
        'form[name="draft_form"]',
      ) as HTMLFormElement;
      if (f) f.submit();
    });
    await expect(page.locator('body')).toContainText(
      /didn.t select|select a player|oops/i,
      { timeout: 10000 },
    );
  });
  }, { extraState: { 'Show Draft Link': 'On' } });
});

test.describe('Draft: phase gating', () => {
  // Note: Admin users bypass ModuleAccessControl, so the "hidden" test
  // only verifies that the Show Draft Link override still shows the table.

  withPhases(['Free Agency'], () => {
    test('draft accessible via Show Draft Link override', async ({
      page,
    }) => {
      await page.goto('modules.php?name=Draft');

      // Draft table should load even outside Draft phase
      const table = page.locator('table.draft-table');
      await expect(table).toBeVisible();
    });
  }, { extraState: { 'Show Draft Link': 'On' } });
});
