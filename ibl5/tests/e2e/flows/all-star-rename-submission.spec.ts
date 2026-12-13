import { randomBytes } from 'node:crypto';
import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/auth';

/** A random 64-hex token — correct format, wrong value. */
function forgedToken(): string {
  return randomBytes(32).toString('hex');
}

const TOKEN_PATTERN = /^[0-9a-f]{64}$/;
const CSRF_REJECTION = {
  success: false,
  error: 'Invalid or expired form submission.',
};

// Every request that mints or submits a token goes through `page` / `page.request`
// so the token and the submit share one session cookie jar.
test.describe('allStarRename.php — CSRF, success and error paths', () => {
  test.describe.configure({ mode: 'serial' });

  let awayId: number;
  let homeId: number;

  test.beforeAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-allstar-names');
    const response = await request.get('test-state.php?action=get-allstar-ids');
    const body = (await response.json()) as {
      rows: Array<{ id: number; name: string }>;
    };
    const away = body.rows.find((r) => r.name === 'Team Away');
    const home = body.rows.find((r) => r.name === 'Team Home');
    expect(away).toBeTruthy();
    expect(home).toBeTruthy();
    awayId = away!.id;
    homeId = home!.id;
  });

  test.afterAll(async ({ request }) => {
    await request.delete('test-state.php?action=reset-allstar-names');
  });

  /** Render the real rename cards and return each card's token by record id. */
  async function renderTokens(page: Page): Promise<Record<number, string>> {
    await page.goto(
      `test-state.php?action=render-allstar-rename&away=${awayId}&home=${homeId}`,
    );
    const cards = page.locator('.all-star-rename');
    await expect(cards).toHaveCount(2);

    const tokens: Record<number, string> = {};
    for (const card of await cards.all()) {
      const id = Number(await card.getAttribute('data-record-id'));
      const token = (await card.getAttribute('data-csrf-token')) ?? '';
      expect(token).toMatch(TOKEN_PATTERN);
      tokens[id] = token;
    }
    return tokens;
  }

  async function nameOf(page: Page, id: number): Promise<string> {
    const response = await page.request.get(
      `test-state.php?action=get-allstar-name&id=${id}`,
    );
    const body = (await response.json()) as { name: string };
    return body.name;
  }

  test('admin GET without a token is refused with 403 and no fresh token', async ({
    page,
  }) => {
    const response = await page.request.get('scripts/allStarRename.php');
    expect(response.status()).toBe(403);
    expect(await response.json()).toEqual(CSRF_REJECTION);
    expect(await nameOf(page, awayId)).toBe('Team Away');
  });

  test('forged token is refused and the away name is unchanged', async ({
    page,
  }) => {
    const response = await page.request.post('scripts/allStarRename.php', {
      form: {
        renameTeamId: String(awayId),
        renameTeamName: 'Forged Name',
        _csrf_token: forgedToken(),
      },
    });
    expect(response.status()).toBe(403);
    expect(await response.json()).toEqual(CSRF_REJECTION);
    expect(await nameOf(page, awayId)).toBe('Team Away');
  });

  test('away card token cannot rename the home row or record 0', async ({
    page,
  }) => {
    const tokens = await renderTokens(page);

    const replay = await page.request.post('scripts/allStarRename.php', {
      form: {
        renameTeamId: String(homeId),
        renameTeamName: 'Replay Name',
        _csrf_token: tokens[awayId],
      },
    });
    expect(replay.status()).toBe(403);
    expect(await nameOf(page, homeId)).toBe('Team Home');

    const zero = await page.request.post('scripts/allStarRename.php', {
      form: {
        renameTeamId: '0',
        renameTeamName: 'Anything',
        _csrf_token: tokens[awayId],
      },
    });
    expect(zero.status()).toBe(403);
  });

  test('valid token with a blank name returns the validation error and a fresh token', async ({
    page,
  }) => {
    const tokens = await renderTokens(page);

    const blank = await page.request.post('scripts/allStarRename.php', {
      form: {
        renameTeamId: String(awayId),
        renameTeamName: '   ',
        _csrf_token: tokens[awayId],
      },
    });
    expect(blank.status()).toBe(200);
    const body = (await blank.json()) as Record<string, unknown>;
    expect(body).toMatchObject({
      success: false,
      error: 'Invalid team ID or name.',
    });
    expect(body.csrfToken).toMatch(TOKEN_PATTERN);

    const reused = await page.request.post('scripts/allStarRename.php', {
      form: {
        renameTeamId: String(awayId),
        renameTeamName: 'Team LeBron',
        _csrf_token: tokens[awayId],
      },
    });
    expect(reused.status()).toBe(403);
    expect(await nameOf(page, awayId)).toBe('Team Away');
  });

  test('admin renames the away team through the real card', async ({
    page,
  }) => {
    await renderTokens(page);
    const card = page.locator(`.all-star-rename[data-record-id="${awayId}"]`);

    await card.locator('.all-star-rename__input').fill('Team LeBron');
    await card.locator('.all-star-rename__btn').click();

    await expect(card.locator('.all-star-rename__success')).toContainText(
      'Team LeBron',
    );
    expect(await nameOf(page, awayId)).toBe('Team LeBron');
  });

  test('duplicate name shows the error, then a retry on the same card succeeds', async ({
    page,
  }) => {
    await renderTokens(page);
    const card = page.locator(`.all-star-rename[data-record-id="${homeId}"]`);
    const input = card.locator('.all-star-rename__input');
    const button = card.locator('.all-star-rename__btn');

    await input.fill('team lebron');
    await button.click();
    await expect(card.locator('.all-star-rename__error')).toHaveText(
      'The other team in this All-Star game already has that name.',
    );
    await expect(button).toBeEnabled();

    // The first token is spent, so this only succeeds if the card adopted the
    // csrfToken from the duplicate-name response.
    await input.fill('Team Durant');
    await button.click();
    await expect(card.locator('.all-star-rename__success')).toContainText(
      'Team Durant',
    );
    expect(await nameOf(page, homeId)).toBe('Team Durant');
  });

  test('render action without a home id returns 400', async ({ page }) => {
    const response = await page.request.get(
      `test-state.php?action=render-allstar-rename&away=${awayId}`,
    );
    expect(response.status()).toBe(400);
  });
});
