# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: smoke/visual-regression.spec.ts >> Visual regression — public pages (full-page) >> news-mobile
- Location: tests/e2e/smoke/visual-regression.spec.ts:258:9

# Error details

```
Error: expect(page).toHaveScreenshot(expected) failed

  Expected an image 375px by 4196px, received 375px by 4223px. 165278 pixels (ratio 0.11 of all image pixels) are different.

  Snapshot: news-mobile.png

Call log:
  - Expect "toHaveScreenshot(news-mobile.png)" with timeout 10000ms
    - verifying given screenshot expectation
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - Expected an image 375px by 4196px, received 375px by 4223px. 165278 pixels (ratio 0.11 of all image pixels) are different.
  - waiting 100ms before taking screenshot
  - taking page screenshot
    - disabled all CSS animations
  - waiting for fonts to load...
  - fonts loaded
  - captured a stable screenshot
  - Expected an image 375px by 4196px, received 375px by 4223px. 165278 pixels (ratio 0.11 of all image pixels) are different.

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
    - heading "News" [level=1] [ref=f1e27]
    - generic [ref=f1e28]:
      - generic [ref=f1e29]:
        - heading "On this day" [level=2] [ref=f1e30]
        - text: League history around Mar 7
      - list [ref=f1e32]:
        - listitem [ref=f1e33]:
          - generic [ref=f1e34]: 2 seasons ago
          - generic [ref=f1e35]:
            - link "Test Player (Metros)" [ref=f1e36] [cursor=pointer]:
              - /url: modules.php?name=Player&pa=showpage&pid=1
            - link "scored 52 points against the Stars" [ref=f1e37] [cursor=pointer]:
              - /url: modules.php?name=GameBoxscore&date=2024-03-07&game=1&team=1
          - text: Mar 7, 2024
        - listitem [ref=f1e38]:
          - generic [ref=f1e39]: 5 seasons ago
          - generic [ref=f1e40]:
            - link "Test Player Two (Metros)" [ref=f1e41] [cursor=pointer]:
              - /url: modules.php?name=Player&pa=showpage&pid=2
            - 'link "posted a triple-double against the Stars: 20 pts, 12 reb, 11 ast" [ref=f1e42] [cursor=pointer]':
              - /url: modules.php?name=GameBoxscore&date=2021-03-07&game=1&team=1
          - text: Mar 7, 2021
    - article [ref=f1e43]:
      - generic [ref=f1e44]:
        - heading "All-Star Game recap" [level=2] [ref=f1e45]
        - generic [ref=f1e46]:
          - time [ref=f1e51]: Thursday, March 5 at 06:00 PM UTC
          - generic [ref=f1e52]: admin
          - generic [ref=f1e56]: 15 reads
      - generic [ref=f1e60]: The Eastern Conference won the All-Star Game.
      - generic [ref=f1e61]:
        - generic [ref=f1e62]:
          - link "Read More..." [ref=f1e63] [cursor=pointer]:
            - /url: modules.php?name=News&file=article&sid=29
          - text: "|"
          - generic [ref=f1e64]: 88 bytes more
        - link "IBL News" [ref=f1e65] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e68]:
      - generic [ref=f1e69]:
        - heading "Trade deadline approaches" [level=2] [ref=f1e70]
        - generic [ref=f1e71]:
          - time [ref=f1e76]: Sunday, March 8 at 02:00 PM UTC
          - generic [ref=f1e77]: admin
          - generic [ref=f1e81]: 25 reads
      - generic [ref=f1e85]: Teams are making final moves before the deadline.
      - generic [ref=f1e86]:
        - generic [ref=f1e87]:
          - link "Read More..." [ref=f1e88] [cursor=pointer]:
            - /url: modules.php?name=News&file=article&sid=28
          - text: "|"
          - generic [ref=f1e89]: 92 bytes more
        - link "IBL News" [ref=f1e90] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e93]:
      - generic [ref=f1e94]:
        - heading "Welcome to the new IBL season" [level=2] [ref=f1e95]
        - generic [ref=f1e96]:
          - time [ref=f1e101]: Tuesday, March 10 at 10:00 AM UTC
          - generic [ref=f1e102]: admin
          - generic [ref=f1e106]: 10 reads
      - generic [ref=f1e110]: The new season is here with exciting changes and new rosters.
      - generic [ref=f1e111]:
        - generic [ref=f1e112]:
          - link "Read More..." [ref=f1e113] [cursor=pointer]:
            - /url: modules.php?name=News&file=article&sid=27
          - text: "|"
          - generic [ref=f1e114]: 123 bytes more
        - link "IBL News" [ref=f1e115] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e118]:
      - generic [ref=f1e119]:
        - heading "Blockbuster trade shakes up the league" [level=2] [ref=f1e120]
        - generic [ref=f1e121]:
          - time [ref=f1e126]: Tuesday, March 3 at 10:00 AM UTC
          - generic [ref=f1e127]: admin
          - generic [ref=f1e131]: 0 reads
      - generic [ref=f1e135]: Three-team deal completed
      - generic [ref=f1e136]:
        - link "Read More..." [ref=f1e138] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=25
        - link "Trade News" [ref=f1e139] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=2
    - article [ref=f1e142]:
      - generic [ref=f1e143]:
        - heading "Stars acquire top free agent" [level=2] [ref=f1e144]
        - generic [ref=f1e145]:
          - time [ref=f1e150]: Wednesday, March 4 at 10:00 AM UTC
          - generic [ref=f1e151]: admin
          - generic [ref=f1e155]: 0 reads
      - generic [ref=f1e159]: Big move for the Stars
      - generic [ref=f1e160]:
        - link "Read More..." [ref=f1e162] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=24
        - link "IBL News" [ref=f1e163] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e166]:
      - generic [ref=f1e167]:
        - heading "Metros win season opener" [level=2] [ref=f1e168]
        - generic [ref=f1e169]:
          - time [ref=f1e174]: Thursday, March 5 at 10:00 AM UTC
          - generic [ref=f1e175]: admin
          - generic [ref=f1e179]: 0 reads
      - generic [ref=f1e183]: Great start to the season
      - generic [ref=f1e184]:
        - link "Read More..." [ref=f1e186] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=23
        - link "IBL News" [ref=f1e187] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e190]:
      - generic [ref=f1e191]:
        - heading [level=2] [ref=f1e192]:
          - link "Category" [ref=f1e193] [cursor=pointer]:
            - /url: modules.php?name=News&file=categories&op=newindex&catid=3
          - text: ": The Mavericks extend the all-star guard"
        - generic [ref=f1e195]:
          - time [ref=f1e200]: Thursday, February 5 at 10:00 AM UTC
          - generic [ref=f1e201]: admin
          - generic [ref=f1e205]: 0 reads
      - generic [ref=f1e209]: The deal is the largest in IBL history
      - generic [ref=f1e210]:
        - link "Read More..." [ref=f1e212] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=22
        - link "IBL News" [ref=f1e213] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e216]:
      - generic [ref=f1e217]:
        - heading [level=2] [ref=f1e218]:
          - link "Category" [ref=f1e219] [cursor=pointer]:
            - /url: modules.php?name=News&file=categories&op=newindex&catid=2
          - text: ": The Pilots trade the young prospect"
        - generic [ref=f1e221]:
          - time [ref=f1e226]: Friday, February 6 at 10:00 AM UTC
          - generic [ref=f1e227]: admin
          - generic [ref=f1e231]: 0 reads
      - generic [ref=f1e235]: The rebuild enters the next phase
      - generic [ref=f1e236]:
        - link "Read More..." [ref=f1e238] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=21
        - link "IBL News" [ref=f1e239] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e242]:
      - generic [ref=f1e243]:
        - heading [level=2] [ref=f1e244]:
          - link "Category" [ref=f1e245] [cursor=pointer]:
            - /url: modules.php?name=News&file=categories&op=newindex&catid=8
          - text: ": The Nuggets sign the veteran shooter"
        - generic [ref=f1e247]:
          - time [ref=f1e252]: Saturday, February 7 at 10:00 AM UTC
          - generic [ref=f1e253]: admin
          - generic [ref=f1e257]: 0 reads
      - generic [ref=f1e261]: The addition fills the gap
      - generic [ref=f1e262]:
        - link "Read More..." [ref=f1e264] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=20
        - link "IBL News" [ref=f1e265] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
    - article [ref=f1e268]:
      - generic [ref=f1e269]:
        - heading [level=2] [ref=f1e270]:
          - link "Category" [ref=f1e271] [cursor=pointer]:
            - /url: modules.php?name=News&file=categories&op=newindex&catid=1
          - text: ": The Bucks waive the reserve center"
        - generic [ref=f1e273]:
          - time [ref=f1e278]: Sunday, February 8 at 10:00 AM UTC
          - generic [ref=f1e279]: admin
          - generic [ref=f1e283]: 0 reads
      - generic [ref=f1e287]: The move opens the roster spot
      - generic [ref=f1e288]:
        - link "Read More..." [ref=f1e290] [cursor=pointer]:
          - /url: modules.php?name=News&file=article&sid=19
        - link "IBL News" [ref=f1e291] [cursor=pointer]:
          - /url: modules.php?name=News&new_topic=1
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