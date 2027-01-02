import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import {
  getContractState,
  resetDraftPick,
  resetExtension,
  resetRookieOption,
  resetTradeOffers,
} from '../helpers/cleanup';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { getVotes, resetVote } from '../helpers/test-state';
import { collectOfferIdSet, navigateToTradeForm } from '../helpers/trading';
import { expandVotingCategory } from '../helpers/voting';

/**
 * backlog#2688 and #2713: every IBL-only write is refused when the league is Olympics.
 *
 * Each test opens the form in IBL context, switches the league cookie to
 * Olympics, then presses the real button. That is the stale-tab case, so the
 * CSRF token is valid and only the league guard can stop the write. Each test
 * reads the IBL data back to prove nothing changed.
 *
 * The IBL success press for each button lives in draft, rookie-option-submission,
 * contract-extension-submission, voting-submission and trading-submission specs.
 * The free agency admin and offer refusals live in free-agency-submission.spec.ts,
 * the only spec allowed to write ibl_fa_offers.
 *
 * Listed in the mutators project: it reads the draft slot, pid=30,
 * pid=200000032 and the Metros vote stamps that other specs write.
 */

test.describe.configure({ mode: 'serial' });

const EXTENSION_PID = 30;
const ROOKIE_PID = 200000032;
// League\IblOnlyActionGuard::REFUSAL_TEXT
const IBL_ONLY_REFUSAL = 'You are viewing the Olympics, so nothing was changed.';

async function switchToOlympics(page: Page): Promise<void> {
  await page.context().addCookies([
    { name: 'ibl_league', value: 'olympics', domain: new URL(page.url()).hostname, path: '/' },
  ]);
}

async function switchToIbl(page: Page): Promise<void> {
  await page.context().clearCookies({ name: 'ibl_league' });
}

/** Collects the status of every page or HTMX response from here on. */
function watchStatuses(page: Page): number[] {
  const statuses: number[] = [];
  page.on('response', (response) => {
    if (['document', 'fetch', 'xhr'].includes(response.request().resourceType())) {
      statuses.push(response.status());
    }
  });
  return statuses;
}

async function expectNoServerError(page: Page, statuses: number[], context: string): Promise<void> {
  expect(statuses.length, 'the press must reach the server').toBeGreaterThan(0);
  expect(Math.max(...statuses)).toBeLessThan(500);
  await assertNoPhpErrors(page, context);
}

test.describe('Olympics refusal: rookie option', () => {
  test.afterEach(async ({ request }) => {
    await resetRookieOption(request, ROOKIE_PID);
  });

  test('rookie option press is refused and writes nothing', async ({ appState, page, request }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    await page.goto(`modules.php?name=Player&pa=rookieoption&pid=${ROOKIE_PID}`);
    const before = await getContractState(request, ROOKIE_PID);
    const button = page.locator('form[name="RookieExtend"] button[type="submit"]');
    await expect(button).toBeVisible();

    await switchToOlympics(page);
    const statuses = watchStatuses(page);
    await button.click();
    await page.waitForURL(/[?&](error|result)=/);

    const url = new URL(page.url());
    expect(url.searchParams.get('pa')).toBe('rookieoption');
    expect(url.searchParams.get('error')).toBe('Rookie options are not available in the Olympics.');
    await expect(page.getByRole('alert')).toHaveText('Rookie options are not available in the Olympics.');
    await expectNoServerError(page, statuses, 'after refused rookie option');
    expect(await getContractState(request, ROOKIE_PID)).toEqual(before);
  });
});

test.describe('Olympics refusal: contract extension', () => {
  test.afterEach(async ({ request }) => {
    await resetExtension(request, EXTENSION_PID);
  });

  test('extension press is refused and writes nothing', async ({ appState, page, request }) => {
    await appState({ 'Current Season Phase': 'Regular Season', 'Current Season Ending Year': '2026' });
    await page.goto(`modules.php?name=Player&pa=negotiate&pid=${EXTENSION_PID}`);
    const before = await getContractState(request, EXTENSION_PID);

    // Offer exactly the shown demands, so a missing guard would process a real offer.
    const form = page.locator('form[name="ExtensionOffer"]');
    const cells = page.locator('.offer-salary-cell__value');
    await expect(cells.first()).toBeVisible();
    const demands = (await cells.allTextContents()).map((text) => text.trim());
    for (let year = 1; year <= 5; year++) {
      await form.locator(`input[name="offerYear${year}"]`).fill(demands[year - 1] ?? '0');
    }

    await switchToOlympics(page);
    const statuses = watchStatuses(page);
    await form.getByRole('button', { name: 'Offer Extension' }).click();
    await page.waitForURL(/[?&]result=extension_/);

    const url = new URL(page.url());
    expect(url.searchParams.get('pa')).toBe('negotiate');
    expect(url.searchParams.get('result')).toBe('extension_error');
    expect(url.searchParams.get('msg')).toBe('Contract extensions are not available in the Olympics.');
    await expectNoServerError(page, statuses, 'after refused extension');
    await expect(page.getByRole('alert')).toHaveText('Contract extensions are not available in the Olympics.');
    expect(await getContractState(request, EXTENSION_PID)).toEqual(before);
  });
});

test.describe('Olympics refusal: draft pick', () => {
  test.afterAll(async ({ request }) => {
    await resetDraftPick(request, 1, 1, 2026);
  });

  test('draft pick press is refused and the pick stays open', async ({ appState, page }) => {
    await appState({
      'Current Season Phase': 'Draft',
      'Current Season Ending Year': '2026',
      'Show Draft Link': 'On',
    });
    await page.goto('modules.php?name=Draft');
    const radio = page.locator('input[type="radio"][name="player"]').first();
    await expect(radio).toBeVisible();
    const playerName = (await radio.getAttribute('value')) as string;
    await radio.check();

    await switchToOlympics(page);
    const statuses = watchStatuses(page);
    await page
      .locator('form[name="draft_form"] button[type="submit"]')
      .filter({ hasText: /draft player/i })
      .first()
      .click();

    await expect(page.locator('body')).toContainText('Draft picks are not available in the Olympics.');
    await expectNoServerError(page, statuses, 'after refused draft pick');

    // Back in IBL the team is still on the clock and the player is still selectable.
    await switchToIbl(page);
    await page.goto('modules.php?name=Draft');
    await expect(
      page.locator(`input[type="radio"][name="player"][value="${playerName.replace(/"/g, '\\"')}"]`),
    ).toHaveCount(1);
  });
});

test.describe('Olympics refusal: votes', () => {
  test.afterAll(async ({ request }) => {
    await resetVote(request, 'Metros', 'asg');
    await resetVote(request, 'Metros', 'eoy');
  });

  test('ASG vote press is refused and records no vote', async ({ appState, page, request }) => {
    await resetVote(request, 'Metros', 'asg');
    await appState({
      'Current Season Phase': 'Regular Season',
      'ASG Voting': 'Yes',
      'Current Season Ending Year': '2026',
    });
    await page.goto('modules.php?name=Voting');
    // A full valid ballot, so a missing guard would save it.
    for (const cat of ['ECF', 'ECB', 'WCF', 'WCB']) {
      await expandVotingCategory(page, cat);
      const boxes = page.locator(`#${cat} input[type="checkbox"]`);
      const toCheck = Math.min(await boxes.count(), 4);
      for (let i = 0; i < toCheck; i++) await boxes.nth(i).check();
    }

    await switchToOlympics(page);
    const statuses = watchStatuses(page);
    await page.locator('form[name="ASGVote"] button[type="submit"]').first().click();

    await expect(page.locator('.voting-submission-error')).toHaveText('Voting is not available in the Olympics.');
    await expect(page.locator('.voting-submission-success')).toHaveCount(0);
    await expectNoServerError(page, statuses, 'after refused ASG vote');
    expect((await getVotes(request, 'Metros')).asg_voted).toBe(false);
  });

  test('EOY vote press is refused and records no vote', async ({ appState, page, request }) => {
    await resetVote(request, 'Metros', 'eoy');
    await appState({
      'Current Season Phase': 'Free Agency',
      'EOY Voting': 'Yes',
      'Current Season Ending Year': '2026',
    });
    await page.goto('modules.php?name=Voting');
    for (const cat of ['MVP', 'Six', 'ROY', 'GM']) {
      await expandVotingCategory(page, cat);
      for (let slot = 1; slot <= 3; slot++) {
        const radios = page.locator(`#${cat} input[type="radio"][name="${cat}[${slot}]"]`);
        if ((await radios.count()) >= slot) await radios.nth(slot - 1).check();
      }
    }

    await switchToOlympics(page);
    const statuses = watchStatuses(page);
    await page.locator('form[name="EOYVote"] button[type="submit"]').first().click();

    await expect(page.locator('.voting-submission-error')).toHaveText('Voting is not available in the Olympics.');
    await expect(page.locator('.voting-submission-success')).toHaveCount(0);
    await expectNoServerError(page, statuses, 'after refused EOY vote');
    expect((await getVotes(request, 'Metros')).eoy_voted).toBe(false);
  });
});

test.describe('Olympics refusal: Free Agency page', () => {
  test('admin opens Free Agency in Olympics context and gets a full page', async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' });
    await page.goto('index.php');
    await switchToOlympics(page);

    const response = await page.goto('modules.php?name=FreeAgency');

    expect(response?.status()).toBe(200);
    // The unguarded page also returned 200, but stopped before the closing tag.
    expect(await response?.text()).toContain('</html>');
    // The admin notice for a closed module uses the same alert class, so match on the text.
    await expect(page.locator('.d-alert-warning').filter({ hasText: IBL_ONLY_REFUSAL })).toBeVisible();
    await assertNoPhpErrors(page, 'Free Agency in Olympics context');
  });
});

test.describe('Olympics refusal: trades', () => {
  test.beforeEach(async ({ appState, request }) => {
    // Seeded offers 1-6 give the Metros both an Accept and a Reject button.
    await resetTradeOffers(request);
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test.afterAll(async ({ request }) => {
    await resetTradeOffers(request);
  });

  test('trade submit press is refused and adds no offer', async ({ page }) => {
    const before = await collectOfferIdSet(page);
    await navigateToTradeForm(page);
    // .trading-roster.team-table: first is the user's roster, second the partner's.
    const rosters = page.locator('.trading-roster.team-table');
    await rosters.first().locator('input[type="checkbox"]').first().check();
    await rosters.nth(1).locator('input[type="checkbox"]').first().check();

    await switchToOlympics(page);
    const statuses = watchStatuses(page);
    await page.locator('form[name="Trade_Offer"] button[type="submit"]').click();

    await expect(page.locator('body')).toContainText(IBL_ONLY_REFUSAL);
    await expectNoServerError(page, statuses, 'after refused trade submit');
    await switchToIbl(page);
    expect(await collectOfferIdSet(page)).toEqual(before);
  });

  for (const press of [
    { name: 'accept', offerId: 1, button: '.ibl-btn--success' },
    { name: 'reject', offerId: 2, button: '.ibl-btn--danger' },
  ]) {
    test(`trade ${press.name} press is refused and the offer stays pending`, async ({ page }) => {
      await page.goto('modules.php?name=Trading&op=reviewtrade');
      // .trade-offer-card holds one [data-preview-offer] and its accept/reject forms.
      const card = page.locator('.trade-offer-card').filter({
        has: page.locator(`[data-preview-offer="${press.offerId}"]`),
      });
      await expect(card.locator(press.button)).toBeVisible();

      await switchToOlympics(page);
      const statuses = watchStatuses(page);
      await card.locator(press.button).click();

      await expect(page.locator('body')).toContainText(IBL_ONLY_REFUSAL);
      await expectNoServerError(page, statuses, `after refused trade ${press.name}`);
      await switchToIbl(page);
      await page.goto('modules.php?name=Trading&op=reviewtrade');
      await expect(card.locator(press.button)).toBeVisible();
    });
  }
});
