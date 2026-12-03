import { test, expect } from '../fixtures/base';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { publicStorageState } from '../helpers/public-storage-state';

// Sortable tables — public, no authentication required.
test.use({ storageState: publicStorageState() });

test.describe('Sortable table functionality', () => {
  test.describe('Standings page sorting', () => {
    test.beforeEach(async ({ page }) => {
      await page.goto('modules.php?name=Standings');
    });

    test('clicking a column header sorts the table descending', async ({ page }) => {
      const firstTable = page.locator('table.sortable').first();
      // Wait for sorttable to initialize
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      // Click Win% header to sort
      const winPctHeader = firstTable.locator('thead th:nth-child(3)');
      await winPctHeader.click();

      // Verify the header got the sorted_reverse class (descending first)
      await expect(winPctHeader).toHaveClass(/sorttable_sorted_reverse/);

      // Verify descending indicator exists
      const revIndicator = page.locator('#sorttable_sortrevind');
      await expect(revIndicator).toBeAttached();
    });

    test('clicking same header twice reverses sort', async ({ page }) => {
      const firstTable = page.locator('table.sortable').first();
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      const winPctHeader = firstTable.locator('thead th:nth-child(3)');

      // First click — descending
      await winPctHeader.click();
      await expect(winPctHeader).toHaveClass(/sorttable_sorted_reverse/);

      // Second click — ascending
      await winPctHeader.click();
      await expect(winPctHeader).toHaveClass(/sorttable_sorted(?!_reverse)/);

      // Verify ascending indicator exists
      const fwdIndicator = page.locator('#sorttable_sortfwdind');
      await expect(fwdIndicator).toBeAttached();
    });

    test('aria-sort attribute is set correctly', async ({ page }) => {
      const firstTable = page.locator('table.sortable').first();
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      const winPctHeader = firstTable.locator('thead th:nth-child(3)');

      // After init — should be none
      await expect(winPctHeader).toHaveAttribute('aria-sort', 'none');

      // First click — descending
      await winPctHeader.click();
      await expect(winPctHeader).toHaveAttribute('aria-sort', 'descending');

      // Second click — ascending
      await winPctHeader.click();
      await expect(winPctHeader).toHaveAttribute('aria-sort', 'ascending');

      // Third click — back to descending
      await winPctHeader.click();
      await expect(winPctHeader).toHaveAttribute('aria-sort', 'descending');
    });

    test('switching columns clears previous sort state', async ({ page }) => {
      const firstTable = page.locator('table.sortable').first();
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      const col3 = firstTable.locator('thead th:nth-child(3)');
      const col4 = firstTable.locator('thead th:nth-child(4)');

      // Sort by column 3 (descending on first click)
      await col3.click();
      await expect(col3).toHaveClass(/sorttable_sorted_reverse/);

      // Sort by column 4 — column 3 should lose sorted class
      await col4.click();
      await expect(col4).toHaveClass(/sorttable_sorted_reverse/);
      await expect(col3).not.toHaveClass(/sorttable_sorted/);
      await expect(col3).toHaveAttribute('aria-sort', 'none');
    });

    test('sorttable_customkey is used for sorting', async ({ page }) => {
      // Standings has sorttable_customkey on Streak column
      const firstTable = page.locator('table.sortable').first();
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      // Find the Streak header
      const headers = firstTable.locator('thead th');
      const headerTexts = await headers.allTextContents();
      const streakIdx = headerTexts.findIndex((t) => t.includes('Streak'));

      if (streakIdx >= 0) {
        const streakHeader = headers.nth(streakIdx);
        await streakHeader.click();
        await expect(streakHeader).toHaveClass(/sorttable_sorted_reverse/);

        // Verify customkey cells exist (they have the attribute)
        const customKeyCells = firstTable.locator(
          `tbody td:nth-child(${streakIdx + 1})[sorttable_customkey]`,
        );
        await expect.poll(() => customKeyCells.count()).toBeGreaterThan(0);
      }
    });

    test('no PHP errors on standings page', async ({ page }) => {
      await assertNoPhpErrors(page, 'on Standings page');
    });
  });

  test.describe('Franchise History sorting', () => {
    test('franchise history table is sortable', async ({ page }) => {
      await page.goto('modules.php?name=FranchiseHistory');
      const sortableTable = page.locator('table.sortable').first();
      await expect(sortableTable).toHaveAttribute('data-sorttable', 'true');

      // Click the first sortable header
      const firstHeader = sortableTable.locator('thead th').first();
      await firstHeader.click();
      await expect(firstHeader).toHaveClass(/sorttable_sorted_reverse/);
      await expect(firstHeader).toHaveAttribute('aria-sort', 'descending');
    });

    test('no PHP errors on franchise history page', async ({ page }) => {
      await page.goto('modules.php?name=FranchiseHistory');
      await assertNoPhpErrors(page, 'on Franchise History page');
    });
  });

  test.describe('HTMX history restore', () => {
    // Regression for sortable tables losing their click handlers after
    // browser Back navigation restores a page from HTMX history cache.
    // HTMX serializes the DOM (including data-sorttable attributes) but
    // event listeners are lost — the init guard in sorttable.makeSortable
    // used to skip re-attachment, leaving cached sort state visible but
    // columns unclickable until a full refresh.
    test('sortable re-attaches click handlers after browser back', async ({ page }) => {
      // Record htmx's history events so the test can wait on them instead of
      // racing them (same witness pattern as voting-submission.spec.ts).
      await page.addInitScript(() => {
        const w = window as unknown as Record<string, unknown>;
        w.__iblPushedIntoHistory = false;
        w.__iblHistoryRestored = false;
        document.addEventListener('htmx:pushedIntoHistory', () => {
          w.__iblPushedIntoHistory = true;
        });
        document.addEventListener('htmx:historyRestore', () => {
          w.__iblHistoryRestored = true;
        });
      });

      await page.goto('modules.php?name=Standings');
      const firstTable = page.locator('table.sortable').first();
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      // Establish a sort on the first visit.
      const col3 = firstTable.locator('thead th:nth-child(3)');
      await col3.click();
      await expect(col3).toHaveClass(/sorttable_sorted_reverse/);

      // Navigate to another page via a boosted link so HTMX caches
      // Standings into history state.
      const boostedLink = page.locator('#site-content a[href*="modules.php?name="]').first();
      await boostedLink.click();

      // The response arriving is too early: htmx pushes the new URL only after
      // the swap. Going back before that push pops past Standings to the blank
      // page the browser opened on, where no table ever appears.
      await expect
        .poll(
          () =>
            page.evaluate(
              () => (window as unknown as Record<string, unknown>).__iblPushedIntoHistory,
            ),
          { message: 'htmx must push the boosted page into history before going back' },
        )
        .toBe(true);

      // Browser back — triggers htmx:historyRestore (NOT htmx:afterSwap).
      await page.goBack();

      // The cached table is visible before htmx:historyRestore re-attaches its
      // listeners, so wait for the event itself before clicking.
      await expect
        .poll(
          () =>
            page.evaluate(
              () => (window as unknown as Record<string, unknown>).__iblHistoryRestored,
            ),
          { message: 'Standings must be restored from the htmx history cache' },
        )
        .toBe(true);
      await expect(page.locator('table.sortable').first()).toBeVisible();

      // Verify a DIFFERENT column now responds to clicks. Before the fix,
      // the init guard skipped re-attachment and this click was a no-op.
      const restoredTable = page.locator('table.sortable').first();
      const col4 = restoredTable.locator('thead th:nth-child(4)');
      await col4.click();
      await expect(col4).toHaveClass(/sorttable_sorted_reverse/);
      await expect(col4).toHaveAttribute('aria-sort', 'descending');
    });
  });

  test.describe('No console errors', () => {
    test('no JS console errors on page with sortable tables', async ({ page }) => {
      const errors: string[] = [];
      page.on('console', (msg) => {
        if (msg.type() === 'error') {
          errors.push(msg.text());
        }
      });

      await page.goto('modules.php?name=Standings');
      const firstTable = page.locator('table.sortable').first();
      await expect(firstTable).toHaveAttribute('data-sorttable', 'true');

      // Click a sort header to exercise the code
      const header = firstTable.locator('thead th:nth-child(3)');
      await header.click();
      await header.click();

      expect(errors).toHaveLength(0);
    });
  });
});
