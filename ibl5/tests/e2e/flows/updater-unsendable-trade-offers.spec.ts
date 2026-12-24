import { test, expect } from '../fixtures/auth';
import { setState, setStaleTradeOffer } from '../helpers/test-state';
import { runUpdater } from '../helpers/updater';

// E2E test for DeclineUnsendableTradesStep: pressing "Update All The Things"
// declines a pending offer whose sender no longer holds one of its players.
//
// Offer 9101 has the Stars send pid 24, a Cougars player. The review page shows
// it to the Metros until the pipeline removes it.
//
// Listed in the `mutators` project: the updater rewrites shared rows, and it
// would remove offer 9101 from under trading-submission's stale-offer test.
test.describe.configure({ mode: 'serial', timeout: 120_000 });

test.describe('Updater: unsendable trade offers', () => {
  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    // The button only renders in some phases, and the LCP reads the phase from the DB.
    const result = await setState(request, { 'Current Season Phase': 'Regular Season' });
    previousSettings = result.previous;
  });

  test.afterEach(async ({ request }) => {
    // Later specs in this project rely on the phase this one found.
    await setState(request, previousSettings);
    await setStaleTradeOffer(request, false);
  });

  test('pressing the updater declines a dead offer', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await setStaleTradeOffer(request, true);

    const deadCard = page.locator('.trade-offer-card').filter({
      has: page.locator('[data-preview-offer="9101"]'),
    });
    await page.goto('modules.php?name=Trading&op=reviewtrade');
    await expect(deadCard).toHaveCount(1);

    await runUpdater(page);

    await expect(page.getByText('Unsendable trade offers declined', { exact: true })).toBeVisible({
      timeout: 60_000,
    });
    await expect(page.locator('body')).toContainText('offer 9101: The Stars no longer have');

    await page.goto('modules.php?name=Trading&op=reviewtrade');
    await expect(deadCard).toHaveCount(0);
  });
});
