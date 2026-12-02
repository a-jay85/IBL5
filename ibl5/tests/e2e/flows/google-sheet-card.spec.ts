import { test, expect } from '../fixtures/auth-regular';
import type { APIRequestContext, Locator, Page } from '@playwright/test';
import { expectButtonRowCentered } from '../helpers/centered-row';
import { countGoogleRequests } from '../fixtures/google-request-counter';

/**
 * Google Sheets card on the ApiKeys page, driven by seeded connection rows for
 * the E2E regular user (test-state.php seed/get/delete-google-sheet-connection).
 * The seeded refresh token is a fixed fake. PHP makes every Google call
 * server-side, so these tests assert on the rendered card and the stored row.
 *
 * Runs in the `mutators` project: it rewrites the regular user's connection row,
 * which security/google-sheets-oauth.spec.ts also reads.
 *
 * It also seeds and revokes an API key for the same user (test-state.php
 * seed-api-key / revoke-api-key) to check the key card's row labels. An active
 * key left behind would change the api-keys-guide VR baseline, so every test
 * revokes it before and after.
 */

const API_KEYS = 'modules.php?name=ApiKeys';
const SHEET_URL = 'https://docs.google.com/spreadsheets/d/e2e-sheet-id/edit';
// The PHP container has no IBL_TEST_USER_REGULAR, so name the user per request.
const USER = `username=${encodeURIComponent(process.env.IBL_TEST_USER_REGULAR ?? '')}`;

async function seed(request: APIRequestContext, status: 'active' | 'broken', reason = ''): Promise<void> {
  const response = await request.post(
    `test-state.php?action=seed-google-sheet-connection&${USER}&status=${status}&reason=${encodeURIComponent(reason)}`,
    { data: {} },
  );
  if (!response.ok()) {
    throw new Error(`seed-google-sheet-connection failed: ${response.status()} ${await response.text()}`);
  }
}

async function clear(request: APIRequestContext): Promise<void> {
  await request.delete(`test-state.php?action=delete-google-sheet-connection&${USER}`);
}

async function connection(request: APIRequestContext): Promise<{ status: number; body: { status?: string } }> {
  const response = await request.get(`test-state.php?action=get-google-sheet-connection&${USER}`);
  return { status: response.status(), body: response.ok() ? await response.json() : {} };
}

async function seedKey(request: APIRequestContext): Promise<void> {
  const response = await request.post(`test-state.php?action=seed-api-key&${USER}`, { data: {} });
  if (!response.ok()) {
    throw new Error(`seed-api-key failed: ${response.status()} ${await response.text()}`);
  }
}

async function clearKey(request: APIRequestContext): Promise<void> {
  const response = await request.delete(`test-state.php?action=revoke-api-key&${USER}`);
  if (!response.ok()) {
    throw new Error(`revoke-api-key failed: ${response.status()} ${await response.text()}`);
  }
}

/** Every row label in `table` has the computed color of a var(--gray-800) probe. */
async function expectRowLabelsUseBodyText(page: Page, table: Locator): Promise<void> {
  const probe = await page.evaluate(() => {
    const span = document.createElement('span');
    span.style.color = 'var(--gray-800)';
    document.body.appendChild(span);
    const style = getComputedStyle(span);
    const result = { token: style.getPropertyValue('--gray-800').trim(), color: style.color };
    span.remove();
    return result;
  });
  expect(probe.token, '--gray-800 must resolve, or the probe falls back to the inherited color').not.toBe('');
  const labels = table.locator('tbody th[scope="row"]');
  await expect(labels.first()).toBeVisible();
  for (const label of await labels.all()) {
    await expect(label).toHaveCSS('color', probe.color);
  }
}

/** The `_csrf_token` inside the form posting to `op`, read from a fresh render. */
async function tokenFor(request: APIRequestContext, op: string): Promise<string> {
  const html = await (await request.get(API_KEYS)).text();
  const formIdx = html.indexOf(`op=${op}"`);
  if (formIdx === -1) {
    throw new Error(`no form for op=${op} on the ApiKeys page`);
  }
  const match = html.slice(formIdx).match(/name="_csrf_token" value="([0-9a-f]+)"/);
  if (match === null) {
    throw new Error(`no _csrf_token in the op=${op} form`);
  }
  return match[1];
}

async function post(request: APIRequestContext, op: string, withToken: boolean): Promise<void> {
  const form: Record<string, string> = withToken ? { _csrf_token: await tokenFor(request, op) } : {};
  const response = await request.post(`${API_KEYS}&op=${op}`, { form, maxRedirects: 0 });
  expect(response.status()).toBe(302);
}

test.describe('Google Sheets card', () => {
  test.describe.configure({ mode: 'serial' });

  // e2e-hygiene-allow: CI-config env gating — auth-regular.setup.ts also skips when IBL_TEST_USER_REGULAR is unset, so regular.json is absent or stale and these assertions would run against an unauthenticated session
  test.skip(
    !process.env.IBL_TEST_USER_REGULAR || !process.env.IBL_TEST_PASS_REGULAR,
    'IBL_TEST_USER_REGULAR / IBL_TEST_PASS_REGULAR not set — regular.json is not freshly authenticated',
  );

  test.beforeEach(async ({ page }) => {
    const html = await (await page.request.get(API_KEYS)).text();
    expect(html, 'set GOOGLE_OAUTH_CLIENT_ID / GOOGLE_OAUTH_CLIENT_SECRET / GOOGLE_TOKEN_KEY for the PHP server').not.toContain('sync is not configured');
    await clear(page.request);
    await clearKey(page.request);
  });

  test.afterEach(async ({ page }) => {
    await clear(page.request);
    await clearKey(page.request);
  });

  test('no connection shows the sign-in button only', async ({ page }) => {
    await page.goto(API_KEYS);

    await expect(page.locator('#google-sheet-connect')).toBeVisible();
    await expect(page.locator('#google-sheet-open')).toHaveCount(0);
  });

  test('active connection shows open, refresh, and disconnect', async ({ page }) => {
    await seed(page.request, 'active');
    await page.goto(API_KEYS);

    await expect(page.locator(`#google-sheet-open[href="${SHEET_URL}"]`)).toBeVisible();
    await expect(page.locator('#google-sheet-refresh')).toHaveText('Refresh');
    await expect(page.locator('#google-sheet-disconnect')).toBeVisible();
    await expect(page.locator('#google-sheet-connect')).toHaveCount(0);
  });

  test('broken connection explains the revoke and offers reconnect', async ({ page }) => {
    await seed(page.request, 'broken', 'invalid_grant');
    await page.goto(API_KEYS);

    await expect(page.locator('#google-sheet-card .ibl-alert--warning')).toContainText('revoked or expired');
    await expect(page.locator('#google-sheet-reconnect')).toBeVisible();
    await expect(page.locator('#google-sheet-refresh')).toHaveCount(0);
  });

  test('active Google card row labels use body text color', async ({ page }) => {
    await seed(page.request, 'active');
    await page.goto(API_KEYS);

    await expectRowLabelsUseBodyText(page, page.locator('#google-sheet-card .api-keys-table'));
  });

  test('API key card row labels use body text color', async ({ page }) => {
    await page.goto(API_KEYS);
    await expect(page.locator('#google-sheet-connect')).toBeVisible();
    await expect(page.locator('.api-keys-table')).toHaveCount(0);

    await seedKey(page.request);
    await page.goto(API_KEYS);

    const keyTable = page.locator('.api-keys-table');
    await expect(keyTable).toHaveCount(1);
    await expectRowLabelsUseBodyText(page, keyTable);
  });

  test('revoking the seeded key hides the key card', async ({ page }) => {
    await seedKey(page.request);
    await clearKey(page.request);
    await page.goto(API_KEYS);

    await expect(page.locator('#google-sheet-connect')).toBeVisible();
    await expect(page.locator('.api-keys-table')).toHaveCount(0);
  });

  for (const status of ['active', 'broken'] as const) {
    test(`${status} card keeps Disconnect inside the card at 390px`, async ({ page }) => {
      await seed(page.request, status, status === 'broken' ? 'invalid_grant' : '');
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(API_KEYS);

      const disconnect = page.locator('#google-sheet-disconnect');
      await expect(disconnect).toBeVisible();
      const cardRight = await page.locator('#google-sheet-card').evaluate((el) => el.getBoundingClientRect().right);
      const buttonRight = await disconnect.evaluate((el) => el.getBoundingClientRect().right);
      expect(buttonRight).toBeLessThanOrEqual(cardRight);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    });
  }

  for (const status of ['none', 'active', 'broken'] as const) {
    for (const width of [1280, 390]) {
      test(`${status} card centers every line of the button row at ${width}px`, async ({ page }) => {
        if (status !== 'none') {
          await seed(page.request, status, status === 'broken' ? 'invalid_grant' : '');
        }
        await page.setViewportSize({ width, height: 900 });
        await page.goto(API_KEYS);

        await expectButtonRowCentered(page.locator('#google-sheet-actions'));
      });
    }
  }

  test('refresh without a token is rejected and leaves the row active', async ({ page }) => {
    const googleRequests = countGoogleRequests(page);
    await seed(page.request, 'active');

    await post(page.request, 'google_refresh', false);
    await page.goto(API_KEYS);

    await expect(page.locator('#apikeys-flash.ibl-alert--error')).toContainText('Invalid or expired form submission');
    expect((await connection(page.request)).body.status).toBe('active');
    expect(googleRequests()).toBe(0);
  });

  test('refresh on a broken row asks to reconnect without calling Google', async ({ page }) => {
    const googleRequests = countGoogleRequests(page);
    // The broken card has no refresh form, so take the token while the row is
    // active, then break it.
    await seed(page.request, 'active');
    const token = await tokenFor(page.request, 'google_refresh');
    await seed(page.request, 'broken', 'invalid_grant');

    const response = await page.request.post(`${API_KEYS}&op=google_refresh`, {
      form: { _csrf_token: token },
      maxRedirects: 0,
    });
    expect(response.status()).toBe(302);
    await page.goto(API_KEYS);

    await expect(page.locator('#apikeys-flash.ibl-alert--error')).toContainText('Reconnect Google');
    expect(googleRequests()).toBe(0);
  });

  test('disconnect on a broken row deletes it without calling Google', async ({ page }) => {
    const googleRequests = countGoogleRequests(page);
    await seed(page.request, 'broken', 'invalid_grant');

    await post(page.request, 'google_disconnect', true);
    await page.goto(API_KEYS);

    await expect(page.locator('#apikeys-flash.ibl-alert--success')).toContainText('stays in your Drive');
    expect((await connection(page.request)).status).toBe(404);
    await expect(page.locator('#google-sheet-connect')).toBeVisible();
    expect(googleRequests()).toBe(0);
  });

  test('disconnect without a token is rejected and keeps the row', async ({ page }) => {
    const googleRequests = countGoogleRequests(page);
    await seed(page.request, 'active');

    await post(page.request, 'google_disconnect', false);
    await page.goto(API_KEYS);

    await expect(page.locator('#apikeys-flash.ibl-alert--error')).toContainText('Invalid or expired form submission');
    expect((await connection(page.request)).status).toBe(200);
    expect(googleRequests()).toBe(0);
  });
});
