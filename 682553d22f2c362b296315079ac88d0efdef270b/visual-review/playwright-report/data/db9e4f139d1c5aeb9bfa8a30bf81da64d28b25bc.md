# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — public pages (full-page) >> activity-tracker-mobile
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  14204 pixels (ratio 0.03 of all image pixels) are different.

  Snapshot: activity-tracker-mobile.png

Call log:
  - Expect "toHaveScreenshot(activity-tracker-mobile.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - 14204 pixels (ratio 0.03 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - 14204 pixels (ratio 0.03 of all image pixels) are different.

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
        - button "Switch to desktop view" [ref=f1e18]
        - button "Toggle menu" [ref=f1e21]
  - main [ref=f1e26]:
    - heading "Activity Tracker" [level=1] [ref=f1e27]
    - region "Scrollable data table" [ref=f1e29]:
      - table [ref=f1e30]:
        - rowgroup [ref=f1e31]:
          - row [ref=f1e32]:
            - columnheader "Team" [ref=f1e33] [cursor=pointer]
            - columnheader "Sim Depth Chart" [ref=f1e34] [cursor=pointer]
            - columnheader "Last Depth Chart" [ref=f1e35] [cursor=pointer]
            - columnheader "ASG Ballot" [ref=f1e36] [cursor=pointer]
            - columnheader "EOY Ballot" [ref=f1e37] [cursor=pointer]
        - rowgroup [ref=f1e38]:
          - row [ref=f1e39]:
            - cell [ref=f1e40]:
              - link "New York Metros" [ref=f1e41] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=1
            - cell "No Depth Chart" [ref=f1e43]
            - cell [ref=f1e44]
            - cell "No Vote" [ref=f1e45]
            - cell "No Vote" [ref=f1e46]
          - row [ref=f1e47]:
            - cell [ref=f1e48]:
              - link "Los Angeles Stars" [ref=f1e49] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=2
            - cell "No Depth Chart" [ref=f1e51]
            - cell [ref=f1e52]
            - cell "No Vote" [ref=f1e53]
            - cell "No Vote" [ref=f1e54]
          - row [ref=f1e55]:
            - cell [ref=f1e56]:
              - link "Chicago Cougars" [ref=f1e57] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=3
            - cell "No Depth Chart" [ref=f1e59]
            - cell [ref=f1e60]
            - cell "No Vote" [ref=f1e61]
            - cell "No Vote" [ref=f1e62]
          - row [ref=f1e63]:
            - cell [ref=f1e64]:
              - link "Detroit Diesels" [ref=f1e65] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=4
            - cell "No Depth Chart" [ref=f1e67]
            - cell [ref=f1e68]
            - cell "No Vote" [ref=f1e69]
            - cell "No Vote" [ref=f1e70]
          - row [ref=f1e71]:
            - cell [ref=f1e72]:
              - link "Boston Minutemen" [ref=f1e73] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=5
            - cell "No Depth Chart" [ref=f1e75]
            - cell [ref=f1e76]
            - cell "No Vote" [ref=f1e77]
            - cell "No Vote" [ref=f1e78]
          - row [ref=f1e79]:
            - cell [ref=f1e80]:
              - link "Philadelphia Rage" [ref=f1e81] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=6
            - cell "No Depth Chart" [ref=f1e83]
            - cell [ref=f1e84]
            - cell "No Vote" [ref=f1e85]
            - cell "No Vote" [ref=f1e86]
          - row [ref=f1e87]:
            - cell [ref=f1e88]:
              - link "Orlando Tropics" [ref=f1e89] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=7
            - cell "No Depth Chart" [ref=f1e91]
            - cell [ref=f1e92]
            - cell "No Vote" [ref=f1e93]
            - cell "No Vote" [ref=f1e94]
          - row [ref=f1e95]:
            - cell [ref=f1e96]:
              - link "Miami Monarchs" [ref=f1e97] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=8
            - cell "No Depth Chart" [ref=f1e99]
            - cell [ref=f1e100]
            - cell "No Vote" [ref=f1e101]
            - cell "No Vote" [ref=f1e102]
          - row [ref=f1e103]:
            - cell [ref=f1e104]:
              - link "Phoenix Flames" [ref=f1e105] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=9
            - cell "No Depth Chart" [ref=f1e107]
            - cell [ref=f1e108]
            - cell "No Vote" [ref=f1e109]
            - cell "No Vote" [ref=f1e110]
          - row [ref=f1e111]:
            - cell [ref=f1e112]:
              - link "San Antonio Spurs" [ref=f1e113] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=10
            - cell "No Depth Chart" [ref=f1e115]
            - cell [ref=f1e116]
            - cell "No Vote" [ref=f1e117]
            - cell "No Vote" [ref=f1e118]
          - row [ref=f1e119]:
            - cell [ref=f1e120]:
              - link "Portland Pioneers" [ref=f1e121] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=11
            - cell "No Depth Chart" [ref=f1e123]
            - cell [ref=f1e124]
            - cell "No Vote" [ref=f1e125]
            - cell "No Vote" [ref=f1e126]
          - row [ref=f1e127]:
            - cell [ref=f1e128]:
              - link "Charlotte Royals" [ref=f1e129] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=12
            - cell "No Depth Chart" [ref=f1e131]
            - cell [ref=f1e132]
            - cell "No Vote" [ref=f1e133]
            - cell "No Vote" [ref=f1e134]
          - row [ref=f1e135]:
            - cell [ref=f1e136]:
              - link "Houston Apollos" [ref=f1e137] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=13
            - cell "No Depth Chart" [ref=f1e139]
            - cell [ref=f1e140]
            - cell "No Vote" [ref=f1e141]
            - cell "No Vote" [ref=f1e142]
          - row [ref=f1e143]:
            - cell [ref=f1e144]:
              - link "Atlanta Phoenixes" [ref=f1e145] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=14
            - cell "No Depth Chart" [ref=f1e147]
            - cell [ref=f1e148]
            - cell "No Vote" [ref=f1e149]
            - cell "No Vote" [ref=f1e150]
          - row [ref=f1e151]:
            - cell [ref=f1e152]:
              - link "Memphis Blues" [ref=f1e153] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=15
            - cell "No Depth Chart" [ref=f1e155]
            - cell [ref=f1e156]
            - cell "No Vote" [ref=f1e157]
            - cell "No Vote" [ref=f1e158]
          - row [ref=f1e159]:
            - cell [ref=f1e160]:
              - link "Minnesota Blizzard" [ref=f1e161] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=16
            - cell "No Depth Chart" [ref=f1e163]
            - cell [ref=f1e164]
            - cell "No Vote" [ref=f1e165]
            - cell "No Vote" [ref=f1e166]
          - row [ref=f1e167]:
            - cell [ref=f1e168]:
              - link "Toronto Huskies" [ref=f1e169] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=17
            - cell "No Depth Chart" [ref=f1e171]
            - cell [ref=f1e172]
            - cell "No Vote" [ref=f1e173]
            - cell "No Vote" [ref=f1e174]
          - row [ref=f1e175]:
            - cell [ref=f1e176]:
              - link "Milwaukee Bucks" [ref=f1e177] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=18
            - cell "No Depth Chart" [ref=f1e179]
            - cell [ref=f1e180]
            - cell "No Vote" [ref=f1e181]
            - cell "No Vote" [ref=f1e182]
          - row [ref=f1e183]:
            - cell [ref=f1e184]:
              - link "Denver Nuggets" [ref=f1e185] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=19
            - cell "No Depth Chart" [ref=f1e187]
            - cell [ref=f1e188]
            - cell "No Vote" [ref=f1e189]
            - cell "No Vote" [ref=f1e190]
          - row [ref=f1e191]:
            - cell [ref=f1e192]:
              - link "Sacramento Pilots" [ref=f1e193] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=20
            - cell "No Depth Chart" [ref=f1e195]
            - cell [ref=f1e196]
            - cell "No Vote" [ref=f1e197]
            - cell "No Vote" [ref=f1e198]
          - row [ref=f1e199]:
            - cell [ref=f1e200]:
              - link "Dallas Mavericks" [ref=f1e201] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=21
            - cell "No Depth Chart" [ref=f1e203]
            - cell [ref=f1e204]
            - cell "No Vote" [ref=f1e205]
            - cell "No Vote" [ref=f1e206]
          - row [ref=f1e207]:
            - cell [ref=f1e208]:
              - link "Cleveland Cavaliers" [ref=f1e209] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=22
            - cell "No Depth Chart" [ref=f1e211]
            - cell [ref=f1e212]
            - cell "No Vote" [ref=f1e213]
            - cell "No Vote" [ref=f1e214]
          - row [ref=f1e215]:
            - cell [ref=f1e216]:
              - link "Seattle Supersonics" [ref=f1e217] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=23
            - cell "No Depth Chart" [ref=f1e219]
            - cell [ref=f1e220]
            - cell "No Vote" [ref=f1e221]
            - cell "No Vote" [ref=f1e222]
          - row [ref=f1e223]:
            - cell [ref=f1e224]:
              - link "New Jersey Nets" [ref=f1e225] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=24
            - cell "No Depth Chart" [ref=f1e227]
            - cell [ref=f1e228]
            - cell "No Vote" [ref=f1e229]
            - cell "No Vote" [ref=f1e230]
          - row [ref=f1e231]:
            - cell [ref=f1e232]:
              - link "Washington Generals" [ref=f1e233] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=25
            - cell "No Depth Chart" [ref=f1e235]
            - cell [ref=f1e236]
            - cell "No Vote" [ref=f1e237]
            - cell "No Vote" [ref=f1e238]
          - row [ref=f1e239]:
            - cell [ref=f1e240]:
              - link "Indiana Pacers" [ref=f1e241] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=26
            - cell "No Depth Chart" [ref=f1e243]
            - cell [ref=f1e244]
            - cell "No Vote" [ref=f1e245]
            - cell "No Vote" [ref=f1e246]
          - row [ref=f1e247]:
            - cell [ref=f1e248]:
              - link "Utah Jazz" [ref=f1e249] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=27
            - cell "No Depth Chart" [ref=f1e251]
            - cell [ref=f1e252]
            - cell "No Vote" [ref=f1e253]
            - cell "No Vote" [ref=f1e254]
          - row [ref=f1e255]:
            - cell [ref=f1e256]:
              - link "Oklahoma City Thunder" [ref=f1e257] [cursor=pointer]:
                - /url: modules.php?name=Team&op=team&teamid=28
            - cell "No Depth Chart" [ref=f1e259]
            - cell [ref=f1e260]
            - cell "No Vote" [ref=f1e261]
            - cell "No Vote" [ref=f1e262]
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