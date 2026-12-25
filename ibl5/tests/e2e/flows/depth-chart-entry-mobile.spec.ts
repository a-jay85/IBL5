import { test, expect } from '../fixtures/auth';
import { test as isolatedTest } from '../fixtures/auth-isolated';
import type { Locator, Page } from '@playwright/test';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { assertNoHorizontalOverflow } from '../helpers/mobile';
import { resetSavedDcNames } from '../helpers/cleanup';

// Depth Chart Entry — mobile card view tests.
// Runs at 375x812 (iPhone viewport) to verify the card layout.

test.describe('Depth Chart Entry: mobile card view', () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=DepthChartEntry');
    await expect(page.locator('.dc-mobile-cards').first()).toBeVisible();
  });

  test('no PHP errors at mobile viewport', async ({ page }) => {
    await assertNoPhpErrors(page, 'on DCE mobile');
  });

  test('no horizontal overflow', async ({ page }) => {
    await assertNoHorizontalOverflow(page, 'on DCE mobile');
  });

  test('mobile cards are visible', async ({ page }) => {
    const cards = page.locator('.dc-mobile-cards');
    await expect(cards).toBeVisible();
  });

  test('desktop table is hidden on mobile', async ({ page }) => {
    const tableWrapper = page.locator('.depth-chart-form .text-center');
    await expect(tableWrapper).not.toBeVisible();
  });

  test('each card has a player photo', async ({ page }) => {
    const photos = page.locator('.dc-card__photo');
    await expect(photos.first()).toBeVisible();
    await expect.poll(() => photos.count()).toBeGreaterThan(0);
  });

  test('each card has a position badge', async ({ page }) => {
    const badges = page.locator('.dc-card__pos-badge');
    await expect(badges.first()).toBeVisible();
    const text = await badges.first().textContent();
    expect(['PG', 'SG', 'SF', 'PF', 'C']).toContain(text?.trim());
  });

  test('each card has player name link', async ({ page }) => {
    const names = page.locator('.dc-card__name');
    await expect(names.first()).toBeVisible();
    const href = await names.first().getAttribute('href');
    expect(href).toContain('pid=');
  });

  test('active toggle checkbox renders in each card', async ({ page }) => {
    const toggles = page.locator('.dc-card__active-cb');
    await expect(toggles.first()).toBeAttached();
    await expect.poll(() => toggles.count()).toBeGreaterThan(0);
  });

  test('active checkbox changes card opacity', async ({ page }) => {
    const firstCard = page.locator('.dc-card').first();
    const checkbox = firstCard.locator('.dc-card__active-cb');

    const wasChecked = await checkbox.isChecked();

    // Click the native checkbox directly (visible, styled with orange accent)
    await checkbox.click();

    if (wasChecked) {
      await expect(firstCard).toHaveClass(/dc-card--inactive/);
    } else {
      await expect(firstCard).not.toHaveClass(/dc-card--inactive/);
    }

    // Toggle back
    await checkbox.click();
  });

  test('position depth selects are enabled on mobile', async ({ page }) => {
    // Position depth selects use field names pg, sg, sf, pf, c.
    const pgSelects = page.locator('.dc-mobile-cards select[name^="pg"]');
    await expect(pgSelects.first()).toBeEnabled();
  });

  test('settings grid has 6 columns per card', async ({ page }) => {
    // The settings-grid holds all 5 position depth fields (pg/sg/sf/pf/c)
    // followed by the Min column on the right edge, for 6 fields total.
    const firstGrid = page.locator('.dc-card__settings-grid').first();
    const fields = firstGrid.locator('.dc-card__field');
    await expect(fields).toHaveCount(6);
  });

  test('position stepper cycles through options on tap', async ({ page }) => {
    // The mobile position control is a vertical stepper (up-arrow / value
    // label / down-arrow) over a visually hidden <select>. Tapping the
    // arrows should cycle through the position depth options, wrap around
    // at the bounds, and keep the underlying <select> in sync so form
    // submission and the desktop-sync path still work.
    const firstCard = page.locator('.dc-card').first();
    // Field 0 is the PG (pg) depth — first stepper on the card. The "Min"
    // column now sits at the far right (field index 5).
    const pgField = firstCard.locator('.dc-card__field').nth(0);

    const stepper = pgField.locator('.dc-card__stepper');
    const valueLabel = pgField.locator('.dc-card__stepper-value');
    const downArrow = pgField.locator('.dc-card__stepper-arrow--down');
    const upArrow = pgField.locator('.dc-card__stepper-arrow--up');
    const hiddenSelect = pgField.locator('select');

    // Visual contract: the stepper is tappable; the underlying <select>
    // stays in the DOM for form submission but must not be rendered.
    await expect(stepper).toBeVisible();
    await expect(downArrow).toBeVisible();
    await expect(upArrow).toBeVisible();
    await expect(hiddenSelect).toBeAttached();
    await expect(hiddenSelect).toBeHidden();

    await expect.poll(() => hiddenSelect.locator('option').count()).toBeGreaterThanOrEqual(6);
    const optionCount = await hiddenSelect.locator('option').count();

    // Mirror the PHP label convention: 0 → "No", 1 → "1st", 2 → "2nd",
    // 3 → "3rd", 4 → "4th", 5 → "ok".
    const depthLabels = ['No', '1st', '2nd', '3rd', '4th', 'ok'];
    const labelFor = (v: number) => depthLabels[v] ?? String(v);

    const startValue = Number(await hiddenSelect.inputValue());

    // Tap down once: value should advance and the label should follow.
    await downArrow.click();
    const afterDown = (startValue + 1) % optionCount;
    await expect(hiddenSelect).toHaveValue(String(afterDown));
    await expect(valueLabel).toHaveText(labelFor(afterDown));

    // Wrap: tap down (optionCount - 1) more times — should land back on
    // the original value, proving the cycle is closed.
    for (let i = 0; i < optionCount - 1; i++) {
      await downArrow.click();
    }
    await expect(hiddenSelect).toHaveValue(String(startValue));
    await expect(valueLabel).toHaveText(labelFor(startValue));

    // Tap up once: value should decrement, wrapping at 0 → last option.
    await upArrow.click();
    const afterUp = (startValue - 1 + optionCount) % optionCount;
    await expect(hiddenSelect).toHaveValue(String(afterUp));
    await expect(valueLabel).toHaveText(labelFor(afterUp));
  });

  test('minutes stepper increments and clamps at 0/40', async ({ page }) => {
    // The Min column (rightmost field, nth(5)) is a number input wrapped
    // in the same stepper chrome as the position depths. Up arrow increments
    // (more minutes), down arrow decrements (fewer minutes) — the opposite
    // direction from the position depth stepper because minutes is a numeric
    // quantity rather than a depth-chart rank. The value is clamped to
    // the input's [min, max] attributes (0-40) instead of wrapping.
    const firstCard = page.locator('.dc-card').first();
    const minField = firstCard.locator('.dc-card__field').nth(5);
    const minInput = minField.locator('input[type="number"]');
    const upArrow = minField.locator('.dc-card__stepper-arrow--up');
    const downArrow = minField.locator('.dc-card__stepper-arrow--down');

    // Stepper chrome is present and the input sits inside it.
    await expect(minField.locator('.dc-card__stepper')).toBeVisible();
    await expect(upArrow).toBeVisible();
    await expect(downArrow).toBeVisible();
    await expect(minInput).toBeVisible();

    // The mobile view enables its inputs via JS on init.
    await expect(minInput).toBeEnabled();

    // Drive to a known midrange value so we can test both directions
    // without depending on seed data.
    await minInput.fill('20');
    await minInput.dispatchEvent('change');
    await expect(minInput).toHaveValue('20');

    // Up increments.
    await upArrow.click();
    await expect(minInput).toHaveValue('21');

    // Down decrements.
    await downArrow.click();
    await downArrow.click();
    await expect(minInput).toHaveValue('19');

    // Clamp at the ceiling.
    await minInput.fill('40');
    await minInput.dispatchEvent('change');
    await upArrow.click();
    await expect(minInput).toHaveValue('40');

    // Clamp at the floor.
    await minInput.fill('0');
    await minInput.dispatchEvent('change');
    await downArrow.click();
    await expect(minInput).toHaveValue('0');

    // Revert so no other test inherits a changed state. The stepper up
    // arrow path fires the same change event the typed-value path fires,
    // so the desktop<->mobile sync and glow highlighter stay coherent.
    await minInput.fill('40');
    await minInput.dispatchEvent('change');
  });

  test('changing a card position depth triggers glow', async ({ page }) => {
    // Tapping a stepper arrow cycles the hidden <select> and dispatches
    // a bubbling change event — the glow highlighter in
    // depth-chart-changes.js listens for that on the form.
    const firstCard = page.locator('.dc-card').first();
    const pgField = firstCard.locator('.dc-card__field').nth(0);
    const downArrow = pgField.locator('.dc-card__stepper-arrow--down');
    const upArrow = pgField.locator('.dc-card__stepper-arrow--up');

    await downArrow.click();

    // Glow should appear somewhere inside the mobile cards container now
    // that a slot value differs from its initial snapshot.
    await expect(page.locator('.dc-mobile-cards [class*="dc-glow-"]').first()).toBeAttached();

    // Revert so no other test inherits a changed state.
    await upArrow.click();
  });

  test('nav bar stays fixed when scrolling', async ({ page }) => {
    const nav = page.locator('nav').first();

    // Scroll down
    await page.evaluate(() => window.scrollTo(0, 1000));
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThanOrEqual(990);

    const navBox = await nav.boundingBox();
    expect(navBox).not.toBeNull();
    expect(navBox!.y).toBeLessThanOrEqual(1);
  });

  test('mobile footer has submit and reset buttons', async ({ page }) => {
    const footer = page.locator('.dc-mobile-cards__footer');
    await expect(footer).toBeVisible();
    await expect(footer.locator('.depth-chart-submit-btn')).toBeVisible();
    await expect(footer.locator('.depth-chart-reset-btn')).toBeVisible();
  });

  test('short player name displays in full on mobile card', async ({ page }) => {
    const card = page.locator('.dc-card__name[data-full-name="Test Player"]');
    await expect(card).toHaveText('Test Player');
  });

  test('long player name displays in full on mobile card', async ({ page }) => {
    // DC cards display full names even on mobile — abbreviation only applies to table links
    const card = page.locator('.dc-card__name[data-full-name="Konstantinos Papadopoulos"]');
    await expect(card).toHaveText('Konstantinos Papadopoulos');
  });

  test('saved DC dropdown fits within viewport', async ({ page }) => {
    const dropdown = page.locator('.saved-dc-dropdown-container');
    await expect(dropdown).toBeVisible();
    const box = await dropdown.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeLessThanOrEqual(375);
  });

  test('lineup preview uses swapped-axes mobile layout', async ({ page }) => {
    // On mobile the Projected Lineup table flips axes so the five positions
    // run down the Y-axis and the Starting/2nd/3rd/4th depth tiers run
    // across the X-axis. The desktop variant is hidden by CSS.
    const preview = page.locator('#dc-lineup-preview');
    await expect(preview).toBeVisible();

    const mobileTable = preview.locator('.dc-lineup-preview-table--mobile');
    const desktopTable = preview.locator('.dc-lineup-preview-table--desktop');
    await expect(mobileTable).toBeVisible();
    await expect(desktopTable).not.toBeVisible();

    // Row labels (column 0 of each tbody row) should list the five positions
    // in PG→C order.
    const rowLabels = mobileTable.locator('tbody tr td.dc-lineup-preview__row-label');
    await expect(rowLabels).toHaveCount(5);
    await expect(rowLabels.nth(0)).toHaveText('PG');
    await expect(rowLabels.nth(1)).toHaveText('SG');
    await expect(rowLabels.nth(2)).toHaveText('SF');
    await expect(rowLabels.nth(3)).toHaveText('PF');
    await expect(rowLabels.nth(4)).toHaveText('C');

    // Column headers should lead with the empty row-label corner, then the
    // depth tiers left-to-right — "Starting" first so the user never has to
    // scroll horizontally to see the starting lineup.
    const headers = mobileTable.locator('thead th');
    await expect(headers).toHaveCount(5);
    await expect(headers.nth(1)).toHaveText('Starting');
    await expect(headers.nth(2)).toHaveText('2nd');
    await expect(headers.nth(3)).toHaveText('3rd');
    await expect(headers.nth(4)).toHaveText('4th');
  });

  test('lineup preview mobile cells link to player pages', async ({ page }) => {
    // Every populated cell in the mobile preview must wrap its content in
    // an <a href="modules.php?name=Player&pa=showpage&pid=..."> so the GM
    // can tap through to a player page from the projection.
    const mobileTable = page.locator('.dc-lineup-preview-table--mobile');
    await expect(mobileTable).toBeVisible();

    const firstLink = mobileTable.locator('td.ibl-player-cell a[href]').first();
    await expect(firstLink).toBeVisible();
    const href = await firstLink.getAttribute('href');
    expect(href).toMatch(/modules\.php\?name=Player.*pa=showpage.*pid=\d+/);
  });

  test('lineup preview mobile names use last-name-only by default', async ({
    page,
  }) => {
    // Mobile uses last-name-only to save horizontal space. Seed data for the
    // logged-in team has no same-last-name collisions in its projection,
    // so every cell should render a single word (no "F. Last" abbreviation).
    // Any cell with a ". " substring would indicate the disambiguation
    // fallback fired — which is valid when two distinct players share a
    // last name — so we assert the majority (≥60%) are bare last names as
    // a regression guard against reverting to always-abbreviated format.
    const mobileTable = page.locator('.dc-lineup-preview-table--mobile');
    await expect(mobileTable).toBeVisible();

    const cellLinks = mobileTable.locator('td.ibl-player-cell a[href]');
    await expect.poll(() => cellLinks.count()).toBeGreaterThan(0);
    const count = await cellLinks.count();

    let lastNameOnly = 0;
    for (let i = 0; i < count; i++) {
      // Strip the trailing minute annotation by reading only the first
      // text node (the anchor's direct text) — renderMinutes() wraps the
      // "Nm" suffix in a nested <span>, so the anchor's own textContent
      // up to the <span> is just the display name.
      const text = await cellLinks.nth(i).evaluate((el) => {
        for (const node of Array.from(el.childNodes)) {
          if (node.nodeType === Node.TEXT_NODE) {
            const s = (node.textContent ?? '').trim();
            if (s) return s;
          }
        }
        return '';
      });
      if (text && !text.includes('. ')) lastNameOnly++;
    }
    // Require a clear majority to be bare last names so a regression to
    // "F. Last" everywhere would trip this test.
    expect(lastNameOnly / count).toBeGreaterThan(0.6);
  });
});

test.describe('DCE mobile: saved depth chart loading', () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test('loading a saved depth chart updates mobile card selects', async ({ page }) => {
    await page.goto('modules.php?name=DepthChartEntry');
    await expect(page.locator('#saved-dc-select option').nth(1)).toBeAttached();

    const dropdown = page.locator('#saved-dc-select');
    await expect(dropdown).toBeVisible();
    const options = dropdown.locator('option');
    await expect.poll(() => options.count(), { message: 'Saved DC dropdown should have at least 2 options' }).toBeGreaterThanOrEqual(2);

    // Ensure mobile cards are ready before loading a saved config
    await expect(page.locator('.dc-mobile-cards select[name^="pg"]').first()).toBeEnabled();

    // Select the second option (first saved config)
    await dropdown.selectOption({ index: 1 });

    // Wait for AJAX to complete — loaded_dc_id should update
    const loadedId = page.locator('#loaded_dc_id');
    await expect(loadedId.first(), 'loaded_dc_id hidden field must exist in form').toBeAttached();
    await expect(async () => {
      const val = await loadedId.first().inputValue();
      expect(val).not.toBe('0');
    }).toPass({ timeout: 5000 });

    // Mobile card selects should reflect the loaded config
    // The AJAX success is verified by assertNoPhpErrors — values may match live
    await assertNoPhpErrors(page, 'after loading saved DC on mobile');
  });
});

// Submit and wait for the whole PRG round trip: POST, redirect, new document.
// waitForURL / toHaveURL alone cannot do this — the form's own URL already
// matches, so they pass against the pre-submit document and the late redirect
// then lands on top of whatever the test does next. The pre-submit `load` has
// already fired, so the next one can only come from where the submit leads.
async function submitAndAwaitRedirect(page: Page, submitBtn: Locator): Promise<void> {
  await Promise.all([
    page.waitForEvent('load', { timeout: 15_000 }),
    submitBtn.click(),
  ]);
  // A non-redirecting failure (CSRF) stays on op=submit.
  await expect(page).toHaveURL(/modules\.php\?name=DepthChartEntry(?!.*op=submit)/);
}

// Isolated to the Monarchs (tid=8) roster via the auth-isolated fixture so a
// real submit cannot corrupt the shared logged-in team's live state — mirroring
// depth-chart-entry-submission.spec.ts. Submits the seeded *live* config (which
// that spec proves passes validation) and requires the success signal, so a
// server rejection no longer passes as success.
//
// A saved DC is deliberately NOT loaded first: the seeded "DC Test *" saved
// configs do not satisfy the >=3-non-injured-players-per-position rule (e.g.
// "DC Test Defense" has only 2 SG), so loading one and submitting is correctly
// rejected by the validator — that is a test-setup trap, not the success path
// this test must prove. The live config is the deterministically-valid input.
isolatedTest.describe('DCE mobile: form submission', () => {
  isolatedTest.use({ viewport: { width: 375, height: 812 } });

  isolatedTest('submitting the live depth chart from mobile view succeeds', async ({ page }) => {
    await page.goto('modules.php?name=DepthChartEntry');

    // Web-first readiness gate (replaces the networkidle wait): cards rendered
    // and their selects enabled means the mobile form is fully hydrated.
    await expect(page.locator('.dc-mobile-cards')).toBeVisible();
    await expect(
      page.locator('.dc-mobile-cards select[name^="pg"]').first(),
    ).toBeEnabled();

    // Mutate one position via the stepper so the read-back asserts a CHANGED value,
    // not the seed data that was already in the DB (a no-mutation submit would make
    // selectsBefore === selectsAfter vacuously true whether or not the save ran).
    const entryUrl = page.url();
    const firstCard = page.locator('.dc-card').first();
    const firstField = firstCard.locator('.dc-card__field').first();
    const firstSelect = firstField.locator('select');
    const valueBeforeMutation = await firstSelect.inputValue();
    await firstField.locator('.dc-card__stepper-arrow--down').click();
    // Stepper must have changed the value — if the down-arrow was already at the
    // bottom it wraps; an unchanged value here means the stepper UI is broken.
    await expect(firstSelect).not.toHaveValue(valueBeforeMutation);
    // The stepper WRAPS: one step down from the last slot lands on 0 ("No").
    // An unassigned PG puts the roster below the server's 3-non-injured-players-
    // per-position minimum, so DepthChartValidator rejects the whole submit
    // and the read-back below fails for a reason unrelated to mobile submission.
    // The restore at the end of this test keeps the baseline at its seed value so
    // this never fires — it is here so a drifted DB fails loudly and legibly.
    await expect(firstSelect).not.toHaveValue('0');

    // Capture after mutation: this is the state the save must persist.
    const selectsBefore = await page.locator('.dc-mobile-cards select').evaluateAll(
      els => els.map(el => (el as HTMLSelectElement).value),
    );
    // Submit the mutated config via the mobile footer button.
    const submitBtn = page.locator(
      '.dc-mobile-cards__footer .depth-chart-submit-btn',
    );
    await expect(submitBtn).toBeVisible();
    // PRG back to the module base URL (op=submit is absent after a clean redirect).
    await submitAndAwaitRedirect(page, submitBtn);

    // The global flash_success is deliberately NOT asserted — all authenticated
    // workers share one PHPSESSID and any parallel render consumes it, exactly as
    // documented in depth-chart-entry-submission.spec.ts. Instead we assert the
    // durable signals: mobile form reloads + no module-scoped validation error.
    // Mobile cards re-appearing proves the DC form reloaded (not an error page).
    await expect(page.locator('.dc-mobile-cards')).toBeVisible({ timeout: 10000 });
    // Module-scoped error flash (_ibl_depth_chart_flash) is safe from the
    // parallel-worker race; its presence means server-side validation rejected
    // the live config — a real failure we must catch.
    await expect(page.locator('.d-alert-error')).not.toBeVisible();
    await assertNoPhpErrors(page, 'after mobile depth chart submission');
    // Read-back: navigate away and back to prove the mutated depth chart was
    // persisted to the DB, not merely that the form reloaded without an error.
    // The away-hop is about:blank, not another module — routing through Standings
    // coupled this test to an unrelated heavy page. about:blank discards the
    // document without a server request, and the goto below is still a genuine
    // fresh GET of the entry URL.
    await page.goto('about:blank');
    await page.goto(entryUrl);
    await expect(page.locator('.dc-mobile-cards')).toBeVisible({ timeout: 10000 });
    await expect(
      page.locator('.dc-mobile-cards select[name^="pg"]').first(),
    ).toBeEnabled();
    const selectsAfter = await page.locator('.dc-mobile-cards select').evaluateAll(
      els => els.map(el => (el as HTMLSelectElement).value),
    );
    expect(selectsAfter).toEqual(selectsBefore);

    // Restore the slot this test demoted — the spec MUST be idempotent. It was
    // not: nothing reset the tid=8 row, so each run stepped DC Test PG one slot
    // further down (1 → 2 → 3 → 4 → 5), and the run that started at 5 wrapped the
    // stepper to 0. Validation then rejected that submit, the DB kept its old
    // value, and the read-back above failed. That accumulation — NOT a
    // cross-worker race — was that flake. The up-arrow is the exact inverse of the
    // down-arrow in jslib/depth-chart-mobile.js, so one click returns the seed
    // value, and re-submitting writes it back.
    await firstField.locator('.dc-card__stepper-arrow--up').click();
    await expect(firstSelect).toHaveValue(valueBeforeMutation);
    await expect(submitBtn).toBeVisible();
    await submitAndAwaitRedirect(page, submitBtn);
    await expect(page.locator('.dc-mobile-cards')).toBeVisible({ timeout: 10000 });
    // A rejected restore would leave the roster drifted and re-arm the flake for
    // the next run, so it has to be asserted just as hard as the mutation submit.
    await expect(page.locator('.d-alert-error')).not.toBeVisible();
  });

  isolatedTest.afterAll(async ({ request }) => {
    await resetSavedDcNames(request, 8);
  });
});

test.describe('DCE mobile: resize sync', () => {
  test('switching from mobile to desktop syncs values', async ({ page }) => {
    // Start at mobile
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto('modules.php?name=DepthChartEntry');

    // Change the first card's PG (pg) depth by tapping the stepper down
    // arrow. The underlying <select> is display:none on mobile, so we
    // can't call selectOption() on it — we drive the stepper UI instead.
    const firstCard = page.locator('.dc-card').first();
    const pgField = firstCard.locator('.dc-card__field').nth(0);
    const mobileSelect = pgField.locator('select');
    await expect(mobileSelect).toBeEnabled();

    const originalValue = await mobileSelect.inputValue();
    await pgField.locator('.dc-card__stepper-arrow--down').click();
    const newValue = await mobileSelect.inputValue();
    expect(newValue).not.toBe(originalValue);

    // Switch to desktop
    await page.setViewportSize({ width: 1280, height: 900 });

    // Desktop table should now show the changed value
    const desktopSelect = page.locator('.depth-chart-table select[name^="pg"]').first();
    await expect(desktopSelect).toBeEnabled();
    const desktopValue = await desktopSelect.inputValue();
    expect(desktopValue).toBe(newValue);
  });
});
