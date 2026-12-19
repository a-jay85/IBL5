import { test as publicTest, expect } from '../fixtures/public';
import { test as authTest } from '../fixtures/auth';
import { test as regularTest } from '../fixtures/auth-regular';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { setAward } from '../helpers/test-state';

// Offseason checklist page: modules.php?name=LeagueControlPanel&view=offseason.
// Selectors mirror OffseasonChecklistView.php (li[data-step-key], .lcp-step-status[data-status],
// .lcp-step-last-run, button[name=offseason_action], .ibl-alert flash).
//
// No test here runs a successful rollover or champion award: a success would move the seed's
// 2026 picks and insert awards into the shared CI database other specs count. PHPUnit DB tests
// own the success paths. Every row below exercises a state the POST leaves unchanged, or toggles
// state through test-state.php and resets it in afterEach.
//
// Seed facts (fixtures/ci-seed.sql): Current Season Ending Year = 2026, Current Season Phase =
// Free Agency, ibl_draft has 4 rows for 2026 with player = '' (draft open), no
// ibl_playoff_series_results rows, no 'IBL Champion' award rows.

const OFFSEASON_URL = 'modules.php?name=LeagueControlPanel&view=offseason';
const SEASON_YEAR = 2026;
const CHAMPION_AWARD = 'IBL Champion';
const E2E_LOG_SUMMARY = '__e2e_test';

const CHAMPION_ROW = 'li[data-step-key="champion_award"]';
const ROLLOVER_ROW = 'li[data-step-key="draft_pick_rollover"]';

publicTest.describe('Offseason checklist — unauthenticated', () => {
  publicTest('anonymous visit redirects to login', async ({ page }) => {
    await page.goto(OFFSEASON_URL);

    await expect(page).toHaveURL(/name=YourAccount/);
  });
});

authTest.describe('Offseason checklist — admin', () => {
  authTest.describe.configure({ mode: 'serial' });

  authTest.afterEach(async ({ request }) => {
    // Remove the harness-inserted champion award and step-log row so neither leaks into other specs.
    await setAward(request, SEASON_YEAR, CHAMPION_AWARD, false);
    const response = await request.delete(
      `test-state.php?action=set-offseason-step-log&year=${SEASON_YEAR}&present=0`,
    );
    if (!response.ok()) {
      throw new Error(
        `test-state.php set-offseason-step-log failed: ${response.status()} ${await response.text()}`,
      );
    }
  });

  authTest('admin sees champion award before pick rollover', async ({ page }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    await expect(page.locator(CHAMPION_ROW)).toBeVisible();
    await expect(page.locator(ROLLOVER_ROW)).toBeVisible();

    // Never pin the total row count: sibling plans can add rows without breaking this test.
    const keys = await page
      .locator('#offseason-checklist > li')
      .evaluateAll((items) => items.map((item) => item.getAttribute('data-step-key')));
    expect(keys).toContain('champion_award');
    expect(keys).toContain('draft_pick_rollover');
    expect(keys.indexOf('champion_award')).toBeLessThan(keys.indexOf('draft_pick_rollover'));
  });

  authTest('college lookup step Open link loads the review page', async ({ page }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    const link = page
      .locator('li[data-step-key="college_lookup_review"]')
      .getByRole('link', { name: 'Open' });
    await expect(link).toHaveAttribute('href', '/ibl5/collegeLookupReview.php');
    await link.click();

    await expect(page).toHaveURL(/collegeLookupReview\.php/);
    await expect(page.getByRole('heading', { name: 'Review College Lookups' })).toBeVisible();
    await assertNoPhpErrors(page, 'on college lookup review page');
  });

  authTest('post without csrf token is rejected', async ({ page }) => {
    const response = await page.request.post(OFFSEASON_URL, {
      form: { offseason_action: 'draft_pick_rollover' },
    });

    expect(response.url()).toContain('error=');
    expect(await response.text()).toContain('Invalid or expired form submission');

    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page after rejected post');
    await expect(page.locator(`${ROLLOVER_ROW} .lcp-step-status`)).toHaveAttribute(
      'data-status',
      'pending',
    );
  });

  authTest('pick rollover refused while seed draft is open', async ({ page }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    page.once('dialog', (dialog) => dialog.accept());
    await page.locator(`${ROLLOVER_ROW} button[name="offseason_action"]`).click();
    await page.waitForURL(/error=/);
    await assertNoPhpErrors(page, 'on offseason checklist page after rollover refusal');

    await expect(page.locator('.ibl-alert')).toContainText('2026 draft is not complete');
    await expect(page.locator(`${ROLLOVER_ROW} .lcp-step-status`)).toHaveAttribute(
      'data-status',
      'pending',
    );
  });

  authTest('dismissing the confirm sends no request', async ({ page }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    const posts: string[] = [];
    page.on('request', (request) => {
      if (request.method() === 'POST') posts.push(request.url());
    });
    let confirmText = '';
    page.once('dialog', async (dialog) => {
      confirmText = dialog.message();
      await dialog.dismiss();
    });

    await page.locator(`${ROLLOVER_ROW} button[name="offseason_action"]`).click();

    expect(confirmText).toContain('Run this offseason step?');
    // The reload gives a submit that slipped through time to show up in posts.
    await page.reload();
    expect(posts).toEqual([]);
    await expect(page.locator('.ibl-alert')).toHaveCount(0);
  });

  authTest('champion award refused without finals result', async ({ page }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');

    page.once('dialog', (dialog) => dialog.accept());
    await page.locator(`${CHAMPION_ROW} button[name="offseason_action"]`).click();
    await page.waitForURL(/error=/);
    await assertNoPhpErrors(page, 'on offseason checklist page after champion refusal');

    await expect(page.locator('.ibl-alert')).toContainText('2026 Finals (round 4) are not complete');
  });

  authTest('champion status flips to done when award exists', async ({ page, request }) => {
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');
    const status = page.locator(`${CHAMPION_ROW} .lcp-step-status`);
    await expect(status).toHaveAttribute('data-status', 'pending');

    await setAward(request, SEASON_YEAR, CHAMPION_AWARD, true);

    await page.reload();
    await assertNoPhpErrors(page, 'on offseason checklist page after award insert');
    await expect(status).toHaveAttribute('data-status', 'done');
  });

  authTest('last run shows never then the seeded log row', async ({ page, request }) => {
    const setStepLog = async (present: 0 | 1): Promise<void> => {
      const response = await request.delete(
        `test-state.php?action=set-offseason-step-log&year=${SEASON_YEAR}&present=${present}`,
      );
      if (!response.ok()) {
        throw new Error(
          `test-state.php set-offseason-step-log failed: ${response.status()} ${await response.text()}`,
        );
      }
    };

    await setStepLog(0);
    await page.goto(OFFSEASON_URL);
    await assertNoPhpErrors(page, 'on offseason checklist page');
    const lastRun = page.locator(`${CHAMPION_ROW} .lcp-step-last-run`);
    await expect(lastRun).toHaveText('Last run: never');

    await setStepLog(1);
    await page.reload();
    await assertNoPhpErrors(page, 'on offseason checklist page after step-log insert');
    await expect(lastRun).toContainText(E2E_LOG_SUMMARY);
  });
});

regularTest.describe('Offseason checklist — non-admin', () => {
  // e2e-hygiene-allow: env-var gate, same as role-gating-non-admin.spec.ts (regular.json is stale when unset)
  regularTest.skip(
    !process.env.IBL_TEST_USER_REGULAR || !process.env.IBL_TEST_PASS_REGULAR,
    'IBL_TEST_USER_REGULAR / IBL_TEST_PASS_REGULAR not set — regular.json is not freshly authenticated',
  );

  regularTest('non-admin is refused', async ({ page }) => {
    await page.goto(OFFSEASON_URL);

    await expect(page.locator('body')).toContainText(
      'Access denied. Administrator privileges required.',
    );
  });
});
