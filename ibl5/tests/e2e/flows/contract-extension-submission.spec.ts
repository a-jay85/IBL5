import { test, expect } from '../fixtures/auth';
import { test as isolatedTest, expect as isolatedExpect } from '../fixtures/auth-isolated';
import { test as publicTest, expect as publicExpect } from '../fixtures/public';
import { getContractState, resetExtension } from '../helpers/cleanup';
import { submitFormAndAssertEffect } from '../helpers/submit-form';
import { setWaivedContractPlayer } from '../helpers/test-state';

/**
 * Contract Extension submission flow — exercises the actual POST to
 * modules/Player/extension.php instead of the read-only render checks in
 * contract-extension.spec.ts.
 *
 * Serial mode: the happy path writes pid=30's contract row and the Metros
 * extension flags, and a rejected offer claims this sim's flag. afterEach resets
 * both so every test starts from the seed and the negotiate form renders.
 */

test.describe.configure({ mode: 'serial' });

const EXTENSION_PID = 30;
const METROS_TEAM_NAME = 'Metros';
const MONARCHS_ELIGIBLE_PID = 111; // 'DC Utility B' (tid=8) — expiring deal in ci-seed
const NEGOTIATE_URL = `modules.php?name=Player&pa=negotiate&pid=${EXTENSION_PID}`;
const EXTENSION_ENDPOINT = '/ibl5/modules/Player/extension.php';
const CONTRACTS_URL = 'modules.php?name=Team&op=team&teamid=1&display=contracts';

test.afterEach(async ({ request }) => {
  await setWaivedContractPlayer(request, EXTENSION_PID, false);
  await resetExtension(request, EXTENSION_PID);
});

interface ExtensionFormFields {
  csrf: string;
  maxyr1: string;
  offerYear1: string;
  offerYear2: string;
  offerYear3: string;
  offerYear4: string;
  offerYear5: string;
}

/**
 * Pull every hidden + numeric field from the rendered Extension Offer form
 * so we can replay the user's submission via APIRequestContext.post.
 *
 * The form only renders when the logged-in user owns pid=30's team
 * (Metros). In CI that's the seeded admin; local dev typically logs in as
 * a different GM and would see "Sorry, X is not on your team." instead.
 * Returns null in that case so the caller can skip the test.
 */
async function readExtensionForm(
  page: import('@playwright/test').Page,
): Promise<ExtensionFormFields | null> {
  const form = page.locator('form[name="ExtensionOffer"]');
  if (!(await form.isVisible().catch(() => false))) { // e2e-hygiene-allow: helper returns null sentinel — callers now hard-assert with expect().not.toBeNull()
    return null;
  }

  return {
    csrf:
      (await form.locator('input[name="_csrf_token"]').getAttribute('value')) ??
      '',
    maxyr1:
      (await form.locator('input[name="maxyr1"]').getAttribute('value')) ?? '0',
    offerYear1:
      (await form.locator('input[name="offerYear1"]').getAttribute('value')) ??
      '0',
    offerYear2:
      (await form.locator('input[name="offerYear2"]').getAttribute('value')) ??
      '0',
    offerYear3:
      (await form.locator('input[name="offerYear3"]').getAttribute('value')) ??
      '0',
    offerYear4:
      (await form.locator('input[name="offerYear4"]').getAttribute('value')) ??
      '0',
    offerYear5:
      (await form.locator('input[name="offerYear5"]').getAttribute('value')) ??
      '0',
  };
}

function buildFormBody(
  fields: ExtensionFormFields,
  overrides: Partial<Record<string, string>> = {},
): Record<string, string> {
  const body: Record<string, string> = {
    _csrf_token: fields.csrf,
    teamName: METROS_TEAM_NAME,
    playerID: String(EXTENSION_PID),
    playerName: 'Extension Vet',
    maxyr1: fields.maxyr1,
    offerYear1: fields.offerYear1,
    offerYear2: fields.offerYear2,
    offerYear3: fields.offerYear3,
    offerYear4: fields.offerYear4,
    offerYear5: fields.offerYear5,
  };
  for (const [key, value] of Object.entries(overrides)) {
    if (value === undefined) {
      delete body[key];
    } else {
      body[key] = value;
    }
  }
  return body;
}

/**
 * The demand amounts the negotiate page shows the GM under "Player Demands:",
 * one `<div class="offer-salary-cell__value">` per demanded year
 * (NegotiationOfferView::buildDemandDisplay).
 */
async function readShownDemands(
  page: import('@playwright/test').Page,
): Promise<string[]> {
  const cells = page.locator('.offer-salary-cell__value');
  await expect(cells.first()).toBeVisible();
  return (await cells.allTextContents()).map((text) => text.trim());
}

/** Offer years 1-5 equal to the shown demands; years with no demand are 0. */
function offerFromDemands(demands: string[]): Record<string, string> {
  return Object.fromEntries(
    [0, 1, 2, 3, 4].map((i) => [`offerYear${i + 1}`, demands[i] ?? '0']),
  );
}

/** Type an offer into the rendered form and press "Offer Extension". */
async function submitOffer(
  page: import('@playwright/test').Page,
  offer: Record<string, string>,
): Promise<URL> {
  const form = page.locator('form[name="ExtensionOffer"]');
  for (const [name, value] of Object.entries(offer)) {
    await form.locator(`input[name="${name}"]`).fill(value);
  }
  await form.getByRole('button', { name: 'Offer Extension' }).click();
  await page.waitForURL(/[?&]result=extension_/);
  return new URL(page.url());
}

// ---------------------------------------------------------------------------
// Block 1 — happy path: matching the demands should produce
// extension_accepted or extension_rejected (both are valid simulation outcomes).
// ---------------------------------------------------------------------------

test.describe('Contract Extension submission: happy path', () => {
  test('valid offer redirects to Team contracts with extension result', async ({
    appState,
    page,
    request,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await page.goto(NEGOTIATE_URL);

    const fields = await readExtensionForm(page);
    // e2e-hygiene-allow: team ownership is user-specific; IBL_TEST_USER may not own Metros in all CI environments
    test.skip(fields === null, 'IBL_TEST_USER does not own Metros — extension form not rendered');
    if (fields === null) return;

    const offer = offerFromDemands(await readShownDemands(page));
    let location = '';

    await submitFormAndAssertEffect(page, {
      submit: async () => {
        // page.request carries the appState phase cookie; the server refuses
        // a submit during free agency (the seed's stored phase).
        const response = await page.request.post(EXTENSION_ENDPOINT, {
          form: buildFormBody(fields!, offer),
          maxRedirects: 0,
        });
        expect([301, 302, 303]).toContain(response.status());
        location = response.headers()['location'] ?? '';
        expect(location).toMatch(
          /^\/ibl5\/modules\.php\?name=Team&op=team&teamid=\d+&display=contracts&result=extension_(accepted|rejected)&msg=[^&]+$/,
        );
      },
      readBack: async () => {
        await page.goto(location.replace('/ibl5/', ''));
        // e2e-hygiene-allow: simulation outcome is non-deterministic; cannot be forced via appState
        if (location.includes('extension_accepted')) {
          await expect(page.locator('.d-alert-success')).toBeVisible();
        } else {
          // extension_rejected: info banner expected
          await expect(page.locator('.d-alert-info')).toBeVisible();
        }
      },
    });

    // salary_yr1 keeps the current season's pay, so offer years 1-3 are saved
    // to salary_yr2-4 (ExtensionRepository::updatePlayerContract).
    const state = await getContractState(request, EXTENSION_PID);
    expect(state.salary_yr2).toBe(Number(offer.offerYear1));
    expect(state.salary_yr3).toBe(Number(offer.offerYear2));
    expect(state.salary_yr4).toBe(Number(offer.offerYear3));
    expect(state.used_extension_this_season).toBe(1);
  });
});

// ---------------------------------------------------------------------------
// Server-side checks, pressed through the real form as the default Metros GM.
// ---------------------------------------------------------------------------

test.describe('Contract Extension submission: server-side checks', () => {
  test.beforeEach(async ({ appState, page }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await page.goto(NEGOTIATE_URL);
  });

  test('extension refuses another team player and writes nothing', async ({
    page,
    request,
  }) => {
    const offer = offerFromDemands(await readShownDemands(page));
    const before = await getContractState(request, MONARCHS_ELIGIBLE_PID);

    await page
      .locator('form[name="ExtensionOffer"] input[name="playerID"]')
      .evaluate((el, pid) => {
        (el as HTMLInputElement).value = pid;
      }, String(MONARCHS_ELIGIBLE_PID));
    const url = await submitOffer(page, offer);

    expect(url.searchParams.get('result')).toBe('extension_error');
    // CommonValidator::validatePlayerOwnership's failure text for pid=111.
    expect(url.searchParams.get('msg')).toBe(
      'Sorry, SF DC Utility B is not on your team.',
    );
    expect(await getContractState(request, MONARCHS_ELIGIBLE_PID)).toEqual(before);
    const metros = await getContractState(request, EXTENSION_PID);
    expect(metros.used_extension_this_chunk).toBe(0);
    expect(metros.used_extension_this_season).toBe(0);
  });

  test('extension ignores injected low demands', async ({ page, request }) => {
    const demands = await readShownDemands(page);
    const half = String(Math.floor(Number(demands[0]) / 2));

    await page.locator('form[name="ExtensionOffer"]').evaluate((el) => {
      for (const name of ['demandsTotal', 'demandsYears']) {
        const forged = document.createElement('input');
        forged.type = 'hidden';
        forged.name = name;
        forged.value = '3';
        el.appendChild(forged);
      }
    });
    const url = await submitOffer(page, {
      offerYear1: half,
      offerYear2: half,
      offerYear3: half,
      offerYear4: '',
      offerYear5: '',
    });

    // Rejected (not refused): the offer passed validation and was weighed against
    // the server's demands. With the injected demands it would be accepted.
    expect(url.searchParams.get('result')).toBe('extension_rejected');
    const state = await getContractState(request, EXTENSION_PID);
    expect(state.salary_yr3).toBe(0);
    expect(state.salary_yr4).toBe(0);
    expect(state.salary_yr5).toBe(0);
    expect(state.used_extension_this_season).toBe(0);
  });
});

// ---------------------------------------------------------------------------
// A player waived off the roster keeps his teamid, so every surface must refuse
// him by ordinal.
// ---------------------------------------------------------------------------

test.describe('Contract Extension submission: waived player', () => {
  test.beforeEach(async ({ appState }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
  });

  test('negotiate page refuses a waived player', async ({ page, request }) => {
    expect((await setWaivedContractPlayer(request, EXTENSION_PID, true)).changed).toBe(1);
    await page.goto(NEGOTIATE_URL);

    await expect(page.getByText(/on waivers/)).toBeVisible();
    await expect(page.locator('form[name="ExtensionOffer"]')).toHaveCount(0);
  });

  test('extension submit refuses a player waived after the page loaded', async ({
    page,
    request,
  }) => {
    await page.goto(NEGOTIATE_URL);
    expect(await readExtensionForm(page)).not.toBeNull();
    const offer = offerFromDemands(await readShownDemands(page));
    const before = await getContractState(request, EXTENSION_PID);

    expect((await setWaivedContractPlayer(request, EXTENSION_PID, true)).changed).toBe(1);
    const url = await submitOffer(page, offer);

    expect(url.searchParams.get('result')).toBe('extension_error');
    expect(url.searchParams.get('msg')).toContain('on waivers');
    expect(await getContractState(request, EXTENSION_PID)).toEqual(before);

    // The refusal did not spend the team's try, so the form is offered again.
    expect((await setWaivedContractPlayer(request, EXTENSION_PID, false)).changed).toBe(1);
    await page.goto(NEGOTIATE_URL);
    await expect(page.locator('form[name="ExtensionOffer"]')).toBeVisible();
  });

  test('team contracts table hides the extension link for a waived player', async ({
    page,
    request,
  }) => {
    const extensionLink = page.locator(`a[href*="pa=negotiate"][href$="pid=${EXTENSION_PID}"]`);
    await page.goto(CONTRACTS_URL);
    await expect(extensionLink).toHaveCount(1);

    expect((await setWaivedContractPlayer(request, EXTENSION_PID, true)).changed).toBe(1);
    await page.reload();

    await expect(extensionLink).toHaveCount(0);
    await expect(
      page.locator(`a[href*="pa=showpage"][href$="pid=${EXTENSION_PID}"]`).first(),
    ).toBeAttached();
  });
});

// ---------------------------------------------------------------------------
// Block 2 — bad CSRF token: HtmxHelper::redirect('/ibl5/index.php')
// ---------------------------------------------------------------------------

test.describe('Contract Extension submission: bad CSRF', () => {
  test('POST without _csrf_token redirects to /ibl5/index.php', async ({
    appState,
    page,
    request,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await page.goto(NEGOTIATE_URL);

    const fields = await readExtensionForm(page);
    // e2e-hygiene-allow: team ownership is user-specific; IBL_TEST_USER may not own Metros in all CI environments
    test.skip(fields === null, 'IBL_TEST_USER does not own Metros — extension form not rendered');
    if (fields === null) return;
    const body = buildFormBody(fields, { _csrf_token: undefined });
    const response = await request.post(EXTENSION_ENDPOINT, {
      form: body,
      maxRedirects: 0,
    });

    expect([301, 302, 303]).toContain(response.status());
    expect(response.headers()['location']).toBe('/ibl5/index.php');
  });
});

// ---------------------------------------------------------------------------
// Block 3 — bogus teamName: with the D-10 ownership gate, a POST whose teamName
// differs from the session team is refused at the ownership check (which runs
// before the team-not-found lookup), so the redirect now carries the distinct
// extension_forbidden signal rather than the bare /ibl5/index.php bounce.
// ---------------------------------------------------------------------------

test.describe('Contract Extension submission: bogus teamName', () => {
  test('POST with a non-owned teamName is refused with extension_forbidden', async ({
    appState,
    page,
    request,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await page.goto(NEGOTIATE_URL);

    const fields = await readExtensionForm(page);
    // e2e-hygiene-allow: team ownership is user-specific; IBL_TEST_USER may not own Metros in all CI environments
    test.skip(fields === null, 'IBL_TEST_USER does not own Metros — extension form not rendered');
    if (fields === null) return;
    const body = buildFormBody(fields, { teamName: 'NonExistentTeam' });
    const response = await request.post(EXTENSION_ENDPOINT, {
      form: body,
      maxRedirects: 0,
    });

    expect([301, 302, 303]).toContain(response.status());
    expect(response.headers()['location']).toBe(
      '/ibl5/index.php?result=extension_forbidden',
    );
  });
});

// ---------------------------------------------------------------------------
// Block 4 — zero offer: processor rejects, redirect carries
// result=extension_error and a non-empty msg.
// ---------------------------------------------------------------------------

test.describe('Contract Extension submission: zero offer', () => {
  test('all-zero offer redirects with extension_error', async ({
    appState,
    page,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await page.goto(NEGOTIATE_URL);

    const fields = await readExtensionForm(page);
    // e2e-hygiene-allow: team ownership is user-specific; IBL_TEST_USER may not own Metros in all CI environments
    test.skip(fields === null, 'IBL_TEST_USER does not own Metros — extension form not rendered');
    if (fields === null) return;
    const body = buildFormBody(fields, {
      offerYear1: '0',
      offerYear2: '0',
      offerYear3: '0',
      offerYear4: '0',
      offerYear5: '0',
    });
    const response = await page.request.post(EXTENSION_ENDPOINT, {
      form: body,
      maxRedirects: 0,
    });

    expect([301, 302, 303]).toContain(response.status());
    const location = response.headers()['location'] ?? '';
    expect(location).toMatch(
      /^\/ibl5\/modules\.php\?name=Team&op=team&teamid=\d+&display=contracts&result=extension_error&msg=[^&]+$/,
    );
  });
});

// ---------------------------------------------------------------------------
// Block 5 — D-10 IDOR ownership gate (deterministic in CI).
//
// Uses the auth-isolated fixture so the session team is Monarchs (tid=8) via the
// `_test_team` cookie, independent of the un-seeded `gm_username`. A Monarchs
// bench player (pid=111) is made extension-eligible in ci-seed.sql so its
// ExtensionOffer form renders and we can mint a valid `extension` CSRF token.
// We then replay that token against a real victim team the session does NOT own
// (Stars, tid=2). The ownership check runs BEFORE processExtension(), so no
// victim contract or extension flag is ever touched — the distinct
// `extension_forbidden` signal proves the ownership gate fired (not the generic
// not-found bounce). The negative "no victim write" is pinned at unit level in
// DepthChartSubmissionHandlerOwnershipTest / ExtensionRepository tests.
// ---------------------------------------------------------------------------

const VICTIM_TEAM_NAME = 'Stars'; // tid=2 — a real team the Monarchs session does not own
const VICTIM_PID = 4; // 'Stars Guard' (ci-seed.sql)

isolatedTest.describe('Contract Extension submission: IDOR ownership gate', () => {
  isolatedTest('Monarchs session POSTing another team is refused', async ({
    appState,
    page,
  }) => {
    await appState({
      'Current Season Phase': 'Regular Season',
      'Current Season Ending Year': '2026',
    });
    await page.goto(`modules.php?name=Player&pa=negotiate&pid=${MONARCHS_ELIGIBLE_PID}`);

    const form = page.locator('form[name="ExtensionOffer"]');
    await isolatedExpect(
      form,
      'Monarchs eligible player (pid=111) must render the extension form so we can mint a valid token',
    ).toBeVisible({ timeout: 15000 });
    const csrf =
      (await form.locator('input[name="_csrf_token"]').getAttribute('value')) ??
      '';
    isolatedExpect(csrf).toMatch(/^[a-f0-9]{64}$/);

    // Use page.request so the POST shares the browser context's cookies — the
    // auth-isolated `_test_team=Monarchs` override is set on the page context,
    // not the standalone `request` fixture, and the CSRF token is bound to the
    // page's server session (PHPSESSID).
    const response = await page.request.post(EXTENSION_ENDPOINT, {
      form: {
        _csrf_token: csrf,
        teamName: VICTIM_TEAM_NAME,
        playerID: String(VICTIM_PID),
        playerName: 'Stars Guard',
        maxyr1: '1000',
        offerYear1: '1000',
        offerYear2: '1000',
        offerYear3: '1000',
        offerYear4: '0',
        offerYear5: '0',
      },
      maxRedirects: 0,
    });

    isolatedExpect([301, 302, 303]).toContain(response.status());
    isolatedExpect(response.headers()['location']).toBe(
      '/ibl5/index.php?result=extension_forbidden',
    );
  });
});

// ---------------------------------------------------------------------------
// Block 6 — D-10 unauthenticated POST is refused.
//
// The `public` fixture sets `_no_auto_login` so DevAutoLogin does not promote
// the request to an admin session. With no valid `extension` token in a public
// session the CSRF gate bounces to /ibl5/index.php (the auth gate would too) —
// either way the request never reaches processExtension(), so no contract or
// flag is written.
// ---------------------------------------------------------------------------

publicTest.describe('Contract Extension submission: unauthenticated', () => {
  publicTest('unauthenticated POST to extension.php is refused', async ({
    request,
  }) => {
    const response = await request.post(EXTENSION_ENDPOINT, {
      form: {
        teamName: VICTIM_TEAM_NAME,
        playerID: String(VICTIM_PID),
        playerName: 'Stars Guard',
        offerYear1: '1000',
      },
      maxRedirects: 0,
    });

    publicExpect([301, 302, 303]).toContain(response.status());
    publicExpect(response.headers()['location']).toBe('/ibl5/index.php');
  });
});

