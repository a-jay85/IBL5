import type { APIRequestContext } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { setState } from '../helpers/test-state';

// Presses "Roll draft picks forward" to success on the offseason checklist page.
// It changes the season year and phase rows, so it runs only in the mutators project.
// test-state.php plants the picks in years no other spec uses.

const OFFSEASON_URL = 'modules.php?name=LeagueControlPanel&view=offseason';
const SEASON_YEAR = 2044;
const OTHER_YEAR = 2045;
const FUTURE_YEAR = 2050;
const ROLLOVER_ROW = 'li[data-step-key="draft_pick_rollover"]';

interface PickRow {
  pickid: number;
  ownerofpick: string;
  owner_teamid: number;
  teampick: string;
  teampick_teamid: number;
  year: number;
  round: number;
  notes: string | null;
}

interface RolloverState {
  live: PickRow[];
  history: PickRow[];
  step_log: { season_year: number; summary: string }[];
  real_team_ids: number[];
}

async function setFixture(request: APIRequestContext, present: 0 | 1): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=set-pick-rollover-fixture&present=${present}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-pick-rollover-fixture failed: ${response.status()} ${await response.text()}`,
    );
  }
}

async function getRollover(request: APIRequestContext): Promise<RolloverState> {
  const response = await request.get('test-state.php?action=get-pick-rollover');
  if (!response.ok()) {
    throw new Error(
      `test-state.php get-pick-rollover failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as RolloverState;
}

const forYear = (rows: PickRow[], year: number): PickRow[] =>
  rows.filter((row) => row.year === year);

test.describe('Draft pick rollover step', () => {
  test.describe.configure({ mode: 'serial' });

  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    const result = await setState(request, {
      'Current Season Ending Year': String(SEASON_YEAR),
      'Current Season Phase': 'Draft',
    });
    previousSettings = result.previous;
    await setFixture(request, 1);
  });

  test.afterEach(async ({ request }) => {
    // Settings go back first, so a failed row cleanup never leaves the league in 2044.
    if (Object.keys(previousSettings).length > 0) {
      await setState(request, previousSettings);
    }
    await setFixture(request, 0);
  });

  test('roll picks forward button: picks move to history and new picks are saved', async ({
    page,
    request,
  }) => {
    const before = await getRollover(request);
    const moving = forYear(before.live, SEASON_YEAR);
    const tradedFuture = forYear(before.live, FUTURE_YEAR);
    expect(moving).toHaveLength(3);
    expect(tradedFuture).toHaveLength(1);
    expect(forYear(before.live, OTHER_YEAR)).toHaveLength(1);
    expect(before.history).toEqual([]);
    expect(before.step_log).toEqual([]);
    expect(before.real_team_ids).toEqual(expect.arrayContaining([1, 2]));

    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    page.once('dialog', (dialog) => dialog.accept());
    await page.locator(`${ROLLOVER_ROW} button[name="offseason_action"]`).click();

    // Two rounds per real team, less the one 2050 pick the fixture already planted.
    const added = before.real_team_ids.length * 2 - 1;
    const message = `Moved 3 ${SEASON_YEAR} picks to history and added ${added} ${FUTURE_YEAR} picks.`;
    await expect(page.locator('.ibl-alert')).toContainText(message);
    await assertNoPhpErrors(page, 'after the pick rollover press');
    await expect(page.locator(`${ROLLOVER_ROW} .lcp-step-status`)).toHaveAttribute(
      'data-status',
      'done',
    );

    const after = await getRollover(request);

    // The finished year moved whole: same ids, owners, rounds and notes.
    expect(after.history).toEqual(moving);
    expect(forYear(after.live, SEASON_YEAR)).toEqual([]);
    expect(forYear(after.live, OTHER_YEAR)).toEqual(forYear(before.live, OTHER_YEAR));

    // Every real team has one pick per round, and the traded pick kept its owner.
    const future = forYear(after.live, FUTURE_YEAR);
    const slot = (teamid: number, round: number): string => `${teamid}-${round}`;
    expect(future.map((row) => slot(row.teampick_teamid, row.round)).sort()).toEqual(
      before.real_team_ids.flatMap((id) => [slot(id, 1), slot(id, 2)]).sort(),
    );
    expect(future.filter((row) => row.owner_teamid !== row.teampick_teamid)).toEqual(
      tradedFuture,
    );

    expect(after.step_log).toEqual([{ season_year: SEASON_YEAR, summary: message }]);
  });
});
