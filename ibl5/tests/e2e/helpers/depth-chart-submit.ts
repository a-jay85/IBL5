import { expect } from '../fixtures/base';
import type { Locator, Page } from '@playwright/test';

// Submit and wait for the whole PRG round trip: POST, redirect, new document.
// waitForURL / toHaveURL alone cannot do this — the form's own URL already
// matches, so they pass against the pre-submit document and the late redirect
// then lands on top of whatever the test does next. The pre-submit `load` has
// already fired, so the next one can only come from where the submit leads.
export async function submitAndAwaitRedirect(page: Page, submitBtn: Locator): Promise<void> {
  await Promise.all([
    page.waitForEvent('load', { timeout: 15_000 }),
    submitBtn.click(),
  ]);
  // A non-redirecting failure (CSRF) stays on op=submit.
  await expect(page).toHaveURL(/modules\.php\?name=DepthChartEntry(?!.*op=submit)/);
}
