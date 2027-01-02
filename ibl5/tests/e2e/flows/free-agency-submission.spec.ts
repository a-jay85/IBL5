import type { Page } from '@playwright/test';
import type { APIRequestContext } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { submitFormAndAssertEffect } from '../helpers/submit-form';
import { assertNoPhpErrors, detectPhpError } from '../helpers/php-errors';
import { offerForm } from '../helpers/free-agency';
import { resetFaSignings } from '../helpers/cleanup';
import { getSavedRows, type SavedRow } from '../helpers/test-state';

// Free Agency submission tests — create, amend, delete offers + quick offer buttons
// + admin clear_offers (block.php).
//
// Serial AND single-file by design: every block here mutates the GLOBAL
// ibl_fa_offers table (pid=11/12 offers, plus the table-wide clear_offers /
// reset-fa-offers). Under Playwright's fullyParallel sharding, two *separate*
// files that both mutate this table run in different workers concurrently, and a
// table-wide wipe (count→0) races against another file's in-flight offer,
// deleting it mid-readback. That is exactly the master CI shard-2 failure the
// PR #884 file-set change exposed: adding spec files reshuffled the shards and
// co-located free-agency-admin-clear-offers.spec.ts with this file.
//
// Fix: this file is the SOLE owner of ibl_fa_offers global mutation. The admin
// clear_offers tests were merged in (and their old file deleted). No other spec
// may reset/clear/submit offers — see bin/check-e2e-fa-offers-owner.
test.describe.configure({ mode: 'serial' });

test.beforeAll(async ({ request }) => {
  await request.delete('test-state.php?action=clear-fa-offers');
});

test.afterAll(async ({ request }) => {
  await request.delete('test-state.php?action=reset-fa-offers');
});

// The `offerForm` locator helper is shared via helpers/free-agency.ts.

async function switchToOlympics(page: Page): Promise<void> {
  await page.context().addCookies([
    { name: 'ibl_league', value: 'olympics', domain: new URL(page.url()).hostname, path: '/' },
  ]);
}

async function switchToIbl(page: Page): Promise<void> {
  await page.context().clearCookies({ name: 'ibl_league' });
}

test.describe('Free Agency -- submit and manage offers', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ appState }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
  });

  test('submit valid 1-year custom offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const form = offerForm(page);
    const year1 = form.locator('input[name="offeryear1"]');
    await expect(year1).toBeVisible();
    await expect(year1, 'no offer is saved before the press').not.toHaveValue('200');
    await expect(page.getByRole('button', { name: /Delete This Offer/i })).toHaveCount(0);
    await year1.fill('200');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
        await page.waitForURL(/result=offer_success/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
        const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
        await expect(deleteBtn).toBeVisible();
        await expect(offerForm(page).locator('input[name="offeryear1"]')).toHaveValue('200');
      },
    });
  });

  test('amend existing offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const form = offerForm(page);
    // Previous offer should pre-fill year 1
    const yr1Input = form.locator('input[name="offeryear1"]');
    const currentValue = await yr1Input.inputValue();
    expect(currentValue).toBe('200');
    // Change offer amount and verify DB persistence
    await yr1Input.fill('250');
    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
        await page.waitForURL(/result=offer_success/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
        const readForm = offerForm(page);
        await expect(readForm.locator('input[name="offeryear1"]')).toHaveValue('250');
      },
    });
  });

  test('delete existing offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
    await expect(deleteBtn).toBeVisible();
    await deleteBtn.click();
    await page.waitForURL(/result=deleted/);
    await expect(page.locator('.ibl-alert--info')).toBeVisible();
  });

  test('submit valid 2-year custom offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const form = offerForm(page);
    await form.locator('input[name="offeryear1"]').fill('200');
    await form.locator('input[name="offeryear2"]').fill('210');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
        await page.waitForURL(/result=offer_success/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
        const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
        await expect(deleteBtn).toBeVisible();
      },
    });
  });

  test('offer appears in Contract Offers table on main page', async ({ page }) => {
    // Clean up any leftover offer from prior tests before submitting
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const existingDelete = page.getByRole('button', { name: /Delete This Offer/i });
    if (await existingDelete.count() > 0) { // e2e-hygiene-allow: cleanup precondition — element may not exist depending on prior test state
      await existingDelete.click();
      await page.waitForURL(/result=deleted/);
    }

    // Submit a custom offer
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const form = offerForm(page);
    await form.locator('input[name="offeryear1"]').fill('200');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    // CI seed has Metros under soft cap — offer must succeed
    await page.waitForURL(/result=offer_success/);
    await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();

    // Verify the offer row appears in the Contract Offers section on the main page
    await page.goto('modules.php?name=FreeAgency');
    const offersTable = page.locator('table.fa-table', {
      has: page.locator('th', { hasText: 'Contract Offers' }),
    });
    await expect(
      offersTable.locator('a[href*="pa=negotiate&pid=11"]'),
    ).toBeVisible();

    // Cleanup: delete the offer
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
    if (await deleteBtn.count() > 0) { // e2e-hygiene-allow: cleanup precondition — element may not exist depending on prior test state
      await deleteBtn.click();
      await page.waitForURL(/result=deleted/);
    }
  });

  test('cleanup 2-year offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
    if (await deleteBtn.count() > 0) { // e2e-hygiene-allow: cleanup precondition — element may not exist depending on prior test state
      await deleteBtn.click();
      await page.waitForURL(/result=deleted/);
    }
  });
});

test.describe('Free Agency -- quick offer buttons', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeAll(async ({ request }) => {
    // The submit-and-manage-offers block above deletes the pid=11 ci-seed offer during cleanup.
    // Reseed all three FA offers so hasExistingOffer=true for pid=11 and pid=12, bypassing the
    // 0-roster-spots guard (Metros is full in CI seed).
    await request.delete('test-state.php?action=reset-fa-offers');
  });

  test.beforeEach(async ({ appState }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
  });

  test('submit veteran minimum offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=12');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        // Quick-offer buttons ask before sending; accept and check the prompt names the offer
        let confirmText = '';
        page.once('dialog', (dialog) => { confirmText = dialog.message(); void dialog.accept(); });
        await page.getByTestId('quick-offer-vetmin').click();
        await page.waitForURL(/result=offer_success/);
        expect(confirmText).toMatch(/a 1-year offer\?/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=12');
        const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
        await expect(deleteBtn).toBeVisible();
      },
    });
  });

  test('submit MLE offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        page.once('dialog', (dialog) => dialog.accept());
        await page.getByTestId('quick-offer-mle-yr1').click();
        await page.waitForURL(/result=offer_success/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
        const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
        await expect(deleteBtn).toBeVisible();
      },
    });
  });

  // LLE test after MLE — delete MLE offer first so HasMLE remains available, then
  // re-seed ONLY pid=11 so it has a (non-MLE) existing offer again. The LLE test
  // navigates to pid=11 on the full Metros roster, where the negotiate form only
  // renders when hasExistingOffer=true; without the re-seed the form is absent and
  // the LLE quick offer click times out. Seeding only pid=11 (not pid=10/12) keeps
  // those offers from consuming Metros soft cap, which the later max-contract test
  // needs (a non-exception max offer must fit under the soft cap).
  test('delete MLE offer before LLE test', async ({ page, request }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
    if (await deleteBtn.count() > 0) { // e2e-hygiene-allow: cleanup precondition — element may not exist depending on prior test state
      await deleteBtn.click();
      await page.waitForURL(/result=deleted/);
    }
    await request.delete('test-state.php?action=reset-fa-offers&pid=11');
  });

  test('submit LLE offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        page.once('dialog', (dialog) => dialog.accept());
        await page.getByTestId('quick-offer-lle').click();
        await page.waitForURL(/result=offer_success/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
        const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
        await expect(deleteBtn).toBeVisible();
      },
    });
  });

  // Delete LLE offer before max contract test, then re-seed ONLY pid=11 so it keeps
  // an existing offer (hasExistingOffer=true) for the max-contract negotiate page
  // while leaving Metros enough soft-cap room for the non-exception max offer
  // (pid=10/12 offers would otherwise consume ~1080 of the cap).
  test('delete LLE offer before max contract test', async ({ page, request }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
    if (await deleteBtn.count() > 0) { // e2e-hygiene-allow: cleanup precondition — element may not exist depending on prior test state
      await deleteBtn.click();
      await page.waitForURL(/result=deleted/);
    }
    await request.delete('test-state.php?action=reset-fa-offers&pid=11');
  });

  test('submit max contract offer', async ({ page }) => {
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        page.once('dialog', (dialog) => dialog.accept());
        await page.getByTestId('quick-offer-max-yr1').click();
        await page.waitForURL(/result=offer_success/);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success', { hasText: /offer.*saved/i })).toBeVisible();
      },
      readBack: async () => {
        await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
        const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
        await expect(deleteBtn).toBeVisible();
      },
    });
  });

  // Cleanup: delete all offers made during this describe block
  test.afterAll(async ({ request }) => {
    // Delete offer for pid=11 (max contract or LLE offer)
    await request.post('modules.php?name=FreeAgency&pa=deleteoffer', {
      form: { teamname: 'Metros', playerID: '11' },
    });
    // Delete offer for pid=12 (vet min offer)
    await request.post('modules.php?name=FreeAgency&pa=deleteoffer', {
      form: { teamname: 'Metros', playerID: '12' },
    });
  });
});

// Admin clear_offers (block.php) — merged from free-agency-admin-clear-offers.spec.ts.
// Kept in this file so its table-wide wipe (count→0) can never run concurrently
// with the offer-submission blocks above (see file header).
test.describe('block.php — Free Agency admin clear_offers flow', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ request }) => {
    await request.delete('test-state.php?action=reset-fa-offers');
  });

  test('page loads and reports 3 pending offers from seed', async ({
    page,
  }) => {
    const response = await page.goto('block.php');
    expect(response?.status()).toBe(200);
    await assertNoPhpErrors(page, 'on block.php');
    await expect(
      page.locator('h2', { hasText: /total number of offers:\s*3/i }),
    ).toBeVisible();
  });

  test('clear_offers POST removes all offers from ibl_fa_offers', async ({
    page,
  }) => {
    await page.goto('block.php');
    const csrfToken = await page
      .locator('input[name="_csrf_token"]')
      .first()
      .getAttribute('value');
    expect(csrfToken).toBeTruthy();

    const response = await page.request.post('block.php', {
      form: {
        _csrf_token: csrfToken!,
        action: 'clear_offers',
      },
    });
    expect(response.status()).toBeLessThan(400);

    // Read-back: reload and verify offers are gone
    await page.goto('block.php');
    await assertNoPhpErrors(page, 'after clear_offers');
    await expect(
      page.locator('h2', { hasText: /total number of offers:\s*0/i }),
    ).toBeVisible();
  });

  test('clear_offers is refused in Olympics context and offers remain', async ({
    page,
  }) => {
    await page.goto('block.php');
    const csrfToken = await page
      .locator('input[name="_csrf_token"]')
      .first()
      .getAttribute('value');
    expect(csrfToken).toBeTruthy();

    // Stale tab: token from IBL context, league cookie switched before the submit.
    await switchToOlympics(page);
    const response = await page.request.post('block.php', {
      form: { _csrf_token: csrfToken!, action: 'clear_offers' },
    });
    expect(response.status()).toBeLessThan(500);
    const body = await response.text();
    expect(body).toMatch(
      /id="actionMessage"[^>]*>\s*Free agency offers cannot be cleared in the Olympics\./,
    );
    expect(detectPhpError(body)).toBeNull();

    await switchToIbl(page);
    await page.goto('block.php');
    await expect(
      page.locator('h2', { hasText: /total number of offers:\s*3/i }),
    ).toBeVisible();
  });

  test('clear_offers without CSRF token fails validation', async ({
    page,
  }) => {
    await page.goto('block.php');
    const response = await page.request.post('block.php', {
      form: { action: 'clear_offers' },
    });
    expect(response.status()).toBeLessThan(400);
    const body = await response.text();
    expect(body).toContain('Security validation failed');

    // Offers should be untouched
    await page.goto('block.php');
    await expect(
      page.locator('h2', { hasText: /total number of offers:\s*3/i }),
    ).toBeVisible();
  });

  test.afterAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-fa-offers');
  });
});

// Admin assign_free_agents (block.php) — exercises the full assign flow end-to-end.
// Kept in this owner file so ibl_fa_offers mutation (re-seed in beforeAll) never races
// with the offer-submission blocks above (see file header).
//
// Assertion strategy: $actionCompleted and $actionMessage are per-request variables in
// block.php (set only inside the POST branch, lines 44-45/81). A follow-up GET
// always re-initialises them to false/''. Therefore success state is asserted directly
// on the POST response body — specifically the rendered id="actionMessage" class="message-success"
// element (block.php:231) and the "Clear All Free Agency Offers" button (block.php:316),
// both of which are gated on $actionCompleted and only appear in the POST response.
// A follow-up GET verifies no PHP errors (structural sanity), not the message element.
//
// executeSigningsTransactionally does NOT delete from ibl_fa_offers — it updates ibl_plr
// and inserts a news story. So the follow-up GET still shows 3 offers; the afterAll
// resetFaSignings restores players to seed state and re-seeds offers.
test.describe('Free Agency admin: assign free agents', () => {
  test.describe.configure({ mode: 'serial' });

  // Captured in the first test for re-use in the duplicate-submit negative-path test.
  let capturedSigningsData = '[]';
  let capturedNewsHometext = '';
  let capturedNewsBodytext = '';

  interface Signing {
    playerId: number;
    teamId: number;
    offers: Record<'offer1' | 'offer2' | 'offer3' | 'offer4' | 'offer5' | 'offer6', number>;
    offerYears: number;
  }

  const playerRow = async (request: APIRequestContext, pid: number): Promise<SavedRow> => {
    const rows = await getSavedRows(request, 'player', { pid });
    expect(rows, `player ${pid} must exist`).toHaveLength(1);
    return rows[0];
  };

  test.beforeAll(async ({ request }) => {
    // Re-seed offers so processDay(1) has data to compute signings from.
    // (The outer file-level beforeAll cleared them; this describe needs them present.)
    await request.delete('test-state.php?action=reset-fa-offers');
  });

  // Runs before the IBL press below, so day 1 is still unprocessed.
  test('assign_free_agents is refused in Olympics context and signs nothing', async ({
    page,
    appState,
    request,
  }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    await page.goto('block.php?day=1');
    const signingsData = await page.locator('#signingsDataInput').getAttribute('value');
    expect(signingsData).toBeTruthy();
    expect(signingsData).not.toBe('[]');
    const csrfToken = await page
      .locator('#assignFreeAgentsForm input[name="_csrf_token"]')
      .getAttribute('value');
    expect(csrfToken).toBeTruthy();
    const newsHometext = await page.locator('#newsHometextArea').inputValue();
    const newsBodytext = await page.locator('#newsBodytextArea').inputValue();

    await switchToOlympics(page);
    const response = await page.request.post('block.php?day=1', {
      form: {
        action: 'assign_free_agents',
        signings_data: signingsData!,
        news_hometext: newsHometext,
        news_bodytext: newsBodytext,
        _csrf_token: csrfToken!,
      },
    });
    expect(response.status()).toBeLessThan(500);
    const body = await response.text();
    expect(body).toMatch(
      /id="actionMessage"[^>]*>\s*Free agency signings are not available in the Olympics\./,
    );
    expect(body).not.toContain('id="executedBanner"');
    expect(detectPhpError(body)).toBeNull();

    await switchToIbl(page);
    await page.goto('block.php?day=1');
    await expect(page.locator('#dayProcessedBanner')).toHaveCount(0);
    const countResponse = await request.get('test-state.php?action=count-fa-stories');
    const countData = await countResponse.json() as { count: number };
    expect(countData.count).toBe(0);
  });

  test('the Olympics view says why it is empty and offers no action button', async ({
    page,
    appState,
  }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    await page.goto('block.php?day=1');
    await expect(page.locator('[data-fa-admin-action="show-assign"]')).toBeVisible();
    await expect(page.locator('#actionMessage')).toHaveCount(0);

    await switchToOlympics(page);
    await page.goto('block.php?day=1');
    await assertNoPhpErrors(page, 'on block.php?day=1 in the Olympics');
    await expect(page.locator('#actionMessage')).toHaveText(
      'Free agency signings are not available in the Olympics.',
    );
    await expect(page.locator('[data-fa-admin-action="show-assign"]')).toHaveCount(0);
    await expect(page.locator('[data-fa-admin-action="show-clear"]')).toHaveCount(0);

    await switchToIbl(page);
  });

  test('assign_free_agents reaches completed state', async ({ page, appState, request }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });

    // Load block.php with day=1. Day 1 is the default and applies a demand multiplier
    // of (11-1)/10 = 1.0 (full demands). The seed offers are constructed so that at
    // least one signing is produced at day=1; this is verified by the precondition
    // assertion on #signingsDataInput below.
    await page.goto('block.php?day=1');
    await assertNoPhpErrors(page, 'on block.php?day=1 before assign');
    await expect(page.locator('#dayProcessedBanner'), 'day 1 is open before the press').toHaveCount(0);
    const countStories = async (): Promise<number> => {
      const response = await request.get('test-state.php?action=count-fa-stories');
      return ((await response.json()) as { count: number }).count;
    };
    expect(await countStories(), 'no assign story before the press').toBe(0);

    // Read the server-rendered form values. signings_data is JSON-encoded in the
    // hidden input by block.php:127,341. news_hometext/bodytext are rendered into
    // textareas (block.php:323,327); the form's hidden inputs start empty and are
    // filled by JS only when the modal opens — we bypass JS and POST textarea values
    // directly as news_hometext / news_bodytext (the server reads $_POST['news_hometext']
    // / $_POST['news_bodytext'] at block.php:68-69).
    const signingsData = await page.locator('#signingsDataInput').getAttribute('value');
    expect(
      signingsData,
      'signingsDataInput must be non-empty JSON array for day=1 to produce signings',
    ).not.toBe('[]');
    expect(signingsData).not.toBeNull();

    const newsHometext = await page.locator('#newsHometextArea').inputValue();
    const newsBodytext = await page.locator('#newsBodytextArea').inputValue();
    const csrfToken = await page
      .locator('#assignFreeAgentsForm input[name="_csrf_token"]')
      .getAttribute('value');
    expect(csrfToken, 'CSRF token must be present in #assignFreeAgentsForm').toBeTruthy();

    // Capture form values for the duplicate-submit negative-path test below.
    capturedSigningsData = signingsData!;
    capturedNewsHometext = newsHometext;
    capturedNewsBodytext = newsBodytext;

    const signings = JSON.parse(signingsData!) as Signing[];
    expect(signings.length, 'day=1 must produce at least one signing').toBeGreaterThan(0);
    for (const signing of signings) {
      const before = await playerRow(request, signing.playerId);
      expect(Number(before.fa_signing_flag), `player ${signing.playerId} before assign`).toBe(0);
    }

    // POST the assign action. page.request shares the pinned PHPSESSID with the page
    // context, so CSRF validation passes (same session as the GET that generated the token).
    const response = await page.request.post('block.php?day=1', {
      form: {
        action: 'assign_free_agents',
        signings_data: signingsData!,
        news_hometext: newsHometext,
        news_bodytext: newsBodytext,
        _csrf_token: csrfToken!,
      },
    });
    expect(response.status()).toBeLessThan(400);

    // A successful assign_free_agents POST returns 303 → block.php?day=N&executed=1.
    // page.request follows the redirect automatically, so `response` is the final GET.
    // That page renders #executedBanner (because $_GET['executed']==='1') and shows the
    // Clear All Free Agency Offers button (because $processedAt !== null after the marker insert).
    const body = await response.text();
    expect(body, 'POST response (after PRG redirect) must render #executedBanner').toContain(
      'id="executedBanner"',
    );
    expect(body, 'POST response (after PRG redirect) must show Clear All Free Agency Offers button').toContain(
      'Clear All Free Agency Offers',
    );

    // Structural read-back: a follow-up GET must load without PHP errors.
    // (Message/button state is per-request and is not re-asserted here — see comment above.)
    await page.goto('block.php?day=1');
    await assertNoPhpErrors(page, 'on block.php?day=1 after assign');
    // The banner reads the saved marker row, so it needs no executed=1 in the URL.
    await expect(page.locator('#dayProcessedBanner')).toBeVisible();
    expect(await countStories(), 'the press saved one story').toBe(1);

    // Read-back: every signing was written to the player's contract.
    for (const signing of signings) {
      const after = await playerRow(request, signing.playerId);
      const saved = {
        teamid: Number(after.teamid),
        fa_signing_flag: Number(after.fa_signing_flag),
        cy: Number(after.cy),
        cyt: Number(after.cyt),
        salaries: [1, 2, 3, 4, 5, 6].map((year) => Number(after[`salary_yr${year}`])),
      };
      expect(saved, `player ${signing.playerId} after assign`).toEqual({
        teamid: signing.teamId,
        fa_signing_flag: 1,
        cy: 0,
        cyt: signing.offerYears,
        salaries: [
          signing.offers.offer1,
          signing.offers.offer2,
          signing.offers.offer3,
          signing.offers.offer4,
          signing.offers.offer5,
          signing.offers.offer6,
        ],
      });
    }
  });

  // New test: verify block.php renders #executedBanner when executed=1 is present
  // in the URL — this is the landing page after the 303 redirect that block.php
  // issues on a successful assign_free_agents submit.
  test('executedBanner visible on redirect target URL', async ({ page }) => {
    await page.goto('block.php?day=1&executed=1');
    await expect(page).toHaveURL(/block\.php.*day=\d+.*executed=1/);
    await expect(page.locator('#executedBanner')).toBeVisible();
  });

  // New test: after day=1 is processed, reloading block.php?day=1 (no executed param)
  // must show #dayProcessedBanner and must NOT show the assign button.
  test('dayProcessedBanner visible and assign button absent once day is processed', async ({ page }) => {
    await page.goto('block.php?day=1');
    await assertNoPhpErrors(page, 'on block.php?day=1 (processed day reload)');
    await expect(page.locator('#dayProcessedBanner')).toBeVisible();
    await expect(
      page.getByRole('button', { name: /Assign Free Agents to Teams and Insert News Story/i }),
    ).not.toBeVisible();
  });

  // New test (negative path): re-submitting the same assign_free_agents payload
  // when day=1 already has a marker row must render the already-processed state
  // and must NOT insert a second news story row.
  test('duplicate assign blocked - already processed, no second news story', async ({ page, request }) => {
    // Get a fresh CSRF token from any form on block.php?day=1 (the clear_offers
    // form is present in the already-processed state and carries a valid token).
    await page.goto('block.php?day=1');
    const csrfToken = await page.locator('input[name="_csrf_token"]').first().getAttribute('value');
    expect(csrfToken, 'CSRF token must be present on block.php for the duplicate-submit test').toBeTruthy();

    const signings = JSON.parse(capturedSigningsData) as Signing[];
    expect(signings.length).toBeGreaterThan(0);
    const rowsBefore: SavedRow[] = [];
    for (const signing of signings) {
      rowsBefore.push(await playerRow(request, signing.playerId));
    }

    const response = await page.request.post('block.php?day=1', {
      form: {
        action: 'assign_free_agents',
        signings_data: capturedSigningsData,
        news_hometext: capturedNewsHometext,
        news_bodytext: capturedNewsBodytext,
        _csrf_token: csrfToken!,
      },
    });
    expect(response.status()).toBeLessThan(400);
    const body = await response.text();
    expect(body, 'duplicate assign_free_agents submit must render dayProcessedBanner').toContain(
      'id="dayProcessedBanner"',
    );

    // Verify nuke_stories has exactly one FA row — no duplicate was inserted.
    const countResponse = await request.get('test-state.php?action=count-fa-stories');
    const countData = await countResponse.json() as { count: number };
    expect(countData.count, 'nuke_stories must have exactly one FA story row (no duplicate)').toBe(1);

    // The refused replay changed no player row.
    for (const [index, signing] of signings.entries()) {
      expect(await playerRow(request, signing.playerId)).toEqual(rowsBefore[index]);
    }
  });

  test.afterAll(async ({ request }) => {
    // Restore pids 10/11/12 to their pre-signing seed state, reset Metros MLE/LLE,
    // delete the assign news story, delete the ibl_fa_days_processed marker, and
    // re-seed ibl_fa_offers.
    await resetFaSignings(request);
  });
});

// Validation errors — merged from free-agency.spec.ts. These submit offers for
// pid=11 and clear the table; as a separate file they raced against the offer
// blocks above. Kept here so all pid=11 / ibl_fa_offers access stays serial.
test.describe('Free Agency -- validation errors', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeAll(async ({ request }) => {
    await request.delete('test-state.php?action=clear-fa-offers');
  });

  test.afterAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-fa-offers');
  });

  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    // Use FA Center pid=11 for validation tests
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    // CI seed provides pid=11 as an unsigned free agent — form must be present
    await expect.poll(() => page.locator('form[name="FAOffer"] input[type="number"]').count(), { message: 'CI seed must provide negotiate form for pid=11' }).toBeGreaterThan(0);
  });

  test('zero first year shows error', async ({ page }) => {
    const form = offerForm(page);
    await form.locator('input[name="offeryear1"]').fill('0');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    await expect(page.locator('.d-alert-error')).toContainText('must enter an amount greater than zero');
  });

  test('below veteran minimum shows error', async ({ page }) => {
    const form = offerForm(page);
    // FA Center exp=8, vet min=89; offer 1 is below that
    await form.locator('input[name="offeryear1"]').fill('1');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    await expect(page.locator('.d-alert-error')).toContainText("Veteran's Minimum");
  });

  test('hard cap exceeded shows error', async ({ page }) => {
    const form = offerForm(page);
    // Offer 9999 — exceeds hard cap space for any team
    await form.locator('input[name="offeryear1"]').fill('9999');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    const alert = page.locator('.d-alert-error');
    await expect(alert).toBeVisible();
    const text = await alert.textContent() ?? '';
    // Either hard cap or max contract error fires (both are valid for 9999)
    expect(text.includes('hard cap') || text.includes('maximum allowed')).toBe(true);
  });

  test('max contract exceeded shows error', async ({ page }) => {
    const form = offerForm(page);
    // Offer above max contract but plausibly under hard cap
    // Max contract for exp 0-6 = 1063, exp 7-9 = 1275, exp 10+ = 1451
    // Use 1500 which exceeds all max contract tiers
    await form.locator('input[name="offeryear1"]').fill('1500');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    const alert = page.locator('.d-alert-error');
    await expect(alert).toBeVisible();
    const text = await alert.textContent() ?? '';
    // Cap space error may fire before max contract check if team is over the cap
    expect(text.includes('maximum allowed') || text.includes('cap space')).toBe(true);
  });

  test('raise too large between years', async ({ page }) => {
    const form = offerForm(page);
    await form.locator('input[name="offeryear1"]').fill('500');
    await form.locator('input[name="offeryear2"]').fill('700');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    const alert = page.locator('.d-alert-error');
    await expect(alert).toBeVisible();
    const text = await alert.textContent() ?? '';
    // CI seed has Metros under hard cap — raise validation fires (not cap space error)
    expect(text).toContain('larger raise than is permitted');
  });

  test('gap in contract years', async ({ page }) => {
    const form = offerForm(page);
    await form.locator('input[name="offeryear1"]').fill('200');
    await form.locator('input[name="offeryear2"]').fill('0');
    await form.locator('input[name="offeryear3"]').fill('200');
    await page.getByRole('button', { name: /Offer.*Free Agent Contract/i }).click();
    const alert = page.locator('.d-alert-error');
    await expect(alert).toBeVisible();
    const text = await alert.textContent() ?? '';
    // CI seed has Metros under hard cap — gap validation fires (not cap space error)
    expect(text).toContain('gaps in contract years');
  });
});

// Bird Rights negotiation — merged from free-agency.spec.ts. Reads pid=10's
// negotiate page, which requires pid=10's seed offer present so hasExistingOffer
// bypasses the 0-roster-spots guard (the CI Metros team is full). The beforeAll
// re-seed mutates ibl_fa_offers, so it must live in this one serial owner file —
// a separate file would race the submission blocks above under fullyParallel.
test.describe('Free Agency -- Bird Rights negotiation', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeAll(async ({ request }) => {
    // Seed the 3 FA offer rows so pid=10 has an existing Metros offer.
    await request.delete('test-state.php?action=reset-fa-offers');
  });

  test.afterAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-fa-offers');
  });

  test('Bird Rights player shows raise info in notes', async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    // pid=10 has bird=4 (Bird Rights) in CI seed
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=10');

    const notesCard = page.locator('.d-card').filter({
      has: page.locator('.d-card-title', { hasText: 'Notes / Reminders' }),
    });
    await expect(notesCard).toBeVisible();

    const notesText = await notesCard.textContent() ?? '';
    // pid=10 has Bird Rights: shows "Bird Rights Player on Your Team" + 12.5% raise
    expect(notesText).toMatch(/\d+%/);
  });
});

// IDOR (D-06 delete / D-07 submit) — the FA write paths must bind the acting team
// to the authenticated session, never to the POST-supplied `teamname` field.
//
// Placement: these rows mutate the global ibl_fa_offers table, so they live HERE in
// the single serial owner file (enforced by bin/check-e2e-fa-offers-owner) rather
// than a standalone tests/e2e/security/ spec. A separate mutating file would dodge
// the guard's flows/-only scan but still race the blocks above under fullyParallel
// (the PR #884/#886 cross-worker wipe race). The plan's "new file" line was a means
// to coverage; coverage lands here race-safely.
//
// Coverage split (honest): the PHPUnit processor-seam test proves the POST team is
// DISCARDED (asserts the team lookup uses the verified name; the POST name never
// reaches the DB). These E2E rows prove the controller DERIVES the acting team from
// the session — the offer is saved/deleted under Metros (the session team, teamid=1),
// whose Contract Offers table is session-scoped (FreeAgencyService::buildOfferPlayers
// keys on the session team's teamid).
test.describe('Free Agency -- IDOR: acting team bound to session, not POST', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-fa-offers');
  });
  test.afterAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-fa-offers');
  });
  test.beforeEach(async ({ appState }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
  });

  test('D-07: offer submit with tampered teamname is saved under the session team', async ({ page }) => {
    // Do NOT delete the existing offer first: the negotiate form only renders when
    // hasExistingOffer=true (Metros is at 0 open roster spots in CI seed). The beforeAll
    // already reset offers to a known-good state (pid=11 offer present), so we can read
    // the CSRF token directly from the form without touching the offer first.

    // Read a valid CSRF token from the negotiate form (page.request shares the PHPSESSID,
    // so the token is valid for the forged POST).
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const csrfToken = await page
      .locator('form[name="FAOffer"] input[name="_csrf_token"]')
      .first()
      .inputValue();
    expect(csrfToken, 'negotiate form must expose a CSRF token').toBeTruthy();

    // Attacker tampers the hidden teamname to a victim team (Stars, teamid=2).
    const response = await page.request.post('modules.php?name=FreeAgency&pa=processoffer', {
      form: {
        _csrf_token: csrfToken,
        teamname: 'Stars', // tampered — the server must ignore this and use the session team
        playerID: '11',
        offeryear1: '200',
        offeryear2: '0',
        offeryear3: '0',
        offeryear4: '0',
        offeryear5: '0',
        offeryear6: '0',
        offerType: '0',
      },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `offer submit should succeed (PRG); got ${location}`).toContain('result=offer_success');

    // Read-back as the session user (Metros): the offer appears in the session team's
    // Contract Offers table. Since that table is keyed on the session teamid, its
    // presence proves the offer was saved under Metros — the tampered 'Stars' was
    // discarded. (Unfixed: the offer is saved under Stars and never appears here.)
    await page.goto('modules.php?name=FreeAgency');
    const offersTable = page.locator('table.fa-table', {
      has: page.locator('th', { hasText: 'Contract Offers' }),
    });
    await expect(
      offersTable.locator('a[href*="pa=negotiate&pid=11"]'),
      'tampered-team offer must be recorded under the session team (Metros)',
    ).toBeVisible();

    // Cleanup: delete the offer so the table returns to its seeded shape.
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    const deleteBtn = page.getByRole('button', { name: /Delete This Offer/i });
    if ((await deleteBtn.count()) > 0) { // e2e-hygiene-allow: cleanup — restore state
      await deleteBtn.click();
      await page.waitForURL(/result=deleted/);
    }
  });

  test('D-06: offer delete with tampered teamname deletes the session team\'s offer', async ({ page, request }) => {
    // Seed the three Metros offers (pid=10/11/12) so pid=11 has a deletable offer
    // and pid=10 remains as a control that the table still renders other offers.
    await request.delete('test-state.php?action=reset-fa-offers');
    await page.goto('modules.php?name=FreeAgency&pa=negotiate&pid=11');
    await expect(
      page.getByRole('button', { name: /Delete This Offer/i }),
      'seed must provide a Metros offer for pid=11',
    ).toBeVisible();

    const csrfToken = await page
      .locator('form[action*="deleteoffer"] input[name="_csrf_token"]')
      .first()
      .inputValue();
    expect(csrfToken, 'delete form must expose a CSRF token').toBeTruthy();

    // Attacker tampers teamname to Stars (which has no pid=11 offer). The server must
    // delete the SESSION team's (Metros) offer, ignoring the POST team.
    const response = await page.request.post('modules.php?name=FreeAgency&pa=deleteoffer', {
      form: { _csrf_token: csrfToken, teamname: 'Stars', playerID: '11' },
      maxRedirects: 0,
    });
    const location = response.headers()['location'] ?? '';
    expect(location, `delete should redirect to result=deleted; got ${location}`).toContain('result=deleted');

    // Read-back on the session team's Contract Offers table: the pid=11 offer is gone
    // while pid=10 remains. (Unfixed: deleteOffers('Stars',11) is a no-op — Stars has no
    // such offer — so the Metros pid=11 offer would still be listed here.)
    await page.goto('modules.php?name=FreeAgency');
    const offersTable = page.locator('table.fa-table', {
      has: page.locator('th', { hasText: 'Contract Offers' }),
    });
    await expect(
      offersTable.locator('a[href*="pa=negotiate&pid=10"]'),
      'control: other seeded offers must still render (table is populated)',
    ).toBeVisible();
    await expect(
      offersTable.locator('a[href*="pa=negotiate&pid=11"]'),
      'session-team offer must be deleted despite the tampered POST team',
    ).toHaveCount(0);
  });
});
