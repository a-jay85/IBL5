import { test, expect } from '../fixtures/auth';
import { assertNoA11yViolations } from '../helpers/accessibility';
import { gotoWithRetry } from '../helpers/navigation';
import { assertNoPhpErrors } from '../helpers/php-errors';
import {
  cleanUpTradeNoteOffer,
  createTradeNoteOffer,
  getTradeNoteState,
  waiveTradeNotePlayer,
  type TradeNoteOffer,
} from '../helpers/test-state';
import type { APIRequestContext, Page } from '@playwright/test';

// Each test makes its own player and offer. Trading specs clear the offer tables,
// so this spec is in the `mutators` project (playwright.config.ts). The CI user's
// team is the Metros.

const REVIEW_URL = 'modules.php?name=Trading&op=reviewtrade';
const DISMISS_URL = 'modules/Trading/dismisstradenote.php';
/** The stored note ci-seed.sql gives the Metros. No spec dismisses it. */
const SEEDED_NOTE_ID = 900001;

const created: TradeNoteOffer[] = [];

async function makeOffer(
  request: APIRequestContext,
  sender: string,
  receiver: string,
  waived: boolean,
): Promise<TradeNoteOffer> {
  const offer = await createTradeNoteOffer(request, sender, receiver, waived);
  created.push(offer);
  return offer;
}

const noteCard = (page: Page, offerId: number) =>
  page.locator(`[data-trade-note="${offerId}"]`);

const offerForms = (page: Page, formName: string, offerId: number) =>
  page.locator(`form[name="${formName}"]:has(input[name="offer"][value="${offerId}"])`);

test.describe('Trade offers: auto-reject note', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ appState }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test.afterEach(async ({ request }) => {
    for (const offer of created.splice(0)) {
      await cleanUpTradeNoteOffer(request, offer);
    }
  });

  test('dismiss clears only my note', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Stars', 'Metros', true);
    await gotoWithRetry(page, REVIEW_URL);

    const card = noteCard(page, offer.offerId);
    await expect(card).toContainText(offer.name);
    await expect(card.getByRole('button')).toHaveCount(1);
    await expect(offerForms(page, 'tradeaccept', offer.offerId)).toHaveCount(0);
    await expect(offerForms(page, 'tradereject', offer.offerId)).toHaveCount(0);

    await card.getByRole('button', { name: 'Dismiss' }).click();
    await expect(page).toHaveURL(/result=note_dismissed/);
    await gotoWithRetry(page, REVIEW_URL);
    await expect(noteCard(page, offer.offerId)).toHaveCount(0);
    await assertNoPhpErrors(page, 'after trade note dismiss');

    const state = await getTradeNoteState(request, offer);
    expect(state.offerRows).toBe(0);
    expect(state.noteTeams).toEqual(['Stars']);
  });

  test('stale Accept lands on the note', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Stars', 'Metros', false);
    await gotoWithRetry(page, REVIEW_URL);
    const accept = offerForms(page, 'tradeaccept', offer.offerId).getByRole('button', { name: 'Accept' });
    await expect(accept).toBeVisible();
    const before = await getTradeNoteState(request, offer);

    await waiveTradeNotePlayer(request, offer.pid);
    await accept.click();

    await expect(page).toHaveURL(/result=auto_rejected/);
    await expect(noteCard(page, offer.offerId)).toContainText(offer.name);
    const after = await getTradeNoteState(request, offer);
    expect(after.playerTeamId).toBe(before.playerTeamId);
    expect(after.offerRows).toBe(0);
    expect(after.noteTeams).toEqual(['Metros', 'Stars']);
  });

  test('stale Reject lands on the note', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Stars', 'Metros', false);
    await gotoWithRetry(page, REVIEW_URL);
    const reject = offerForms(page, 'tradereject', offer.offerId).getByRole('button', { name: 'Reject' });
    await expect(reject).toBeVisible();

    await waiveTradeNotePlayer(request, offer.pid);
    await reject.click();

    await expect(page).toHaveURL(/result=auto_rejected/);
    await expect(noteCard(page, offer.offerId)).toContainText(offer.name);
    const after = await getTradeNoteState(request, offer);
    expect(after.offerRows).toBe(0);
    expect(after.noteTeams).toEqual(['Metros', 'Stars']);
  });

  test('stale withdraw by the offering GM lands on the note', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Metros', 'Stars', false);
    await gotoWithRetry(page, REVIEW_URL);
    const withdraw = offerForms(page, 'tradereject', offer.offerId).getByRole('button', { name: 'Reject' });
    await expect(withdraw).toBeVisible();

    await waiveTradeNotePlayer(request, offer.pid);
    await withdraw.click();

    await expect(page).toHaveURL(/result=auto_rejected/);
    await expect(noteCard(page, offer.offerId)).toContainText(offer.name);
    const after = await getTradeNoteState(request, offer);
    expect(after.offerRows).toBe(0);
    expect(after.noteTeams).toEqual(['Metros', 'Stars']);
  });

  test('a called-off offer keeps the live card, with a gray Dismiss button of the same size', async ({ page, request }) => {
    const live = await makeOffer(request, 'Stars', 'Metros', false);
    const dead = await makeOffer(request, 'Stars', 'Metros', true);
    await gotoWithRetry(page, REVIEW_URL);

    const card = noteCard(page, dead.offerId);
    await expect(card).toContainText(`Trade Offer #${dead.offerId}`);
    await expect(card).toContainText(`The Stars put ${dead.name} on waivers.`);
    const line = card.locator('p', { hasText: 'The Stars send' });
    await expect(line).toContainText(dead.name);
    // The card reads top to bottom: why, then what, then the button.
    const paragraphs = card.locator('p');
    await expect(paragraphs.nth(0)).toHaveText('This trade is no longer valid:');
    await expect(paragraphs.nth(1)).toHaveText(`The Stars put ${dead.name} on waivers.`);
    await expect(paragraphs.nth(2)).toHaveText('The offer was:');
    const edges = await card.evaluate((el) => {
      const paragraphs = el.querySelectorAll('p');
      const rect = (node: Element) => node.getBoundingClientRect();
      return {
        headerBottom: rect(el.querySelector('.trade-offer-card__header')!).bottom,
        firstTop: rect(paragraphs[0]).top,
        lastBottom: rect(paragraphs[paragraphs.length - 1]).bottom,
        buttonTop: rect(el.querySelector('button')!).top,
        lineGap: rect(paragraphs[1]).top - rect(paragraphs[0]).bottom,
        blockGap: rect(paragraphs[2]).top - rect(paragraphs[1]).bottom,
        offerLineGap: rect(paragraphs[3]).top - rect(paragraphs[2]).bottom,
      };
    });
    expect(edges.buttonTop).toBeGreaterThanOrEqual(edges.lastBottom);
    expect(edges.firstTop - edges.headerBottom).toBeLessThan(24);
    // The reasons and the offer read as two blocks: lines sit close, the blocks sit apart.
    expect(edges.lineGap).toBeLessThanOrEqual(4);
    expect(edges.offerLineGap).toBeLessThanOrEqual(4);
    // The gap between the blocks matches the gap under the card title.
    expect(Math.abs(edges.blockGap - (edges.firstTop - edges.headerBottom))).toBeLessThanOrEqual(1);
    expect(edges.blockGap).toBeGreaterThan(edges.lineGap + 4);

    const accept = offerForms(page, 'tradeaccept', live.offerId).getByRole('button', { name: 'Accept' });
    const dismiss = card.getByRole('button', { name: 'Dismiss' });
    await expect(dismiss).toHaveClass('ibl-btn ibl-btn--neutral');
    const box = (button: typeof accept) =>
      button.evaluate((el) => {
        const style = getComputedStyle(el);
        return [el.getBoundingClientRect().height, style.fontSize, style.padding];
      });
    expect(await box(dismiss)).toEqual(await box(accept));
  });

  test('dismiss without a token is refused', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Stars', 'Metros', true);

    const response = await page.request.post(DISMISS_URL, {
      form: { offer: String(offer.offerId) },
      maxRedirects: 0,
    });
    expect(response.headers()['location'] ?? '').toContain('error=');

    const state = await getTradeNoteState(request, offer);
    expect(state.offerRows).toBe(1);
    expect(state.noteTeams).toEqual([]);
  });

  test('a team outside the offer cannot dismiss', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Cougars', 'Stars', true);
    await gotoWithRetry(page, REVIEW_URL);
    const token = await noteCard(page, SEEDED_NOTE_ID).locator('input[name="_csrf_token"]').inputValue();

    const response = await page.request.post(DISMISS_URL, {
      form: { _csrf_token: token, offer: String(offer.offerId) },
      maxRedirects: 0,
    });
    expect(response.headers()['location'] ?? '').toContain('result=note_missing');

    const state = await getTradeNoteState(request, offer);
    expect(state.offerRows).toBe(1);
    expect(state.noteTeams).toEqual([]);
  });

  test('note passes accessibility and phone width', async ({ page, request }) => {
    const offer = await makeOffer(request, 'Stars', 'Metros', true);
    await page.setViewportSize({ width: 375, height: 812 });
    await gotoWithRetry(page, REVIEW_URL);

    const card = noteCard(page, offer.offerId);
    await expect(card).toBeVisible();
    await assertNoA11yViolations(page, 'on the trade note card', {
      include: `[data-trade-note="${offer.offerId}"]`,
    });

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    const dismiss = card.getByRole('button', { name: 'Dismiss' });
    await dismiss.scrollIntoViewIfNeeded();
    await expect(dismiss).toBeInViewport({ ratio: 1 });
  });
});
