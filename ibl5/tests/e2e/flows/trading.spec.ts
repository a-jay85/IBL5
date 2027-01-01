import { test, expect } from '../fixtures/auth';
import type { Page } from '../fixtures/base';
import type { Locator } from '@playwright/test';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { gotoWithRetry } from '../helpers/navigation';
import { navigateToTradeForm } from '../helpers/trading';
import { withPhases, CONTRACT_BOUNDARY_PHASES } from '../fixtures/phase';

// ---------------------------------------------------------------------------
// Shared constants & helpers
// ---------------------------------------------------------------------------

/**
 * Mock the roster-preview-api endpoint so tests don't depend on live data.
 *
 * The mock returns a minimal table whose rows contain `<a href="…pid=N">` links
 * matching the `addPids` and `removePids` query-string values, so the JS
 * `classifyAndReorderTradeRows()` logic works correctly on the mocked HTML.
 */
async function mockRosterPreviewApi(page: Page): Promise<void> {
  await page.route('**/modules.php*op=roster-preview-api**', async (route) => {
    const url = new URL(route.request().url(), 'http://localhost');
    const addPids = (url.searchParams.get('addPids') || '')
      .split(',')
      .filter(Boolean);
    const removePids = (url.searchParams.get('removePids') || '')
      .split(',')
      .filter(Boolean);

    // Build rows for each PID so the JS can classify them
    const rows = [
      ...addPids.map(
        (pid) =>
          `<tr><td><a href="modules.php?name=Player&pa=showpage&pid=${pid}">Added ${pid}</a></td><td>PF</td><td>80</td></tr>`,
      ),
      ...removePids.map(
        (pid) =>
          `<tr><td><a href="modules.php?name=Player&pa=showpage&pid=${pid}">Removed ${pid}</a></td><td>SG</td><td>75</td></tr>`,
      ),
      // A non-traded player row (no matching PID)
      '<tr><td><a href="modules.php?name=Player&pa=showpage&pid=99999">Existing Player</a></td><td>C</td><td>85</td></tr>',
    ].join('');

    const html = `<table class="ibl-data-table sortable"><thead><tr><th>Name</th><th>Pos</th><th>OVR</th></tr></thead><tbody>${rows}</tbody></table>`;

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ html }),
    });
  });
}

// ===========================================================================
// Existing "Trading flow" tests (kept intact)
// ===========================================================================

test.describe('Trading flow', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading');
  });

  test('navigate to trade form via team select', async ({ page }) => {
    // Click first team link in the team selection table
    const firstTeamLink = page.locator('.trading-team-select a').first();
    await expect(firstTeamLink).toBeVisible();
    const href = await firstTeamLink.getAttribute('href');
    await page.goto(href!);

    // Trade form should appear with roster tables (2 player + 2 picks)
    await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();
    const rosterTables = page.locator('.trading-roster');
    await expect(rosterTables).toHaveCount(4);
  });

  test('player checkboxes exist in roster tables', async ({ page }) => {
    const firstTeamLink = page.locator('.trading-team-select a').first();
    const href = await firstTeamLink.getAttribute('href');
    await page.goto(href!);

    await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();

    const checkboxes = page.locator('.trading-roster input[type="checkbox"]');
    await expect(checkboxes.first()).toBeVisible();
  });

  // Matrix #8 — conference split / city-sort / interleave + mobileOrder slot moved
  // from TradingView::renderTeamSelectionLinks into TradingService::buildTeamList()
  // (PR 9 step 4). The View is now pure iteration; these tests pin the rendered
  // sidebar against the seed roster of real franchises.
  test('team-selection sidebar renders every real franchise under West/East headers', async ({ page }) => {
    const sidebar = page.locator('.trading-team-select');
    await expect(sidebar).toBeVisible();
    await expect(sidebar.locator('thead th')).toHaveText(['West', 'East']);
    // ci-seed.sql ibl_team_info seeds 28 real franchises (teamid 1..28); buildTeamList
    // emits one cell per real team (Free Agents / special teams excluded).
    await expect(sidebar.locator('td.ibl-team-cell--colored')).toHaveCount(28);
  });

  test('team-selection sidebar interleaves teams in West, East, West, East order', async ({ page }) => {
    // League::WESTERN/EASTERN_CONFERENCE_TEAMIDS (14 each, balanced) → buildTeamList
    // interleaves West[0], East[0], West[1], East[1], … so DOM cell parity encodes
    // conference: even index = West, odd index = East. teamid is read from the cell
    // logo src (images/logo/new{teamid}.png).
    const WEST = new Set([6, 13, 14, 15, 16, 17, 18, 19, 20, 21, 23, 24, 26, 28]);
    const EAST = new Set([1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 22, 25, 27]);

    const teamIds = await page
      .locator('.trading-team-select td.ibl-team-cell--colored img.ibl-team-cell__logo')
      .evaluateAll((imgs) =>
        imgs.map((img) => {
          const match = (img.getAttribute('src') ?? '').match(/new(\d+)\.png/);
          return match ? Number(match[1]) : -1;
        }),
      );

    expect(teamIds).toHaveLength(28);
    teamIds.forEach((id, index) => {
      const expectedConference = index % 2 === 0 ? WEST : EAST;
      const label = index % 2 === 0 ? 'West' : 'East';
      expect(expectedConference.has(id), `sidebar cell ${index} (team ${id}) must be ${label}`).toBe(true);
    });
  });

});

// The offers-present vs empty-state tests delete and re-seed the trade offers,
// so they live in trading-review-offers.spec.ts in the `mutators` project.

// ===========================================================================
// Trade offer form structure
// ===========================================================================

test.describe('Trade offer form structure', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await navigateToTradeForm(page);
  });

  test('roster tables have team-colored styling and collapsible details', async ({
    page,
  }) => {
    const rosters = page.locator('.trading-roster.team-table');
    await expect(rosters).toHaveCount(2);

    for (let i = 0; i < 2; i++) {
      const roster = rosters.nth(i);
      // Each roster should have a data-team-id attribute
      await expect(roster).toHaveAttribute('data-team-id', /^\d+$/);
      // Each roster should have a team-color CSS variable set
      const style = await roster.getAttribute('style');
      expect(style).toContain('--team-color-primary');
    }

    // Logo should be in <summary>, not in <thead>
    const details = page.locator('.trading-roster-details');
    await expect(details).toHaveCount(2);
    for (let i = 0; i < 2; i++) {
      const summary = details.nth(i).locator('.trading-roster-details__summary');
      await expect(summary).toBeVisible();
      const logo = summary.locator('.trading-roster-details__logo');
      await expect(logo).toBeVisible();
    }
  });

  test('cash exchange section renders inside tab panels with number inputs', async ({
    page,
  }) => {
    // Cash inputs live inside the "Cash" tab panel on each team's roster card
    const cashTables = page.locator('.trading-cash-exchange');
    await expect(cashTables).toHaveCount(2);

    // Click the Cash tab on both team details to make inputs visible
    const details = page.locator('.trading-roster-details');
    for (let i = 0; i < 2; i++) {
      const cashTab = details.nth(i).locator('.ibl-tab[data-panel="cash"]');
      await cashTab.click();
      await expect(
        details.nth(i).locator('.trading-cash-exchange input[type="number"]').first(),
      ).toBeVisible();
    }
  });

  test('roster preview panel is present but hidden with correct structure', async ({
    page,
  }) => {
    const preview = page.locator('#trade-roster-preview');
    await expect(preview).toBeHidden();

    // Two team logos
    const logos = preview.locator('.trade-roster-preview__logo');
    await expect(logos).toHaveCount(2);

    // Tab bar with expected tabs
    const tabs = preview.locator('.ibl-tab[data-display]');
    const expectedDisplays = [
      'ratings',
      'total_s',
      'avg_s',
      'per36mins',
      'contracts',
    ];
    await expect(tabs).toHaveCount(expectedDisplays.length);

    for (const display of expectedDisplays) {
      await expect(
        preview.locator(`.ibl-tab[data-display="${display}"]`),
      ).toHaveCount(1);
    }

    // "Ratings" tab should be active by default
    await expect(
      preview.locator('.ibl-tab[data-display="ratings"]'),
    ).toHaveClass(/ibl-tab--active/);
  });

  test('IBL_TRADE_CONFIG is injected with expected keys', async ({ page }) => {
    const config = await page.evaluate(
      () => (window as Record<string, unknown>).IBL_TRADE_CONFIG,
    );

    expect(config).toBeTruthy();
    const cfg = config as Record<string, unknown>;
    expect(typeof cfg.rosterPreviewApiBaseUrl).toBe('string');
    expect(typeof cfg.userTeamId).toBe('number');
    expect(typeof cfg.partnerTeamId).toBe('number');
    expect(typeof cfg.switchCounter).toBe('number');
    expect(typeof cfg.hardCap).toBe('number');
  });
});

// ===========================================================================
// Trade offer form: roster preview interactions
// ===========================================================================

test.describe('Trade offer form: roster preview interactions', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await mockRosterPreviewApi(page);
    await navigateToTradeForm(page);
  });

  test('selecting players shows roster preview', async ({ page }) => {

    // Preview should be hidden initially
    const preview = page.locator('#trade-roster-preview');
    await expect(preview).toBeHidden();

    // Check one player from each player roster table
    const rosterTables = page.locator('.trading-roster.team-table');
    for (let i = 0; i < 2; i++) {
      const checkbox = rosterTables
        .nth(i)
        .locator('input[type="checkbox"]')
        .first();
      await expect(checkbox, 'trading roster checkbox must render for this team').toBeVisible();
      await checkbox.check();
    }

    // Preview should now be visible
    await expect(preview).toBeVisible();
  });

  test('preview hides when all players unchecked', async ({ page }) => {

    const preview = page.locator('#trade-roster-preview');
    const checkbox = page
      .locator('.trading-roster input[type="checkbox"]')
      .first();

    // Check a player — preview should appear
    await checkbox.check();
    await expect(preview).toBeVisible();

    // Uncheck — preview should hide and show empty state
    await checkbox.uncheck();
    await expect(preview).toBeHidden();
  });

  test('cash-only trade shows preview and auto-switches to Contracts tab', async ({
    page,
  }) => {
    const preview = page.locator('#trade-roster-preview');

    // Click the Cash tab to reveal number inputs (they're inside a tab panel)
    const cashTab = page.locator('.trading-roster-details').first()
      .locator('.ibl-tab[data-panel="cash"]');
    await cashTab.click();

    // Fill a cash input (no checkboxes checked)
    const cashInput = page.locator('.trading-cash-exchange input[type="number"]').first();
    await cashInput.fill('100');
    // Trigger the input event since fill alone may not fire it
    await cashInput.dispatchEvent('input');

    // Wait for debounced fetch + panel to appear
    await expect(preview).toBeVisible();

    // Contracts tab should be auto-selected
    await expect(
      preview.locator('.ibl-tab[data-display="contracts"]'),
    ).toHaveClass(/ibl-tab--active/);
  });

  test('clicking logo switches viewed team', async ({ page }) => {

    const preview = page.locator('#trade-roster-preview');
    const logos = preview.locator('.trade-roster-preview__logo');

    // Check a player to show preview
    await page
      .locator('.trading-roster input[type="checkbox"]')
      .first()
      .check();
    await expect(preview).toBeVisible();

    // First logo (user team) should be active initially
    const firstLogo = logos.first();
    const secondLogo = logos.nth(1);
    await expect(firstLogo).toHaveClass(
      /trade-roster-preview__logo--active/,
    );

    // Click second logo
    await secondLogo.click();
    await expect(secondLogo).toHaveClass(
      /trade-roster-preview__logo--active/,
    );
    await expect(firstLogo).not.toHaveClass(
      /trade-roster-preview__logo--active/,
    );
  });

  test('clicking tab switches display and refetches', async ({ page }) => {

    const preview = page.locator('#trade-roster-preview');

    // Check a player to show preview
    await page
      .locator('.trading-roster input[type="checkbox"]')
      .first()
      .check();
    await expect(preview).toBeVisible();

    // Click "Totals" tab
    const totalsTab = preview.locator('.ibl-tab[data-display="total_s"]');
    const ratingsTab = preview.locator('.ibl-tab[data-display="ratings"]');
    await totalsTab.click();

    await expect(totalsTab).toHaveClass(/ibl-tab--active/);
    await expect(ratingsTab).not.toHaveClass(/ibl-tab--active/);
  });

  test('incoming and outgoing rows are classified after fetch', async ({
    page,
  }) => {

    const preview = page.locator('#trade-roster-preview');

    // Check one player from each player roster (use .team-table to skip picks tables)
    const rosterTables = page.locator('.trading-roster.team-table');
    for (let i = 0; i < 2; i++) {
      const checkbox = rosterTables
        .nth(i)
        .locator('input[type="checkbox"]')
        .first();
      await expect(checkbox, 'trading roster checkbox must render for this team').toBeVisible();
      await checkbox.check();
    }

    await expect(preview).toBeVisible();

    // Wait for the table to render (the mock responds with rows)
    const table = preview.locator('table.ibl-data-table');
    await expect(table).toBeVisible();

    // The JS classifies rows — check that at least one of each class exists
    const incomingRows = preview.locator('tr.trade-incoming-row');
    const outgoingRows = preview.locator('tr.trade-outgoing-row');

    await expect(incomingRows.first()).toBeVisible();
    await expect(outgoingRows.first()).toBeVisible();
  });

  test('debounced refresh coalesces rapid changes', async ({ page }) => {
    // Track API requests
    let requestCount = 0;
    page.on('request', (req) => {
      if (req.url().includes('roster-preview-api')) {
        requestCount++;
      }
    });

    // Rapidly check 3 checkboxes
    const checkboxes = page.locator(
      '.trading-roster input[type="checkbox"]',
    );
    const count = Math.min(await checkboxes.count(), 3);
    for (let i = 0; i < count; i++) {
      await checkboxes.nth(i).check();
    }

    // Wait for debounce (300ms) + fetch to complete
    await page.waitForResponse(
      resp => resp.url().includes('op=roster-preview-api'),
      { timeout: 5000 },
    );

    // Should have fewer requests than checkboxes checked (debounce coalesces)
    expect(requestCount).toBeLessThan(count);
  });

  test('roster preview endpoint lists an incoming player in the split and playoffs views', async ({ page }) => {
    // page.request skips the page.route mock above, so these calls reach PHP.
    // The trailing quote keeps pid=4 from matching pid 40.
    const previewHtml = async (view: string): Promise<string> => {
      const response = await page.request.get(
        `modules.php?name=Trading&op=roster-preview-api&teamid=1&addPids=4&removePids=&display=${view}`,
      );
      const body = (await response.json()) as { html: string };
      return body.html;
    };

    const homeSplit = await previewHtml('split&split=home');
    expect(homeSplit).toContain('pid=4"');
    expect(homeSplit).toContain('pid=1"');
    expect(homeSplit).not.toContain('pid=5"');

    const roadSplit = await previewHtml('split&split=road');
    expect(roadSplit).not.toContain('pid=4"');

    const playoffs = await previewHtml('playoffs');
    expect(playoffs).toContain('pid=4"');
    expect(playoffs).toContain('pid=1"');
  });
});

// ===========================================================================
// Trade offer form: cap warnings
// ===========================================================================

test.describe('Trade offer form: cap warnings', () => {
  withPhases(CONTRACT_BOUNDARY_PHASES, (phase) => {
    test.beforeEach(async ({ page }) => {
      await mockRosterPreviewApi(page);
      await navigateToTradeForm(page);
    });

    test('no cap warnings when no players selected', async ({ page }) => {
      const capWarningLogos = page.locator('.cap-warning-logo');
      const capWarningBanners = page.locator('.cap-warning-banner');

      await expect(capWarningLogos).toHaveCount(0);
      await expect(capWarningBanners).toHaveCount(0);
      await assertNoPhpErrors(page, `on trade offer form in ${phase}`);
    });

    test('cap warning classes appear when post-trade cap exceeds hard cap', async ({
      page,
    }) => {

      // Inflate the user team's future salary so any incoming player pushes over the cap
      await page.evaluate(() => {
        const cfg = (window as Record<string, unknown>)
          .IBL_TRADE_CONFIG as Record<string, unknown>;
        // Set all future salary entries to 7500 (above hardCap of 7000)
        const futureSalary = cfg.userFutureSalary as Record<number, number>;
        for (const key of Object.keys(futureSalary)) {
          futureSalary[Number(key)] = 7500;
        }
      });

      // Check a player on the partner side to trigger updateCapWarnings
      const partnerRoster = page.locator('.trading-roster.team-table').nth(1);
      const partnerCheckbox = partnerRoster
        .locator('input[type="checkbox"]')
        .first();
      await expect(partnerCheckbox, 'trading roster checkbox must render for this team').toBeVisible();
      await partnerCheckbox.check();

      // Cap warning should appear on the user team's preview logo
      const config = await page.evaluate(
        () =>
          (
            (window as Record<string, unknown>).IBL_TRADE_CONFIG as Record<
              string,
              unknown
            >
          ).userTeamId,
      );

      const warningLogo = page.locator(
        `.trade-roster-preview__logo[data-team-id="${config}"].cap-warning-logo`,
      );
      await expect(warningLogo).toBeVisible();

      // Cap warning banner on the user team's roster details summary
      const warningBanner = page.locator(
        `.trading-roster-details:has(.trading-roster[data-team-id="${config}"]) .trading-roster-details__summary.cap-warning-banner`,
      );
      await expect(warningBanner).toBeVisible();
      await assertNoPhpErrors(page, `on trade offer form with cap warnings in ${phase}`);
    });
  }, { extraState: { 'Allow Trades': 'Yes' } });
});

// ===========================================================================
// Trade review page: offer cards and preview
// ===========================================================================

test.describe('Trade review page: offer cards and preview', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('offer cards have Preview buttons', async ({ page }) => {
    const cards = page.locator('.trade-offer-card');
    await expect.poll(() => cards.count(), { message: 'CI seed must provide trade offers' }).toBeGreaterThan(0);
    const cardCount = await cards.count();

    for (let i = 0; i < cardCount; i++) {
      const card = cards.nth(i);
      await expect(card.locator('[data-preview-offer]')).toBeVisible();
      await expect(card.locator('.ibl-btn--danger')).toBeVisible();
    }
  });

  test('preview button toggles panel and changes button text', async ({
    page,
  }) => {
    await mockRosterPreviewApi(page);

    const cards = page.locator('.trade-offer-card');
    await expect.poll(() => cards.count(), { message: 'CI seed must provide trade offers' }).toBeGreaterThan(0);

    const previewBtn = page.locator('[data-preview-offer]').first();
    const offerId = await previewBtn.getAttribute('data-preview-offer');
    const panel = page.locator(`#trade-review-preview-${offerId}`);

    // Click Preview — panel should show, button text changes
    await previewBtn.click();
    await expect(previewBtn).toHaveText('Hide Preview');
    await expect(panel).toBeVisible();

    // Click again — panel should hide, text reverts
    await previewBtn.click();
    await expect(previewBtn).toHaveText('Preview');
    await expect(panel).toBeHidden();
  });

  test('preview panel loads roster data on first toggle', async ({ page }) => {
    await mockRosterPreviewApi(page);

    const cards = page.locator('.trade-offer-card');
    await expect.poll(() => cards.count(), { message: 'CI seed must provide trade offers' }).toBeGreaterThan(0);

    let apiRequestCount = 0;
    page.on('request', (req) => {
      if (req.url().includes('roster-preview-api')) {
        apiRequestCount++;
      }
    });

    const previewBtn = page.locator('[data-preview-offer]').first();

    // First click — should fire API request
    await Promise.all([
      page.waitForResponse(
        resp => resp.url().includes('op=roster-preview-api'),
        { timeout: 5000 },
      ),
      previewBtn.click(),
    ]);
    expect(apiRequestCount).toBeGreaterThanOrEqual(1);

    const firstCount = apiRequestCount;

    // Hide then show again — should NOT fire new request (already initialized)
    await previewBtn.click(); // Hide
    await previewBtn.click(); // Show again
    expect(apiRequestCount).toBe(firstCount);
  });

  test('each preview panel has independent state', async ({ page }) => {
    await mockRosterPreviewApi(page);

    const buttons = page.locator('[data-preview-offer]');
    await expect.poll(() => buttons.count(), { message: 'CI seed must provide at least 2 trade offers' }).toBeGreaterThanOrEqual(2);

    // Open first panel, switch to Totals tab
    const btn1 = buttons.first();
    const offerId1 = await btn1.getAttribute('data-preview-offer');
    await btn1.click();

    const panel1 = page.locator(`#trade-review-preview-${offerId1}`);
    await expect(panel1).toBeVisible();

    const totalsTab1 = panel1.locator('.ibl-tab[data-display="total_s"]');
    await totalsTab1.click();
    await expect(totalsTab1).toHaveClass(/ibl-tab--active/);

    // Open second panel — should default to Ratings
    const btn2 = buttons.nth(1);
    const offerId2 = await btn2.getAttribute('data-preview-offer');
    await btn2.click();

    const panel2 = page.locator(`#trade-review-preview-${offerId2}`);
    await expect(panel2).toBeVisible();

    const ratingsTab2 = panel2.locator('.ibl-tab[data-display="ratings"]');
    await expect(ratingsTab2).toHaveClass(/ibl-tab--active/);

    // First panel should still be on Totals
    await expect(totalsTab1).toHaveClass(/ibl-tab--active/);
  });

  test('trade offer card has fit-content width constraint', async ({
    page,
  }) => {
    const cards = page.locator('.trade-offer-card');
    await expect.poll(() => cards.count(), { message: 'CI seed must provide trade offers' }).toBeGreaterThan(0);

    // The CSS fix sets width: fit-content so the card constrains its
    // intrinsic size and doesn't stretch to match sibling elements
    const cardStyles = await cards.first().evaluate((el) => {
      const cs = getComputedStyle(el);
      return {
        marginLeft: cs.marginLeft,
        marginRight: cs.marginRight,
        minWidth: cs.minWidth,
      };
    });

    // Card should be centered (auto margins) with a minimum width
    // Use approximate comparison — sub-pixel rendering can cause <1px differences
    expect(Math.abs(parseFloat(cardStyles.marginLeft) - parseFloat(cardStyles.marginRight))).toBeLessThan(1);
    expect(parseFloat(cardStyles.minWidth)).toBeGreaterThanOrEqual(300);
  });
});

// ===========================================================================
// Trading pages: no PHP errors
// ===========================================================================

test.describe('Trading pages: no PHP errors', () => {
  test('no PHP errors on trade form', async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading');

    const firstTeamLink = page.locator('.trading-team-select a').first();
    const href = await firstTeamLink.getAttribute('href');
    await page.goto(href!);
    await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();

    await assertNoPhpErrors(page);
  });

  test('no PHP errors on trade review page', async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    await assertNoPhpErrors(page);
  });
});

// ===========================================================================
// Trading: trades-closed state
// ===========================================================================

test.describe('Trading: trades-closed state', () => {
  test.beforeEach(async ({ appState, page }) => {
    // Phase must NOT be Draft or Free Agency — areTradesAllowed() always
    // returns true during those phases regardless of the Allow Trades setting.
    await appState({
      'Current Season Phase': 'Regular Season',
      'Allow Trades': 'No',
      'Current Season Ending Year': '2026',
    });
    await gotoWithRetry(page, 'modules.php?name=Trading');
  });

  test('shows closed message when trades disabled', async ({ page }) => {
    await expect(
      page.getByText('Sorry, but trades are not allowed right now.'),
    ).toBeVisible();
  });

  test('no PHP errors on closed trading page', async ({ page }) => {
    await assertNoPhpErrors(page);
  });
});

// ===========================================================================
// Trading: result banners
// ===========================================================================

test.describe('Trading: result banners', () => {
  test.beforeEach(async ({ appState }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
  });

  test('offer_sent success banner', async ({ page }) => {
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade&result=offer_sent');
    await expect(page.locator('.ibl-alert--success')).toBeVisible();
    await expect(page.locator('.ibl-alert--success')).toContainText(
      'Trade offer sent!',
    );
  });

  test('trade_accepted success banner', async ({ page }) => {
    await gotoWithRetry(
      page,
      'modules.php?name=Trading&op=reviewtrade&result=trade_accepted',
    );
    await expect(page.locator('.ibl-alert--success')).toBeVisible();
    await expect(page.locator('.ibl-alert--success')).toContainText(
      'Trade accepted!',
    );
  });

  test('trade_rejected info banner', async ({ page }) => {
    await gotoWithRetry(
      page,
      'modules.php?name=Trading&op=reviewtrade&result=trade_rejected',
    );
    await expect(page.locator('.ibl-alert--info')).toBeVisible();
    await expect(page.locator('.ibl-alert--info')).toContainText(
      'Trade offer rejected.',
    );
  });

  test('already_processed warning banner', async ({ page }) => {
    await gotoWithRetry(
      page,
      'modules.php?name=Trading&op=reviewtrade&result=already_processed',
    );
    // Scope by text — the admin phase-gate notice ("Admin mode: …") shares
    // the .ibl-alert--warning class and bleeds in when a prior parallel test
    // switched the shared session to Olympics (Trading is IBL-only).
    const banner = page.locator('.ibl-alert--warning').filter({
      hasText: 'already been accepted',
    });
    await expect(banner).toBeVisible();
    await expect(banner).toContainText(
      'already been accepted, declined, or withdrawn',
    );
  });

  test('error param renders error banner', async ({ page }) => {
    await gotoWithRetry(
      page,
      'modules.php?name=Trading&op=reviewtrade&error=Test+error',
    );
    await expect(page.locator('.ibl-alert--error')).toBeVisible();
    await expect(page.locator('.ibl-alert--error')).toContainText('Test error');
  });
});

// ===========================================================================
// Trading — mobile viewport
// ===========================================================================

test.describe('Trading — mobile viewport', () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test('trade form collapsible roster cards toggle on mobile', async ({
    appState,
    page,
  }) => {
    await appState({ 'Allow Trades': 'Yes' });
    await navigateToTradeForm(page);

    const details = page.locator('.trading-roster-details');
    await expect(details).toHaveCount(2);

    // Both should start open
    for (let i = 0; i < 2; i++) {
      await expect(details.nth(i)).toHaveAttribute('open', '');
    }

    // Collapse first roster by clicking its summary
    const firstSummary = details.first().locator('.trading-roster-details__summary');
    await firstSummary.click();

    // First roster table should be hidden, second still open
    await expect(details.first()).not.toHaveAttribute('open', '');
    await expect(details.nth(1)).toHaveAttribute('open', '');

    // Re-open first roster
    await firstSummary.click();
    await expect(details.first()).toHaveAttribute('open', '');
  });

  test('trade review uses semantic layout on mobile', async ({
    appState,
    page,
  }) => {
    await appState({ 'Allow Trades': 'Yes' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');

    // Semantic layout should be present, not table layout
    await expect(page.locator('.trading-layout__header')).toBeVisible();
    await expect(page.locator('.trading-review-wrapper')).toBeVisible();
    await expect(page.locator('table.trading-layout')).toHaveCount(0);
  });

  test('no PHP errors on trade form at mobile viewport', async ({
    appState,
    page,
  }) => {
    await appState({ 'Allow Trades': 'Yes' });
    await navigateToTradeForm(page);
    await assertNoPhpErrors(page);
  });

  test('no PHP errors on trade review at mobile viewport', async ({
    appState,
    page,
  }) => {
    await appState({ 'Allow Trades': 'Yes' });
    await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    await assertNoPhpErrors(page);
  });
});

// ===========================================================================
// Trade roster preview: shared view dropdown
// ===========================================================================

type DropdownMockMode = 'ok' | 'error' | 'empty';

interface DropdownMock {
  /** Every preview request URL, oldest first. */
  requests: URL[];
  mode: DropdownMockMode;
  /** Hold later responses until the returned function runs. */
  hold: () => () => void;
}

const DROPDOWN_MOCK_OPTIONS = [
  'ratings',
  'total_s',
  'avg_s',
  'per36mins',
  'chunk',
  'playoffs',
  'contracts',
  'split:home',
];

/**
 * Mock the preview API with the view dropdown caption the real API sends.
 * The dropdown's color follows the requested team, so a test can tell which
 * response the control on screen came from.
 */
async function mockPreviewApiWithDropdown(page: Page): Promise<DropdownMock> {
  let gate: Promise<void> = Promise.resolve();
  const mock: DropdownMock = {
    requests: [],
    mode: 'ok',
    hold: () => {
      let release: () => void = () => {};
      gate = new Promise<void>((resolve) => {
        release = resolve;
      });
      return release;
    },
  };

  await page.route('**/modules.php*op=roster-preview-api**', async (route) => {
    const url = new URL(route.request().url(), 'http://localhost');
    mock.requests.push(url);
    const mode = mock.mode;
    await gate;

    if (mode === 'error') {
      await route.fulfill({ status: 500, contentType: 'application/json', body: '{}' });
      return;
    }

    const display = url.searchParams.get('display') || 'ratings';
    const selected = display === 'split' ? `split:${url.searchParams.get('split')}` : display;
    const color = String(Number(url.searchParams.get('teamid'))).padStart(6, '0');
    const options = DROPDOWN_MOCK_OPTIONS.map(
      (value) => `<option value="${value}"${value === selected ? ' selected' : ''}>${value}</option>`,
    ).join('');
    const caption =
      '<caption class="team-table-caption">' +
      `<div class="ibl-view-dropdown" style="--team-tab-bg-color: #${color};">` +
      `<select class="ibl-view-select" data-ibl-change="view-dropdown" data-ibl-base-url="">${options}</select>` +
      '</div></caption>';
    const html =
      `<table class="ibl-data-table sortable">${caption}<thead><tr><th>Name</th></tr></thead>` +
      '<tbody><tr><td><a href="modules.php?name=Player&pa=showpage&pid=99999">Existing Player</a></td></tr></tbody></table>';

    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ html: mode === 'empty' ? '' : html }),
    });
  });

  return mock;
}

/** `display`, plus the split key when the request asked for a split. */
function requestedView(mock: DropdownMock): string {
  const url = mock.requests[mock.requests.length - 1];
  if (url === undefined) {
    return '';
  }
  const display = url.searchParams.get('display') ?? '';
  const split = url.searchParams.get('split');
  return split === null ? display : `${display}:${split}`;
}

/** Check the first player on each side of the offer form. */
async function selectOnePlayerPerSide(page: Page): Promise<void> {
  const rosterTables = page.locator('.trading-roster.team-table');
  for (let i = 0; i < 2; i++) {
    const checkbox = rosterTables.nth(i).locator('input[type="checkbox"]').first();
    await expect(checkbox, 'trading roster checkbox must render for this team').toBeVisible();
    await checkbox.check();
  }
}

test.describe('trade preview view dropdown', () => {
  test.describe('offer form', () => {
    let mock: DropdownMock;

    test.beforeEach(async ({ appState, page }) => {
      await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
      mock = await mockPreviewApiWithDropdown(page);
      await navigateToTradeForm(page);
    });

    test('offer preview: dropdown requests Sim Averages, Playoffs and a split', async ({ page }) => {
      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');

      await selectOnePlayerPerSide(page);
      await expect(select).toBeVisible();
      await expect(preview.locator('.ibl-view-dropdown')).toHaveCount(1);

      for (const [value, request] of [
        ['chunk', 'chunk'],
        ['playoffs', 'playoffs'],
        ['split:home', 'split:home'],
      ]) {
        await select.selectOption(value);
        await expect.poll(() => requestedView(mock)).toBe(request);
        await expect(preview.locator('table.ibl-data-table')).toBeVisible();
        await expect(select).toHaveValue(value);
        await expect(preview.locator('.ibl-tab--active')).toHaveCount(0);
      }
    });

    test('offer preview: chosen view survives team switch and player change', async ({ page }) => {
      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');

      await selectOnePlayerPerSide(page);
      await select.selectOption('split:home');
      await expect.poll(() => requestedView(mock)).toBe('split:home');

      const beforeSwitch = mock.requests.length;
      await preview.locator('.trade-roster-preview__logo').nth(1).click();
      await expect.poll(() => mock.requests.length).toBeGreaterThan(beforeSwitch);
      expect(requestedView(mock)).toBe('split:home');
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();
      await expect(select).toHaveValue('split:home');

      const beforeCheck = mock.requests.length;
      await page.locator('.trading-roster.team-table').first().locator('input[type="checkbox"]').nth(1).check();
      await expect.poll(() => mock.requests.length).toBeGreaterThan(beforeCheck);
      expect(requestedView(mock)).toBe('split:home');
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();
      await expect(select).toHaveValue('split:home');
    });

    test('offer preview: dropdown survives an error and an empty response', async ({ page }) => {
      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');

      await selectOnePlayerPerSide(page);
      await expect(select).toBeVisible();

      mock.mode = 'error';
      await select.selectOption('chunk');
      await expect(preview.getByText('Error loading roster preview')).toBeVisible();
      await expect(select).toBeVisible();

      mock.mode = 'ok';
      await select.selectOption('avg_s');
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();

      mock.mode = 'empty';
      await select.selectOption('per36mins');
      await expect(preview.getByText('No data available')).toBeVisible();
      await expect(select).toBeVisible();

      mock.mode = 'ok';
      await select.selectOption('avg_s');
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();
    });

    test('offer preview: tabs and dropdown stay in sync', async ({ page }) => {
      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');

      await selectOnePlayerPerSide(page);
      await expect(select).toHaveValue('ratings');

      const release = mock.hold();
      await preview.locator('.ibl-tab[data-display="total_s"]').click();
      await expect(preview.locator('.trade-roster-preview__loading')).toBeVisible();
      await expect(select).toHaveValue('total_s');
      release();
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();

      await select.selectOption('avg_s');
      await expect(preview.locator('.ibl-tab[data-display="avg_s"]')).toHaveClass(/ibl-tab--active/);
      await expect(preview.locator('.ibl-tab--active')).toHaveCount(1);
    });

    test('offer preview: cash-only trade shows contracts in the dropdown', async ({ page }) => {
      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');

      await page.locator('.trading-roster-details').first().locator('.ibl-tab[data-panel="cash"]').click();
      const cashInput = page.locator('.trading-cash-exchange input[type="number"]').first();
      await cashInput.fill('100');
      await cashInput.dispatchEvent('input');

      await expect(select).toHaveValue('contracts');

      const beforePick = mock.requests.length;
      await select.selectOption('chunk');
      await expect.poll(() => mock.requests.length).toBeGreaterThan(beforePick);
      expect(requestedView(mock)).toBe('contracts');
      await expect(select).toHaveValue('contracts');
    });

    test('offer preview: picking a view never navigates or joins the form post', async ({ page }) => {
      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');

      await selectOnePlayerPerSide(page);
      await expect(select).toBeVisible();
      await expect(select).toHaveJSProperty('name', '');

      // ui-actions.js only navigates when htmx is absent.
      await page.evaluate(() => {
        (window as unknown as Record<string, unknown>).htmx = undefined;
      });
      let navigations = 0;
      page.on('request', (req) => {
        if (req.isNavigationRequest()) {
          navigations++;
        }
      });
      const url = page.url();

      await select.selectOption('chunk');
      await expect.poll(() => requestedView(mock)).toBe('chunk');
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();

      expect(navigations).toBe(0);
      expect(page.url()).toBe(url);
    });

    test('offer preview: dropdown works after a boosted navigation', async ({ page }) => {
      await gotoWithRetry(page, 'modules.php?name=Trading');
      const teamLink = page.locator('.trading-team-select a').first();
      await expect(teamLink).toBeVisible();
      const href = await teamLink.getAttribute('href');

      await page.evaluate((target) => {
        const win = window as unknown as { htmx: { process: (el: Element) => void }; boostMarker?: boolean };
        const link = document.createElement('a');
        link.id = 'boosted-trade-link';
        link.href = target;
        link.textContent = 'Boosted trade form';
        document.getElementById('site-content')?.prepend(link);
        win.htmx.process(link);
        win.boostMarker = true;
      }, href ?? '');
      await page.locator('#boosted-trade-link').click();
      await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();
      // A full page load would drop the marker.
      expect(await page.evaluate(() => (window as unknown as { boostMarker?: boolean }).boostMarker)).toBe(true);

      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');
      await selectOnePlayerPerSide(page);
      await expect(select).toBeVisible();
      await select.selectOption('chunk');
      await expect.poll(() => requestedView(mock)).toBe('chunk');
      await expect(select).toHaveValue('chunk');
    });

    test('offer preview: Back never shows a stale split table', async ({ page }) => {
      await watchHistoryRestore(page);
      await page.reload();
      await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();

      const preview = page.locator('#trade-roster-preview');
      const select = preview.locator('select.ibl-view-select');
      await selectOnePlayerPerSide(page);
      await expect(select).toBeVisible();
      await select.selectOption('split:home');
      await expect.poll(() => requestedView(mock)).toBe('split:home');
      await expect(preview.locator('table.ibl-data-table')).toBeVisible();

      await leaveAndGoBack(page);

      // The snapshot drops the ticks, so there is no trade left to preview.
      await expect(page.locator('form[name="Trade_Offer"]')).toBeVisible();
      await expect(page.locator('.trading-roster input[type="checkbox"]:checked')).toHaveCount(0);
      await expect(preview).toBeHidden();

      await selectOnePlayerPerSide(page);
      await expectRatingsInStep(preview, mock);
    });
  });

  test('offer preview: real API serves Sim Averages', async ({ appState, page }) => {
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    await navigateToTradeForm(page);

    const preview = page.locator('#trade-roster-preview');
    const select = preview.locator('select.ibl-view-select');
    await selectOnePlayerPerSide(page);
    await expect(select).toBeVisible();

    const [response] = await Promise.all([
      page.waitForResponse(
        (r) => r.url().includes('name=Trading') && r.url().includes('op=roster-preview-api') && r.url().includes('display=chunk'),
      ),
      select.selectOption('chunk'),
    ]);

    expect(response.status()).toBe(200);
    expect(((await response.json()) as { html: string }).html).toContain('<table');
    // Sim Averages has a points column; the ratings table it replaces does not.
    await expect(preview.locator('table.ibl-data-table').getByRole('columnheader', { name: 'pts', exact: true })).toBeVisible();
    await expect(select).toHaveValue('chunk');
  });

  test('preview dropdown fits a 375px viewport and follows team color', async ({ appState, page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
    const mock = await mockPreviewApiWithDropdown(page);
    await navigateToTradeForm(page);

    const preview = page.locator('#trade-roster-preview');
    const select = preview.locator('select.ibl-view-select');
    const dropdown = preview.locator('.ibl-view-dropdown');
    await selectOnePlayerPerSide(page);
    await select.selectOption('split:home');
    await expect.poll(() => requestedView(mock)).toBe('split:home');
    await expect(preview.locator('table.ibl-data-table')).toBeVisible();
    await expect(select).toBeVisible();

    const selectBox = await select.boundingBox();
    const panelBox = await preview.boundingBox();
    if (selectBox === null || panelBox === null) {
      throw new Error('dropdown and panel must both have a box');
    }
    expect(selectBox.x + selectBox.width).toBeLessThanOrEqual(panelBox.x + panelBox.width);

    const secondLogo = preview.locator('.trade-roster-preview__logo').nth(1);
    const secondTeamId = await secondLogo.getAttribute('data-team-id');
    const secondColor = `#${String(Number(secondTeamId)).padStart(6, '0')}`;
    await secondLogo.click();
    await expect
      .poll(() =>
        dropdown.evaluate((el) => (el as HTMLElement).style.getPropertyValue('--team-tab-bg-color')),
      )
      .toBe(secondColor);
  });

  test.describe('review page', () => {
    test.beforeEach(async ({ appState, page }) => {
      await appState({ 'Allow Trades': 'Yes', 'Current Season Ending Year': '2026' });
      await gotoWithRetry(page, 'modules.php?name=Trading&op=reviewtrade');
    });

    test('review preview: dropdown requests a split and keeps it across team switch', async ({ page }) => {
      const mock = await mockPreviewApiWithDropdown(page);
      const panel = await openFirstReviewPreview(page);
      const select = panel.locator('select.ibl-view-select');

      await expect(select).toHaveValue('ratings');
      await select.selectOption('split:home');
      await expect.poll(() => requestedView(mock)).toBe('split:home');
      await expect(panel.locator('table.ibl-data-table')).toBeVisible();
      await expect(panel.locator('.ibl-tab--active')).toHaveCount(0);

      const beforeSwitch = mock.requests.length;
      await panel.locator('.trade-roster-preview__logo:not(.trade-roster-preview__logo--active)').click();
      await expect.poll(() => mock.requests.length).toBeGreaterThan(beforeSwitch);
      expect(requestedView(mock)).toBe('split:home');
      await expect(panel.locator('table.ibl-data-table')).toBeVisible();
      await expect(select).toHaveValue('split:home');
      await expect(panel.locator('.ibl-view-dropdown')).toHaveCount(1);
    });

    test('review preview: dropdown survives an error response', async ({ page }) => {
      const mock = await mockPreviewApiWithDropdown(page);
      const panel = await openFirstReviewPreview(page);
      const select = panel.locator('select.ibl-view-select');
      await expect(select).toBeVisible();

      mock.mode = 'error';
      await select.selectOption('chunk');
      await expect(panel.getByText('Error loading roster preview')).toBeVisible();
      await expect(select).toBeVisible();

      mock.mode = 'ok';
      await select.selectOption('avg_s');
      await expect(panel.locator('table.ibl-data-table')).toBeVisible();
      await expect(panel.locator('.ibl-tab[data-display="avg_s"]')).toHaveClass(/ibl-tab--active/);
    });

    test('review preview: Back reloads the open preview', async ({ page }) => {
      const mock = await mockPreviewApiWithDropdown(page);
      await watchHistoryRestore(page);
      await page.reload();
      const panel = await openFirstReviewPreview(page);
      const select = panel.locator('select.ibl-view-select');
      await expect(select).toHaveValue('ratings');
      await select.selectOption('split:home');
      await expect.poll(() => requestedView(mock)).toBe('split:home');
      await expect(panel.locator('table.ibl-data-table')).toBeVisible();

      await leaveAndGoBack(page);

      await expectRatingsInStep(panel, mock);
    });

    test('review preview: real API serves Sim Averages', async ({ page }) => {
      const panel = await openFirstReviewPreview(page);
      const select = panel.locator('select.ibl-view-select');
      await expect(select).toBeVisible();

      const [response] = await Promise.all([
        page.waitForResponse(
          (r) => r.url().includes('name=Trading') && r.url().includes('op=roster-preview-api') && r.url().includes('display=chunk'),
        ),
        select.selectOption('chunk'),
      ]);

      expect(response.status()).toBe(200);
      expect(((await response.json()) as { html: string }).html).toContain('<table');
      // Sim Averages has a points column; the ratings table it replaces does not.
      await expect(panel.locator('table.ibl-data-table').getByRole('columnheader', { name: 'pts', exact: true })).toBeVisible();
      await expect(select).toHaveValue('chunk');
    });
  });
});

/** Open the preview panel of the first offer card on the review page. */
async function openFirstReviewPreview(page: Page): Promise<Locator> {
  const button = page.locator('[data-preview-offer]').first();
  await expect(button, 'CI seed must provide trade offers').toBeVisible();
  const offerId = await button.getAttribute('data-preview-offer');
  await button.click();
  return page.locator(`#trade-review-preview-${offerId}`);
}

/** Record htmx history restores. A cache miss would reload a clean page. */
async function watchHistoryRestore(page: Page): Promise<void> {
  await page.addInitScript(() => {
    document.addEventListener('htmx:historyRestore', () => {
      (window as unknown as { iblHistoryRestored?: boolean }).iblHistoryRestored = true;
    });
  });
}

/** Follow a boosted link out of the page, then press Back. */
async function leaveAndGoBack(page: Page): Promise<void> {
  await page.evaluate(() => {
    const win = window as unknown as { htmx: { process: (el: Element) => void } };
    const link = document.createElement('a');
    link.id = 'boosted-away-link';
    link.href = 'modules.php?name=Standings';
    link.textContent = 'Boosted standings';
    document.getElementById('site-content')?.prepend(link);
    win.htmx.process(link);
  });
  await page.locator('#boosted-away-link').click();
  await expect(page).toHaveURL(/name=Standings/);
  await expect(page.locator('#boosted-away-link')).toHaveCount(0);
  await page.goBack();
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { iblHistoryRestored?: boolean }).iblHistoryRestored), {
      message: 'page must be restored from the htmx history cache',
    })
    .toBe(true);
}

/** Table, dropdown and tab all show ratings, and the Ratings tab still works. */
async function expectRatingsInStep(panel: Locator, mock: DropdownMock): Promise<void> {
  const select = panel.locator('select.ibl-view-select');
  await expect(select).toHaveValue('ratings');
  await expect(panel.locator('table.ibl-data-table')).toBeVisible();
  expect(requestedView(mock)).toBe('ratings');
  await expect(panel.locator('.ibl-tab--active')).toHaveAttribute('data-display', 'ratings');

  await select.selectOption('split:home');
  await expect.poll(() => requestedView(mock)).toBe('split:home');
  await panel.locator('.ibl-tab[data-display="ratings"]').click();
  await expect.poll(() => requestedView(mock)).toBe('ratings');
  await expect(select).toHaveValue('ratings');
}
