import type { Page } from '@playwright/test';
import { expect } from '../fixtures/base';
import { assertNoPhpErrors } from './php-errors';

export interface OlympicsTeamCard {
  wins: number;
  losses: number;
  group: string;
  gamesBack: number;
}

/** Read the "Current Season" card of one Olympics team. */
export async function readOlympicsTeamCard(page: Page, teamid: number): Promise<OlympicsTeamCard> {
  const url = `modules.php?name=Team&op=team&teamid=${teamid}&league=olympics`;
  await page.goto(url);
  await assertNoPhpErrors(page, `on ${url}`);

  const card = page.locator('.team-info-list').first();
  const value = async (label: string): Promise<string> =>
    (
      await card
        .locator(`.team-info-list__label:text-is("${label}") + .team-info-list__value`)
        .innerText()
    ).trim();

  const record = await value('Record');
  const gamesBack = await value('Games Back');
  expect(record).toMatch(/^\d+-\d+$/);
  // Number('') is 0, so require a real number before converting.
  expect(gamesBack).toMatch(/^-?\d+(\.\d+)?$/);
  const [wins, losses] = record.split('-').map(Number);

  return {
    wins,
    losses,
    // Drop the trailing position, e.g. "Group A (1st)".
    group: (await value('Conference')).replace(/\s*\(\d+(st|nd|rd|th)\)$/, ''),
    gamesBack: Number(gamesBack),
  };
}
