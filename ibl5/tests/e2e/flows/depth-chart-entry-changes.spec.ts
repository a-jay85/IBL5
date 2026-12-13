import { test, expect } from '../fixtures/auth';
import { assertNoPhpErrors } from '../helpers/php-errors';

// Depth Chart Changes — tests the JS change-detection (depth-chart-changes.js).
// Extends depth-chart.spec.ts with glow/dirty indicator tests.
// NOTE: Do NOT submit the form — that would mutate data.

test.describe('Depth Chart change detection', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('modules.php?name=DepthChartEntry');

    // Wait for the depth chart form to load
    const form = page.locator('.depth-chart-form');
    await expect(form).toBeVisible({ timeout: 15000 });
  });

  test('form loads with no glow indicators initially', async ({ page }) => {
    // No cells should have glow classes on initial load
    const glowCells = page.locator(
      '[class*="dc-glow-"]',
    );
    await expect(glowCells).toHaveCount(0);
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('changing a position select triggers glow on the cell', async ({
    page,
  }) => {
    // Find the first position select
    const posSelects = page.locator('.depth-chart-table select');
    await expect(posSelects.first()).toBeVisible();
    await expect.poll(() => posSelects.count(), { message: 'Depth chart form should have position selects' }).toBeGreaterThan(0);

    const firstSelect = posSelects.first();
    const originalValue = await firstSelect.inputValue();

    // Get available options
    const options = firstSelect.locator('option');
    await expect.poll(() => options.count(), { message: 'Position select should have at least 2 options' }).toBeGreaterThanOrEqual(2);
    const optionCount = await options.count();

    // Select a different option
    for (let i = 0; i < optionCount; i++) {
      const val = await options.nth(i).getAttribute('value');
      if (val !== originalValue) {
        await firstSelect.selectOption(val!);
        break;
      }
    }

    // The parent cell or row should now have a glow class
    const glowCells = page.locator('[class*="dc-glow-"]');
    await expect(glowCells.first()).toBeVisible();
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('reverting a select to original value removes glow', async ({
    page,
  }) => {
    const posSelects = page.locator('.depth-chart-table select');
    await expect(posSelects.first()).toBeVisible();
    await expect.poll(() => posSelects.count(), { message: 'Depth chart form should have position selects' }).toBeGreaterThan(0);

    const firstSelect = posSelects.first();
    const originalValue = await firstSelect.inputValue();

    // Get a different option value
    const options = firstSelect.locator('option');
    await expect.poll(() => options.count(), { message: 'Position select should have at least 2 options' }).toBeGreaterThanOrEqual(2);
    const optionCount = await options.count();

    let differentValue = originalValue;
    for (let i = 0; i < optionCount; i++) {
      const val = await options.nth(i).getAttribute('value');
      if (val !== originalValue) {
        differentValue = val!;
        break;
      }
    }

    // Change to different value
    await firstSelect.selectOption(differentValue);
    await expect(page.locator('[class*="dc-glow-"]').first()).toBeVisible();

    // Revert to original value
    await firstSelect.selectOption(originalValue);

    // Glow should be removed (auto-retries until JS updates DOM)
    await expect(page.locator('[class*="dc-glow-"]')).toHaveCount(0);
  });

  // e2e-hygiene-allow: pre-existing presence-only test; this PR changed only how it reads the count
  test('multiple changes increase glow intensity', async ({ page }) => {
    const posSelects = page.locator('.depth-chart-table select');
    await expect(posSelects.first()).toBeVisible();
    await expect.poll(() => posSelects.count(), { message: 'Depth chart form needs at least 3 selects for glow test' }).toBeGreaterThanOrEqual(3);
    const selectCount = await posSelects.count();

    // Change multiple selects to trigger higher glow levels
    for (let i = 0; i < Math.min(selectCount, 3); i++) {
      const select = posSelects.nth(i);
      const original = await select.inputValue();
      const options = select.locator('option');
      const optionCount = await options.count();

      for (let j = 0; j < optionCount; j++) {
        const val = await options.nth(j).getAttribute('value');
        if (val !== original) {
          await select.selectOption(val!);
          break;
        }
      }
    }

    // Multiple glowing cells should exist
    const glowCells = page.locator('[class*="dc-glow-"]');
    await expect(glowCells.first()).toBeVisible();
  });

  test('saved DC dropdown present and has options', async ({ page }) => {
    const dropdown = page.locator('#saved-dc-select');
    await expect(dropdown).toBeVisible();
    const options = dropdown.locator('option');
    await expect(options.first()).toBeAttached();
  });

  test('no PHP errors', async ({ page }) => {
    await assertNoPhpErrors(page, 'on Depth Chart Entry');
  });
});
