import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { gotoWithRetry } from '../helpers/navigation';
import { setCashLegOffer } from '../helpers/test-state';

// Both tests share offer 9103, so they must not run side by side.
test.describe.configure({ mode: 'serial' });

test.describe('Trade accept: a cash leg is booked or the trade is refused', () => {
  test.beforeEach(async ({ appState }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test.afterEach(async ({ request }) => {
    await setCashLegOffer(request, 'off');
  });

  test('accepting a cash offer books both ledger rows', async ({ page, request }) => {
    await setCashLegOffer(request, 'good');
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    const card = page.locator('.trade-offer-card').filter({
      has: page.locator('[data-preview-offer="9103"]'),
    });
    await expect(card).toHaveCount(1);
    await Promise.all([
      page.waitForURL(/result=trade_accepted/),
      card.locator('.ibl-btn--success').click(),
    ]);
    await assertNoPhpErrors(page, 'after cash accept');
    await expect(page.locator('.ibl-alert--success')).toContainText('Trade accepted!');

    const after = await setCashLegOffer(request, 'off');
    expect(after.ledger).toEqual([
      { team: 'Stars', salary_yr1: 100 },
      { team: 'Metros', salary_yr1: -100 },
    ]);
    expect(after.approvals).toEqual(['completed']);
  });

  test('accepting a cash offer with no cash row is refused and stays pending', async ({ page, request }) => {
    await setCashLegOffer(request, 'no-cash-row');
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    const card = page.locator('.trade-offer-card').filter({
      has: page.locator('[data-preview-offer="9103"]'),
    });
    await expect(card).toHaveCount(1);
    await Promise.all([
      page.waitForURL(/result=accept_error/),
      card.locator('.ibl-btn--success').click(),
    ]);
    await assertNoPhpErrors(page, 'after refused cash accept');
    await expect(page.locator('.ibl-alert--error')).toContainText(
      'The cash in this trade could not be recorded',
    );

    const after = await setCashLegOffer(request, 'off');
    expect(after.ledger).toEqual([]);
    expect(after.approvals).toEqual(['Metros']);
  });
});
