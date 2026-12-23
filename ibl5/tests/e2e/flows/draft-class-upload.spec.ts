import { randomBytes } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import type { Page } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors, detectPhpError } from '../helpers/php-errors';
import { fetchToken } from '../helpers/csrf';
import {
  getDraftClass,
  getSavedRows,
  setDraftClassSnapshot,
  setSeasonDraftPick,
} from '../helpers/test-state';

/**
 * uploadDraftClass.php — CSRF rejection, preview flow, output escaping, and the
 * empty-session commit guard.
 *
 * THREE TESTS PRESS IMPORT AND TWO OF THEM WRITE. The commit path wipes
 * ibl_draft_class and replaces it wholesale; draft.spec.ts, draft-history.spec.ts and
 * projected-draft-order*.spec.ts all read that table under fullyParallel
 * sharding. This file therefore runs in the `mutators` project
 * (playwright.config.ts), which CI runs with one worker against its own DB, and
 * chromium's testIgnore keeps it out of the sharded run. The last test proves
 * the import queues blank colleges for lookup. Rollback safety is covered by the
 * DB integration test
 * (tests/DatabaseIntegration/DraftClassImport/DraftClassImportIntegrationTest.php),
 * which owns its own transaction.
 *
 * Draft-started check: the page refuses an upload once its season has a pick, and
 * it reads that season through the `_test_overrides` cookie. Every test that
 * uploads a valid file runs in a season from before the league existed, so a real
 * pick cannot change its result. The real season's draft slots are never written.
 *
 * Every test copies ibl_draft_class aside first and puts it back afterwards.
 *
 * Session hygiene: the `page` and `request` fixtures share one pinned
 * server-side PHPSESSID (see playwright-tests.md § Shared server session), and a
 * successful upload parks the parsed rows in $_SESSION until commit or cancel.
 * Every test therefore ends by GETting ?action=cancel, so no test — here or in
 * another worker — inherits a primed preview.
 *
 * Role gating (403 for a non-admin) lives in flows/role-gating-non-admin.spec.ts
 * Block A: that file already carries the IBL_TEST_USER_REGULAR skip guard and
 * the matching .e2e-hygiene-skip-allowlist entry, and its header commits to
 * holding the whole role-gating matrix. Putting the guard in THIS file would
 * skip the CSRF/preview/escaping tests too whenever the regular-user env vars
 * are unset.
 */

const PAGE = 'uploadDraftClass.php';

/** A random 64-hex token — correct format, wrong value. */
function forgedToken(): string {
  return randomBytes(32).toString('hex');
}

/**
 * A syntactically valid 27-field row. Field 4 (team) is deliberately blank —
 * that is what the real export ships.
 */
const DEFAULT_RATINGS = [50, 45, 20, 80, 10, 35, 5, 10, 8, 4, 3, 2, 60, 55, 50, 45, 50, 50, 50, 50];

function csvRow(name: string, pos = 'PG', ratingList: number[] = DEFAULT_RATINGS): string {
  const ratings = ratingList.join(',');
  return `${name},${pos},20,,${ratings},70,60,55`;
}

/** 28 characters — inside the 32-char name cap, so it reaches the preview cell. */
const XSS_PAYLOAD = '<img src=x onerror=alert(1)>';

/** A season from before the league existed, where a planted pick touches nothing real. */
const GUARD_YEAR = 1950;

/**
 * Upload rows that each name a college (field 36), so an import that goes through
 * queues no off-site lookup.
 */
async function uploadRows(page: Page, names: string[]): Promise<void> {
  await page.locator('#draftClassFile').setInputFiles({
    name: 'guard.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(
      names.map((name) => `${csvRow(name)}${','.repeat(8)},Duke\n`).join(''),
    ),
  });
}

async function pressImport(page: Page): Promise<void> {
  await Promise.all([
    page.waitForEvent('load'),
    page.getByRole('button', { name: 'Import' }).click(),
  ]);
}

/** The row count the preview says an import would delete. */
async function previewDeleteCount(page: Page): Promise<number> {
  const sentence = page.getByText(/^This will delete /);
  await expect(sentence).toBeVisible();
  return Number((await sentence.textContent())?.match(/delete (\d+) existing/)?.[1]);
}

test.describe('uploadDraftClass.php', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ request }) => {
    await setDraftClassSnapshot(request, 'snapshot');
  });

  test.afterEach(async ({ request }) => {
    // Drop any parked preview payload from the shared server session.
    await request.get(`${PAGE}?action=cancel`);
    await setSeasonDraftPick(request, GUARD_YEAR, false);
    await setDraftClassSnapshot(request, 'restore');
  });

  // ── CSRF (matrix rows 21, 22) ─────────────────────────────────────────────

  test('upload POST with a forged token is rejected before parsing', async ({
    request,
  }) => {
    const response = await request.post(PAGE, {
      form: { action: 'upload', _csrf_token: forgedToken() },
    });
    expect(response.status()).toBe(403);
    const html = await response.text();
    // The gate precedes the file read, so this message is itself proof that
    // nothing was parsed and nothing was parked in $_SESSION.
    expect(html).toContain('Invalid or expired form submission');
    expect(detectPhpError(html)).toBeNull();
  });

  test('commit POST with a forged token is rejected before any DB write', async ({
    request,
  }) => {
    const response = await request.post(PAGE, {
      form: { action: 'commit', _csrf_token: forgedToken() },
    });
    expect(response.status()).toBe(403);
    const html = await response.text();
    // Rejected before the DELETE/INSERT transaction opens.
    expect(html).toContain('Invalid or expired form submission');
    expect(html).not.toContain('Imported');
    expect(detectPhpError(html)).toBeNull();
  });

  // ── Empty-session commit guard (matrix row 31) ────────────────────────────

  test('commit with a valid token but no parked upload redirects to the expired notice', async ({
    request,
  }) => {
    // Guarantee an empty payload first — the shared session may carry one from
    // an earlier test in this file.
    await request.get(`${PAGE}?action=cancel`);

    const token = await fetchToken(request, PAGE);
    const response = await request.post(PAGE, {
      form: { action: 'commit', _csrf_token: token },
    });

    expect(response.url()).toContain('uploadDraftClass.php');
    const html = await response.text();
    // Proves the empty-session guard fires ahead of the transaction: a valid
    // token got past CSRF, and the request still never reached a DB write.
    expect(html).toContain('Your upload expired');
    expect(html).not.toContain('Imported');
    expect(detectPhpError(html)).toBeNull();
  });

  // ── Preview flow (matrix row 24) ──────────────────────────────────────────

  test('admin uploading 98rookies.csv sees a 67-row preview announcing 67 insertions', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR) });
    const fixture = readFileSync(
      resolve(
        test.info().project.testDir,
        '../DraftClassImport/fixtures/98rookies.csv',
      ),
    );

    await page.goto(PAGE);
    // The picker label is the only visible control, and choosing a file submits
    // the form — there is no second button to press.
    await expect(page.getByText('Click to choose .csv')).toBeVisible();
    await page.locator('#draftClassFile').setInputFiles({
      name: '98rookies.csv',
      mimeType: 'text/csv',
      buffer: fixture,
    });

    await expect(page.locator('.ibl-data-table tbody tr')).toHaveCount(67);

    // The insert count (67) is deterministic from the fixture. The delete count
    // is a live SELECT COUNT(*) over ibl_draft_class, which differs between the
    // CI seed (6 rows, fixtures/ci-seed.sql) and a developer's own database, so
    // it is matched structurally rather than pinned to an environment-specific
    // number — pinning it would make this test pass only in CI.
    await expect(page.getByText(/^This will delete /)).toHaveText(
      /^This will delete \d+ existing rows? and insert 67 new ones\.$/,
    );
    // Nothing may have been written yet.
    await expect(page.getByText('Nothing has been written yet.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Import' })).toBeVisible();

    // Headers are the labels the league reads on the ratings table, not the
    // SQL-safe DB column names (r_3ga, r_drive_off, r_trans_off).
    await expect(
      page.locator('.ibl-data-table thead th').allTextContents(),
    ).resolves.toEqual([
      'Player', 'Pos', 'Age', 'Team',
      '2ga', '2g%', 'fta', 'ft%', '3ga', '3g%',
      'orb', 'drb', 'ast', 'stl', 'tvr', 'blk',
      'oo', 'do', 'po', 'to', 'od', 'dd', 'pd', 'td',
      'Tal', 'Skl', 'Int',
      'Height', 'Weight', 'Peak Age', 'Clutch', 'Consistency', 'Games', 'Avg Min', 'PF',
      'College',
    ]);

    // Column-group separators (csv-import.css) mirror the ratings table's
    // grouping. Asserting the computed border, not just the class, is what proves
    // the rule survives: Ratings.php's own sep-r rules are scoped to .team-table,
    // so a class alone would render nothing here.
    const strongBorder = page
      .locator('.ibl-data-table tbody tr')
      .first()
      .locator('td.sep-r-team')
      .first();
    await expect(strongBorder).toHaveCSS('border-right-width', '2px');
    // --gray-400: the strong rule has to stay visibly darker than the weak one,
    // or the grouping it draws collapses into a single flat tier.
    await expect(strongBorder).toHaveCSS('border-right-color', 'rgb(156, 163, 175)');
    const weakBorder = page
      .locator('.ibl-data-table tbody tr')
      .first()
      .locator('td.sep-r-weak')
      .first();
    await expect(weakBorder).toHaveCSS('border-right-width', '2px');
    await expect(weakBorder).toHaveCSS('border-right-color', 'rgb(229, 231, 235)'); // --gray-200

    await assertNoPhpErrors(page, 'on the draft class preview');
  });

  test('uploads a 36-field CSV and previews the College column', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR) });
    await page.goto(PAGE);
    await page.locator('#draftClassFile').setInputFiles({
      name: 'with-college.csv',
      mimeType: 'text/csv',
      // Fields 28-35 are the offseason columns (left blank); field 36 is the college.
      buffer: Buffer.from(`${csvRow('College Prospect')}${','.repeat(8)},Duke\n`),
    });

    await expect(page.locator('.ibl-data-table thead th').last()).toHaveText('College');
    await expect(
      page.locator('.ibl-data-table tbody tr').first().locator('td').last(),
    ).toHaveText('Duke');

    await assertNoPhpErrors(page, 'on the 36-field preview');
  });

  test('choosing a non-.csv file is refused in the browser and never uploaded', async ({
    page,
  }) => {
    await page.goto(PAGE);
    await page.locator('#draftClassFile').setInputFiles({
      name: '98rookies.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from(`${csvRow('Safe Prospect')}\n`),
    });

    await expect(page.getByText('That is not a .csv file.')).toBeVisible();
    // No submit fired: the picker button is still what renders, and no preview exists.
    await expect(page.getByText('Click to choose .csv')).toBeVisible();
    await expect(page.locator('.ibl-data-table')).toHaveCount(0);

    await assertNoPhpErrors(page, 'on the rejected-extension form');
  });

  test('client-side .csv error stays hidden until a non-.csv file is chosen', async ({
    page,
  }) => {
    await page.goto(PAGE);
    // The alert carries d-alert's grid display; preflight's [hidden] rule must still win.
    await expect(page.locator('#draftClassClientError')).toBeHidden();

    await page.locator('#draftClassFile').setInputFiles({
      name: 'notes.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('x'),
    });

    await expect(page.locator('#draftClassClientError.d-alert-error')).toBeVisible();
  });

  // ── Escaping (matrix rows 25, 26) ─────────────────────────────────────────

  test('an HTML payload in a name renders as literal text in the preview cell', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR) });
    let dialogFired = false;
    page.on('dialog', (dialog) => {
      dialogFired = true;
      void dialog.dismiss();
    });

    await page.goto(PAGE);
    await page.locator('#draftClassFile').setInputFiles({
      name: 'xss-name.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(
        `${csvRow(XSS_PAYLOAD)}\n${csvRow('Safe Prospect')}\n`,
      ),
    });

    const firstNameCell = page.locator('.ibl-data-table tbody tr').first().locator('td').first();
    await expect(firstNameCell).toHaveText(XSS_PAYLOAD);
    // The payload must never have been parsed as markup.
    await expect(page.locator('img[onerror]')).toHaveCount(0);
    expect(dialogFired, 'an alert() dialog fired — the payload executed').toBe(false);

    await assertNoPhpErrors(page, 'on the escaped-name preview');
  });

  test('an HTML payload echoed inside an error message renders as literal text', async ({
    page,
    request,
  }) => {
    let dialogFired = false;
    page.on('dialog', (dialog) => {
      dialogFired = true;
      void dialog.dismiss();
    });

    await page.goto(PAGE);
    await page.locator('#draftClassFile').setInputFiles({
      name: 'xss-pos.csv',
      mimeType: 'text/csv',
      // The payload sits in `pos`, which is invalid, so the parser quotes it
      // back inside a per-line error message rather than a table cell.
      buffer: Buffer.from(
        `${csvRow('Bad Position Guy', XSS_PAYLOAD)}\n${csvRow('Safe Prospect')}\n`,
      ),
    });

    const firstError = page.locator('.d-alert-error li').first();
    await expect(firstError).toContainText(XSS_PAYLOAD);
    await expect(page.locator('img[onerror]')).toHaveCount(0);
    expect(dialogFired, 'an alert() dialog fired — the payload executed').toBe(false);
    // A rejected file is never parked, so the upload form is still what renders.
    await expect(page.locator('.ibl-data-table')).toHaveCount(0);

    await assertNoPhpErrors(page, 'on the escaped-error page');
    // The rejected file saved nothing, not even its good row.
    expect(await getSavedRows(request, 'draft-class-row', { name: 'Safe Prospect' })).toEqual([]);
  });

  // ── No re-upload once the season's draft has started ──────────────────────

  test('Import is refused when a pick lands after the preview', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR) });
    // An open slot does not block the preview. The pick below fills it.
    await setSeasonDraftPick(request, GUARD_YEAR, 'open');
    await page.goto(PAGE);
    await uploadRows(page, ['Late Pick Prospect']);
    const before = await previewDeleteCount(page);
    // A one-row import that slipped through would leave the table at 1.
    expect(before).toBeGreaterThan(1);

    await setSeasonDraftPick(request, GUARD_YEAR, true);
    await pressImport(page);

    await expect(page.getByRole('alert')).toContainText('draft has already started');
    await expect(page.getByRole('alert')).toContainText('Nothing was changed');
    await expect(page.getByText(/^Imported /)).toHaveCount(0);

    // goto, never reload: a reload would re-send the Import form.
    await page.goto(PAGE);
    await expect(page.locator('#draftClassLabel')).toBeVisible();
    await expect(page.locator('.ibl-data-table')).toHaveCount(0);

    await setSeasonDraftPick(request, GUARD_YEAR, false);
    await uploadRows(page, ['Late Pick Prospect']);
    expect(await previewDeleteCount(page)).toBe(before);

    await assertNoPhpErrors(page, 'after a refused import');
  });

  test('an upload made after the draft started shows the refusal instead of a preview', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR) });
    await setSeasonDraftPick(request, GUARD_YEAR, true);
    await page.goto(PAGE);
    await uploadRows(page, ['Too Late Prospect']);

    await expect(page.getByRole('alert')).toContainText('draft has already started');
    await expect(page.locator('.ibl-data-table')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Import' })).toHaveCount(0);
    await expect(page.locator('#draftClassLabel')).toBeVisible();

    await assertNoPhpErrors(page, 'on the refused preview');
  });

  test('Import still works when only another season has picks', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR + 1) });
    await setSeasonDraftPick(request, GUARD_YEAR, true);
    await page.goto(PAGE);
    await uploadRows(page, ['Next Class One', 'Next Class Two']);
    await expect(page.locator('.ibl-data-table tbody tr')).toHaveCount(2);

    await pressImport(page);

    await expect(page.getByText('Imported 2 players.')).toBeVisible();
    await expect(page.getByRole('alert')).toHaveCount(0);
    // The message above comes from the URL, so read the saved rows too.
    const saved = { pos: 'PG', age: 20, college: 'Duke', drafted: 0 };
    expect(await getDraftClass(request)).toEqual([
      { name: 'Next Class One', ...saved },
      { name: 'Next Class Two', ...saved },
    ]);
    await assertNoPhpErrors(page, 'after an allowed import');
  });

  test('the draft-pick fixture refuses a real season', async ({ request }) => {
    const response = await request.delete(
      'test-state.php?action=set-season-draft-pick&year=2026&present=1',
    );
    expect(response.status()).toBe(400);
  });

  // ── Import queues blank colleges for lookup (plan matrix row 21) ──────────

  test('importing a class queues each blank-college row on the review page', async ({
    appState,
    page,
    request,
  }) => {
    await appState({ 'Current Season Ending Year': String(GUARD_YEAR) });
    // Twenty different-enough ratings, so a column saved to the wrong field shows up.
    const ratings = [50, 45, 20, 80, 10, 35, 5, 11, 8, 4, 3, 2, 60, 59, 58, 57, 56, 55, 54, 53];
    const ratingColumns = [
      'fga', 'fgp', 'fta', 'ftp', 'r_3ga', 'r_3gp', 'orb', 'drb', 'ast', 'stl',
      'tvr', 'blk', 'oo', 'r_drive_off', 'po', 'r_trans_off', 'od', 'dd', 'pd', 'td',
    ];
    const saved: Record<string, number> = {
      ...Object.fromEntries(ratingColumns.map((column, i) => [column, ratings[i]])),
      talent: 70,
      skill: 60,
      intangibles: 55,
    };
    // Fresh names each run, so the delta stays 3 on a re-run against the same DB.
    const suffix = randomBytes(4).toString('hex');
    const blankNames = [`Queue A ${suffix}`, `Queue B ${suffix}`, `Queue C ${suffix}`];
    const queued = page.getByTestId('count-queued');

    await page.goto('collegeLookupReview.php');
    const before = Number(await queued.textContent());
    expect(Number.isInteger(before), 'Queued count is not a number').toBe(true);

    await page.goto(PAGE);
    await page.locator('#draftClassFile').setInputFiles({
      name: 'queue.csv',
      mimeType: 'text/csv',
      // Three rows with no college field, and one row that names its college
      // in field 36 (fields 28-35 left blank).
      // Only the three blank rows may reach the queue.
      buffer: Buffer.from(
        `${blankNames.map((name) => csvRow(name, 'PG', ratings)).join('\n')}\n${csvRow(`Queue D ${suffix}`, 'PG', ratings)}${','.repeat(8)},Duke\n`,
      ),
    });
    await expect(page.locator('.ibl-data-table tbody tr')).toHaveCount(4);

    await Promise.all([
      page.waitForEvent('load'),
      page.getByRole('button', { name: 'Import' }).click(),
    ]);
    await expect(page.getByText('Imported 4 players.')).toBeVisible();

    // Read-back: all four rows hold the uploaded values.
    for (const name of [...blankNames, `Queue D ${suffix}`]) {
      const rows = await getSavedRows(request, 'draft-class-row', { name });
      expect(rows, `${name} must be saved once`).toHaveLength(1);
      expect(rows[0]).toMatchObject(saved);
      expect(rows[0].college ?? '').toBe(name.startsWith('Queue D') ? 'Duke' : '');
    }

    await page.goto('collegeLookupReview.php');
    await expect(queued).toHaveText(String(before + 3));
    await assertNoPhpErrors(page, 'on the review page after an import');
  });
});
