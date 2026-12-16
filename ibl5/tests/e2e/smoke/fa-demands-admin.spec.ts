import { test, expect } from '../fixtures/auth';
import { publicStorageState } from '../helpers/public-storage-state';

// fa-demands.php is admin-gated (is_admin() → 403 for non-admins). The admin
// storage state from fixtures/auth (roles_mask=1) passes the gate.
//
// No test here posts a valid CSRF token: a successful write would replace the
// seeded ibl_demands rows that the Free Agency specs read in parallel workers.

test('fa-demands.php renders the preview for admin', async ({ appState, page }) => {
  await appState({ 'Current Season Phase': 'Free Agency' });
  const response = await page.goto('fa-demands.php');
  expect(response?.status()).toBe(200);
  // Grounded in ci-seed.sql: ibl_plr pid=1 'Test Player', retired=0 → in the preview.
  await expect(page.locator('table.fa-demands-preview')).toContainText('Test Player');
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  // Phase pinned to 'Free Agency' above → the confirm form renders.
  await expect(page.locator('#fa-demands-confirm button[name="confirm"]')).toBeVisible();
});

test('rejects a confirm POST with an invalid CSRF token', async ({ appState, page }) => {
  await appState({ 'Current Season Phase': 'Free Agency' });
  await page.goto('fa-demands.php');
  await page
    .locator('#fa-demands-confirm input[name="_csrf_token"]')
    .evaluate((el: HTMLInputElement) => {
      el.value = 'invalid';
    });
  await page.locator('#fa-demands-confirm button[name="confirm"]').click();
  await expect(page.locator('.alert-error')).toContainText('Invalid or expired form submission');
  await expect(page.locator('.alert-success')).toHaveCount(0);
});

test('rejects a confirm POST with no CSRF token', async ({ page }) => {
  // The preview table lists each player's stored demands in its Current columns, so an
  // identical table before and after the rejected POST means nothing was written.
  const previewTable = async (): Promise<string> => {
    const html = await (await page.request.get('fa-demands.php')).text();
    const match = /<table class="ibl-data-table fa-demands-preview">[\s\S]*?<\/table>/.exec(html);
    expect(match).not.toBeNull();
    return match![0];
  };
  const before = await previewTable();
  const response = await page.request.post('fa-demands.php', { form: { confirm: '1' } });
  expect(response.status()).toBe(200);
  const body = await response.text();
  expect(body).toContain('Invalid or expired form submission');
  expect(body).not.toContain('player demands to ibl_demands');
  expect(await previewTable()).toBe(before);
});

test.describe('fa-demands.php anonymous', () => {
  test.use({ storageState: publicStorageState() });

  test('returns 403 for an unauthenticated visitor', async ({ page }) => {
    const response = await page.goto('fa-demands.php');
    expect(response?.status()).toBe(403);
    await expect(page.locator('body')).toContainText('Forbidden');
    await expect(page.locator('table')).toHaveCount(0);
  });
});
