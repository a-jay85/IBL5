import { test, expect } from '../fixtures/base';
import { openMobileMenu, gotoWithRetry } from '../helpers/navigation';
import { publicStorageState } from '../helpers/public-storage-state';

test.use({ storageState: publicStorageState() });
test.use({ viewport: { width: 375, height: 812 } });

// Whole-token match: \bhidden\b would also match the overlay's lg:hidden.
const HIDDEN_CLASS = /(^|\s)hidden(\s|$)/;

// NOTE: Safari bfcache edge case (not testable here)
// On iOS Safari, using the browser back button restores the page from bfcache,
// which can silently drop element-level event listeners. This kills the
// hamburger button. The fix (navigation.js pageshow handler + cloneNode
// re-init) cannot be E2E-tested because Playwright runs Chromium, whose
// bfcache preserves JS heap state including listeners. To verify the fix,
// test manually on an iPhone: navigate away → Safari back button → tap
// hamburger. See the pageshow handler in navigation.js.

test.describe('Mobile nav interaction tests', () => {
  test.beforeEach(async ({ page }) => {
    await gotoWithRetry(page, 'index.php');
  });

  test('overlay closes menu', async ({ page }) => {
    await openMobileMenu(page);
    await expect(page.locator('#nav-mobile-menu')).toBeVisible();
    // Overlay is z-40, menu panel is z-50 on the right — click the exposed left side
    await page.locator('#nav-overlay').click({ position: { x: 20, y: 400 } });
    await expect(page.locator('#nav-mobile-menu')).not.toBeVisible();
  });

  test('escape key closes menu', async ({ page }) => {
    await openMobileMenu(page);
    await expect(page.locator('#nav-mobile-menu')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('#nav-mobile-menu')).not.toBeVisible();
  });

  test('reopening within the 300 ms overlay hide window keeps the overlay visible', async ({ page }) => {
    const overlay = page.locator('#nav-overlay');
    await openMobileMenu(page);
    await expect(page.locator('#nav-mobile-menu')).toBeVisible();
    await expect(overlay).toBeVisible();

    // Close then reopen in one synchronous task so the gap is 0 ms, not a
    // racy pair of Playwright clicks. The close arms the 300 ms hide timer;
    // the reopen must clear it.
    await page.evaluate(() => {
      const hamburger = document.getElementById('nav-hamburger')!;
      hamburger.click(); // close
      hamburger.click(); // reopen
    });

    // Wait past the original 300 ms hide deadline, then assert the stale
    // timer never fired.
    // eslint-disable-next-line playwright/no-wait-for-timeout -- must outlast the 300 ms overlayHideTimer to prove it was cleared
    await page.waitForTimeout(500);
    // Match `hidden` as a whole class token; `\b` would also match the
    // overlay's permanent `lg:hidden` class.
    await expect(overlay).not.toHaveClass(/(^|\s)hidden(\s|$)/);
    await expect(overlay).toBeVisible();
    await expect(page.locator('#nav-hamburger')).toHaveAttribute('aria-expanded', 'true');
  });

  test('exclusive dropdowns — opening one closes the other', async ({ page }) => {
    await openMobileMenu(page);

    // Open "Season" dropdown and verify "Standings" link is visible
    await page.getByRole('button', { name: /season/i }).click();
    await expect(page.locator('#nav-mobile-menu').getByText('Standings').first()).toBeVisible();

    // Open "Stats" dropdown — "Standings" should no longer be visible
    await page.getByRole('button', { name: /stats/i }).click();
    await expect(page.locator('#nav-mobile-menu').getByText('Standings').first()).not.toBeVisible();
  });

  test('body scroll lock when menu is open', async ({ page }) => {
    await openMobileMenu(page);
    const overflow = await page.evaluate(() => getComputedStyle(document.body).overflow);
    expect(overflow).toBe('hidden');
  });

  test('hamburger bars animate to X on open and reset on close', async ({ page }) => {
    await openMobileMenu(page);
    await expect(page.locator('#hamburger-top')).not.toHaveCSS('transform', 'none');
    await expect(page.locator('#hamburger-bottom')).not.toHaveCSS('transform', 'none');
    await expect(page.locator('#hamburger-middle')).toHaveCSS('opacity', '0');
    await expect(page.locator('#nav-overlay')).toHaveCSS('opacity', '1');

    await page.keyboard.press('Escape');
    await expect(page.locator('#hamburger-top')).toHaveCSS('transform', 'none');
    await expect(page.locator('#hamburger-middle')).toHaveCSS('opacity', '1');
    await expect(page.locator('#nav-overlay')).toHaveClass(HIDDEN_CLASS);
  });

  test('menu state is class-driven and leaves no inline styles', async ({ page }) => {
    await openMobileMenu(page);
    await expect(page.locator('body')).toHaveClass(/\bmenu-open\b/);
    await expect(page.locator('#nav-overlay')).toHaveClass(/nav-overlay--visible/);

    await page.keyboard.press('Escape');
    await expect(page.locator('#nav-overlay')).toHaveClass(HIDDEN_CLASS);
    const state = await page.evaluate(() => ({
      bodyInlineOverflow: document.body.style.overflow,
      bodyMenuOpen: document.body.classList.contains('menu-open'),
      bodyOverflow: getComputedStyle(document.body).overflow,
      overlayInlineOpacity: (document.getElementById('nav-overlay') as HTMLElement).style.opacity,
      barsWithStyle: ['hamburger-top', 'hamburger-middle', 'hamburger-bottom'].filter((id) =>
        document.getElementById(id)?.hasAttribute('style'),
      ),
    }));
    expect(state.bodyInlineOverflow).toBe('');
    expect(state.bodyMenuOpen).toBe(false);
    expect(state.bodyOverflow).not.toBe('hidden');
    expect(state.overlayInlineOpacity).toBe('');
    expect(state.barsWithStyle).toEqual([]);
  });

  test('reopening inside the close fade keeps the overlay visible', async ({ page }) => {
    // Fake clock (scoped to this test) so the 300ms close-fade timer fires on demand.
    await page.clock.install();
    await openMobileMenu(page);
    await page.keyboard.press('Escape');
    // Programmatic click so the fading overlay cannot intercept it.
    await page.evaluate(() => (document.getElementById('nav-hamburger') as HTMLElement).click());
    // Run past the close-fade timer; a stale timer must not re-hide the overlay.
    await page.clock.runFor(450);
    await expect(page.locator('#nav-overlay')).not.toHaveClass(HIDDEN_CLASS);
    await expect(page.locator('#nav-overlay')).toHaveCSS('opacity', '1');
  });

  test('closing inside the open stagger window leaves no stagger class', async ({ page }) => {
    // Fake clock so the 50ms stagger timer fires only after the close.
    await page.clock.install();
    await openMobileMenu(page);
    await page.keyboard.press('Escape');
    await page.clock.runFor(100);
    await expect(page.locator('#nav-mobile-menu')).not.toHaveClass(/\bmobile-menu-open\b/);
  });

  test('mobile menu scroller uses the standard thin scrollbar width', async ({ page }) => {
    await openMobileMenu(page);
    const scroller = page.locator('#nav-mobile-menu .mobile-menu-scroll');
    // thin comes from the base rule. auto means the @supports-not fallback
    // applied in an engine that supports scrollbar-color.
    await expect(scroller).toHaveCSS('scrollbar-width', 'thin');
  });

  test('mobile menu scroller sets the orange standard scrollbar color', async ({ page }) => {
    await openMobileMenu(page);
    const scroller = page.locator('#nav-mobile-menu .mobile-menu-scroll');
    await expect(scroller).toHaveCSS(
      'scrollbar-color',
      'rgba(249, 115, 22, 0.4) rgba(255, 255, 255, 0.05)',
    );
  });

  test('mobile menu scroller never scrolls sideways', async ({ page }) => {
    await openMobileMenu(page);
    const scroller = page.locator('#nav-mobile-menu .mobile-menu-scroll');
    // Without this the section slide-in shows a horizontal scrollbar.
    await expect(scroller).toHaveCSS('overflow-x', 'hidden');
    await expect(scroller).toHaveCSS('overflow-y', 'auto');
  });

  test('league switcher present in mobile menu', async ({ page }) => {
    await openMobileMenu(page);
    await page.getByRole('button', { name: /season/i }).click();
    await expect(page.locator('#mobile-league-select')).toBeAttached();
  });

  test('aria-expanded toggles on hamburger', async ({ page }) => {
    const hamburger = page.locator('#nav-hamburger');
    await expect(hamburger).toHaveAttribute('aria-expanded', 'false');
    await hamburger.click();
    await expect(hamburger).toHaveAttribute('aria-expanded', 'true');
  });

  test('nav link navigates to correct page', async ({ page }) => {
    await openMobileMenu(page);
    await page.getByRole('button', { name: /season/i }).click();
    const standingsLink = page.locator('#nav-mobile-menu').getByRole('link', { name: 'Standings' });
    const href = await standingsLink.getAttribute('href');
    expect(href).toBeTruthy();
    await gotoWithRetry(page, href!);
    await expect(page.locator('.ibl-data-table').first()).toBeVisible();
  });
});
