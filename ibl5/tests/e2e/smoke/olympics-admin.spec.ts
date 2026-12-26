import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { readOlympicsTeamCard, type OlympicsTeamCard } from '../helpers/olympics-team-card';
import { runUpdater, triggerUpdater } from '../helpers/updater';

const halfGames = (card: OlympicsTeamCard): number => (card.wins - card.losses) / 2;
const winPct = (card: OlympicsTeamCard): number =>
  card.wins + card.losses > 0 ? card.wins / (card.wins + card.losses) : 0;

// Olympics admin page — verify pipeline loads in Olympics context.
test.describe('Olympics admin smoke tests', () => {
  test('updateAllTheThings runs in Olympics context via LCP button', async ({ page }) => {
    // The Olympics LCP carries a `league=olympics` hidden input, so clicking the
    // CSRF-tokened "Update All The Things" button POSTs the Olympics context to
    // the script. The Olympics seed phase (Preseason) renders the button, so no
    // phase mutation is needed.
    await runUpdater(page, { league: 'olympics' });
    await expect(page.locator('body')).toContainText('Olympics');
    await assertNoPhpErrors(page, 'on Olympics pipeline');
  });

  test('updater press keeps card games back correct', async ({ page, request }) => {
    const output = await triggerUpdater(request, { league: 'olympics' });
    expect(output).toContain('The Olympics standings table has been updated.');

    const cards: OlympicsTeamCard[] = [];
    for (const teamid of [1, 2, 3, 4]) {
      cards.push(await readOlympicsTeamCard(page, teamid));
    }

    // Values follow the records the press left behind, which depend on the phase's date range.
    for (const card of cards) {
      const [leader] = cards
        .filter((other) => other.group === card.group)
        .sort((a, b) => winPct(b) - winPct(a) || b.wins - a.wins || a.losses - b.losses);

      expect(card.gamesBack, `${card.group} ${card.wins}-${card.losses}`).toBe(
        halfGames(leader) - halfGames(card),
      );
    }
  });

  test('runUpdater times out when no POST reaches the named script', async ({ page }) => {
    const realPost = page
      .waitForResponse(
        (r) => r.url().includes('updateAllTheThings.php') && r.request().method() === 'POST',
      )
      .then((r) => r.finished());

    await expect(
      runUpdater(page, { league: 'olympics', scriptName: 'updateAllTheThing.php' }),
    ).rejects.toThrow(/waitForResponse/);

    // Let the real updater run end before the next test starts.
    await realPost;
  });

  test('Olympics LCP loads with sim length visible', async ({ page }) => {
    await page.goto('modules.php?name=LeagueControlPanel&league=olympics');
    await expect(page.locator('input[name="SimLengthInDays"]')).toBeVisible();
    await assertNoPhpErrors(page, 'on Olympics LCP');
  });

  test('Olympics LCP hides IBL-only buttons', async ({ page }) => {
    await page.goto('modules.php?name=LeagueControlPanel&league=olympics');
    await expect(page.locator('button[value="set_sim_length"]')).toBeVisible();
    const body = await page.locator('body').textContent();
    expect(body).not.toContain('Trivia');
    expect(body).not.toContain('Quick Links');
  });
});
