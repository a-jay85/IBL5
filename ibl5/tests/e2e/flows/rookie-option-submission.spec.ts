import { test, expect } from '../fixtures/auth';
import { getContractState, resetRookieOption } from '../helpers/cleanup';
import { setWaivedContractPlayer } from '../helpers/test-state';

/**
 * Rookie option submit: presses the real "Exercise Rookie Option" button and reads
 * the saved rows back. Runs as the default logged-in E2E GM (Metros, teamid=1).
 *
 * pid=200000032 is on the Metros; pid=200000034 is the same fixture on the
 * Monarchs. Both have salary_yr3=500 in round 1, so the option value is 1000 and
 * it is written to salary_yr4.
 *
 * Listed in the mutators project: pid=200000032 is also read by
 * player-subpages.spec.ts and free-agency.spec.ts.
 */

test.describe.configure({ mode: 'serial' });

const OWN_PID = 200000032;
const RIVAL_PID = 200000034;
const OPTION_VALUE = 1000;
const OPTION_URL = `modules.php?name=Player&pa=rookieoption&pid=${OWN_PID}`;
const CONTRACTS_URL = 'modules.php?name=Team&op=team&teamid=1&display=contracts';

test.beforeEach(async ({ appState, page }) => {
  await appState({
    'Current Season Phase': 'Free Agency',
    'Current Season Ending Year': '2026',
  });
  await page.goto(OPTION_URL);
});

test.afterEach(async ({ request }) => {
  await setWaivedContractPlayer(request, OWN_PID, false);
  await resetRookieOption(request, OWN_PID);
  await resetRookieOption(request, RIVAL_PID);
});

test('rookie option refuses an eligible player on another team', async ({
  page,
  request,
}) => {
  const form = page.locator('form[name="RookieExtend"]');
  await form
    .locator('input[name="playerID"]')
    .evaluate((el, pid) => {
      (el as HTMLInputElement).value = pid;
    }, String(RIVAL_PID));
  await form.locator('button[type="submit"]').click();
  await page.waitForURL(/[?&](error|result)=/);

  expect(new URL(page.url()).searchParams.get('error')).toBe(
    'You can only exercise options for your own team.',
  );
  const state = await getContractState(request, RIVAL_PID);
  expect(state.salary_yr4).toBe(0);
  expect(state.stories).toBe(0);
});

test('rookie option stores the server value when the amount is tampered', async ({
  page,
  request,
}) => {
  const form = page.locator('form[name="RookieExtend"]');
  await form.evaluate((el) => {
    el.querySelectorAll('input[name="rookieOptionValue"]').forEach((input) => input.remove());
    const forged = document.createElement('input');
    forged.type = 'hidden';
    forged.name = 'rookieOptionValue';
    forged.value = '999';
    el.appendChild(forged);
  });
  await form.locator('button[type="submit"]').click();
  await page.waitForURL(/[?&](error|result)=/);

  // CI has no mail server, so the controller reports email_failed after a
  // successful save. Both results mean the option was exercised.
  expect(['rookie_option_success', 'email_failed']).toContain(
    new URL(page.url()).searchParams.get('result'),
  );
  const state = await getContractState(request, OWN_PID);
  expect(state.salary_yr4).toBe(OPTION_VALUE);
});

test('rookie option page shows the server option value', async ({ page }) => {
  await expect(page.getByText(`Rookie Option Value: ${OPTION_VALUE}`)).toBeVisible();
});

test('rookie option page refuses a waived player', async ({ page, request }) => {
  expect((await setWaivedContractPlayer(request, OWN_PID, true)).changed).toBe(1);
  await page.goto(OPTION_URL);

  await expect(page.getByText(/on waivers/)).toBeVisible();
  await expect(page.locator('form[name="RookieExtend"]')).toHaveCount(0);
});

test('rookie option submit refuses a player waived after the page loaded', async ({
  page,
  request,
}) => {
  const form = page.locator('form[name="RookieExtend"]');
  await expect(form).toBeVisible();

  expect((await setWaivedContractPlayer(request, OWN_PID, true)).changed).toBe(1);
  await form.locator('button[type="submit"]').click();
  await page.waitForURL(/[?&](error|result)=/);

  expect(new URL(page.url()).searchParams.get('error')).toContain('on waivers');
  const state = await getContractState(request, OWN_PID);
  expect(state.salary_yr4).toBe(0);
  expect(state.stories).toBe(0);
});

test('team contracts table hides the rookie option link for a waived player', async ({
  page,
  request,
}) => {
  const optionLink = page.locator(`a[href*="pa=rookieoption"][href*="pid=${OWN_PID}"]`);
  await page.goto(CONTRACTS_URL);
  await expect(optionLink).toHaveCount(1);

  expect((await setWaivedContractPlayer(request, OWN_PID, true)).changed).toBe(1);
  await page.reload();

  await expect(optionLink).toHaveCount(0);
  await expect(
    page.locator(`a[href*="pa=showpage"][href*="pid=${OWN_PID}"]`).first(),
  ).toBeAttached();
});
