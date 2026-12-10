# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — public pages (full-page) >> game-boxscore
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  18149 pixels (ratio 0.02 of all image pixels) are different.

  Snapshot: game-boxscore.png

Call log:
  - Expect "toHaveScreenshot(game-boxscore.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - 18149 pixels (ratio 0.02 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - 18149 pixels (ratio 0.02 of all image pixels) are different.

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
      - heading "Game Boxscore" [level=1] [ref=f1e72]
      - generic [ref=f1e73]:
        - generic [ref=f1e74]:
          - generic [ref=f1e75]: 2026-02-20
          - generic [ref=f1e76]: Game 1
        - generic [ref=f1e77]:
          - generic [ref=f1e78]:
            - img "New York Metros logo" [ref=f1e79]
            - generic [ref=f1e80]: New York Metros
            - generic [ref=f1e81]: "105"
          - generic [ref=f1e82]: "@"
          - generic [ref=f1e83]:
            - img "Los Angeles Stars logo" [ref=f1e84]
            - generic [ref=f1e85]: Los Angeles Stars
            - generic [ref=f1e86]: "98"
      - radio "Away" [ref=f1e87]
      - radio "Home" [checked] [ref=f1e88]
      - generic [ref=f1e89]:
        - generic [ref=f1e90] [cursor=pointer]: Away
        - generic [ref=f1e91] [cursor=pointer]: Home
      - generic [ref=f1e92]:
        - heading "Los Angeles Stars" [level=2] [ref=f1e93]
        - table [ref=f1e96]:
          - rowgroup [ref=f1e97]:
            - row [ref=f1e98]:
              - columnheader "Pos" [ref=f1e99] [cursor=pointer]
              - columnheader "Name" [ref=f1e100] [cursor=pointer]
              - columnheader "Min" [ref=f1e101] [cursor=pointer]
              - columnheader "FGM" [ref=f1e102] [cursor=pointer]
              - columnheader "FGA" [ref=f1e103] [cursor=pointer]
              - columnheader "FTM" [ref=f1e104] [cursor=pointer]
              - columnheader "FTA" [ref=f1e105] [cursor=pointer]
              - columnheader "3PM" [ref=f1e106] [cursor=pointer]
              - columnheader "3PA" [ref=f1e107] [cursor=pointer]
              - columnheader "PTS" [ref=f1e108] [cursor=pointer]
              - columnheader "ORB" [ref=f1e109] [cursor=pointer]
              - columnheader "REB" [ref=f1e110] [cursor=pointer]
              - columnheader "AST" [ref=f1e111] [cursor=pointer]
              - columnheader "STL" [ref=f1e112] [cursor=pointer]
              - columnheader "BLK" [ref=f1e113] [cursor=pointer]
              - columnheader "TOV" [ref=f1e114] [cursor=pointer]
              - columnheader "PF" [ref=f1e115] [cursor=pointer]
          - rowgroup [ref=f1e116]:
            - row [ref=f1e117]:
              - cell "PG" [ref=f1e118]
              - cell [ref=f1e119]:
                - link "Stars Guard" [ref=f1e120] [cursor=pointer]:
                  - /url: ./modules.php?name=Player&pa=showpage&pid=4
              - cell "35" [ref=f1e121]
              - cell "9" [ref=f1e122]
              - cell "21" [ref=f1e123]
              - cell "4" [ref=f1e124]
              - cell "5" [ref=f1e125]
              - cell "3" [ref=f1e126]
              - cell "8" [ref=f1e127]
              - cell "25" [ref=f1e128]
              - cell "2" [ref=f1e129]
              - cell "7" [ref=f1e130]
              - cell "7" [ref=f1e131]
              - cell "2" [ref=f1e132]
              - cell "0" [ref=f1e133]
              - cell "3" [ref=f1e134]
              - cell "3" [ref=f1e135]
            - row [ref=f1e136]:
              - cell "SF" [ref=f1e137]
              - cell [ref=f1e138]:
                - link "Stars Forward" [ref=f1e139] [cursor=pointer]:
                  - /url: ./modules.php?name=Player&pa=showpage&pid=5
              - cell "32" [ref=f1e140]
              - cell "7" [ref=f1e141]
              - cell "17" [ref=f1e142]
              - cell "3" [ref=f1e143]
              - cell "4" [ref=f1e144]
              - cell "2" [ref=f1e145]
              - cell "6" [ref=f1e146]
              - cell "19" [ref=f1e147]
              - cell "4" [ref=f1e148]
              - cell "10" [ref=f1e149]
              - cell "5" [ref=f1e150]
              - cell "1" [ref=f1e151]
              - cell "2" [ref=f1e152]
              - cell "2" [ref=f1e153]
              - cell "4" [ref=f1e154]
            - row [ref=f1e155]:
              - cell "SF" [ref=f1e156]
              - cell [ref=f1e157]:
                - link "FA Forward" [ref=f1e158] [cursor=pointer]:
                  - /url: ./modules.php?name=Player&pa=showpage&pid=12
              - cell "26" [ref=f1e159]
              - cell "4" [ref=f1e160]
              - cell "12" [ref=f1e161]
              - cell "2" [ref=f1e162]
              - cell "3" [ref=f1e163]
              - cell "1" [ref=f1e164]
              - cell "4" [ref=f1e165]
              - cell "11" [ref=f1e166]
              - cell "2" [ref=f1e167]
              - cell "5" [ref=f1e168]
              - cell "3" [ref=f1e169]
              - cell "2" [ref=f1e170]
              - cell "1" [ref=f1e171]
              - cell "1" [ref=f1e172]
              - cell "2" [ref=f1e173]
          - rowgroup [ref=f1e174]:
            - row [ref=f1e175]:
              - cell "Totals" [ref=f1e176]
              - cell [ref=f1e177]
              - cell "93" [ref=f1e178]
              - cell "20" [ref=f1e179]
              - cell "50" [ref=f1e180]
              - cell "9" [ref=f1e181]
              - cell "12" [ref=f1e182]
              - cell "6" [ref=f1e183]
              - cell "18" [ref=f1e184]
              - cell "55" [ref=f1e185]
              - cell "8" [ref=f1e186]
              - cell "22" [ref=f1e187]
              - cell "15" [ref=f1e188]
              - cell "5" [ref=f1e189]
              - cell "3" [ref=f1e190]
              - cell "6" [ref=f1e191]
              - cell "9" [ref=f1e192]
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