import { test, expect } from '../fixtures/auth';
import type { Page } from '@playwright/test';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { gotoWithRetry } from '../helpers/navigation';
import { submitFormAndAssertEffect } from '../helpers/submit-form';
import {
  buildFormBody,
  collectNewOfferIds,
  collectOfferIdSet,
  type FormData,
} from '../helpers/trading';

/**
 * The trade submit endpoint saves an offer only when each checked player and
 * pick belongs to the side that sends it. Every row id comes from the live form,
 * so the spec needs no seed rows of its own.
 */

// Serial: each test compares the offer list before and after its own submit.
test.describe.configure({ mode: 'serial' });

const MAKE_ENDPOINT = '/ibl5/modules/Trading/maketradeoffer.php';
const REFUSAL_TEXT = 'no longer belongs to the team sending it';

/** Extract all form field data from the currently-loaded trade offer form. */
async function extractFormData(page: Page): Promise<FormData> {
  return page.evaluate(() => {
    const form = document.querySelector(
      'form[name="Trade_Offer"]',
    ) as HTMLFormElement;
    const cfg = (window as unknown as Record<string, unknown>)
      .IBL_TRADE_CONFIG as Record<string, unknown>;

    const read = (name: string): string | null =>
      form.querySelector<HTMLInputElement>(`input[name="${name}"]`)?.value ?? null;

    const fieldsCounter = parseInt(read('fieldsCounter') ?? '0', 10);
    const fields: FormData['fields'] = [];

    for (let k = 0; k < fieldsCounter; k++) {
      fields.push({
        index: read(`index${k}`) ?? '0',
        type: read(`type${k}`) ?? '0',
        contract: read(`contract${k}`) ?? '0',
        hasCheckbox:
          form.querySelector(`input[name="check${k}"][type="checkbox"]`) !== null,
      });
    }

    return {
      offeringTeam: read('offeringTeam') ?? '',
      listeningTeam: read('listeningTeam') ?? '',
      switchCounter: cfg.switchCounter as number,
      fieldsCounter,
      cashStartYear: cfg.cashStartYear as number,
      cashEndYear: cfg.cashEndYear as number,
      fields,
    };
  });
}

/** Extract the CSRF token from the trading form on the current page. */
async function getCsrfToken(page: Page): Promise<string> {
  const token = await page
    .locator('form[name="Trade_Offer"] input[name="_csrf_token"]')
    .getAttribute('value');
  return token ?? '';
}

/**
 * First checkable pick on one side, or the first checkable row when that side
 * has no pick. A pick leaves the cap and the roster count alone.
 */
function chooseRow(fd: FormData, side: 'user' | 'partner'): number | undefined {
  const rows = fd.fields
    .map((field, k) => ({ field, k }))
    .filter(
      ({ field, k }) =>
        field.hasCheckbox && (side === 'user' ? k < fd.switchCounter : k >= fd.switchCounter),
    );

  return (rows.find(({ field }) => field.type === '0') ?? rows[0])?.k;
}

/**
 * A swap of picks leaves both salary totals alone, so a side that is already
 * over the hard cap gets the cap refusal on every offer. Real league data has
 * such teams.
 */
function bothSidesUnderCap(fd: FormData, hardCap: number): boolean {
  const total = (from: number, to: number): number =>
    fd.fields.slice(from, to).reduce((sum, field) => sum + (parseInt(field.contract, 10) || 0), 0);

  return total(0, fd.switchCounter) <= hardCap && total(fd.switchCounter, fd.fieldsCounter) <= hardCap;
}

interface OfferForm {
  fd: FormData;
  url: string;
  userRow: number;
  partnerRow: number;
}

/** Open partner forms in turn until one can take an offer from both sides. */
async function openOfferForm(page: Page): Promise<OfferForm> {
  await gotoWithRetry(page, 'modules.php?name=Trading');
  const hrefs = await page
    .locator('.trading-team-select a')
    .evaluateAll((links) => links.map((link) => link.getAttribute('href') ?? ''));

  let found: OfferForm | null = null;
  for (const href of hrefs.slice(0, 10)) {
    await page.goto(href);
    await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();
    const fd = await extractFormData(page);
    const hardCap = await page.evaluate(
      () => (window as unknown as { IBL_TRADE_CONFIG: { hardCap: number } }).IBL_TRADE_CONFIG.hardCap,
    );
    const userRow = chooseRow(fd, 'user');
    const partnerRow = chooseRow(fd, 'partner');
    if (userRow !== undefined && partnerRow !== undefined && bothSidesUnderCap(fd, hardCap)) {
      found = { fd, url: page.url(), userRow, partnerRow };
      break;
    }
  }

  expect(found, 'some trade form must have a checkable row and cap room on both sides').not.toBeNull();
  return found as OfferForm;
}

/** Open the tab that holds a row, then tick its checkbox the way a GM does. */
async function tickRow(page: Page, fd: FormData, row: number): Promise<void> {
  const box = `input[type="checkbox"][name="check${row}"]`;
  const team = page
    .locator('form[name="Trade_Offer"] details.trading-roster-details')
    .filter({ has: page.locator(box) });
  await team.getByRole('tab', { name: fd.fields[row].type === '0' ? 'Picks' : 'Players' }).click();
  await team.locator(box).check();
}

/** Withdraw offers with the review page's own button, which carries its CSRF token. */
async function withdrawOffers(page: Page, offerIds: number[]): Promise<void> {
  for (const offerId of offerIds) {
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    const card = page.locator('.trade-offer-card').filter({
      has: page.locator(`[data-preview-offer="${offerId}"]`),
    });
    await Promise.all([
      page.waitForURL(/result=trade_rejected/),
      card.locator('.ibl-btn--danger').click(),
    ]);
  }
}

test.describe('Trade offer ownership: the sending side must own each checked asset', () => {
  /** Offers that existed before the test; null until the test has read them. */
  let before: Set<number> | null = null;

  test.beforeEach(async ({ appState }) => {
    before = null;
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test.afterEach(async ({ page }) => {
    const snapshot = before;
    const created = snapshot === null ? [] : await collectNewOfferIds(page, snapshot);
    await withdrawOffers(page, created);
  });

  test("forged POST naming the partner's asset as the user's own is refused", async ({ page }) => {
    const { fd, partnerRow } = await openOfferForm(page);
    const body = buildFormBody(fd, [], undefined, undefined, await getCsrfToken(page));
    body['index0'] = fd.fields[partnerRow].index;
    body['type0'] = fd.fields[partnerRow].type;
    body['check0'] = 'on';
    // The cap check runs first and reads salaries from the POST. Zero them all
    // so only the ownership check can refuse this offer.
    for (let k = 0; k < fd.fieldsCounter; k++) {
      body[`contract${k}`] = '0';
    }
    before = await collectOfferIdSet(page);

    const response = await page.request.post(MAKE_ENDPOINT, { form: body });

    expect(response.url()).toContain('error=');
    expect(await response.text()).toContain(REFUSAL_TEXT);
    expect(await collectNewOfferIds(page, before), 'a refused offer must not be saved').toEqual([]);
    await assertNoPhpErrors(page, 'after a refused forged offer');
  });

  test('offer with one owned asset from each side is sent', async ({ page }) => {
    const { fd, url, userRow, partnerRow } = await openOfferForm(page);
    const existing = await collectOfferIdSet(page);
    before = existing;
    await page.goto(url);

    await tickRow(page, fd, userRow);
    await tickRow(page, fd, partnerRow);

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        await Promise.all([
          page.waitForURL(/result=offer_sent/),
          page.locator('form[name="Trade_Offer"] button[type="submit"]').click(),
        ]);
      },
      expectSameSpot: async () => {
        await expect(page.locator('.ibl-alert--success')).toBeVisible();
        await assertNoPhpErrors(page, 'after sending an offer of owned assets');
      },
      readBack: async () => {
        expect(await collectNewOfferIds(page, existing)).toHaveLength(1);
      },
    });
  });

  test('refusal shows two lines on the fresh form and keeps the ticked boxes', async ({ page }) => {
    const { fd, url, userRow, partnerRow } = await openOfferForm(page);
    before = await collectOfferIdSet(page);
    await page.goto(url);
    await tickRow(page, fd, userRow);
    await tickRow(page, fd, partnerRow);

    // The same partner asset ends up checked on both sides, as if the GM's row
    // had moved. Zero salaries so the cap check cannot refuse first.
    await page.locator('form[name="Trade_Offer"]').evaluate(
      (form, { row, index, type }) => {
        const input = (name: string): HTMLInputElement =>
          form.querySelector<HTMLInputElement>(`input[name="${name}"]`) as HTMLInputElement;
        input(`index${row}`).value = index;
        input(`type${row}`).value = type;
        form
          .querySelectorAll<HTMLInputElement>('input[name^="contract"]')
          .forEach((contract) => (contract.value = '0'));
      },
      { row: userRow, index: fd.fields[partnerRow].index, type: fd.fields[partnerRow].type },
    );

    await Promise.all([
      page.waitForURL(/error=/),
      page.locator('form[name="Trade_Offer"] button[type="submit"]').click(),
    ]);

    const alert = page.locator('.ibl-alert--error');
    await expect(alert).toContainText(REFUSAL_TEXT);
    // innerText follows the CSS, so this fails without the newline or without pre-line.
    expect((await alert.innerText()).split('\n')).toEqual([
      'Your trade offer was not sent because one of the checked items no longer belongs to the team sending it, or the player is on waivers or has retired.',
      'Check your players and picks, then send the offer again.',
    ]);
    await expect(alert).not.toContainText('Reload');

    await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();
    await expect(page.locator(`input[type="checkbox"][name="check${partnerRow}"]`)).toBeChecked();
    expect(await collectNewOfferIds(page, before), 'a refused offer must not be saved').toEqual([]);
    await assertNoPhpErrors(page, 'after a refused offer');
  });

  test('forged POST without a CSRF token saves nothing', async ({ page }) => {
    const { fd, userRow, partnerRow } = await openOfferForm(page);
    const body = buildFormBody(fd, [userRow, partnerRow]);
    before = await collectOfferIdSet(page);

    const response = await page.request.post(MAKE_ENDPOINT, { form: body });

    expect(response.url()).not.toContain('result=offer_sent');
    expect(await response.text()).toContain('Invalid or expired form submission');
    expect(await collectNewOfferIds(page, before), 'a refused offer must not be saved').toEqual([]);
  });
});
