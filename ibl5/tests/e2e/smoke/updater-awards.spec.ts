import { test, expect } from '../fixtures/auth';
import type { Locator, Page } from '@playwright/test';
import {
  setState,
  setEoyVotes,
  setLeadersHtm,
  setLeadersHtmWithStatLeader,
  setChampion,
  setAward,
  getAwards,
  deleteAwardsAfter,
} from '../helpers/test-state';
import { runUpdater } from '../helpers/updater';

// E2E tests for the updater awards steps:
//   - GenerateSeasonAwardsStep (Season awards card)
//   - EndOfSeasonImportStep Finals MVP card
//
// The updater is now POST-only + CSRF-validated: it runs when the admin clicks
// the LCP "Update All The Things" button (carrying a valid token). runUpdater()
// navigates to the LCP and clicks that button. The button is phase-gated, so
// every test sets a button-rendering phase (Regular Season or Playoffs) via
// DB-level setState before triggering — the CI seed phase ('Free Agency')
// renders no button.
//
// The updater script queries ibl_settings via $lcpRepo->getSetting()
// (direct DB read), so cookie-based appState overrides don't work here — and
// the LCP reads the phase the same way, so setState (DB-level) is required.
//
// The CI seed has:
//   - Phase = 'Free Agency' (non-Playoffs, renders no Update-All button)
//   - No ibl_jsb_history rows with won_championship=1 for year 2026,
//     so EndOfSeasonImportStep is skipped ("No champion determined yet")
//   - No Leaders.htm at $basePath/ibl/IBL/Leaders.htm, so the Generate button
//     is gated behind "Leaders.htm not found" even when votes ≥ 75%
//   - No 'Most Valuable Player (1st)' award for 2026, so
//     awardsAlreadyGenerated = false (no short-circuit)
//
// Tests are serial because they mutate shared DB rows.
// The updater pipeline runs many steps before reaching the awards steps,
// so we need a longer test timeout than the default 30s.
test.describe.configure({ mode: 'serial', timeout: 120_000 });

const SEASON_YEAR = 2026;

// A seeded player (ibl_plr in ci-seed.sql). The name belongs to one pid only, so
// the award writer must find it.
const FINALS_MVP = { name: 'Test Player', pid: 1 };

/**
 * Click a card's button and wait for the redirect back to the League Control
 * Panel. Fails if the panel rejected the form (missing or stale CSRF token).
 */
async function clickAndLand(page: Page, button: Locator): Promise<void> {
  await Promise.all([
    page.waitForURL(/name=LeagueControlPanel&(success|error)=/, {
      timeout: 60_000,
    }),
    button.click(),
  ]);
  await expect(
    page.getByRole('heading', { name: 'League Control Panel' }),
  ).toBeVisible();
  await expect(page.locator('body')).not.toContainText(
    'Invalid or expired form submission',
  );
}

test.describe('Updater awards — GenerateSeasonAwardsStep', () => {
  // Highest row ids from the snapshot taken before the button click. Null until
  // a test takes a snapshot. The button writes real player names, so cleanup
  // deletes by row id and leaves rows that existed before the test alone.
  let snapshotAwardId: number | null = null;
  let snapshotGmId: number | null = null;

  test.afterEach(async ({ request }) => {
    if (snapshotAwardId !== null && snapshotGmId !== null) {
      await deleteAwardsAfter(
        request,
        SEASON_YEAR,
        snapshotAwardId,
        snapshotGmId,
      );
    }
    snapshotAwardId = null;
    snapshotGmId = null;
    await setEoyVotes(request, 0);
    await setLeadersHtm(request, false);
    await setAward(request, SEASON_YEAR, 'Most Valuable Player (1st)', false);
    await setState(request, { 'Current Season Phase': 'Regular Season' });
  });

  test('phase not Playoffs: shows "Only available during Playoffs phase"', async ({
    page,
    request,
  }) => {
    // Regular Season is a non-Playoffs phase that still renders the Update-All
    // button, so the "Only available during Playoffs phase" skip holds.
    await setState(request, { 'Current Season Phase': 'Regular Season' });
    await runUpdater(page);

    await expect(
      page.getByText('Only available during Playoffs phase'),
    ).toBeVisible({ timeout: 60_000 });
  });

  test('Playoffs + votes < 75%: shows "Voting not yet complete"', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setEoyVotes(request, 15);
    await runUpdater(page);

    await expect(
      page.getByText(/Voting not yet complete/),
    ).toBeVisible({ timeout: 60_000 });
  });

  test('Playoffs + votes ≥ 75% + no Leaders.htm: shows upload prompt', async ({
    page,
    request,
  }) => {
    // 21/28 = 75% threshold met, but Leaders.htm is not present in the
    // test environment — the step shows the missing-file message instead
    // of the Generate button.
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setEoyVotes(request, 21);
    await runUpdater(page);

    await expect(
      page.getByText('Leaders.htm not found'),
    ).toBeVisible({ timeout: 60_000 });
  });

  test('all conditions met: renders Generate Season Awards card with button', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setEoyVotes(request, 21);
    await setLeadersHtm(request, true);
    await runUpdater(page);

    const card = page.locator('.ibl-card', { hasText: 'Season Awards' });
    await expect(card).toBeVisible({ timeout: 60_000 });
    await expect(card.getByText(/21\/28 EOY votes submitted/)).toBeVisible();
    await expect(
      card.getByRole('button', { name: 'Generate Season Awards' }),
    ).toBeVisible();
  });

  test('Generate Season Awards button: awards are recorded', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setEoyVotes(request, 21);
    await setLeadersHtm(request, true);

    const before = await getAwards(request, SEASON_YEAR);
    // The delete is also scoped by year, so 0 is right for a year with no rows.
    snapshotAwardId = Math.max(0, ...before.awards.map((r) => r.table_id));
    snapshotGmId = Math.max(0, ...before.gm_awards.map((r) => r.table_id));
    const oldAwardIds = new Set(before.awards.map((r) => r.table_id));
    const oldGmIds = new Set(before.gm_awards.map((r) => r.table_id));

    await runUpdater(page);

    const card = page.locator('.ibl-card', { hasText: 'Season Awards' });
    await expect(card).toBeVisible({ timeout: 60_000 });
    await clickAndLand(
      page,
      card.getByRole('button', { name: 'Generate Season Awards' }),
    );

    const alert = page.locator('.ibl-alert--success');
    await expect(alert).toHaveText(
      /Season awards generated: (\d+) inserted, 0 already existed\. Total: (\d+)\./,
    );
    const match = /Season awards generated: (\d+) inserted/.exec(
      (await alert.textContent()) ?? '',
    );
    const inserted = Number(match?.[1]);

    const after = await getAwards(request, SEASON_YEAR);
    const newAwards = after.awards.filter((r) => !oldAwardIds.has(r.table_id));
    const newGmAwards = after.gm_awards.filter(
      (r) => !oldGmIds.has(r.table_id),
    );

    expect(newAwards.length + newGmAwards.length).toBe(inserted);
    expect(inserted).toBeGreaterThan(0);
    expect(newAwards.map((r) => r.award)).toContain(
      'Most Valuable Player (1st)',
    );
    expect(
      newAwards.find((r) => r.award === 'Most Valuable Player (1st)')?.pid,
    ).toEqual(expect.any(Number));
    expect(newGmAwards.map((r) => r.award)).toContain('GM of the Year');
    // The test Leaders.htm is a comment with no tables, so every new
    // ibl_awards row comes from the seeded votes.
    for (const row of newAwards) {
      expect(row.award).toMatch(
        /^(Most Valuable Player|6th Man Award|Rookie of the Year) \(|^All-League |^All-Rookie /,
      );
    }
  });

  test('Generate Season Awards button: one name per stat leader spot', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setEoyVotes(request, 21);
    await setLeadersHtmWithStatLeader(request, SEASON_YEAR);

    const before = await getAwards(request, SEASON_YEAR);
    snapshotAwardId = Math.max(0, ...before.awards.map((r) => r.table_id));
    snapshotGmId = Math.max(0, ...before.gm_awards.map((r) => r.table_id));
    expect(
      before.awards.filter((r) => r.award === 'Scoring Leader (1st)'),
    ).toHaveLength(0);
    expect(
      before.awards.filter((r) => r.award === 'Rebounding Leader (1st)'),
    ).toHaveLength(1);

    await runUpdater(page);

    const card = page.locator('.ibl-card', { hasText: 'Season Awards' });
    await expect(card).toBeVisible({ timeout: 60_000 });
    await clickAndLand(
      page,
      card.getByRole('button', { name: 'Generate Season Awards' }),
    );

    // The one skip is the planted rebounding spot.
    await expect(page.locator('.ibl-alert--success')).toHaveText(
      /Season awards generated: \d+ inserted, 1 already existed\./,
    );

    const after = await getAwards(request, SEASON_YEAR);
    const namesFor = (award: string): string[] =>
      after.awards.filter((r) => r.award === award).map((r) => r.name);
    expect(namesFor('Scoring Leader (1st)')).toEqual(["E2E O'Leader"]);
    expect(namesFor('Rebounding Leader (1st)')).toEqual(['E2E Prior Holder']);
  });

  test('awards already generated: shows success message, no card', async ({
    page,
    request,
  }) => {
    // The already-generated short-circuit fires before the phase gate, so the
    // message holds at any phase; Regular Season just renders the trigger button.
    await setState(request, { 'Current Season Phase': 'Regular Season' });
    await setAward(request, SEASON_YEAR, 'Most Valuable Player (1st)', true);
    await runUpdater(page);

    await expect(
      page.getByText(`Season awards already generated for ${SEASON_YEAR}`),
    ).toBeVisible({ timeout: 60_000 });
    await expect(
      page.getByRole('button', { name: 'Generate Season Awards' }),
    ).not.toBeVisible();
  });
});

test.describe('Updater awards — EndOfSeasonImportStep', () => {
  // Highest row ids before the Finals MVP press. The press saves a real player
  // name, so cleanup deletes by row id. Null until the press test sets it.
  let snapshot: { awardId: number; gmId: number } | null = null;

  test.afterEach(async ({ request }) => {
    if (snapshot !== null) {
      await deleteAwardsAfter(
        request,
        SEASON_YEAR,
        snapshot.awardId,
        snapshot.gmId,
      );
    }
    snapshot = null;
    await setChampion(request, SEASON_YEAR, false);
    await setAward(request, SEASON_YEAR, 'IBL Finals MVP', false);
    await setState(request, { 'Current Season Phase': 'Regular Season' });
  });

  test('no champion: Finals MVP UI is not shown', async ({ page, request }) => {
    // CI seed has no won_championship=1 row for season year 2026, so
    // EndOfSeasonImportStep returns skipped and "IBL Finals MVP" is never rendered.
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await runUpdater(page);

    // Anchor: confirm the pipeline ran to completion before checking negative
    await expect(
      page.getByText(/\d+\s+(steps?\s+completed|succeeded)/i),
    ).toBeVisible({ timeout: 60_000 });

    await expect(page.getByText('IBL Finals MVP')).not.toBeVisible();
  });

  test('champion exists + no Finals MVP: renders Finals MVP input form', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setChampion(request, SEASON_YEAR, true);
    await runUpdater(page);

    const card = page.locator('.ibl-card', { hasText: 'IBL Finals MVP' });
    await expect(card).toBeVisible({ timeout: 60_000 });
    await expect(
      card.locator('input[name="finals_mvp_name"]'),
    ).toBeVisible();
    await expect(
      card.getByRole('button', { name: 'Set Finals MVP' }),
    ).toBeVisible();
  });

  test('champion exists + Finals MVP already set: shows "already recorded"', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setChampion(request, SEASON_YEAR, true);
    await setAward(request, SEASON_YEAR, 'IBL Finals MVP', true);
    await runUpdater(page);

    const card = page.locator('.ibl-card', { hasText: 'IBL Finals MVP' });
    await expect(card).toBeVisible({ timeout: 60_000 });
    await expect(card.getByText('Finals MVP already recorded')).toBeVisible();
    await expect(
      card.getByRole('button', { name: 'Set Finals MVP' }),
    ).not.toBeVisible();
  });

  test('Set Finals MVP button: award is recorded with the player pid', async ({
    page,
    request,
  }) => {
    await setState(request, { 'Current Season Phase': 'Playoffs' });
    await setChampion(request, SEASON_YEAR, true);
    const before = await getAwards(request, SEASON_YEAR);
    expect(
      before.awards.filter((r) => r.award === 'IBL Finals MVP'),
    ).toHaveLength(0);
    snapshot = {
      awardId: Math.max(0, ...before.awards.map((r) => r.table_id)),
      gmId: Math.max(0, ...before.gm_awards.map((r) => r.table_id)),
    };

    await runUpdater(page);

    const card = page.locator('.ibl-card', { hasText: 'IBL Finals MVP' });
    await expect(card).toBeVisible({ timeout: 60_000 });
    await card.locator('input[name="finals_mvp_name"]').fill(FINALS_MVP.name);
    await clickAndLand(
      page,
      card.getByRole('button', { name: 'Set Finals MVP' }),
    );

    await expect(page.locator('.ibl-alert--success')).toContainText(
      `IBL Finals MVP set to ${FINALS_MVP.name} for ${SEASON_YEAR}.`,
    );
    const after = await getAwards(request, SEASON_YEAR);
    const rows = after.awards.filter((r) => r.award === 'IBL Finals MVP');
    expect(rows.map((r) => [r.name, r.pid])).toEqual([
      [FINALS_MVP.name, FINALS_MVP.pid],
    ]);
  });
});
