import type { APIRequestContext, Page } from '@playwright/test';
import { test, expect } from '../fixtures/auth';
import {
  fetchSubresourcesThroughNode,
  installCspAttrProbe,
  scriptCspViolations,
} from '../helpers/csp-violations';
import { gotoWithRetry } from '../helpers/navigation';
import { triggerUpdater } from '../helpers/updater';
import { getState, setDraftPickNotes, setState } from '../helpers/test-state';

// Behaviors that used to run from inline `on*=` handlers. Each test drives the
// page the way a user does, so it holds for the old and the new markup.
//
// This spec is in the `mutators` project (playwright.config.ts): it writes a
// draft pick note and a season phase row, and it runs the updater.

type MarkedWindow = Window & { __iblNoReload?: number; __iblHit?: number };
type UiWindow = Window & {
  htmx?: { process(element: Element): void };
  IBL_uiActions?: { init(root: Element): void };
};

const REVOKE_CONFIRM =
  'Are you sure? You will need to generate a new key and update any spreadsheets that use the current one.';

/**
 * Add the API key revoke form to a page. The seed user has no key, so the real
 * page never renders it. With `arm` false the button stays disabled.
 */
async function injectRevokeForm(page: Page, arm: boolean): Promise<void> {
  await page.goto('index.php');
  await page.waitForFunction(() => 'htmx' in window && 'IBL_uiActions' in window);
  await page.evaluate(
    ({ message, armIt }) => {
      const form = document.createElement('form');
      form.method = 'post';
      form.setAttribute('action', 'modules.php?name=ApiKeys&op=revoke');
      form.setAttribute('data-ibl-confirm', message);
      form.innerHTML =
        '<button type="submit" disabled data-ibl-confirm-submit>Revoke Key</button>';
      document.querySelector('#site-content')?.appendChild(form);
      const w = window as UiWindow;
      w.htmx?.process(form);
      if (armIt) {
        w.IBL_uiActions?.init(form);
      }
    },
    { message: REVOKE_CONFIRM, armIt: arm },
  );
}

/** Answer every revoke POST in the browser, and count them. */
async function interceptRevoke(page: Page): Promise<{ count: number }> {
  const hits = { count: 0 };
  await page.route(/modules\.php\?name=ApiKeys&op=revoke/, (route) => {
    hits.count += 1;
    return route.fulfill({
      status: 200,
      contentType: 'text/html; charset=utf-8',
      body: '<html><body>revoke-intercepted</body></html>',
    });
  });
  return hits;
}

/** Serve htmx as an empty script, so the page runs without it. */
async function removeHtmx(page: Page): Promise<void> {
  await page.route('**/jslib/htmx.min.js*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/javascript', body: '' }),
  );
}

async function expectHtmxAbsent(page: Page): Promise<void> {
  expect(await page.evaluate(() => 'htmx' in window)).toBe(false);
}

/**
 * With htmx loaded, change a select and wait for the swap. Returns the window
 * marker, which survives only if the document was not replaced.
 */
async function markerAfterSwap(
  page: Page,
  selector: string,
  value: string,
  apiModule: string,
): Promise<number | undefined> {
  const select = page.locator(selector).first();
  await expect(select).toBeVisible();
  await page.waitForFunction(() => 'htmx' in window);
  await page.evaluate(() => {
    (window as MarkedWindow).__iblNoReload = 1;
  });
  await Promise.all([
    page.waitForResponse(
      (r) =>
        r.url().includes(`name=${apiModule}`) &&
        r.url().includes('op=api') &&
        r.status() === 200,
    ),
    select.selectOption(value),
  ]);
  await expect(page.locator('.htmx-request')).toHaveCount(0);
  await expect(page.locator('.htmx-swapping')).toHaveCount(0);
  await expect(page.locator('.htmx-settling')).toHaveCount(0);
  return page.evaluate(() => (window as MarkedWindow).__iblNoReload);
}

test('csp probe reports a seeded inline handler', async ({ context }) => {
  // The violation this test provokes is a console error, so it uses a page
  // without the fixture's console watcher.
  const page = await context.newPage();
  await installCspAttrProbe(page);
  await page.goto('index.php');

  await page.evaluate(() => {
    const button = document.createElement('button');
    button.id = 'csp-seeded-button';
    button.setAttribute('onclick', 'window.__iblHit = 1');
    document.body.appendChild(button);
    button.click();
  });

  await expect
    .poll(async () =>
      (await scriptCspViolations(page)).filter((v) => v.directive === 'script-src-attr').length,
    )
    .toBeGreaterThan(0);
  expect(await page.evaluate(() => (window as MarkedWindow).__iblHit)).toBeUndefined();
});

test.describe('select navigation', () => {
  test('league select navigates to the chosen league', async ({ page }) => {
    await page.goto('index.php');
    // DesktopNavView::renderLeagueSwitcher: select#desktop-league-select, inside
    // a closed dropdown, so the test sets the value and fires `change` itself.
    await page.locator('#desktop-league-select').evaluate((el) => {
      (el as HTMLSelectElement).value = 'index.php?league=olympics';
      el.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await expect(page).toHaveURL(/index\.php\?league=olympics/);
  });

  test('view select navigates when htmx is unavailable', async ({ page }) => {
    await removeHtmx(page);
    await page.goto('modules.php?name=Team&op=team&teamID=1');
    await expectHtmxAbsent(page);
    // TableViewDropdown: select.ibl-view-select
    await page.locator('select.ibl-view-select').first().selectOption('total_s');
    await expect(page).toHaveURL(/display=total_s/);
  });

  test('draft history year select navigates when htmx is unavailable', async ({ page }) => {
    await removeHtmx(page);
    await page.goto('modules.php?name=DraftInfo&tab=history');
    await expectHtmxAbsent(page);
    // DraftHistoryView: select#draft-year-select
    await page.locator('#draft-year-select').selectOption('2025');
    await expect(page).toHaveURL(/tab=history&year=2025/);
  });

  test('record book team select submits when htmx is unavailable', async ({ page }) => {
    await removeHtmx(page);
    await page.goto('modules.php?name=Records&tab=byfranchise');
    await expectHtmxAbsent(page);
    // FranchiseRecordBookView::renderTeamSelector: select#record-book-team
    await page.locator('#record-book-team').selectOption('13');
    await expect(page).toHaveURL(/tab=byfranchise&teamid=13/);
  });

  test('htmx loaded: view select change does no full navigation', async ({ page }) => {
    await page.goto('modules.php?name=Team&op=team&teamID=1');
    expect(await markerAfterSwap(page, 'select.ibl-view-select', 'total_s', 'Team')).toBe(1);
  });

  test('htmx loaded: draft year select change does no full navigation', async ({ page }) => {
    await page.goto('modules.php?name=DraftInfo&tab=history');
    expect(await markerAfterSwap(page, '#draft-year-select', '2025', 'DraftInfo')).toBe(1);
  });

  test('htmx loaded: record book select change does no full navigation', async ({ page }) => {
    await page.goto('modules.php?name=Records&tab=byfranchise');
    expect(await markerAfterSwap(page, '#record-book-team', '13', 'FranchiseRecordBook')).toBe(1);
  });

  test('player mobile menu select navigates', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('modules.php?name=Player&pa=showpage&pid=1');
    // PlayerMenuView: select.plr-nav__mobile-select
    await page
      .locator('select.plr-nav__mobile-select')
      .selectOption('modules.php?name=Player&pa=showpage&pid=1&pageView=3');
    await expect(page).toHaveURL(/pid=1&pageView=3/);
  });
});

async function toggleDraftPickNotes(page: Page, request: APIRequestContext): Promise<void> {
  await page.goto('modules.php?name=DraftInfo&tab=order');
  const year = Number(
    (await page.locator('.ibl-title').first().textContent())?.match(/(\d{4})/)?.[1],
  );
  expect(year).toBeGreaterThan(1900);

  const previous = await setDraftPickNotes(request, year, 1, 'Metros', 'csp probe note');
  try {
    await page.reload();
    // ProjectedDraftOrderView: td.projected-draft-order-notes holding the toggle button
    const cell = page
      .locator('#draft-order-round1 td.projected-draft-order-notes')
      .filter({ has: page.locator('.projected-draft-order-notes__toggle') });
    await expect(cell).toHaveCount(1);
    const toggle = cell.locator('.projected-draft-order-notes__toggle');

    // Click the cell padding, outside the button.
    await cell.click({ position: { x: 2, y: 2 } });
    await expect(cell).toHaveClass(/is-expanded/);
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');

    await toggle.click();
    await expect(cell).not.toHaveClass(/is-expanded/);
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  } finally {
    await setDraftPickNotes(request, year, 1, 'Metros', previous);
  }
}

test('draft pick notes cell click toggles the expanded state', async ({ page, request }) => {
  await toggleDraftPickNotes(page, request);
});

async function pressEnterInSimLength(page: Page, request: APIRequestContext): Promise<void> {
  // The LCP reads the phase from the database, so the cookie override is not enough.
  const before = await getState(request);
  await setState(request, { 'Current Season Phase': 'Regular Season' });
  try {
    await page.goto('modules.php?name=LeagueControlPanel');
    // LeagueControlPanelView: input[name=SimLengthInDays]
    const input = page.locator('input[name="SimLengthInDays"]');
    await expect(input).toBeVisible();
    const url = page.url();
    await page.evaluate(() => {
      const w = window as MarkedWindow;
      w.__iblNoReload = 1;
      w.__iblHit = 0;
      document.addEventListener('submit', (e) => {
        e.preventDefault();
        w.__iblHit = 1;
      });
    });
    await input.fill('5');
    await input.press('Enter');

    expect(await page.evaluate(() => (window as MarkedWindow).__iblHit)).toBe(0);
    expect(await page.evaluate(() => (window as MarkedWindow).__iblNoReload)).toBe(1);
    expect(page.url()).toBe(url);
    await expect(input).toHaveValue('5');
  } finally {
    await setState(request, { 'Current Season Phase': before['Current Season Phase'] });
  }
}

test('league control panel: Enter in the sim length input does not submit', async ({
  page,
  request,
}) => {
  await pressEnterInSimLength(page, request);
  await expect(page.locator('input[name="SimLengthInDays"]')).toBeVisible();
});

async function resetDepthChartTwice(page: Page): Promise<void> {
  await page.goto('modules.php?name=DepthChartEntry');
  // DepthChartView::renderFormFooter: .depth-chart-reset-btn
  const select = page.locator('.depth-chart-table select[name^="pg"]').first();
  await expect(select).toBeVisible({ timeout: 15_000 });
  await select.selectOption('1');
  const reset = page.locator('.depth-chart-buttons .depth-chart-reset-btn');

  const messages: string[] = [];
  page.once('dialog', async (dialog) => {
    messages.push(dialog.message());
    await dialog.dismiss();
  });
  await reset.click();
  await expect.poll(() => messages.length).toBe(1);
  expect(messages[0]).toContain('Are you sure you want to reset all fields');
  await expect(select).toHaveValue('1');

  page.once('dialog', (dialog) => dialog.accept());
  await reset.click();
  await expect(select).toHaveValue('0');
}

test('depth chart Reset asks first and only resets when accepted', async ({ page }) => {
  await resetDepthChartTwice(page);
});

async function resetPlayerSearchForm(page: Page): Promise<void> {
  await page.goto('modules.php?name=PlayerSearch');
  // PlayerSearchView: form[name=Search], select#active, button "Reset"
  const name = page.locator('#search_name');
  const active = page.locator('#active');
  await name.fill('csp probe');
  await active.selectOption('1');

  await page.getByRole('button', { name: 'Reset' }).click();

  await expect(name).toHaveValue('');
  await expect(active).toHaveValue('1');
}

test('player search Reset clears text inputs and keeps the active filter', async ({ page }) => {
  await resetPlayerSearchForm(page);
});

async function toggleVotingResults(page: Page): Promise<void> {
  await gotoWithRetry(page, 'modules.php?name=Voting');
  // VotingBallotView::renderResultsExpander: .voting-category + #Results
  const toggle = page.locator('[aria-controls="Results"]');
  const header = page.locator('.voting-category').filter({ has: toggle });
  const results = page.locator('#Results');
  await expect(results).toHaveClass(/voting-collapsed/);

  await header.locator('.voting-category-instruction').click();
  await expect(results).not.toHaveClass(/voting-collapsed/);
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');

  await header.locator('.voting-category-instruction').click();
  await expect(results).toHaveClass(/voting-collapsed/);
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
}

test('voting results header click shows and hides the results', async ({ page, appState }) => {
  await appState({ 'Current Season Phase': 'Regular Season' });
  await toggleVotingResults(page);
});

async function openAndCloseAssignModal(page: Page): Promise<void> {
  await page.goto('block.php');
  // block.php: the unprocessed state renders the assign opener. NEVER press Yes.
  const modal = page.locator('#assignFreeAgentsModal');
  await expect(modal).not.toHaveClass(/active/);
  await page.locator('#newsHometextArea').fill('csp copy probe');

  await page
    .getByRole('button', { name: 'Assign Free Agents to Teams and Insert News Story' })
    .click();
  await expect(modal).toHaveClass(/active/);
  await expect(page.locator('#newsHometextInput')).toHaveValue('csp copy probe');

  await modal.getByRole('button', { name: 'No', exact: true }).click();
  await expect(modal).not.toHaveClass(/active/);

  // A click on the overlay itself closes the modal.
  await page
    .getByRole('button', { name: 'Assign Free Agents to Teams and Insert News Story' })
    .click();
  await expect(modal).toHaveClass(/active/);
  await modal.click({ position: { x: 5, y: 5 } });
  await expect(modal).not.toHaveClass(/active/);
}

test('free agency admin page: assign modal opens, copies the news text, and closes', async ({
  page,
}) => {
  await openAndCloseAssignModal(page);
});

test('jsb export Cancel returns to the previous page', async ({ page }) => {
  await page.goto('index.php');
  await page.goto('scripts/jsbExport.php');
  // scripts/jsbExport.php confirm page: button "Cancel"
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page).toHaveURL(/index\.php/);
});

async function toggleDebugPanel(
  page: Page,
  headers: Record<string, string> = {},
): Promise<void> {
  // Only the updater emits DebugOutput. Serve its real response at a same-origin
  // URL so the panel can be clicked.
  const body = await triggerUpdater(page.request);
  // The fulfilled page cannot load ui-actions.js from the app host in CI.
  await fetchSubresourcesThroughNode(page);
  await page.route('**/csp-debug-probe.html', (route) =>
    route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', headers, body }),
  );
  await page.goto('csp-debug-probe.html');

  // UI\DebugOutput::display: .debug-panel__header + pre.debug-panel__content
  const panel = page.locator('.debug-panel').first();
  const content = panel.locator('pre.debug-panel__content');
  // The updater wraps each log in a closed <details>. Open them all first.
  await page.locator('details').evaluateAll((nodes) => {
    for (const node of nodes) node.setAttribute('open', '');
  });
  await expect(content).toBeHidden();

  const header = panel.locator('.debug-panel__header');
  await header.click();
  await expect(content).toBeVisible();

  await header.click();
  await expect(content).toBeHidden();
}

test('debug panel header click shows the hidden log', async ({ page }) => {
  test.setTimeout(180_000);
  await toggleDebugPanel(page);
});

test('no script-src violations: api keys', async ({ page }) => {
  await installCspAttrProbe(page);
  await page.goto('modules.php?name=ApiKeys');
  await expect(page.getByRole('heading', { name: 'Google Sheets Sync' })).toBeVisible();
  expect(await scriptCspViolations(page)).toEqual([]);
});

test('api key revoke: dismissing the confirm sends no revoke POST', async ({ page }) => {
  const hits = await interceptRevoke(page);
  await injectRevokeForm(page, true);

  const messages: string[] = [];
  page.once('dialog', async (dialog) => {
    messages.push(dialog.message());
    await dialog.dismiss();
  });
  const button = page.getByRole('button', { name: 'Revoke Key' });
  await button.click();
  await expect.poll(() => messages.length).toBe(1);
  expect(messages[0]).toBe(REVOKE_CONFIRM);

  // Give a wrongly sent request time to reach the route.
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 500)));
  expect(hits.count).toBe(0);
  await expect(button).toBeVisible();
});

test('api key revoke: accepting the confirm sends exactly one revoke POST', async ({ page }) => {
  const hits = await interceptRevoke(page);
  await injectRevokeForm(page, true);

  page.once('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: 'Revoke Key' }).click();

  await expect(page.getByText('revoke-intercepted')).toBeVisible();
  // Give a second request time to reach the route.
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 500)));
  expect(hits.count).toBe(1);
});

test('confirm submit buttons arm only inside a confirm form', async ({ page }) => {
  await injectRevokeForm(page, false);
  await page.evaluate(() => {
    const bare = document.createElement('button');
    bare.type = 'submit';
    bare.id = 'csp-bare-confirm-submit';
    bare.disabled = true;
    bare.setAttribute('data-ibl-confirm-submit', '');
    bare.textContent = 'Bare';
    document.querySelector('#site-content')?.appendChild(bare);
  });
  const armed = page.getByRole('button', { name: 'Revoke Key' });
  const bare = page.locator('#csp-bare-confirm-submit');
  await expect(armed).toBeDisabled();

  await page.evaluate(() => {
    const root = document.querySelector('#site-content');
    if (root) {
      (window as UiWindow).IBL_uiActions?.init(root);
    }
  });

  await expect(armed).toBeEnabled();
  await expect(bare).toBeDisabled();
});

async function expectNoScriptViolations(page: Page): Promise<void> {
  await page.waitForLoadState('load');
  expect(await scriptCspViolations(page)).toEqual([]);
}

// The league select runs `changeActions.navigate` (jslib/ui-actions.js). Delete
// that entry and the URL assertion below fails.
test('no script-src violations: index navigation', async ({ page }) => {
  await installCspAttrProbe(page);
  await page.goto('index.php');
  await expectNoScriptViolations(page);
  await page.locator('#desktop-league-select').evaluate((el) => {
    (el as HTMLSelectElement).value = 'index.php?league=olympics';
    el.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await expect(page).toHaveURL(/index\.php\?league=olympics/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: team page', async ({ page }) => {
  await installCspAttrProbe(page);
  await removeHtmx(page);
  await page.goto('modules.php?name=Team&op=team&teamID=1');
  await expectNoScriptViolations(page);
  await page.locator('select.ibl-view-select').first().selectOption('total_s');
  await expect(page).toHaveURL(/display=total_s/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: draft history', async ({ page }) => {
  await installCspAttrProbe(page);
  await removeHtmx(page);
  await page.goto('modules.php?name=DraftInfo&tab=history');
  await expectNoScriptViolations(page);
  await page.locator('#draft-year-select').selectOption('2025');
  await expect(page).toHaveURL(/tab=history&year=2025/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: franchise record book', async ({ page }) => {
  await installCspAttrProbe(page);
  await removeHtmx(page);
  await page.goto('modules.php?name=Records&tab=byfranchise');
  await expectNoScriptViolations(page);
  await page.locator('#record-book-team').selectOption('13');
  await expect(page).toHaveURL(/tab=byfranchise&teamid=13/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: player page', async ({ page }) => {
  await installCspAttrProbe(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('modules.php?name=Player&pa=showpage&pid=1');
  await expectNoScriptViolations(page);
  await page
    .locator('select.plr-nav__mobile-select')
    .selectOption('modules.php?name=Player&pa=showpage&pid=1&pageView=3');
  await expect(page).toHaveURL(/pid=1&pageView=3/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: projected draft order', async ({ page, request }) => {
  await installCspAttrProbe(page);
  await toggleDraftPickNotes(page, request);
  await expectNoScriptViolations(page);
});

test('no script-src violations: league control panel', async ({ page, request }) => {
  await installCspAttrProbe(page);
  await pressEnterInSimLength(page, request);
  await expectNoScriptViolations(page);
});

test('Go Back returns to the previous page without a boosted request', async ({ page }) => {
  await page.goto('modules.php?name=Team&op=team&teamID=1');
  // PlayerActionController::renderErrorWithGoBack, inside the boosted #site-content
  await page.goto('modules.php?name=Player&pa=rookieoption&pid=999999');
  const boosted: string[] = [];
  page.on('request', (request) => {
    if (request.headers()['hx-boosted'] === 'true') boosted.push(request.url());
  });
  await page.waitForFunction(() => 'htmx' in window);

  await page.getByRole('link', { name: 'Go Back', exact: true }).click();

  await expect(page).toHaveURL(/name=Team&op=team&teamID=1/);
  expect(boosted).toEqual([]);
});

test('history-back links carry no javascript: URL', async ({ page }) => {
  // Fail every image, so the card photo takes the hide-on-error path.
  await page.route('**/*', (route) =>
    route.request().resourceType() === 'image'
      ? route.fulfill({ status: 404, body: '' })
      : route.fallback(),
  );

  await page.goto('index.php');
  await expect(page.locator('a[href^="javascript:"]')).toHaveCount(0);

  await page.goto('modules.php?name=Player&pa=showpage&pid=1');
  await expect(page.locator('a[href^="javascript:"]')).toHaveCount(0);

  const photos = page.locator('img[data-ibl-hide-on-error]');
  await expect(photos.first()).toBeAttached();
  await expect
    .poll(() =>
      photos.evaluateAll((nodes) =>
        nodes
          .filter((node) => (node as HTMLImageElement).naturalWidth === 0)
          .map((node) => getComputedStyle(node).display)
          .join(','),
      ),
    )
    .toMatch(/^none(,none)*$/);
});

test('navigate refuses a javascript: value', async ({ page }) => {
  await page.goto('index.php');
  await page.waitForFunction(() => 'IBL_uiActions' in window);
  await page.evaluate(() => {
    const select = document.createElement('select');
    select.id = 'csp-hostile-select';
    select.setAttribute('data-ibl-change', 'navigate');
    select.add(new Option('', ''));
    select.add(new Option('x', 'javascript:window.__iblHit=1'));
    document.querySelector('#site-content')?.appendChild(select);
  });
  const url = page.url();

  await page.locator('#csp-hostile-select').selectOption({ index: 1 });
  // A javascript: navigation runs in a later task.
  await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 500)));

  expect(await page.evaluate(() => (window as MarkedWindow).__iblHit)).toBeUndefined();
  expect(page.url()).toBe(url);
});

test('no script-src violations: depth chart', async ({ page }) => {
  await installCspAttrProbe(page);
  await resetDepthChartTwice(page);
  await expectNoScriptViolations(page);
});

test('no script-src violations: player search', async ({ page }) => {
  await installCspAttrProbe(page);
  await resetPlayerSearchForm(page);
  await expectNoScriptViolations(page);
});

test('no script-src violations: voting', async ({ page, appState }) => {
  await installCspAttrProbe(page);
  await appState({ 'Current Season Phase': 'Regular Season' });
  await toggleVotingResults(page);
  await expectNoScriptViolations(page);
});

test('no script-src violations: block.php fa admin', async ({ page }) => {
  await installCspAttrProbe(page);
  await openAndCloseAssignModal(page);

  // The seeded state renders only the assign opener. Add a clear opener, so the
  // delegated listener opens and closes the second modal too. NEVER press Yes.
  await page.evaluate(() => {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = 'csp open clear';
    button.setAttribute('data-fa-admin-action', 'show-clear');
    document.body.prepend(button);
  });
  const modal = page.locator('#clearOffersModal');
  await page.getByRole('button', { name: 'csp open clear' }).click();
  await expect(modal).toHaveClass(/active/);
  await modal.getByRole('button', { name: 'No', exact: true }).click();
  await expect(modal).not.toHaveClass(/active/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: jsb export', async ({ page }) => {
  await installCspAttrProbe(page);
  await page.goto('index.php');
  await page.goto('scripts/jsbExport.php');
  await expectNoScriptViolations(page);
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page).toHaveURL(/index\.php/);
  await expectNoScriptViolations(page);
});

test('no script-src violations: debug output', async ({ page }) => {
  test.setTimeout(180_000);
  await installCspAttrProbe(page);
  await toggleDebugPanel(page, { 'content-security-policy': "script-src-attr 'none'" });
  await expectNoScriptViolations(page);
});

test('no script-src violations: draft class upload', async ({ page }) => {
  await installCspAttrProbe(page);
  await page.goto('uploadDraftClass.php');
  await expect(page.getByRole('heading', { name: 'Upload Draft Class' })).toBeVisible();
  await expectNoScriptViolations(page);
});
