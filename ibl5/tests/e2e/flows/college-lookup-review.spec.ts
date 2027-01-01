import type { Page, Locator } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import {
  deleteCollegeLookup,
  getCollegeLookup,
  getState,
  seedCollegeLookup,
  setState,
} from '../helpers/test-state';

/**
 * collegeLookupReview.php: admin review of college suggestions.
 *
 * Seed: the `ibl_college_lookups` block at the end of tests/e2e/fixtures/ci-seed.sql.
 *   - 'E2E College Duke'    draft_class, suggested 'Duke' (approved here)
 *   - 'Test Player Two'     plr pid 2 (ibl_plr seed row 2), unresolved. It only ever
 *                           gets an invalid value, so ibl_plr.college never changes.
 *   - 'Retired Legend'      plr pid 3 (ibl_plr seed row 3). Its suggestion is
 *                           `<img src=x onerror=alert(1)>` and it is never approved.
 *   - 'E2E College Reject'  draft_class, reserved for the reject case
 *   - 'E2E College NoCsrf'  draft_class, target of the tokenless POST
 *   - 'E2E College Pending' the one pending row (counted, never listed)
 *
 * The draft_class names match no ibl_plr or ibl_draft_class row, so approving
 * them writes no player row that another spec reads. Approving 'E2E College Duke'
 * therefore exercises the approved_later notice. The 'Approve button' block seeds
 * its own prospects through test-state.php and removes them after each test.
 *
 * Role gating (403 for a non-admin) lives in flows/role-gating-non-admin.spec.ts.
 */

const PAGE = 'collegeLookupReview.php';

const APPROVED = 'Approved. The college was saved to the player.';
const APPROVED_PROSPECT =
  'Approved. The college was saved to the draft class prospect. No player was changed.';
const APPROVED_LATER =
  'Approved, but nobody with that name was found for that draft, so the college is not saved to anyone yet. A later .plr import can save it if exactly one player drafted that year has the name.';
const SHARED =
  'The college was not saved to a player: two or more rows from that draft have the name. Set it in the database for the right person: by pid in ibl_plr if drafted, by id in ibl_draft_class if not. Then reject this row to clear it.';
const UNMATCHED =
  'No player was changed: that player is gone, or the site already has a college for that name. Reject this row to clear it.';

function rowFor(page: Page, name: string): Locator {
  return page.locator('#collegeLookupTable tbody tr', { hasText: name });
}

/** Submit a row form and wait for the PRG redirect target to load. */
async function submitAndLoad(page: Page, button: Locator): Promise<void> {
  await Promise.all([page.waitForEvent('load'), button.click()]);
}

test.describe('collegeLookupReview.php', () => {
  test.describe.configure({ mode: 'serial' });

  test('lists suggested and unresolved rows and escapes model output', async ({ page }) => {
    await page.goto(PAGE);
    await assertNoPhpErrors(page, 'college lookup review');

    await expect(page.getByRole('heading', { name: 'Review College Lookups' })).toBeVisible();
    await expect(page.getByTestId('college-lookup-counts')).toContainText('Queued:');
    await expect(rowFor(page, 'E2E College Duke')).toBeVisible();
    await expect(rowFor(page, 'Test Player Two')).toBeVisible();
    await expect(rowFor(page, 'Test Player Two').locator('input[name="college"]')).toHaveValue('');
    await expect(rowFor(page, 'E2E College Pending')).toHaveCount(0);

    // The seeded <img> suggestion must render as literal text, never as an element.
    const xssRow = rowFor(page, 'Retired Legend');
    await expect(xssRow).toContainText('<img src=x onerror=alert(1)>');
    await expect(page.locator('img[src="x"]')).toHaveCount(0);
    // A javascript: source_url renders as text, never as a link.
    await expect(xssRow.locator('a')).toHaveCount(0);
  });

  for (const width of [390, 1280]) {
    test(`at ${width}px the controls stay on screen and a long college fits its box`, async ({ page }) => {
      await page.setViewportSize({ width, height: 844 });
      await page.goto(PAGE);
      await expect(page.locator('meta[name="viewport"]')).toHaveAttribute('content', /width=device-width/);

      const row = rowFor(page, 'E2E College Duke');
      const input = row.locator('input[name="college"]');
      await input.fill('Eastern Washington University');
      await expect.poll(() => input.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);

      // The table must fit its scroll container, so Reject (the last control) needs no sideways scroll.
      await expect
        .poll(() => page.locator('.table-scroll-container').evaluate((el) => el.scrollWidth <= el.clientWidth))
        .toBe(true);
      await expect(row.getByRole('button', { name: 'Reject' })).toBeInViewport({ ratio: 1 });
    });
  }

  test('approving the Duke suggestion shows the approved_later notice and removes the row', async ({ page }) => {
    await page.goto(PAGE);
    const row = rowFor(page, 'E2E College Duke');
    await expect(row.locator('input[name="college"]')).toHaveValue('Duke');
    await submitAndLoad(page, row.getByRole('button', { name: 'Approve' }));

    await expect(page).toHaveURL(/result=approved_later$/);
    await expect(page.getByRole('status')).toHaveText(APPROVED_LATER);
    await expect(rowFor(page, 'E2E College Duke')).toHaveCount(0);
  });

  test('edit-and-approve with markup shows invalid and keeps the row', async ({ page }) => {
    await page.goto(PAGE);
    const row = rowFor(page, 'Test Player Two');
    await row.locator('input[name="college"]').fill('Duke<script>');
    await submitAndLoad(page, row.getByRole('button', { name: 'Approve' }));

    await expect(page).toHaveURL(/result=invalid/);
    await expect(page.getByRole('alert')).toContainText('invalid');
    await expect(rowFor(page, 'Test Player Two')).toBeVisible();
  });

  test('rejecting the reserved row shows Rejected and removes it', async ({ page }) => {
    await page.goto(PAGE);
    await submitAndLoad(page, rowFor(page, 'E2E College Reject').getByRole('button', { name: 'Reject' }));

    await expect(page).toHaveURL(/result=rejected/);
    await expect(page.getByRole('status')).toContainText('Rejected');
    await expect(rowFor(page, 'E2E College Reject')).toHaveCount(0);
  });

  test('a POST with no CSRF token changes nothing and shows expired', async ({ page, request }) => {
    await page.goto(PAGE);
    const id = await rowFor(page, 'E2E College NoCsrf').getAttribute('data-lookup-id');
    expect(id).toMatch(/^[0-9]+$/);

    const response = await request.post(PAGE, {
      form: { action: 'approve', id: id ?? '', college: 'Kansas' },
    });
    expect(response.url()).toContain('result=expired');
    const body = await response.text();
    expect(body).toContain('This page expired');
    expect(body).not.toContain('That was invalid');

    await page.goto(PAGE);
    await expect(rowFor(page, 'E2E College NoCsrf')).toBeVisible();
  });

  test('the League Control Panel links to the review page', async ({ page, request }) => {
    // The link sits beside the draft class uploader, which renders in the Playoffs
    // and Draft phases. The LCP reads the phase from ibl_settings through a
    // repository, so the appState cookie never reaches it: set the DB, then restore.
    const before = await getState(request);
    await setState(request, { 'Current Season Phase': 'Draft' });
    try {
      await page.goto('modules.php?name=LeagueControlPanel');
      const link = page.getByRole('link', { name: 'Review College Lookups' });
      await expect(link).toHaveAttribute('href', '/ibl5/collegeLookupReview.php');
      const href = await link.getAttribute('href');
      await page.goto(href ?? '');
      await expect(page).toHaveURL(/collegeLookupReview\.php/);
      await expect(page.getByRole('heading', { name: 'Review College Lookups' })).toBeVisible();
    } finally {
      await setState(request, { 'Current Season Phase': before['Current Season Phase'] ?? '' });
    }
  });
});

test.describe('collegeLookupReview.php: Approve button', () => {
  const ONE_PROSPECT = 'E2E Approve One';
  const TWO_PROSPECTS = 'E2E Approve Twins';
  const OLD_YEAR = 'E2E Approve Oldyear';
  const ONE_PLAYER = 'E2E Approve Player';
  const TWO_PLAYERS = 'E2E Approve Namesakes';
  const HAS_COLLEGE = 'E2E Approve Holder';

  test.describe.configure({ mode: 'serial' });

  test.afterEach(async ({ request }) => {
    for (const name of [ONE_PROSPECT, TWO_PROSPECTS, OLD_YEAR, ONE_PLAYER, TWO_PLAYERS, HAS_COLLEGE]) {
      await deleteCollegeLookup(request, name);
    }
  });

  /** Press the real Approve button on the row for `name`. */
  async function approve(page: Page, name: string): Promise<void> {
    await page.goto(PAGE);
    await submitAndLoad(page, rowFor(page, name).getByRole('button', { name: 'Approve' }));
  }

  test('saves the edited college to the matching prospect', async ({ page, request }) => {
    await seedCollegeLookup(request, ONE_PROSPECT, 1);
    expect(await getCollegeLookup(request, ONE_PROSPECT)).toEqual({
      status: 'suggested', colleges: [''], player_colleges: [],
    });

    await page.goto(PAGE);
    const row = rowFor(page, ONE_PROSPECT);
    await expect(row.locator('input[name="college"]')).toHaveValue('Duke');
    await row.locator('input[name="college"]').fill('Gonzaga');
    await submitAndLoad(page, row.getByRole('button', { name: 'Approve' }));

    await expect(page).toHaveURL(/result=approved_prospect$/);
    await expect(page.getByRole('status')).toHaveText(APPROVED_PROSPECT);
    await expect(rowFor(page, ONE_PROSPECT)).toHaveCount(0);
    expect(await getCollegeLookup(request, ONE_PROSPECT)).toEqual({
      status: 'approved', colleges: ['Gonzaga'], player_colleges: [],
    });
  });

  test('saves the college to the one player with the name', async ({ page, request }) => {
    await seedCollegeLookup(request, ONE_PLAYER, 0, { players: 1 });

    await approve(page, ONE_PLAYER);

    await expect(page).toHaveURL(/result=approved$/);
    await expect(page.getByRole('status')).toHaveText(APPROVED);
    await expect(rowFor(page, ONE_PLAYER)).toHaveCount(0);
    expect(await getCollegeLookup(request, ONE_PLAYER)).toEqual({
      status: 'approved', colleges: [], player_colleges: ['Duke'],
    });
  });

  test('saves nothing when two players share the name', async ({ page, request }) => {
    await seedCollegeLookup(request, TWO_PLAYERS, 0, { players: 2 });

    await approve(page, TWO_PLAYERS);

    await expect(page).toHaveURL(/result=shared$/);
    await expect(page.getByRole('alert')).toHaveText(SHARED);
    await expect(rowFor(page, TWO_PLAYERS)).toBeVisible();
    expect(await getCollegeLookup(request, TWO_PLAYERS)).toEqual({
      status: 'suggested', colleges: [], player_colleges: ['', ''],
    });
  });

  test('keeps the college a player already has', async ({ page, request }) => {
    await seedCollegeLookup(request, HAS_COLLEGE, 0, { players: 1, playerCollege: 'Kansas' });

    await approve(page, HAS_COLLEGE);

    await expect(page).toHaveURL(/result=unmatched$/);
    await expect(page.getByRole('alert')).toHaveText(UNMATCHED);
    await expect(rowFor(page, HAS_COLLEGE)).toBeVisible();
    expect(await getCollegeLookup(request, HAS_COLLEGE)).toEqual({
      status: 'suggested', colleges: [], player_colleges: ['Kansas'],
    });
  });

  test('an old-year lookup leaves a new prospect with the same name blank', async ({ page, request }) => {
    await seedCollegeLookup(request, OLD_YEAR, 1, { yearsAgo: 10 });

    await approve(page, OLD_YEAR);

    await expect(page).toHaveURL(/result=approved_later$/);
    await expect(page.getByRole('status')).toHaveText(APPROVED_LATER);
    await expect(rowFor(page, OLD_YEAR)).toHaveCount(0);
    expect(await getCollegeLookup(request, OLD_YEAR)).toEqual({
      status: 'approved', colleges: [''], player_colleges: [],
    });
  });

  test('saves nothing when two prospects share the name, and Reject clears the row', async ({ page, request }) => {
    await seedCollegeLookup(request, TWO_PROSPECTS, 2);

    await approve(page, TWO_PROSPECTS);

    await expect(page).toHaveURL(/result=shared$/);
    await expect(page.getByRole('alert')).toHaveText(SHARED);
    expect(await getCollegeLookup(request, TWO_PROSPECTS)).toEqual({
      status: 'suggested', colleges: ['', ''], player_colleges: [],
    });

    // The notice says to reject the row, so press it.
    await submitAndLoad(page, rowFor(page, TWO_PROSPECTS).getByRole('button', { name: 'Reject' }));
    await expect(page).toHaveURL(/result=rejected$/);
    await expect(rowFor(page, TWO_PROSPECTS)).toHaveCount(0);
    expect(await getCollegeLookup(request, TWO_PROSPECTS)).toEqual({
      status: 'rejected', colleges: ['', ''], player_colleges: [],
    });
  });
});
