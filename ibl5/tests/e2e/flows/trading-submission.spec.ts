import { test, expect } from '../fixtures/auth';
import type { Page, APIRequestContext, Locator } from '../fixtures/base';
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
  getSavedRows,
  getTradeNoteState,
  plantOlderTradeStory,
  plantReadbackTrade,
  removeOlderTradeStory,
  restoreReadbackTrade,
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

/** The player id a roster checkbox stands for: the `index<k>` input beside `check<k>`. */
async function checkedPlayerId(checkbox: Locator): Promise<number> {
  return checkbox.evaluate((el) => {
    const box = el as HTMLInputElement;
    const k = box.name.replace('check', '');
    const index = box.form?.querySelector<HTMLInputElement>(`input[name="index${k}"]`);
    return Number(index?.value ?? 0);
  });
}

/** Highest saved cash row id, so a restore only deletes rows written after it. */
async function highestCashId(request: APIRequestContext): Promise<number> {
  const rows = await getSavedRows(request, 'cash-considerations');
  return rows.reduce((max, row) => Math.max(max, Number(row.id)), 0);
}

// ---------------------------------------------------------------------------
// Block 1: Players-only trade (UI-driven)
// ---------------------------------------------------------------------------

test.describe('Trade submission: players-only (UI)', () => {
  const createdOfferIds: number[] = [];

  test('submit a player-for-player trade via the form', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });

    const offersBefore = await collectOfferIdSet(page);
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
    const userPid = await checkedPlayerId(userCheckbox);

    const partnerCheckbox = page
      .locator('.trading-roster.team-table')
      .nth(1)
      .locator('input[type="checkbox"]')
      .first();
    await partnerCheckbox.check();
    const partnerPid = await checkedPlayerId(partnerCheckbox);
    expect(userPid, 'checked user player id').toBeGreaterThan(0);
    expect(partnerPid, 'checked partner player id').toBeGreaterThan(0);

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
        const wanted = [userPid, partnerPid].sort((a, b) => a - b);
        const matches: number[] = [];
        for (const id of await collectNewOfferIds(page, offersBefore)) {
          const items = await getSavedRows(request, 'trade-items', { offer: id });
          const itemIds = items.map((r) => Number(r.itemid)).sort((a, b) => a - b);
          if (JSON.stringify(itemIds) === JSON.stringify(wanted)) matches.push(id);
        }
        expect(matches, 'exactly one new offer holds the two checked players').toHaveLength(1);
        createdOfferIds.push(...matches);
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
  let plantedCashMaxId: number | null = null;
  let plantedStoryMaxId: number | null = null;
  let olderStoryId: number | null = null;

  const rivalOffers: RivalOffer[] = [];

  test.afterEach(async ({ request }) => {
    for (const rival of rivalOffers.splice(0)) {
      await cleanUpTradeNoteOffer(request, rival);
    }
  });

  test.afterAll(async ({ request }) => {
    await restoreReadbackTrade(
      request,
      plantedCashMaxId ?? (await highestCashId(request)),
      plantedStoryMaxId,
    );
    if (olderStoryId !== null) await removeOlderTradeStory(request, olderStoryId);
    await request.delete('test-state.php?action=reset-trade-offers');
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

    const itemsBefore = await getSavedRows(request, 'trade-items', { offer: offerAId });
    expect(itemsBefore.length, 'offer A has items').toBeGreaterThan(0);
    const playerPids = itemsBefore.filter((r) => r.itemtype === '1').map((r) => Number(r.itemid));
    const teamsOf = async (): Promise<number[]> => {
      const teams: number[] = [];
      for (const pid of playerPids) {
        const [player] = await getSavedRows(request, 'player', { pid });
        teams.push(Number(player?.teamid));
      }
      return teams;
    };
    const teamsBefore = await teamsOf();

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
    expect(await getSavedRows(request, 'trade-items', { offer: offerAId })).toEqual(itemsBefore);
    expect(await teamsOf(), 'no offered player moved').toEqual(teamsBefore);
  });

  test('accept offer via UI', async ({ appState, page, request }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await restoreReadbackTrade(request, await highestCashId(request));
    olderStoryId = await plantOlderTradeStory(request);
    const planted = await plantReadbackTrade(request);
    plantedCashMaxId = planted.cashMaxId;
    plantedStoryMaxId = planted.storyMaxId;
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    const acceptedOfferId = planted.offerId;
    const acceptBtn = page
      .locator('.trade-offer-card')
      .filter({ has: page.locator(`[data-preview-offer="${acceptedOfferId}"]`) })
      .locator('.ibl-btn--success');
    await expect(acceptBtn, 'planted offer shows an Accept button').toHaveCount(1);

    const [playerBefore] = await getSavedRows(request, 'player', { pid: planted.pid });
    expect(Number(playerBefore?.teamid)).toBe(planted.partnerTeamid);
    const [pickBefore] = await getSavedRows(request, 'pick-owner', { pick: planted.pickId });
    expect(Number(pickBefore?.owner_teamid)).toBe(1);
    const cashBefore = await getSavedRows(request, 'cash-considerations');
    expect(cashBefore.filter((r) => Number(r.id) > planted.cashMaxId)).toEqual([]);

    const rival = await createRivalOffer(request, acceptedOfferId);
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

        const [player] = await getSavedRows(request, 'player', { pid: planted.pid });
        expect(Number(player?.teamid), 'the player moved to Metros').toBe(1);
        const [pick] = await getSavedRows(request, 'pick-owner', { pick: planted.pickId });
        expect(Number(pick?.owner_teamid), 'the pick moved to the partner').toBe(planted.partnerTeamid);

        const newCash = (await getSavedRows(request, 'cash-considerations'))
          .filter((r) => Number(r.id) > planted.cashMaxId)
          .map((r) => ({
            teamid: Number(r.teamid),
            counterparty: Number(r.counterparty_teamid),
            offer: Number(r.trade_offer_id),
            cy: Number(r.cy),
            cyt: Number(r.cyt),
            salary_yr1: Number(r.salary_yr1),
            salary_yr2: Number(r.salary_yr2),
          }));
        const leg = { offer: acceptedOfferId, cy: 1, cyt: 1, salary_yr2: 0 };
        expect(newCash).toEqual([
          { ...leg, teamid: planted.partnerTeamid, counterparty: 1, salary_yr1: planted.cash },
          { ...leg, teamid: 1, counterparty: planted.partnerTeamid, salary_yr1: -planted.cash },
        ]);

        const items = await getSavedRows(request, 'trade-items', { offer: acceptedOfferId });
        expect(items.map((r) => r.approval)).toEqual(['completed', 'completed', 'completed']);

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

  test('restoring the accepted trade deletes its news story and keeps an older one', async ({ request }) => {
    expect(olderStoryId, 'the accept test planted an older story').not.toBeNull();
    const storyIds = async () =>
      (await getSavedRows(request, 'trade-stories', { pid: 6 })).map((r) => Number(r.sid));
    const before = await storyIds();
    const older = before.filter((sid) => sid <= plantedStoryMaxId!);
    expect(older).toContain(olderStoryId);
    expect(before.length - older.length, 'the accept wrote one story').toBe(1);

    await restoreReadbackTrade(request, plantedCashMaxId!, plantedStoryMaxId);
    expect(await storyIds()).toEqual(older);
  });
});

// ---------------------------------------------------------------------------
// A dead run can leave either fixture planted, so neither may touch the other
// ---------------------------------------------------------------------------

test.describe('Trade fixtures: read-back and waived offers stay apart', () => {
  let cashAfterId = 0;

  test.beforeEach(async ({ request }) => {
    cashAfterId = await highestCashId(request);
  });

  test.afterEach(async ({ request }) => {
    await restoreReadbackTrade(request, cashAfterId);
    await setWaivedTradeOffer(request, false);
  });

  test('planting and restoring the read-back offer leaves a leftover waived offer alone', async ({ request }) => {
    const { teams } = await setWaivedTradeOffer(request, true);
    const waivedRows = async () => ({
      items: await getSavedRows(request, 'trade-items', { offer: 9102 }),
      waived: await getSavedRows(request, 'player', { pid: 200002545 }),
      other: await getSavedRows(request, 'player', { pid: 10 }),
    });
    const before = await waivedRows();
    expect(before.items).toHaveLength(2);
    expect(Number(before.waived[0]?.teamid)).toBe(teams.waived);

    // The accept test starts with a restore, before it has planted anything.
    await restoreReadbackTrade(request, cashAfterId);
    expect(await waivedRows(), 'a restore with nothing planted').toEqual(before);

    await plantReadbackTrade(request);
    await restoreReadbackTrade(request, cashAfterId);
    expect(await waivedRows(), 'a plant and restore').toEqual(before);
  });

  test('removing the waived offer leaves a leftover read-back offer alone', async ({ request }) => {
    await restoreReadbackTrade(request, cashAfterId);
    const planted = await plantReadbackTrade(request);
    const before = await getSavedRows(request, 'trade-items', { offer: planted.offerId });
    expect(before).toHaveLength(3);

    await setWaivedTradeOffer(request, true);
    await setWaivedTradeOffer(request, false);

    expect(await getSavedRows(request, 'trade-items', { offer: planted.offerId })).toEqual(before);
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
