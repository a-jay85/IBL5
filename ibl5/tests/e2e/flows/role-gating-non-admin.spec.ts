import { test, expect } from '../fixtures/auth-regular';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { desktopNav } from '../helpers/navigation';

/**
 * Tier 2 role-gating coverage: exercises the production gate paths that
 * fixtures/auth.ts (admin) bypasses by virtue of roles_mask=1.
 *
 * Skips entirely when IBL_TEST_USER_REGULAR is unset — auth-regular.setup.ts
 * also skips in that case, so playwright/.auth/regular.json is absent or
 * stale and these assertions would run against an unauthenticated session.
 *
 * The blocks below cover every code-level admin gate we currently enforce.
 * Surfaces that gate only by `is_user()` (or have no gate at all) are
 * listed in the plan's "Out of scope" section and intentionally not tested
 * here — a future security-hardening PR would add gates AND tests together.
 */

test.skip(
  !process.env.IBL_TEST_USER_REGULAR || !process.env.IBL_TEST_PASS_REGULAR,
  'IBL_TEST_USER_REGULAR / IBL_TEST_PASS_REGULAR not set — regular.json is not freshly authenticated',
);

// _MODULENOTACTIVE message rendered by modules.php when a non-admin requests
// a gated module. Source: ibl5/language/lang-english.php define _MODULENOTACTIVE.
const MODULE_NOT_ACTIVE = "Sorry, this Module isn't active!";

// ---------------------------------------------------------------------------
// Block A — admin entry-point scripts return 403 for an authenticated non-admin
// ---------------------------------------------------------------------------

test.describe('Admin entry-point scripts: non-admin gets 403', () => {
  // scripts/updateAllTheThings.php is also smoke-tested in smoke/auth-regular.spec.ts;
  // duplicated here so the full role-gating matrix lives in one file.
  test('scripts/updateAllTheThings.php returns 403', async ({ page }) => {
    const response = await page.goto('scripts/updateAllTheThings.php');
    expect(response?.status()).toBe(403);
  });

  test('scripts/allStarRename.php returns 403 JSON', async ({ request }) => {
    const response = await request.get('scripts/allStarRename.php');
    expect(response.status()).toBe(403);
    const body = (await response.json()) as { success: boolean };
    expect(body.success).toBe(false);
  });

  test('block.php returns 403', async ({ page }) => {
    const response = await page.goto('block.php');
    expect(response?.status()).toBe(403);
  });

  // The rest of uploadDraftClass.php (CSRF, preview, escaping) is covered by
  // flows/draft-class-upload.spec.ts; the role gate lives here so this file
  // stays the single home of the role-gating matrix.
  test('uploadDraftClass.php returns 403', async ({ page }) => {
    const response = await page.goto('uploadDraftClass.php');
    expect(response?.status()).toBe(403);
  });

  // The admin flows live in flows/college-lookup-review.spec.ts.
  test('collegeLookupReview.php returns 403', async ({ page }) => {
    const response = await page.goto('collegeLookupReview.php');
    expect(response?.status()).toBe(403);
  });

  test('simSummaries.php returns 403', async ({ page }) => {
    const response = await page.goto('simSummaries.php');
    expect(response?.status()).toBe(403);
  });

  test('simSummaries.php?sim=689&format=txt returns 403 without leaking the recap', async ({
    request,
  }) => {
    const response = await request.get('simSummaries.php?sim=689&format=txt');
    expect(response.status()).toBe(403);
    // Seeded body of sim 689 (tests/e2e/fixtures/ci-seed.sql) — a 403 that still
    // wrote the payload would pass a status-only assertion.
    expect(await response.text()).not.toContain('the Cannons erased a nine-point');
  });

  test('LeagueControlPanel module returns 403 for non-admin', async ({ page }) => {
    const response = await page.goto('modules.php?name=LeagueControlPanel');
    expect(response?.status()).toBe(403);
    expect(await response?.text()).toContain('Access denied. Administrator privileges required.');
  });

  test('non-admin is denied the trade suggestions tuning page', async ({ page }) => {
    const response = await page.goto('modules.php?name=TradeSuggestionsTuning');
    expect(response?.status()).toBe(403);
  });

  test('LeagueControlPanel module POST export=active_players is denied before the JSON handler', async ({
    request,
  }) => {
    const response = await request.post('modules.php?name=LeagueControlPanel', {
      form: { export: 'active_players' },
    });
    expect(response.status()).toBe(403);
    expect(await response.text()).toContain('Access denied. Administrator privileges required.');
    // The export handler sets this header first; seeing it means the gate ran too late.
    expect(response.headers()['content-type'] ?? '').not.toContain('application/json');
  });

  test('faprep.php returns 403', async ({ page }) => {
    const response = await page.goto('faprep.php');
    expect(response?.status()).toBe(403);
  });

  test('fa-demands.php returns 403 on GET and POST', async ({ page }) => {
    const response = await page.goto('fa-demands.php');
    expect(response?.status()).toBe(403);
    const post = await page.request.post('fa-demands.php', { form: { confirm: '1' } });
    expect(post.status()).toBe(403);
  });
});

// ---------------------------------------------------------------------------
// Block B — save_order handler JSON 403 for non-admin
// ---------------------------------------------------------------------------

test.describe('ProjectedDraftOrder save_order: non-admin gets 403 JSON', () => {
  test('POST save_order without admin returns 403 success:false', async ({
    request,
  }) => {
    const response = await request.post(
      'modules.php?name=DraftInfo&op=save_order',
      {
        data: { order: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] },
        headers: { 'Content-Type': 'application/json' },
      },
    );
    expect(response.status()).toBe(403);
    const body = (await response.json()) as { success: boolean };
    expect(body.success).toBe(false);
  });
});

// ---------------------------------------------------------------------------
// Block C — ProjectedDraftOrder index renders for non-admin but hides admin JS
// ---------------------------------------------------------------------------

test.describe('ProjectedDraftOrder index: admin controls hidden for non-admin', () => {
  test('non-admin sees the draft order table without admin drag JS', async ({
    page,
  }) => {
    const response = await page.goto('modules.php?name=DraftInfo&tab=order');
    expect(response?.status()).toBe(200);

    const table = page
      .locator('.projected-draft-order-table')
      .first();
    await expect(table).toBeVisible();

    // The drag handler ships only when both isAdmin and !isDraftStarted.
    // For a roles_mask=0 user it must never be on the page.
    const html = await page.content();
    expect(html).not.toContain('draft-order-drag.js');

    await assertNoPhpErrors(page, 'on ProjectedDraftOrder as non-admin');
  });
});

// ---------------------------------------------------------------------------
// Block D — phase-restricted modules hide for non-admin when phase is wrong
// ---------------------------------------------------------------------------

test.describe('Phase-restricted modules: hidden for non-admin', () => {
  test('Draft module shows _MODULENOTACTIVE when phase != Draft', async ({
    appState,
    page,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Show Draft Link': 'Off',
    });
    await page.goto('modules.php?name=Draft');

    const body = await page.locator('body').textContent();
    expect(body).toContain(MODULE_NOT_ACTIVE);
  });

  test('FreeAgency module shows _MODULENOTACTIVE outside Free Agency phase', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto('modules.php?name=FreeAgency');

    const body = await page.locator('body').textContent();
    expect(body).toContain(MODULE_NOT_ACTIVE);
  });

  test('Waivers module shows _MODULENOTACTIVE when waivers disallowed', async ({
    appState,
    page,
  }) => {
    // Waivers is always-on during HEAT / Regular Season / Playoffs, so the
    // "Allow Waiver Moves" setting only takes effect during Free Agency or
    // Preseason. Use Preseason here — Free Agency would let the gate run
    // but adds the FA module's own phase noise to the picture.
    await appState({
      'Current Season Phase': 'Preseason',
      'Allow Waiver Moves': 'No',
    });
    await page.goto('modules.php?name=Waivers');

    const body = await page.locator('body').textContent();
    expect(body).toContain(MODULE_NOT_ACTIVE);
  });
});

// ---------------------------------------------------------------------------
// Block E — Trivia-hidden modules for non-admin when Trivia Mode is on
// ---------------------------------------------------------------------------

test.describe('Trivia-mode hidden modules: non-admin sees notice', () => {
  test('Player module hidden when Trivia Mode is On', async ({
    appState,
    page,
  }) => {
    await appState({ 'Trivia Mode': 'On' });
    await page.goto('modules.php?name=Player');

    const body = await page.locator('body').textContent();
    expect(body).toContain(MODULE_NOT_ACTIVE);
  });

  test('Leaderboards career tab hidden when Trivia Mode is On', async ({
    appState,
    page,
  }) => {
    await appState({ 'Trivia Mode': 'On' });
    await page.goto('modules.php?name=Leaderboards&tab=career');

    const body = await page.locator('body').textContent();
    expect(body).toContain(MODULE_NOT_ACTIVE);
  });

  test('Leaderboards season tab hidden when Trivia Mode is On', async ({
    appState,
    page,
  }) => {
    await appState({ 'Trivia Mode': 'On' });
    await page.goto('modules.php?name=Leaderboards&tab=season');

    const body = await page.locator('body').textContent();
    expect(body).toContain(MODULE_NOT_ACTIVE);
  });
});

// ---------------------------------------------------------------------------
// Block F — GM-only pages: authenticated user with no team assignment
//
// These pages don't enforce admin or team-membership in code today; the plan
// intentionally exercises the "no team" branch to document current behavior.
//
// Trading, FreeAgency negotiate and DepthChartEntry each render a canonical
// `h1.ibl-title` for a no-team user, so those three assert `.ibl-title` alone
// — no `.ibl-card__title, h1, h2` fallback — plus an exact `h1.ibl-title`
// count of 1 and the page's heading text, which is what makes the check
// non-vacuous. `.first()` is retained on the visibility assertion because
// DepthChartEntry legitimately emits a second `.ibl-title` (the `h2` "Next
// Sim" heading); the count assertion is scoped to `h1.ibl-title` for the same
// reason. Player negotiate is deliberately different: it renders no title for
// a no-team user and asserts `.d-alert-error` instead.
//
// Assertions below were grounded against the running stack.
// IBL_TEST_USER_REGULAR must be set to run.
// ---------------------------------------------------------------------------

test.describe('GM-only pages: non-admin / no-team behavior', () => {
  test('Trading renders without PHP errors for a user with no team', async ({
    appState,
    page,
  }) => {
    await appState({
      'Allow Trades': 'Yes',
      'Current Season Phase': 'Regular Season',
    });
    const response = await page.goto('modules.php?name=Trading');
    expect(response?.status()).toBe(200);
    await assertNoPhpErrors(page, 'on Trading as non-admin');
    await expect(page.locator('.ibl-title').first(), 'Trading must render module chrome for a no-team user, not a blank page').toBeVisible();
    await expect(page.locator('h1.ibl-title')).toHaveCount(1);
    await expect(page.locator('h1.ibl-title')).toHaveText('Trading');
  });

  test('FreeAgency negotiate renders without PHP errors for a user with no team', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Phase': 'Free Agency' });
    const response = await page.goto(
      'modules.php?name=FreeAgency&pa=negotiate&pid=11',
    );
    expect(response?.status()).toBe(200);
    await assertNoPhpErrors(page, 'on FreeAgency negotiate as non-admin');
    await expect(page.locator('.ibl-title').first(), 'FreeAgency negotiate must render module chrome for a no-team user, not a blank page').toBeVisible();
    await expect(page.locator('h1.ibl-title')).toHaveCount(1);
    await expect(page.locator('h1.ibl-title')).toHaveText('Free Agency');
  });

  test('Player negotiate renders without PHP errors for a user with no team', async ({
    appState,
    page,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    const response = await page.goto(
      'modules.php?name=Player&pa=negotiate&pid=30',
    );
    expect(response?.status()).toBe(200);
    await assertNoPhpErrors(page, 'on Player negotiate as non-admin');
    await expect(
      page.locator('.d-alert-error').first(),
      'Player negotiate must show the no-team error message for a user with no team assignment',
    ).toBeVisible();
  });

  test('DepthChartEntry renders without PHP errors for a user with no team', async ({
    page,
  }) => {
    const response = await page.goto('modules.php?name=DepthChartEntry');
    expect(response?.status()).toBe(200);
    await assertNoPhpErrors(page, 'on DepthChartEntry as non-admin');
    await expect(page.locator('.ibl-title').first(), 'DepthChartEntry must render module chrome for a no-team user, not a blank page').toBeVisible();
    await expect(page.locator('h1.ibl-title')).toHaveCount(1);
    await expect(page.locator('h1.ibl-title')).toHaveText('Depth Chart Entry');
  });
});

// ---------------------------------------------------------------------------
// Block G — nav: admin-only "Voting Results" link is never shown to a non-admin
//
// The auth-regular user is roles_mask=0 with no ibl_team_info row
// (ci-seed.sql:1929), so getMyTeamMenu() returns null and the My Team menu
// does not render at all — the link is absent because no admin session ever
// emits it. The precise "menu present, Voting shown, Voting Results hidden"
// isolation is carried by NavigationMenuBuilderTest (admin=false + teamId set).
// ---------------------------------------------------------------------------

test.describe('Nav: Voting Results link hidden for non-admin', () => {
  test('rendered desktop nav has no Voting Results link', async ({ page }) => {
    await page.goto('index.php');
    await expect(
      desktopNav(page).getByRole('link', { name: 'Voting Results' }),
    ).toHaveCount(0);
  });
});
