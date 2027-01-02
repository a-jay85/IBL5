import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { gotoWithRetry } from '../helpers/navigation';
import { getTradeNoteState, setCashLegOffer } from '../helpers/test-state';

const REVIEW_URL = 'modules.php?name=Trading&op=reviewtrade';

// Both tests share offer 9103, so they must not run side by side.
test.describe.configure({ mode: 'serial' });

test.describe('Trade accept: a cash leg is booked or the trade is called off', () => {
  test.beforeEach(async ({ appState }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test.afterEach(async ({ request }) => {
    await setCashLegOffer(request, 'off');
  });

  test('accepting a cash offer books both ledger rows', async ({ page, request }) => {
    await setCashLegOffer(request, 'good');
    await gotoWithRetry(page, REVIEW_URL);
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

  test('accepting a cash offer with no cash row calls the whole trade off', async ({ page, request }) => {
    const { players } = await setCashLegOffer(request, 'no-cash-row');
    await gotoWithRetry(page, REVIEW_URL);
    const offer = page.locator('.trade-offer-card').filter({
      has: page.locator('[data-preview-offer="9103"]'),
    });
    await expect(offer).toHaveCount(1);
    await Promise.all([
      page.waitForURL(/result=auto_rejected/),
      offer.locator('.ibl-btn--success').click(),
    ]);
    await assertNoPhpErrors(page, 'after called-off cash accept');
    await expect(offer).toHaveCount(0);

    const note = page.locator('.trade-offer-card[data-trade-note="9103"]');
    await expect(note).toContainText('This trade is no longer valid:');
    await expect(note).not.toContainText('Nothing in this offer');
    await expect(note).toContainText('The cash from the Stars to the Metros could not be paid, because the site has no saved amount for it.');
    for (const player of players) {
      await expect(note).toContainText(player.name);
    }
    await expect(note).toContainText('The Metros send 100 in cash to the Stars');
    await expect(note).toContainText('The Stars send cash to the Metros, but the site has no record of the amount.');
    await expect(note.getByRole('button')).toHaveText(['Dismiss']);
    await expect(note.getByRole('button')).toHaveClass('ibl-btn ibl-btn--neutral');

    for (const player of players) {
      const state = await getTradeNoteState(request, { offerId: 9103, ...player });
      expect(state).toEqual({ offerRows: 0, playerTeamId: player.teamid, noteTeams: ['Metros', 'Stars'] });
    }

    await note.getByRole('button', { name: 'Dismiss' }).click();
    await expect(page).toHaveURL(/result=note_dismissed/);
    await expect(note).toHaveCount(0);
    const dismissed = await getTradeNoteState(request, { offerId: 9103, ...players[0] });
    expect(dismissed.noteTeams).toEqual(['Stars']);

    const after = await setCashLegOffer(request, 'off');
    expect(after.ledger).toEqual([]);
    expect(after.approvals).toEqual([]);
  });
});
