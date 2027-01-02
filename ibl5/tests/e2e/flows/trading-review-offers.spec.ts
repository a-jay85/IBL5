import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { gotoWithRetry } from '../helpers/navigation';
import { clearTradeOffers, resetTradeOffers } from '../helpers/cleanup';

// This spec deletes and re-seeds the trade-review offers (1-6), which other
// trading specs read. It is in the `mutators` project (playwright.config.ts).

test.describe('Trade review: offers present vs empty', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ appState }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test.afterAll(async ({ request }) => {
    await resetTradeOffers(request);
  });

  test('shows offer card when offers exist', async ({ page, request }) => {
    await resetTradeOffers(request);
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    // Seed offer 1 (Stars <-> Metros) renders as its own card; exact match skips #10+.
    await expect(page.getByText('Trade Offer #1', { exact: true })).toBeVisible();
  });

  test('shows empty-state message when no offers', async ({ page, request }) => {
    await clearTradeOffers(request);
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    await expect(page.locator('.trading-review-wrapper')).toBeVisible();
    await expect(page.locator('.trade-offer-card:not([data-trade-note])')).toHaveCount(0);
    // The partner-selection table still renders below the empty offer list.
    await expect(page.locator('.trading-team-select tbody')).toContainText('Stars');
    await assertNoPhpErrors(page, 'trade review empty state');
  });
});
