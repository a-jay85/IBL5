# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — public pages (full-page) >> franchise-record-book
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  7576 pixels (ratio 0.01 of all image pixels) are different.

  Snapshot: franchise-record-book.png

Call log:
  - Expect "toHaveScreenshot(franchise-record-book.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - 7576 pixels (ratio 0.01 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - 7576 pixels (ratio 0.01 of all image pixels) are different.

```

# Page snapshot

```yaml
- generic [active] [ref=f1e1]:
  - navigation [ref=f1e2]:
    - generic [ref=f1e6]:
      - link "IBL Sim League" [ref=f1e7] [cursor=pointer]:
        - /url: index.php
        - generic [ref=f1e14]:
          - generic [ref=f1e15]: IBL
          - generic [ref=f1e16]: Sim League
      - generic [ref=f1e17]:
        - generic [ref=f1e18]:
          - button "Season" [ref=f1e19]
          - option "IBL" [selected]
          - option "Olympics"
        - button "Stats" [ref=f1e27]
        - button "History" [ref=f1e35]
        - button "Community" [ref=f1e43]
        - button "Teams" [ref=f1e52]
        - button "Login" [ref=f1e63]
  - main [ref=f1e70]:
    - generic [ref=f1e71]:
      - generic [ref=f1e72]:
        - link "All-Time" [ref=f1e73] [cursor=pointer]:
          - /url: modules.php?name=Records&tab=alltime
        - link "By Franchise" [ref=f1e74] [cursor=pointer]:
          - /url: modules.php?name=Records&tab=byfranchise
        - link "This Season" [ref=f1e75] [cursor=pointer]:
          - /url: modules.php?name=Records&tab=thisseason
      - generic [ref=f1e76]:
        - generic [ref=f1e77]:
          - generic [ref=f1e78]: "Select Team:"
          - combobox "Select Team:" [ref=f1e79]:
            - option "League-Wide"
            - option "Apollos"
            - option "Blizzard"
            - option "Blues"
            - option "Bucks"
            - option "Cavaliers"
            - option "Cougars"
            - option "Diesels"
            - option "Flames"
            - option "Generals"
            - option "Huskies"
            - option "Jazz"
            - option "Mavericks"
            - option "Metros" [selected]
            - option "Minutemen"
            - option "Monarchs"
            - option "Nets"
            - option "Nuggets"
            - option "Pacers"
            - option "Phoenixes"
            - option "Pilots"
            - option "Pioneers"
            - option "Rage"
            - option "Royals"
            - option "Spurs"
            - option "Stars"
            - option "Supersonics"
            - option "Thunder"
            - option "Tropics"
        - generic [ref=f1e80]:
          - heading "Metros Franchise Record Book" [level=1] [ref=f1e81]
          - heading "Single-Season Records" [level=3] [ref=f1e82]
          - generic [ref=f1e83]:
            - table [ref=f1e85]:
              - rowgroup [ref=f1e86]:
                - row [ref=f1e87]:
                  - columnheader "Points Per Game" [ref=f1e88]
              - rowgroup [ref=f1e89]:
                - row [ref=f1e90]:
                  - cell "1" [ref=f1e91]
                  - cell [ref=f1e92]:
                    - link "Test Player" [ref=f1e93] [cursor=pointer]:
                      - /url: modules.php?name=Player&pa=showpage&pid=1
                  - cell "15.50" [ref=f1e94]
                  - cell [ref=f1e95]:
                    - link "2026" [ref=f1e96] [cursor=pointer]:
                      - /url: modules.php?name=Team&op=team&teamid=1&yr=2026
                - row [ref=f1e97]:
                  - cell "2" [ref=f1e98]
                  - cell [ref=f1e99]:
                    - link "Test Player Two" [ref=f1e100] [cursor=pointer]:
                      - /url: modules.php?name=Player&pa=showpage&pid=2
                  - cell "13.95" [ref=f1e101]
                  - cell [ref=f1e102]:
                    - link "2026" [ref=f1e103] [cursor=pointer]:
                      - /url: modules.php?name=Team&op=team&teamid=1&yr=2026
            - table [ref=f1e105]:
              - rowgroup [ref=f1e106]:
                - row [ref=f1e107]:
                  - columnheader "Rebounds Per Game" [ref=f1e108]
              - rowgroup [ref=f1e109]:
                - row [ref=f1e110]:
                  - cell "1" [ref=f1e111]
                  - cell [ref=f1e112]:
                    - link "Test Player Two" [ref=f1e113] [cursor=pointer]:
                      - /url: modules.php?name=Player&pa=showpage&pid=2
                  - cell "4.74" [ref=f1e114]
                  - cell [ref=f1e115]:
                    - link "2026" [ref=f1e116] [cursor=pointer]:
                      - /url: modules.php?name=Team&op=team&teamid=1&yr=2026
                - row [ref=f1e117]:
                  - cell "2" [ref=f1e118]
                  - cell [ref=f1e119]:
                    - link "Test Player" [ref=f1e120] [cursor=pointer]:
                      - /url: modules.php?name=Player&pa=showpage&pid=1
                  - cell "4.00" [ref=f1e121]
                  - cell [ref=f1e122]:
                    - link "2026" [ref=f1e123] [cursor=pointer]:
                      - /url: modules.php?name=Team&op=team&teamid=1&yr=2026
            - table [ref=f1e125]:
              - rowgroup [ref=f1e126]:
                - row [ref=f1e127]:
                  - columnheader "Assists Per Game" [ref=f1e128]
              - rowgroup [ref=f1e129]:
                - row [ref=f1e130]:
                  - cell "1" [ref=f1e131]
                  - cell [ref=f1e132]:
                    - link "Test Player" [ref=f1e133] [cursor=pointer]:
                      - /url: modules.php?name=Player&pa=showpage&pid=1
                  - cell "4.50" [ref=f1e134]
                  - cell [ref=f1e135]:
                    - link "2026" [ref=f1e136] [cursor=pointer]:
                      - /url: modules.php?name=Team&op=team&teamid=1&yr=2026
                - row [ref=f1e137]:
                  - cell "2" [ref=f1e138]
                  - cell [ref=f1e139]:
                    - link "Test Player Two" [ref=f1e140] [cursor=pointer]:
                      - /url: modules.php?name=Player&pa=showpage&pid=2
                  - cell "3.95" [ref=f1e141]
                  - cell [ref=f1e142]:
                    - link "2026" [ref=f1e143] [cursor=pointer]:
                      - /url: modules.php?name=Team&op=team&teamid=1&yr=2026
```

# Test source

```ts
  99  |     writeFileSync(path, prev);
  100 |   }
  101 | }
  102 | 
  103 | async function captureSnapshot(
  104 |   page: Page,
  105 |   row: VrRow,
  106 |   state: StateVariant,
  107 |   viewport: Viewport,
  108 |   tab?: HtmxTab,
  109 | ): Promise<void> {
  110 |   if (viewport === 'mobile') {
  111 |     await page.setViewportSize({ width: 375, height: 812 });
  112 |   }
  113 | 
  114 |   const filename = snapshotFilename(row, state, viewport, tab);
  115 |   const title = filename.replace(/\.png$/, '');
  116 |   const anchor = page.locator(row.anchor).first();
  117 |   if (recordingOn()) await setVrCellCookie(page, row.name, title);
  118 | 
  119 |   // Re-establish the same visual state after a (re)load: wait for the anchor,
  120 |   // and re-trigger the HTMX tab swap if any. Runs after both the initial
  121 |   // navigation and the render-B reload. Late image/font loads settle inside
  122 |   // captureStable() (re-samples until two consecutive shots differ by at most
  123 |   // STABLE_MAX_DIFF_RATIO) and the toHaveScreenshot() gate.
  124 |   async function settle(): Promise<void> {
  125 |     await anchor.waitFor({ state: 'visible' });
  126 |     if (tab) {
  127 |       // The swap target already exists before the click, so waiting on its
  128 |       // visibility alone can pass against the old tab. Start the response wait
  129 |       // before the click so the HTMX GET is confirmed to have landed. The
  130 |       // module name keeps an unrelated API fetch from satisfying the wait.
  131 |       await Promise.all([
  132 |         page.waitForResponse(
  133 |           (r) =>
  134 |             r.url().includes('name=LeagueStarters') &&
  135 |             r.url().includes('op=api') &&
  136 |             r.request().method() === 'GET' &&
  137 |             r.status() === 200,
  138 |         ),
  139 |         page.locator(tab.trigger).first().click(),
  140 |       ]);
  141 |       await page.locator(tab.swapTarget).first().waitFor({ state: 'visible' });
  142 |     }
  143 |   }
  144 | 
  145 |   await gotoWithRetry(page, row.url);
  146 |   await assertNoPhpErrors(page, `on ${row.url}`);
  147 |   await settle();
  148 | 
  149 |   // What to screenshot, and whether it's a full-page capture (page only).
  150 |   const fullPage = !tab?.swapTarget && !row.elementScreenshot;
  151 |   const captureTarget: Locator | Page = tab?.swapTarget
  152 |     ? page.locator(tab.swapTarget).first()
  153 |     : row.elementScreenshot
  154 |       ? anchor
  155 |       : page;
  156 | 
  157 |   // Capture options for the raw PR renders. Deliberately EXCLUDE
  158 |   // maxDiffPixelRatio — that governs the toHaveScreenshot() gate below, not a
  159 |   // raw render capture.
  160 |   const captureOpts = {
  161 |     animations: 'disabled' as const,
  162 |     mask: buildMasks(page, row.extraMask),
  163 |     ...(fullPage ? { fullPage: true } : {}),
  164 |   };
  165 | 
  166 |   // Render A — the PR's actual render of this cell. captureStable retries a
  167 |   // thrown capture and re-samples until settled; if every attempt throws it
  168 |   // writes no .a.png and the gallery builder triages the cell as infra.
  169 |   await captureStable(page, captureTarget, `${ACTUALS_DIR}/${title}.a.png`, captureOpts);
  170 | 
  171 |   // Render B — an independent second render after a full reload, used to demote
  172 |   // self-disagreeing (flaky) cells out of the change gallery.
  173 |   try {
  174 |     await page.reload({ waitUntil: 'load' });
  175 |     await settle();
  176 |     await captureStable(page, captureTarget, `${ACTUALS_DIR}/${title}.b.png`, captureOpts);
  177 |   } catch {
  178 |     // A missing .b.png skips the self-stability check (gallery handles null B).
  179 |   }
  180 |   if (recordingOn()) assertCellRecorded(row.name, title);
  181 | 
  182 |   // The pass/fail gate stays LAST and unchanged — this is what the
  183 |   // `update-baselines` regen workflow signs off and what the green/red check
  184 |   // reflects. The gallery above is independent of this assertion's outcome.
  185 |   const screenshotOpts = {
  186 |     animations: 'disabled' as const,
  187 |     mask: buildMasks(page, row.extraMask),
  188 |     ...(row.extraMaxDiffPixelRatio !== undefined
  189 |       ? { maxDiffPixelRatio: row.extraMaxDiffPixelRatio }
  190 |       : {}),
  191 |   };
  192 | 
  193 |   if (tab?.swapTarget) {
  194 |     const target = page.locator(tab.swapTarget).first();
  195 |     await expect(target).toHaveScreenshot(filename, screenshotOpts);
  196 |   } else if (row.elementScreenshot) {
  197 |     await expect(anchor).toHaveScreenshot(filename, screenshotOpts);
  198 |   } else {
> 199 |     await expect(page).toHaveScreenshot(filename, {
      |                        ^ Error: expect(page).toHaveScreenshot(expected) failed
  200 |       fullPage: true,
  201 |       ...screenshotOpts,
  202 |     });
  203 |   }
  204 | }
  205 | 
  206 | function rowsByAuth(auth: AuthMode): VrRow[] {
  207 |   return VR_MANIFEST.filter((r) => r.auth === auth);
  208 | }
  209 | 
  210 | function expandRow(row: VrRow): Array<{
  211 |   state: StateVariant;
  212 |   viewport: Viewport;
  213 |   tab?: HtmxTab;
  214 |   testName: string;
  215 | }> {
  216 |   const states = row.states ?? [DEFAULT_STATE];
  217 |   const viewports = row.viewports ?? ['desktop'];
  218 |   const tabs: Array<HtmxTab | undefined> = [undefined, ...(row.htmxTabs ?? [])];
  219 |   const cells: Array<{
  220 |     state: StateVariant;
  221 |     viewport: Viewport;
  222 |     tab?: HtmxTab;
  223 |     testName: string;
  224 |   }> = [];
  225 | 
  226 |   for (const state of states) {
  227 |     for (const viewport of viewports) {
  228 |       for (const tab of tabs) {
  229 |         const filename = snapshotFilename(row, state, viewport, tab);
  230 |         cells.push({
  231 |           state,
  232 |           viewport,
  233 |           tab: tab ?? undefined,
  234 |           testName: filename.replace(/\.png$/, ''),
  235 |         });
  236 |       }
  237 |     }
  238 |   }
  239 |   return cells;
  240 | }
  241 | 
  242 | function registerTests(
  243 |   testFn: typeof publicTest,
  244 |   auth: AuthMode,
  245 |   label: string,
  246 |   beforeEachHook?: (fixtures: { appState: (s: Record<string, string>) => Promise<void> }) => Promise<void>,
  247 | ): void {
  248 |   testFn.describe(`Visual regression — ${label}`, () => {
  249 |     if (beforeEachHook) {
  250 |       testFn.beforeEach(async ({ appState }) => {
  251 |         await beforeEachHook({ appState });
  252 |       });
  253 |     }
  254 | 
  255 |     for (const row of rowsByAuth(auth)) {
  256 |       const cells = expandRow(row);
  257 |       for (const cell of cells) {
  258 |         testFn(cell.testName, async ({ appState, page }) => {
  259 |           if (cell.state.appState && Object.keys(cell.state.appState).length > 0) {
  260 |             await appState(cell.state.appState);
  261 |           }
  262 |           if (row.notes) {
  263 |             console.log(`[visual-regression] ${row.name}: ${row.notes}`);
  264 |           }
  265 |           await captureSnapshot(page, row, cell.state, cell.viewport, cell.tab);
  266 |         });
  267 |       }
  268 |     }
  269 |   });
  270 | }
  271 | 
  272 | // ============================================================
  273 | // Public visual regression — no authentication required
  274 | // ============================================================
  275 | 
  276 | registerTests(publicTest, 'public', 'public pages (full-page)', async ({ appState }) => {
  277 |   await appState({ 'Trivia Mode': 'Off' });
  278 | });
  279 | 
  280 | // ============================================================
  281 | // Authenticated visual regression — requires test user
  282 | // ============================================================
  283 | 
  284 | registerTests(authTest, 'auth', 'authenticated pages (full-page)');
  285 | 
  286 | // ============================================================
  287 | // Non-admin visual regression — roles_mask=0, no franchise
  288 | // ============================================================
  289 | 
  290 | registerTests(authRegularTest, 'auth-regular', 'non-admin authenticated pages');
  291 | 
```