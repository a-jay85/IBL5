import { test, expect } from '../fixtures/auth';
import type { Page, APIRequestContext } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { gotoWithRetry } from '../helpers/navigation';
import { submitFormAndAssertEffect } from '../helpers/submit-form';
import {
  buildFormBody,
  collectNewOfferIds,
  collectOfferIdSet,
  rejectOfferSafe,
  type FormData,
} from '../helpers/trading';
import {
  cleanUpTradeNoteOffer,
  createRivalOffer,
  getTradeNoteState,
  setCashTradeOffer,
  setStaleTradeOffer,
  setWaivedTradeOffer,
  type RivalOffer,
} from '../helpers/test-state';

// Serial: tests create and consume trade offers sequentially.
test.describe.configure({ mode: 'serial' });

// ---------------------------------------------------------------------------
// Types and helpers
// ---------------------------------------------------------------------------

/**
 * Extract all form field data from the currently-loaded trade offer form.
 * The page must already be on a trade form page.
 */
async function extractFormData(page: Page): Promise<FormData> {
  return page.evaluate(() => {
    const form = document.querySelector(
      'form[name="Trade_Offer"]',
    ) as HTMLFormElement;
    const cfg = (window as Record<string, unknown>)
      .IBL_TRADE_CONFIG as Record<string, unknown>;

    const switchCounter = cfg.switchCounter as number;
    const cashStartYear = cfg.cashStartYear as number;
    const cashEndYear = cfg.cashEndYear as number;

    const fieldsCounterInput = form.querySelector(
      'input[name="fieldsCounter"]',
    ) as HTMLInputElement;
    const fieldsCounter = parseInt(fieldsCounterInput.value, 10);

    const offeringTeamInput = form.querySelector(
      'input[name="offeringTeam"]',
    ) as HTMLInputElement;
    const listeningTeamInput = form.querySelector(
      'input[name="listeningTeam"]',
    ) as HTMLInputElement;

    const fields: Array<{
      index: string;
      type: string;
      contract: string;
      hasCheckbox: boolean;
    }> = [];

    for (let k = 0; k < fieldsCounter; k++) {
      const indexEl = form.querySelector(
        `input[name="index${k}"]`,
      ) as HTMLInputElement | null;
      const typeEl = form.querySelector(
        `input[name="type${k}"]`,
      ) as HTMLInputElement | null;
      const contractEl = form.querySelector(
        `input[name="contract${k}"]`,
      ) as HTMLInputElement | null;
      const checkboxEl = form.querySelector(
        `input[name="check${k}"][type="checkbox"]`,
      ) as HTMLInputElement | null;

      fields.push({
        index: indexEl?.value ?? '0',
        type: typeEl?.value ?? '0',
        contract: contractEl?.value ?? '0',
        hasCheckbox: checkboxEl !== null,
      });
    }

    return {
      offeringTeam: offeringTeamInput.value,
      listeningTeam: listeningTeamInput.value,
      switchCounter,
      fieldsCounter,
      cashStartYear,
      cashEndYear,
      fields,
    };
  });
}

/** Get checkable user player indices (type=1, before switchCounter) */
function getUserPlayerIndices(fd: FormData): number[] {
  return fd.fields
    .map((f, i) => i)
    .filter(
      (i) =>
        i < fd.switchCounter &&
        fd.fields[i].type === '1' &&
        fd.fields[i].hasCheckbox,
    );
}

/** Get checkable partner player indices (type=1, at/after switchCounter) */
function getPartnerPlayerIndices(fd: FormData): number[] {
  return fd.fields
    .map((f, i) => i)
    .filter(
      (i) =>
        i >= fd.switchCounter &&
        fd.fields[i].type === '1' &&
        fd.fields[i].hasCheckbox,
    );
}

/** Index (from `indices`) of the player carrying the highest contract salary. */
function maxByContract(fd: FormData, indices: number[]): number {
  return indices.reduce((best, i) =>
    Number(fd.fields[i].contract) > Number(fd.fields[best].contract) ? i : best,
  );
}

/** Index (from `indices`) of the player carrying the lowest contract salary. */
function minByContract(fd: FormData, indices: number[]): number {
  return indices.reduce((best, i) =>
    Number(fd.fields[i].contract) < Number(fd.fields[best].contract) ? i : best,
  );
}

/** Get checkable user pick indices (type=0, before switchCounter) */
function getUserPickIndices(fd: FormData): number[] {
  return fd.fields
    .map((f, i) => i)
    .filter(
      (i) =>
        i < fd.switchCounter &&
        fd.fields[i].type === '0' &&
        fd.fields[i].hasCheckbox,
    );
}

/**
 * Navigate to the trading page, try each partner until one satisfies the
 * predicate, and return its FormData. Returns null if none qualify.
 */
async function findPartner(
  page: Page,
  predicate: (fd: FormData) => boolean,
  maxTries = 10,
): Promise<FormData | null> {
  await gotoWithRetry(page, 'modules.php?name=Trading');
  const teamLinks = page.locator('.trading-team-select a');
  const linkCount = await teamLinks.count();

  for (let i = 0; i < Math.min(linkCount, maxTries); i++) {
    const href = await teamLinks.nth(i).getAttribute('href');
    await page.goto(href!);

    const form = page.locator('form[name="Trade_Offer"]');
    if ((await form.count()) === 0) {
      await gotoWithRetry(page, 'modules.php?name=Trading');
      continue;
    }

    const fd = await extractFormData(page);
    if (predicate(fd)) {
      return fd;
    }
    await gotoWithRetry(page, 'modules.php?name=Trading');
  }
  return null;
}

/**
 * Extract the CSRF token from the trading form on the current page.
 */
async function getCsrfToken(page: Page): Promise<string> {
  const token = await page
    .locator('form[name="Trade_Offer"] input[name="_csrf_token"]')
    .getAttribute('value');
  return token ?? '';
}

/**
 * Extract a valid trade_accept CSRF token from the review page.
 * The trade_accept token is generated per accept form, not the offer form.
 */
async function getAcceptCsrfToken(page: Page): Promise<string> {
  await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
  const tokenInput = page.locator(
    '.trade-offer-card form[action*="accepttradeoffer"] input[name="_csrf_token"]',
  );
  if ((await tokenInput.count()) === 0) return '';
  return (await tokenInput.first().getAttribute('value')) ?? '';
}

/**
 * Submit a trade offer via API POST. Returns the redirect Location header.
 */
async function submitOffer(
  request: APIRequestContext,
  formBody: Record<string, string>,
): Promise<string> {
  const response = await request.post(
    '/ibl5/modules/Trading/maketradeoffer.php',
    { form: formBody, maxRedirects: 0 },
  );
  return response.headers()['location'] ?? '';
}

// ---------------------------------------------------------------------------
// Block 1: Players-only trade (UI-driven)
// ---------------------------------------------------------------------------

test.describe('Trade submission: players-only (UI)', () => {
  const createdOfferIds: number[] = [];

  test('submit a player-for-player trade via the form', async ({
    appState,
    page,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(
      page,
      (fd) =>
        getUserPlayerIndices(fd).length > 0 &&
        getPartnerPlayerIndices(fd).length > 0,
    );

    expect(fd, 'CI seed must provide a trade partner with tradeable players on both sides').toBeTruthy();

    // Page is already on the form — check one player from each player roster
    const userCheckbox = page
      .locator('.trading-roster.team-table')
      .first()
      .locator('input[type="checkbox"]')
      .first();
    await userCheckbox.check();

    const partnerCheckbox = page
      .locator('.trading-roster.team-table')
      .nth(1)
      .locator('input[type="checkbox"]')
      .first();
    await partnerCheckbox.check();

    const submitBtn = page.locator(
      'form[name="Trade_Offer"] button[type="submit"]',
    );

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await Promise.all([
          page.waitForURL(/result=offer_sent/),
          submitBtn.click(),
        ]);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await assertNoPhpErrors(page, 'after player trade submission');
      },
      readBack: async () => {
        const buttons = page.locator('[data-preview-offer]');
        const count = await buttons.count();
        let maxId = 0;
        for (let i = 0; i < count; i++) {
          const idStr = await buttons.nth(i).getAttribute('data-preview-offer');
          const id = parseInt(idStr ?? '0', 10);
          if (id > maxId) maxId = id;
        }
        expect(maxId, 'new offer ID should be positive').toBeGreaterThan(0);
        createdOfferIds.push(maxId);
      },
    });
  });

  test.afterAll(async ({ request }) => {
    for (const id of createdOfferIds) {
      await rejectOfferSafe(request, id);
    }
  });
});

// ---------------------------------------------------------------------------
// Block 2: Draft pick trade (API-driven)
// ---------------------------------------------------------------------------

test.describe('Trade submission: draft pick trade (API)', () => {
  let createdOfferIds: number[] = [];

  test('submit a player-for-pick trade via API', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(
      page,
      (fd) =>
        getUserPickIndices(fd).length > 0 &&
        getPartnerPlayerIndices(fd).length > 0,
    );

    expect(fd, 'CI seed must provide a partner with user pick + partner player').toBeTruthy();

    const token = await getCsrfToken(page);
    const existingIds = await collectOfferIdSet(page);

    const pickIdx = getUserPickIndices(fd!)[0];
    const partnerIdx = getPartnerPlayerIndices(fd!)[0];
    const body = buildFormBody(fd!, [pickIdx, partnerIdx], undefined, undefined, token);
    const location = await submitOffer(request, body);

    // Player-for-pick gives away a salaried player for a salary-free pick, so
    // the offering team's post-trade salary can only drop → always clears cap.
    expect(location).toContain('result=offer_sent');
    createdOfferIds = await collectNewOfferIds(page, existingIds);
  });

  test.afterAll(async ({ request }) => {
    for (const id of createdOfferIds) {
      await rejectOfferSafe(request, id);
    }
  });
});

// ---------------------------------------------------------------------------
// Block 3: Cash-only trade (API-driven)
// ---------------------------------------------------------------------------

test.describe('Trade submission: cash-only trade (API)', () => {
  let createdOfferIds: number[] = [];

  test('submit a cash-only trade via API', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    // Any partner works for a cash-only trade
    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

    const token = await getCsrfToken(page);
    const existingIds = await collectOfferIdSet(page);

    const cashYear = fd!.cashStartYear;
    const body = buildFormBody(fd!, [], { [cashYear]: 200 }, undefined, token);
    const location = await submitOffer(request, body);

    // CI seed provides teams under cap — cash trade must succeed
    expect(location).toContain('result=offer_sent');

    createdOfferIds = await collectNewOfferIds(page, existingIds);
  });

  test('submit the maximum cash amount via the form', async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    // Collect ids first: the helper may leave the offer form.
    const existingIds = await collectOfferIdSet(page);
    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();
    // A later season keeps the 2000 out of the current-season cap check.
    expect(fd!.cashEndYear).toBeGreaterThan(fd!.cashStartYear);

    const cashInput = page.locator(
      `form[name="Trade_Offer"] input[name="userSendsCash${fd!.cashEndYear}"]`,
    );
    await expect(cashInput).toHaveAttribute('max', '2000');
    // The cash inputs sit behind each team card's Cash tab; the user's card is first.
    const cashTabs = page.locator('form[name="Trade_Offer"] button[data-panel="cash"]');
    await cashTabs.nth(0).click();
    await cashInput.fill('2000');
    // The submit button stays disabled until both teams send something.
    await cashTabs.nth(1).click();
    await page
      .locator(`form[name="Trade_Offer"] input[name="partnerSendsCash${fd!.cashEndYear}"]`)
      .fill('100');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await Promise.all([
          page.waitForURL(/result=offer_sent/),
          page.locator('form[name="Trade_Offer"] button[type="submit"]').click(),
        ]);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await assertNoPhpErrors(page, 'after maximum cash submission');
      },
      readBack: async () => {
        const newIds = await collectNewOfferIds(page, existingIds);
        createdOfferIds.push(...newIds);
        expect(newIds).toHaveLength(1);
        const card = page
          .locator('.trade-offer-card')
          .filter({ has: page.locator(`[data-preview-offer="${newIds[0]}"]`) });
        await expect(card).toContainText(/2,?000/);
      },
    });
  });

  test.afterAll(async ({ request }) => {
    for (const id of createdOfferIds) {
      await rejectOfferSafe(request, id);
    }
  });
});

// ---------------------------------------------------------------------------
// Block 4: Mixed trade (API-driven)
// ---------------------------------------------------------------------------

test.describe('Trade submission: mixed trade (API)', () => {
  let createdOfferIds: number[] = [];
  let offeringTeam = '';
  let listeningTeam = '';

  test('submit a player + cash trade via API', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(
      page,
      (fd) =>
        getUserPlayerIndices(fd).length > 0 &&
        getPartnerPlayerIndices(fd).length > 0,
    );
    expect(fd, 'CI seed must provide a partner with tradeable players on both sides').toBeTruthy();

    const token = await getCsrfToken(page);
    const existingIds = await collectOfferIdSet(page);

    // Player+cash adds the partner's player salary to the offering team — the
    // genuine cap-risk case. Make the selection cap-safe (seed-independent):
    // send the user's most expensive tradeable player, take the partner's
    // cheapest, so the offering team's post-trade salary can only drop. The
    // `contract<k>` field carries each player's salary (see TradingView), so
    // this reads salaries already present in the form, no extra extraction.
    const userIdx = maxByContract(fd!, getUserPlayerIndices(fd!));
    const partnerIdx = minByContract(fd!, getPartnerPlayerIndices(fd!));
    const cashYear = fd!.cashStartYear;
    const body = buildFormBody(
      fd!,
      [userIdx, partnerIdx],
      { [cashYear]: 100 },
      { [cashYear]: 150 },
      token,
    );
    const location = await submitOffer(request, body);

    // Cap-safe selection above keeps the offering team under the hard cap, so
    // success is required. A red here after cap-safe selection is a real bug.
    expect(location).toContain('result=offer_sent');
    createdOfferIds = await collectNewOfferIds(page, existingIds);
    offeringTeam = fd!.offeringTeam;
    listeningTeam = fd!.listeningTeam;
  });

  // Uses the offer the test above made: 100 from the user's team, 150 back.
  // No API stub here, so the page's request and the server's cash rows are both checked.
  test('review preview shows each team its own side of the cash', async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    expect(createdOfferIds).toHaveLength(1);
    const offerId = createdOfferIds[0];

    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    await page.locator(`[data-preview-offer="${offerId}"]`).click();
    const panel = page.locator(`#trade-review-preview-${offerId}`);
    await expect(panel).toBeVisible();

    const cashRows = panel.locator('tr[data-cash-row]');
    const expectCashRow = async (label: string, amount: string) => {
      const row = cashRows.filter({ hasText: label });
      await expect(row).toHaveCount(1);
      await expect(row.locator('td.col-salary').getByText(amount, { exact: true })).toHaveCount(1);
    };

    await panel.getByLabel('View', { exact: true }).selectOption('contracts');
    await expectCashRow(`Cash to ${listeningTeam}`, '100');
    await expectCashRow(`Cash from ${listeningTeam}`, '-150');
    await expect(cashRows.filter({ hasText: listeningTeam })).toHaveCount(2);

    await panel
      .locator('.trade-roster-preview__logo:not(.trade-roster-preview__logo--active)')
      .click();
    await expectCashRow(`Cash to ${offeringTeam}`, '150');
    await expectCashRow(`Cash from ${offeringTeam}`, '-100');
    await expect(cashRows.filter({ hasText: offeringTeam })).toHaveCount(2);
    await assertNoPhpErrors(page, 'after previewing the other team');
  });

  test.afterAll(async ({ request }) => {
    for (const id of createdOfferIds) {
      await rejectOfferSafe(request, id);
    }
  });
});

// ---------------------------------------------------------------------------
// Block 5: Validation errors
// ---------------------------------------------------------------------------

test.describe('Trade submission: validation errors', () => {
  test('cash below minimum returns error', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

    const token = await getCsrfToken(page);
    const cashYear = fd!.cashStartYear;
    // 50 is below the 100 minimum
    const body = buildFormBody(fd!, [], { [cashYear]: 50 }, undefined, token);
    const location = await submitOffer(request, body);
    expect(location).toContain('error=');

    // Navigate to the error URL and verify it renders
    await page.goto(location.replace('/ibl5/', ''));
    await expect(page.locator('.ibl-alert--error')).toBeVisible();
    await assertNoPhpErrors(page, 'on trade error page');
  });

  for (const { side, userAmount, partnerAmount, message } of [
    { side: 'the user', userAmount: 5000, partnerAmount: 0, message: 'maximum amount of cash that your team can send' },
    { side: 'the partner', userAmount: 0, partnerAmount: 2001, message: 'maximum amount of cash that the other team can send' },
  ]) {
    test(`cash above maximum from ${side} is refused and saves no offer`, async ({ appState, page, request }) => {
      await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

      const existingIds = await collectOfferIdSet(page);
      const fd = await findPartner(page, () => true);
      expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

      const token = await getCsrfToken(page);
      // Last cash season, so the hard cap cannot be what refuses the offer.
      const cashYear = fd!.cashEndYear;
      const body = buildFormBody(fd!, [], { [cashYear]: userAmount }, { [cashYear]: partnerAmount }, token);
      const location = await submitOffer(request, body);

      expect(location).not.toContain('result=offer_sent');
      expect(decodeURIComponent(location)).toContain(message);
      expect(await collectNewOfferIds(page, existingIds)).toEqual([]);
    });
  }

  test('empty offer is refused with an error', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

    const token = await getCsrfToken(page);
    const body = buildFormBody(fd!, [], undefined, undefined, token);
    const location = await submitOffer(request, body);
    expect(location).not.toContain('result=offer_sent');
    expect(decodeURIComponent(location)).toContain('it is empty');

    await page.goto(location.replace('/ibl5/', ''));
    await expect(page.locator('.ibl-alert--error')).toContainText('it is empty');
    await assertNoPhpErrors(page, 'on empty trade error page');
  });

  test('checked row with no real player or pick is refused with an error', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

    const token = await getCsrfToken(page);
    // Written by hand: buildFormBody always sends an index and a type.
    const location = await submitOffer(request, {
      offeringTeam: fd!.offeringTeam,
      listeningTeam: fd!.listeningTeam,
      switchCounter: '1',
      fieldsCounter: '0',
      check0: 'on',
      _csrf_token: token,
    });
    expect(location).not.toContain('result=offer_sent');
    expect(decodeURIComponent(location)).toContain(
      'one of the checked items is not a real player or draft pick',
    );

    await page.goto(location.replace('/ibl5/', ''));
    await expect(page.locator('.ibl-alert--error')).toContainText(
      'one of the checked items is not a real player or draft pick',
    );
    await assertNoPhpErrors(page, 'on missing asset trade error page');
  });

  test('checked row with an unknown item type is refused with an error', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

    const token = await getCsrfToken(page);
    // Written by hand: buildFormBody always sends an index and a type.
    const location = await submitOffer(request, {
      offeringTeam: fd!.offeringTeam,
      listeningTeam: fd!.listeningTeam,
      switchCounter: '1',
      fieldsCounter: '0',
      check0: 'on',
      index0: '1',
      type0: '2',
      _csrf_token: token,
    });
    expect(location).not.toContain('result=offer_sent');
    expect(decodeURIComponent(location)).toContain(
      'one of the checked items is not a real player or draft pick',
    );

    await page.goto(location.replace('/ibl5/', ''));
    await expect(page.locator('.ibl-alert--error')).toContainText(
      'one of the checked items is not a real player or draft pick',
    );
    await assertNoPhpErrors(page, 'on missing asset trade error page');
  });

  test('offer without a CSRF token is refused', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(page, () => true);
    expect(fd, 'CI seed must provide a trade partner').toBeTruthy();

    // Valid cash, so only the missing token can refuse it.
    const body = buildFormBody(fd!, [], { [fd!.cashStartYear]: 200 });
    const location = await submitOffer(request, body);
    expect(decodeURIComponent(location)).toContain('Invalid or expired form submission');
  });

  test('trades disabled shows closed message', async ({
    appState,
    page,
  }) => {
    // areTradesAllowed() returns true during Draft/Free Agency regardless of setting.
    // Must use a non-FA phase to test the "Allow Trades" check.
    await appState({
      'Allow Trades': 'No',
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await gotoWithRetry(page, 'modules.php?name=Trading');

    await expect(
      page.locator('form[name="Trade_Offer"]'),
    ).not.toBeAttached();

    const body = await page.locator('body').textContent();
    expect(body).toContain('trades are not allowed');

    await assertNoPhpErrors(page, 'on trades-closed page');
  });
});

// ---------------------------------------------------------------------------
// Block 6: Accept and reject flows
// ---------------------------------------------------------------------------

test.describe('Trade submission: accept and reject', () => {
  let offerAId = 0;
  let offerBId = 0;
  let setupDone = false;
  const rivalOffers: RivalOffer[] = [];

  test.afterEach(async ({ request }) => {
    for (const rival of rivalOffers.splice(0)) {
      await cleanUpTradeNoteOffer(request, rival);
    }
  });

  test('create offers for accept/reject tests', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const fd = await findPartner(
      page,
      (fd) =>
        getUserPlayerIndices(fd).length >= 2 &&
        getPartnerPlayerIndices(fd).length >= 2,
    );

    expect(fd, 'CI seed must provide a partner with 2+ tradeable players on each side').toBeTruthy();

    const tokenA = await getCsrfToken(page);
    const tradeFormUrl = page.url();
    const existingIds = await collectOfferIdSet(page);
    const userPlayers = getUserPlayerIndices(fd!);
    const partnerPlayers = getPartnerPlayerIndices(fd!);
    const bodyA = buildFormBody(fd!, [userPlayers[0], partnerPlayers[0]], undefined, undefined, tokenA);
    const locationA = await submitOffer(request, bodyA);

    // Reload trading form to get a fresh CSRF token (single-use tokens)
    await page.goto(tradeFormUrl);
    const tokenB = await getCsrfToken(page);
    const bodyB = buildFormBody(fd!, [userPlayers[1], partnerPlayers[1]], undefined, undefined, tokenB);
    const locationB = await submitOffer(request, bodyB);

    // CI seed provides teams under cap — both offers must succeed
    expect(locationA).toContain('result=offer_sent');
    expect(locationB).toContain('result=offer_sent');

    const newIds = await collectNewOfferIds(page, existingIds);
    newIds.sort((a, b) => a - b);
    expect(newIds.length).toBeGreaterThanOrEqual(2);
    offerAId = newIds[0];
    offerBId = newIds[1];
    setupDone = true;
  });

  test('reject offer via UI', async ({ appState, page }) => {
    expect(setupDone, 'Setup test must have created offers').toBe(true);

    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    const offerBCard = page.locator('.trade-offer-card').filter({
      has: page.locator(`[data-preview-offer="${offerBId}"]`),
    });
    await expect(offerBCard).toBeVisible();

    const rejectBtn = offerBCard.locator('.ibl-btn--danger');

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await Promise.all([
          page.waitForURL(/result=trade_rejected/),
          rejectBtn.click(),
        ]);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--info')).toBeVisible();
        await assertNoPhpErrors(page, 'after reject');
      },
      readBack: async () => {
        const rejectedCard = page.locator('.trade-offer-card').filter({
          has: page.locator(`[data-preview-offer="${offerBId}"]`),
        });
        await expect(rejectedCard).toHaveCount(0);
      },
    });
  });

  test('rejecting already-processed offer returns warning', async ({
    appState,
    page,
  }) => {
    expect(setupDone, 'Setup test must have created offers').toBe(true);

    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    // Navigate to review page — offerA should still be visible with a reject button
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    const offerACard = page.locator('.trade-offer-card').filter({
      has: page.locator(`[data-preview-offer="${offerAId}"]`),
    });

    // Tamper with the reject form's offer ID to point at the already-rejected offerB.
    // This simulates submitting a reject for an already-processed offer while
    // still using a valid CSRF token from the browser's form.
    await offerACard.locator('form[name="tradereject"] input[name="offer"]')
      .evaluate((el, id) => { (el as HTMLInputElement).value = String(id); }, offerBId);

    const rejectBtn = offerACard.locator('.ibl-btn--danger');
    await Promise.all([
      page.waitForURL(/result=already_processed/),
      rejectBtn.click(),
    ]);

    // Scope by text — admin phase-gate notice may share .ibl-alert--warning.
    await expect(
      page.locator('.ibl-alert--warning').filter({ hasText: 'already' }),
    ).toBeVisible();
  });

  test('offering team cannot accept its own offer', async ({ appState, page, request }) => {
    expect(setupDone, 'Setup test must have created offers').toBe(true);

    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    // The token comes from a seeded incoming offer's accept form. Offer A has
    // no accept button for its own author, so the request is crafted by hand.
    const token = await getAcceptCsrfToken(page);
    expect(token, 'CI seed must provide offers with accept forms on review page').toBeTruthy();

    const response = await request.post(
      '/ibl5/modules/Trading/accepttradeoffer.php',
      {
        form: { offer: String(offerAId), _csrf_token: token },
        maxRedirects: 0,
      },
    );
    const location = response.headers()['location'] ?? '';
    expect(location).toContain('result=accept_error');
    expect(decodeURIComponent(location.replace(/\+/g, ' '))).toContain(
      'You are not authorized to act on this trade.',
    );

    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    const offerACard = page.locator('.trade-offer-card').filter({
      has: page.locator(`[data-preview-offer="${offerAId}"]`),
    });
    await expect(offerACard, 'refused offer must stay pending').toBeVisible();
  });

  test('accept offer via UI', async ({ appState, page, request }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    // Find any offer card with an Accept button (user has the "hammer").
    // Self-created offers show "Awaiting Approval" — only partner-created
    // or seeded offers (where approval = user's team) have Accept.
    // Skip the stale (9101), waived (9102) and cash (9103) cards in case one is left over.
    const acceptableCard = page.locator('.trade-offer-card').filter({
      has: page.locator('.ibl-btn--success'),
      hasNot: page.locator('[data-preview-offer="9101"]'),
    }).filter({
      hasNot: page.locator('[data-preview-offer="9102"]'),
    }).filter({
      hasNot: page.locator('[data-preview-offer="9103"]'),
    });

    await expect.poll(() => acceptableCard.count(), { message: 'CI seed must provide offers with Accept button' }).toBeGreaterThan(0);

    const acceptBtn = acceptableCard.first().locator('.ibl-btn--success');
    const acceptedOfferId = await acceptableCard.first().locator('[data-preview-offer]').getAttribute('data-preview-offer');
    const rival = await createRivalOffer(request, Number(acceptedOfferId));
    rivalOffers.push(rival);
    expect((await getTradeNoteState(request, rival)).offerRows).toBe(1);

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await Promise.all([
          page.waitForURL(/result=trade_accepted/),
          acceptBtn.click(),
        ]);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await assertNoPhpErrors(page, 'after accept');
      },
      readBack: async () => {
        await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
        // The accepted card should no longer be present in the review list
        const acceptedCard = page.locator('.trade-offer-card').filter({
          has: page.locator(`[data-preview-offer="${acceptedOfferId}"]`),
        });
        await expect(acceptedCard, 'accepted offer card must be gone after trade is processed').toHaveCount(0);
        const rivalState = await getTradeNoteState(request, rival);
        expect(rivalState.offerRows, 'the other offer for the traded player must be called off').toBe(0);
        expect(rivalState.noteTeams).toEqual([...rival.teams].sort());
      },
    });

    // Clean up offer A if it still exists
    if (setupDone && offerAId > 0) {
      await rejectOfferSafe(request, offerAId);
    }
  });
});

// ---------------------------------------------------------------------------
// Stale offer: the sender no longer holds one asset
// ---------------------------------------------------------------------------

test.describe('Trade accept: stale offer is called off (UI)', () => {
  test.afterEach(async ({ request }) => {
    await setStaleTradeOffer(request, false);
  });

  // Pressing Accept on an offer that dies after the page loads is covered by
  // trading-auto-reject-note.spec.ts.
  test('stale offer shows a note in place of its Accept button', async ({ appState, page, request }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    const before = await setStaleTradeOffer(request, true);
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    const note = page.locator('[data-trade-note="9101"]');
    await expect(note).toContainText('Cougars Forward');
    await expect(note.getByRole('button', { name: 'Dismiss' })).toBeVisible();
    await expect(page.locator('[data-preview-offer="9101"]')).toHaveCount(0);
    await assertNoPhpErrors(page, 'on review page with a stale offer');

    const after = await setStaleTradeOffer(request, false);
    expect(after.teamid, 'pid 24 must not move').toBe(before.teamid);
  });
});

test.describe('Trade accept: waived player offer is called off (UI)', () => {
  test.afterEach(async ({ request }) => {
    await setWaivedTradeOffer(request, false);
  });

  test('offer with a waived player shows a note in place of its Accept button', async ({ appState, page, request }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    const before = await setWaivedTradeOffer(request, true);
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    const note = page.locator('[data-trade-note="9102"]');
    await expect(note).toContainText('put Waived Trade Target on waivers');
    await expect(note.getByRole('button', { name: 'Dismiss' })).toBeVisible();
    await expect(page.locator('[data-preview-offer="9102"]')).toHaveCount(0);
    await assertNoPhpErrors(page, 'on review page with a waived player offer');

    const after = await setWaivedTradeOffer(request, false);
    expect(after.teams, 'neither player moves').toEqual(before.teams);
  });
});

// ---------------------------------------------------------------------------
// Cash-only offer: Accept books both ledger rows
// ---------------------------------------------------------------------------

test.describe('Trade accept: cash-only offer is booked (UI)', () => {
  test.afterEach(async ({ request }) => {
    await setCashTradeOffer(request, false);
  });

  test('accept cash offer via UI writes both ledger rows', async ({ appState, page, request }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await setCashTradeOffer(request, true);
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    const cashCard = page.locator('.trade-offer-card').filter({
      has: page.locator('[data-preview-offer="9103"]'),
    });
    await expect(cashCard).toHaveCount(1);

    await Promise.all([
      page.waitForURL(/result=trade_accepted/),
      cashCard.locator('.ibl-btn--success').click(),
    ]);
    await assertNoPhpErrors(page, 'after cash accept');

    const after = await setCashTradeOffer(request, false);
    expect(after.ledger).toEqual([
      { team: 'Stars', salary_yr1: 100, cyt: 1 },
      { team: 'Metros', salary_yr1: -100, cyt: 1 },
    ]);
  });
});

// ---------------------------------------------------------------------------
// Block 7: PHP error coverage on review page after mutations
// ---------------------------------------------------------------------------

test.describe('Trade review page: no PHP errors after mutations', () => {
  test('review page has no PHP errors', async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    await assertNoPhpErrors(page, 'on review page after mutations');
  });
});

// ---------------------------------------------------------------------------
// Block 8: Trade accept: error branches (API)
// ---------------------------------------------------------------------------

test.describe('Trade accept: error branches (API)', () => {
  test('accept with stale offer ID returns already_processed', async ({
    appState,
    page,
    request,
  }) => {
    await appState({
      'Allow Trades': 'Yes',
      'Current Season Ending Year': '2026',
    });
    const token = await getAcceptCsrfToken(page);
    expect(
      token,
      'CI seed must provide offers with accept forms on review page',
    ).toBeTruthy();

    const response = await request.post(
      '/ibl5/modules/Trading/accepttradeoffer.php',
      {
        form: { offer: '999999', _csrf_token: token },
        maxRedirects: 0,
      },
    );
    const location = response.headers()['location'] ?? '';
    expect(location).toContain('result=already_processed');
  });

  test('accept with non-numeric offer redirects to reviewtrade', async ({
    appState,
    page,
    request,
  }) => {
    await appState({
      'Allow Trades': 'Yes',
      'Current Season Ending Year': '2026',
    });
    const token = await getAcceptCsrfToken(page);
    expect(token).toBeTruthy();

    const response = await request.post(
      '/ibl5/modules/Trading/accepttradeoffer.php',
      {
        form: { offer: 'not-a-number', _csrf_token: token },
        maxRedirects: 0,
      },
    );
    const location = response.headers()['location'] ?? '';
    expect(location).toContain('op=reviewtrade');
    expect(location).not.toContain('result=');
  });

  test('accept without CSRF token returns error', async ({
    appState,
    request,
  }) => {
    await appState({
      'Allow Trades': 'Yes',
      'Current Season Ending Year': '2026',
    });

    const response = await request.post(
      '/ibl5/modules/Trading/accepttradeoffer.php',
      {
        form: { offer: '1' },
        maxRedirects: 0,
      },
    );
    const location = response.headers()['location'] ?? '';
    expect(location).toContain('error=');
  });
});
