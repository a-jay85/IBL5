/**
 * Trading E2E helpers.
 *
 * Shared trade-form plumbing consumed by `flows/trading.spec.ts` and
 * `flows/trading-submission.spec.ts`. Extracted verbatim from those specs so
 * both files reference one copy: `navigateToTradeForm` (form navigation),
 * `buildFormBody` (POST body assembly), `collectNewOfferIds` (review-page id
 * diff), and `rejectOfferSafe` (best-effort cleanup). The `FormData` /
 * `FormField` shapes the body builder depends on live here too.
 */
import { expect } from '../fixtures/base';
import type { Page, APIRequestContext } from '@playwright/test';
import { gotoWithRetry } from './navigation';
import { fetchToken } from './csrf';

export interface FormField {
  index: string;
  type: string;
  contract: string;
  hasCheckbox: boolean;
}

export interface FormData {
  offeringTeam: string;
  listeningTeam: string;
  switchCounter: number;
  fieldsCounter: number;
  cashStartYear: number;
  cashEndYear: number;
  fields: FormField[];
}

/**
 * Navigate to the trade offer form by picking the first available partner.
 */
export async function navigateToTradeForm(page: Page): Promise<void> {
  await gotoWithRetry(page, 'modules.php?name=Trading');

  const firstTeamLink = page.locator('.trading-team-select a').first();
  await expect(firstTeamLink).toBeVisible();
  // Use goto() with the href instead of click() — click() triggers navigation
  // that can time out under concurrency with parallel workers.
  const href = await firstTeamLink.getAttribute('href');
  await page.goto(href!);
  await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();
}

/**
 * Build the POST form body from extracted form data, checking specified indices.
 */
export function buildFormBody(
  formData: FormData,
  checkedIndices: number[],
  userCash?: Record<number, number>,
  partnerCash?: Record<number, number>,
  csrfToken?: string,
): Record<string, string> {
  const body: Record<string, string> = {
    offeringTeam: formData.offeringTeam,
    listeningTeam: formData.listeningTeam,
    switchCounter: String(formData.switchCounter),
    fieldsCounter: String(formData.fieldsCounter),
  };

  if (csrfToken) {
    body['_csrf_token'] = csrfToken;
  }

  for (let k = 0; k < formData.fieldsCounter; k++) {
    const field = formData.fields[k];
    body[`index${k}`] = field.index;
    body[`type${k}`] = field.type;
    body[`contract${k}`] = field.contract;
    if (checkedIndices.includes(k)) {
      body[`check${k}`] = 'on';
    }
  }

  for (let i = 0; i < 7; i++) {
    body[`userSendsCash${i}`] = String(userCash?.[i] ?? 0);
    body[`partnerSendsCash${i}`] = String(partnerCash?.[i] ?? 0);
  }

  return body;
}

/**
 * Collect all offer IDs from the review page that are NOT in the exclusion set.
 */
export async function collectNewOfferIds(
  page: Page,
  excludeIds: Set<number>,
): Promise<number[]> {
  await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
  const buttons = page.locator('[data-preview-offer]');
  const count = await buttons.count();
  const ids: number[] = [];
  for (let i = 0; i < count; i++) {
    const idStr = await buttons.nth(i).getAttribute('data-preview-offer');
    const id = parseInt(idStr ?? '0', 10);
    if (!excludeIds.has(id)) {
      ids.push(id);
    }
  }
  return ids;
}

/**
 * Collect all offer IDs currently on the review page as a Set.
 *
 * Unlike `collectNewOfferIds`, this collects every visible offer with no
 * exclusion filter — use it to snapshot the full offer set before an action,
 * then diff against the result to find what changed.
 */
export async function collectOfferIdSet(page: Page): Promise<Set<number>> {
  await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
  const buttons = page.locator('[data-preview-offer]');
  const count = await buttons.count();
  const ids = new Set<number>();
  for (let i = 0; i < count; i++) {
    const idStr = await buttons.nth(i).getAttribute('data-preview-offer');
    ids.add(parseInt(idStr ?? '0', 10));
  }
  return ids;
}

/**
 * Cookie header that renders the review page even when the database has trading
 * closed: the `request` fixture does not carry the `appState` override cookie.
 * An explicit header replaces the cookie jar, so the jar cookies are repeated.
 */
async function tradingOpenCookie(request: APIRequestContext): Promise<string> {
  const { cookies } = await request.storageState();
  const override = encodeURIComponent(
    JSON.stringify({ 'Current Season Phase': 'Free Agency' }),
  );
  return [
    ...cookies
      .filter((cookie) => cookie.name !== '_test_overrides')
      .map((cookie) => `${cookie.name}=${cookie.value}`),
    `_test_overrides=${override}`,
  ].join('; ');
}

/**
 * Reject a trade offer via API POST for cleanup.
 *
 * An already-processed offer is a no-op. Every other failure throws, so a
 * cleanup that left the offer in the database is visible.
 */
export async function rejectOfferSafe(
  request: APIRequestContext,
  offerId: number,
): Promise<void> {
  const reviewPath = 'modules.php?name=Trading&op=reviewtrade';
  const headers = { Cookie: await tradingOpenCookie(request) };
  const review = await (await request.get(reviewPath, { headers })).text();
  // Only a rendered review page proves a missing card means the offer is gone.
  // With no cards left it also has no reject form to take a token from.
  if (
    review.includes('trading-review-wrapper') &&
    !review.includes(`data-preview-offer="${offerId}"`)
  ) {
    return;
  }

  const token = await fetchToken(request, reviewPath, 'tradereject', headers);
  const response = await request.post(
    '/ibl5/modules/Trading/rejecttradeoffer.php',
    { form: { offer: String(offerId), _csrf_token: token }, maxRedirects: 0 },
  );
  const location = response.headers()['location'] ?? '';
  if (!/[?&]result=(trade_rejected|already_processed)(&|$)/.test(location)) {
    throw new Error(
      `cleanup reject of offer ${offerId} failed: ` +
        `status ${response.status()}, location "${location}"`,
    );
  }
}
