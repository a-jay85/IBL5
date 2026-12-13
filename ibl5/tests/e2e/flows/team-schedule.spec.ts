import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';
import {
  assertScheduleStructure,
  assertUnplayedGameDash,
  injectScrollRoom,
  readTargetPosition,
} from '../helpers/schedule-page';

const TEAM_SCHEDULE_URL = 'modules.php?name=Schedule&teamid=1'; // Metros

// ============================================================
// Team Schedule — smoke (Regular Season)
// ============================================================

test.describe('Team Schedule — smoke', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('shared schedule structure (title, legend, month nav, game rows, no PHP errors)', async ({ page }) => {
    await assertScheduleStructure(page, { minGames: 1 });
  });

  test('team banner visible', async ({ page }) => {
    await expect(page.locator('.schedule-team-banner').first()).toBeVisible();
  });

  test('team container class present', async ({ page }) => {
    await expect(
      page.locator('.schedule-container--team').first(),
    ).toBeVisible();
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('streak column rendered', async ({ page }) => {
    await expect.poll(() => page.locator('.schedule-game__streak').count()).toBeGreaterThanOrEqual(1);
  });
});

// ============================================================
// Team Schedule — team colors
// ============================================================

test.describe('Team Schedule — team colors', () => {
  test('CSS custom property set via inline style', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
    const html = await page.content();
    expect(html).toContain('--team-color-primary');
  });
});

// ============================================================
// Team Schedule — jump button
// ============================================================

test.describe('Team Schedule — jump button', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('jump button visible when unplayed games exist', async ({ page }) => {
    // CI seed guarantees unplayed (upcoming) Metros games, so the jump button
    // must render unconditionally — no dual-path branch.
    await expect(page.locator('.schedule-jump-btn')).toBeVisible();
  });

  test('upcoming games are highlighted', async ({ page }) => {
    // CI seed has unplayed games for Metros
    const upcoming = page.locator('.schedule-game--upcoming');
    await expect(upcoming.first()).toBeVisible();
  });
});

// ============================================================
// Team Schedule — scroll behavior (characterization, jslib extract)
// ============================================================

test.describe('Team Schedule — scroll behavior', () => {
  // league-schedule.spec.ts also loads modules.php?name=Schedule in the same shard.
  // Both files use 60s (playwright-gotchas.md, CI & environment).
  test.describe.configure({ timeout: 60000 });

  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('month link scrolls its target to the 70px header offset', async ({ page }) => {
    const monthLink = page.locator('.schedule-months__link').last();
    const href = await monthLink.getAttribute('href');
    expect(href).toMatch(/^#team-month-\d{4}-\d{2}$/);
    const targetId = (href ?? '').slice(1);

    await injectScrollRoom(page, targetId);
    const before = await readTargetPosition(page, targetId);
    // Precondition: the target starts below the fold, so the click must scroll.
    expect(before.top).toBeGreaterThan(before.viewport);

    await monthLink.click();
    await expect
      .poll(async () => Math.abs((await readTargetPosition(page, targetId)).top - 70), { timeout: 10000 })
      .toBeLessThanOrEqual(2);
  });

  test('Next Games button centres its target vertically', async ({ page }) => {
    const jumpBtn = page.locator('.schedule-jump-btn');
    const href = await jumpBtn.getAttribute('href');
    expect(href).toMatch(/^#team-game-.+/);
    const targetId = (href ?? '').slice(1);

    await injectScrollRoom(page, targetId);
    const before = await readTargetPosition(page, targetId);
    expect(before.top).toBeGreaterThan(before.viewport);

    await jumpBtn.click();
    await expect
      .poll(async () => {
        const pos = await readTargetPosition(page, targetId);
        return Math.abs(pos.centre - pos.viewport / 2);
      }, { timeout: 10000 })
      .toBeLessThanOrEqual(2);
    // Centred, not header-offset: the top edge sits well below the 70px offset.
    const after = await readTargetPosition(page, targetId);
    expect(Math.abs(after.top - 70)).toBeGreaterThan(20);
  });

  test('script re-injection keeps exactly one scroll handler', async ({ page }) => {
    const monthLink = page.locator('.schedule-months__link').last();
    expect(await monthLink.getAttribute('href')).toMatch(/^#team-month-\d{4}-\d{2}$/);

    await page.evaluate(() => {
      const spyWindow = window as Window & { __scrollToCalls?: number };
      spyWindow.__scrollToCalls = 0;
      window.scrollTo = (() => {
        spyWindow.__scrollToCalls = (spyWindow.__scrollToCalls ?? 0) + 1;
      }) as typeof window.scrollTo;
    });
    // hx-boost swaps re-run the page's <script src>; simulate two more executions.
    await page.addScriptTag({ url: 'jslib/schedule-scroll.js' });
    await page.addScriptTag({ url: 'jslib/schedule-scroll.js' });

    await monthLink.click();
    const calls = await page.evaluate(
      () => (window as Window & { __scrollToCalls?: number }).__scrollToCalls,
    );
    expect(calls).toBe(1);
  });
});

// ============================================================
// Team Schedule — unplayed game rows
// ============================================================

test.describe('Team Schedule — unplayed game rows', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('dash scores shown for unplayed games', async ({ page }) => {
    // CI seed has unplayed games — scores render as "–" in <span> elements
    // (also proves the unplayed score is a <span>, not an <a> link).
    await assertUnplayedGameDash(page);
  });

  test('no cumulative record on unplayed games', async ({ page }) => {
    // CI seed has unplayed games — find one (has span scores with dash)
    const unplayedGames = page.locator(
      '.schedule-game:has(span.schedule-game__score-link:text("–"))',
    );
    const first = unplayedGames.first();
    await expect(first).toBeVisible();
    // Unplayed games show the opposing team's season record but NOT the
    // user's cumulative W-L record (since the game hasn't been played).
    const records = first.locator('.schedule-game__record');
    await expect.poll(() => records.count()).toBeLessThanOrEqual(1);
  });
});

// ============================================================
// Team Schedule — played game rows
// ============================================================

test.describe('Team Schedule — played game rows', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('real scores shown', async ({ page }) => {
    const scoreLinks = page.locator(
      '.schedule-game .schedule-game__score-link',
    );
    const allTexts = await scoreLinks.allTextContents();
    const numericScores = allTexts.filter((t) => /\d+/.test(t));
    expect(numericScores.length).toBeGreaterThanOrEqual(2);
  });

  test('win class on winning team', async ({ page }) => {
    await expect(
      page.locator('.schedule-game__team--win').first(),
    ).toBeVisible();
  });

  test('cumulative record shown', async ({ page }) => {
    // Played games should show cumulative W-L record
    const records = page.locator('.schedule-game__record');
    const allTexts = await records.allTextContents();
    const recordPattern = allTexts.some((t) => /\d+-\d+/.test(t));
    expect(recordPattern).toBe(true);
  });

  test('win streak shows W + number', async ({ page }) => {
    // Feb 20 is a Metros win → streak should show W1
    await expect(
      page.locator('.schedule-game__streak--win').first(),
    ).toBeVisible();
    const text = await page
      .locator('.schedule-game__streak--win')
      .first()
      .textContent();
    expect(text).toMatch(/W\s*\d+/);
  });

  test('loss streak shows L + number', async ({ page }) => {
    // Feb 22 is a Metros loss → streak should show L1
    await expect(
      page.locator('.schedule-game__streak--loss').first(),
    ).toBeVisible();
    const text = await page
      .locator('.schedule-game__streak--loss')
      .first()
      .textContent();
    expect(text).toMatch(/L\s*\d+/);
  });
});

// ============================================================
// Team Schedule — home vs visitor alignment
// ============================================================

test.describe('Team Schedule — home vs visitor alignment', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('Metros appears as visitor in away games', async ({ page }) => {
    // Feb 20: Metros (visitor=1) @ Stars (home=2) → Metros on visitor side
    const gameRows = page.locator('.schedule-game');
    const allRows = await gameRows.all();
    let foundVisitorMetros = false;
    for (const row of allRows) {
      const visitorTeam = row.locator('.schedule-game__team-link').first();
      const text = await visitorTeam.textContent();
      if (text?.includes('Metros')) {
        // Check it's the visitor side (first team link)
        foundVisitorMetros = true;
        break;
      }
    }
    expect(foundVisitorMetros).toBe(true);
  });

  test('Metros appears as home in home games', async ({ page }) => {
    // Feb 22: Cougars (visitor=3) @ Metros (home=1) → Metros on home side
    const gameRows = page.locator('.schedule-game');
    const allRows = await gameRows.all();
    let foundHomeMetros = false;
    for (const row of allRows) {
      const homeTeam = row.locator('.schedule-game__team-link').last();
      const text = await homeTeam.textContent();
      if (text?.includes('Metros')) {
        foundHomeMetros = true;
        break;
      }
    }
    expect(foundHomeMetros).toBe(true);
  });
});

// ============================================================
// Team Schedule — box score links
// ============================================================

test.describe('Team Schedule — box score links', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('internal GameBoxscore link on game with game_of_that_day', async ({ page }) => {
    // Feb 20 game has ibl_box_scores_teams row with game_of_that_day=1
    const boxscoreLink = page.locator(
      '.schedule-game a.schedule-game__score-link[href*="GameBoxscore"]',
    );
    await expect(boxscoreLink.first()).toBeVisible();
  });

  test('legacy link on game with box_id only', async ({ page }) => {
    // Feb 24 game has box_id=42 but no ibl_box_scores_teams row
    const legacyLink = page.locator(
      '.schedule-game a.schedule-game__score-link[href*=".htm"]',
    );
    await expect(legacyLink.first()).toBeVisible();
  });
});

// ============================================================
// Team Schedule — SOS summary
// ============================================================

test.describe('Team Schedule — SOS summary', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season', 'Current Season Ending Year': '2026' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('SOS summary visible when power data exists', async ({ page }) => {
    await expect(page.locator('.sos-summary')).toBeVisible();
  });

  test('SOS value and rank displayed', async ({ page }) => {
    await expect(page.locator('.sos-summary__value')).toBeVisible();
    const rankText = await page
      .locator('.sos-summary__rank')
      .textContent();
    expect(rankText).toContain('#');
  });
});

// ============================================================
// Team Schedule — SOS tier dot in streak
// ============================================================

test.describe('Team Schedule — SOS tier dot in streak', () => {
  test('unplayed game streak shows tier dot', async ({
    appState,
    page,
  }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
    // CI seed has unplayed games and power rankings for Metros — tier dots should render
    const tierDots = page.locator('.schedule-game__streak .sos-tier-dot');
    await expect(tierDots.first()).toBeVisible();
  });
});

// ============================================================
// Team Schedule — card-header primitive on month headers
// ============================================================

test.describe('Team Schedule — month header card primitive', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('schedule-month__header renders without the legacy card-header class', async ({ page }) => {
    await expect(page.locator('.schedule-month__header').first()).toBeVisible();
    await expect(page.locator('.schedule-month .ibl-card__header')).toHaveCount(0);
  });
});

// ============================================================
// Team Schedule — no SOS data (team with no ibl_power row)
// ============================================================

test.describe('Team Schedule — no SOS data', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Regular Season' });
    // Use teamid=5 which has no ibl_power row seeded
    await page.goto('modules.php?name=Schedule&teamid=5');
  });

  test('no PHP errors', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Team Schedule (no SOS data, teamid=5)');
  });

  test('SOS summary absent when no power rankings for team', async ({ page }) => {
    // CI seed: teamid=5 has no ibl_power row → .sos-summary absent.
    await expect(page.locator('.sos-summary')).toHaveCount(0);
  });

  test('page renders schedule without power data', async ({ page }) => {
    // The schedule page must render its structure even when teamid=5 has no ibl_power row.
    // ci-seed has no games for teamid=5; wtdb has 82 — using structural invariant.
    await expect(page.locator('.schedule-team-banner').first()).toBeVisible();
    // Negative path: a crash from missing ibl_power data would take down the container.
    await expect(page.locator('.schedule-container--team').first()).toBeVisible();
  });
});

// ============================================================
// Team Schedule — Playoff phase
// ============================================================

test.describe('Team Schedule — Playoff phase', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Playoffs', 'Current Season Ending Year': '2026' });
    await page.goto(TEAM_SCHEDULE_URL);
  });

  test('no PHP errors in playoff phase', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Team Schedule (Playoffs)');
  });

  test('June relabeled Playoffs', async ({ page }) => {
    // CI seed: team has playoff games, so "Playoffs" header should appear
    const headers = page.locator('.schedule-month__header');
    const allTexts = await headers.allTextContents();
    const hasPlayoffs = allTexts.some((t) => t.includes('Playoffs'));
    expect(hasPlayoffs).toBe(true);
  });

  test('--playoffs class applied', async ({ page }) => {
    const playoffHeader = page.locator('.schedule-month__header--playoffs');
    await expect(playoffHeader.first()).toBeVisible();
  });
});

// ============================================================
// Team Schedule — Draft phase
// ============================================================

test.describe('Team Schedule — Draft phase', () => {
  test('Draft treated as playoff phase', async ({ appState, page }) => {
    await appState({ 'Current Season Phase': 'Draft', 'Current Season Ending Year': '2026' });
    await page.goto(TEAM_SCHEDULE_URL);
    await assertNoPhpErrors(page, 'on Team Schedule (Draft)');
    // Draft is in the playoff phase array, so June should be relabeled
    const headers = page.locator('.schedule-month__header');
    const allTexts = await headers.allTextContents();
    const hasPlayoffs = allTexts.some((t) => t.includes('Playoffs'));
    expect(hasPlayoffs).toBe(true);
  });
});
