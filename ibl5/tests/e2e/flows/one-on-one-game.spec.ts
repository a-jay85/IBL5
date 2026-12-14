import { test, expect } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';

// OneOnOneGame — public page, fan mini-game.
test.use({ storageState: publicStorageState() });

test.describe('One-on-One Game flow', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=OneOnOneGame');
  });

  test('page loads with title', async ({ page }) => {
    const body = await page.locator('body').textContent();
    expect(body).toContain('One-on-One');
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('player selection dropdowns are available', async ({ page }) => {
    // Two player select dropdowns for Player One and Player Two
    const selects = page.locator('select');
    await expect.poll(() => selects.count()).toBeGreaterThanOrEqual(2);
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('player dropdowns have options', async ({ page }) => {
    const options = page.locator('select').first().locator('option');
    await expect.poll(() => options.count()).toBeGreaterThanOrEqual(1);
  });

  test('begin match button is present', async ({ page }) => {
    const button = page.getByRole('button', { name: /begin|match|play/i });
    await expect(button).toBeVisible();
  });

  test('replaying a seeded game shows the game replay', async ({ page }) => {
    await page.goto('modules.php?name=OneOnOneGame&gameid=1');
    await expect(page.locator('.ibl-card__title', { hasText: 'Replay of Game Number 1' }).first()).toBeVisible();
    await expect(page.locator('.ibl-card__body .text-center strong').first()).toContainText('Test Player');
    await expect(page.locator('.ibl-card__body .text-center strong').first()).toContainText('21');
    await assertNoPhpErrors(page, 'OneOnOne replay');
  });

  test('submitting a match produces results', async ({ page }) => {
    // The page has a form with two visible select dropdowns and a submit button
    const form = page.locator('form').filter({ has: page.getByRole('button', { name: /begin/i }) });
    const selects = form.locator('select');
    await expect.poll(() => selects.count()).toBeGreaterThanOrEqual(2);

    const firstSelect = selects.nth(0);
    const secondSelect = selects.nth(1);

    // Get options from first select (skip any blank/placeholder)
    const options = firstSelect.locator('option');
    await expect.poll(() => options.count()).toBeGreaterThanOrEqual(2);
    const optionCount = await options.count();

    // Select different players in each dropdown using index
    await firstSelect.selectOption({ index: 1 });
    await secondSelect.selectOption({ index: Math.min(2, optionCount - 1) });

    // Submit the form
    await page.getByRole('button', { name: /begin/i }).click();

    // Axis E: no networkidle — the web-first assertion below auto-waits for the
    // results render. Axis C: assert the seed-grounded discriminator, not a loose
    // any-of-seven-words body scan.
    // renderGameResult() appends <strong>GAME ID: N</strong> to the card body.
    // (renderGameReplay uses .text-center strong — different template.)
    await expect(page.locator('.ibl-card__body')).toContainText(/GAME ID:/i, {
      timeout: 10000,
    });
    // The module renders form + results on the same page; form intentionally stays.
    await assertNoPhpErrors(page, 'on OneOnOneGame results page');
  });

  test('no PHP errors on game page', async ({ page }) => {
    await assertNoPhpErrors(page, 'on OneOnOneGame page');
  });
});
