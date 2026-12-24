import type { APIRequestContext } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { getAwards, setState } from '../helpers/test-state';

// Presses the champion award step to success on the offseason checklist page.
// It writes award rows and league settings, so it runs only in the mutators project.

const OFFSEASON_URL = 'modules.php?name=LeagueControlPanel&view=offseason';
const SEASON_YEAR = 2026;
const CHAMPION_ROW = 'li[data-step-key="champion_award"]';

async function testStateDelete(
  request: APIRequestContext,
  action: string,
  present: 0 | 1,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=${action}&year=${SEASON_YEAR}&present=${present}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php ${action} failed: ${response.status()} ${await response.text()}`,
    );
  }
}

test.describe('Champion award step', () => {
  test.describe.configure({ mode: 'serial' });

  let previousSettings: Record<string, string> = {};

  test.beforeEach(async ({ request }) => {
    const result = await setState(request, {
      'Current Season Ending Year': String(SEASON_YEAR),
    });
    previousSettings = result.previous;
    await testStateDelete(request, 'set-title-fixture', 0);
    await testStateDelete(request, 'set-title-fixture', 1);
  });

  test.afterEach(async ({ request }) => {
    await testStateDelete(request, 'set-title-fixture', 0);
    await testStateDelete(request, 'set-offseason-step-log', 0);
    await setState(request, previousSettings);
  });

  test('champion award button: rows carry the player pid', async ({
    page,
    request,
  }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    page.once('dialog', (dialog) => dialog.accept());
    await page
      .locator(`${CHAMPION_ROW} button[name="offseason_action"]`)
      .click();

    await expect(page.locator('.ibl-alert')).toContainText(
      'Added 1 IBL Champion rows for 2026.',
    );
    await assertNoPhpErrors(page, 'after the champion award press');

    const { awards } = await getAwards(request, SEASON_YEAR);
    expect(
      awards
        .filter((r) => r.award === 'IBL Champion')
        .map((r) => [r.name, r.pid]),
    ).toEqual([['Test Player', 1]]);
  });
});
