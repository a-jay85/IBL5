// Single source of truth for visual-regression coverage. Consumed by both
// visual-regression.spec.ts (screenshot diffs) and vr-anchors-discriminate.spec.ts
// (per-row anchor/content discrimination), so the two cannot drift apart.

export type AuthMode = 'public' | 'auth' | 'auth-regular';
export type Viewport = 'desktop' | 'mobile';

export type StateVariant = {
  name: string;
  appState: Record<string, string>;
};

export type HtmxTab = {
  key: string;
  trigger: string;
  swapTarget: string;
};

export type VrRow = {
  name: string;
  auth: AuthMode;
  url: string;
  anchor: string;
  viewports?: Viewport[];
  states?: StateVariant[];
  htmxTabs?: HtmxTab[];
  extraMask?: string[];
  extraMaxDiffPixelRatio?: number;
  elementScreenshot?: boolean;
  dataDriven?: boolean;
  notes?: string;
  // vr-anchors-discriminate.spec.ts only: skip the tbody-tr / form-input content
  // check when the CI seed renders the anchor empty (anchor visibility is the
  // strongest available check). The VR screenshot spec ignores this field.
  skipContentCheck?: boolean;
  // vr-anchors-discriminate.spec.ts only: per-row anchor-visibility timeout (ms)
  // for slow-rendering pages. Falls back to the config default when unset.
  timeout?: number;
  // Source paths whose change implies this row's page changed. When omitted, the
  // default glob is derived from the module name in `url` (ibl5/modules/<Name>/**).
  // Set explicitly only for cross-cutting rows (homepage, news, error pages).
  sourceGlobs?: string[];
};

const DEFAULT_STATE: StateVariant = { name: 'default', appState: {} };

export const VR_MANIFEST: VrRow[] = [
  // ── Public modules ──────────────────────────────────────────
  { name: 'index', auth: 'public', url: 'index.php', anchor: 'article',
    extraMask: ['div.news-article__body'],
    sourceGlobs: ['ibl5/index.php', 'ibl5/themes/**', 'ibl5/modules/News/**'] },
  { name: 'on-this-day', auth: 'public', url: 'index.php', anchor: '.on-this-day__list',
    viewports: ['desktop', 'mobile'],
    sourceGlobs: ['ibl5/classes/OnThisDay/**', 'ibl5/design/components/on-this-day.css', 'ibl5/modules/News/**'] },
  { name: 'activity-tracker', auth: 'public', url: 'modules.php?name=ActivityTracker',
    anchor: '.ibl-data-table', extraMask: ['.activity-row time'],
    viewports: ['desktop', 'mobile'] },
  { name: 'all-star-appearances', auth: 'public', url: 'modules.php?name=AllStarAppearances',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'award-history', auth: 'public', url: 'modules.php?name=AwardHistory',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'], skipContentCheck: true },
  { name: 'career-leaderboards', auth: 'public', url: 'modules.php?name=Leaderboards&tab=career&submitted=1',
    anchor: 'form[name="CareerLeaderboards"]', viewports: ['desktop', 'mobile'] },
  { name: 'compare-players', auth: 'public', url: 'modules.php?name=ComparePlayers',
    anchor: 'form[action*="ComparePlayers"]', viewports: ['desktop', 'mobile'] },
  { name: 'contracts-players', auth: 'public', url: 'modules.php?name=Contracts&tab=players',
    anchor: '.totals-row', viewports: ['desktop', 'mobile'] },
  { name: 'draft-history', auth: 'public', url: 'modules.php?name=DraftInfo&tab=history',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'draft-history-my-team-anon', auth: 'public', url: 'modules.php?name=DraftInfo&tab=history&view=team',
    anchor: '.ibl-tab-card', viewports: ['desktop', 'mobile'] },
  { name: 'draft-pick-locator', auth: 'public', url: 'modules.php?name=DraftInfo&tab=picks',
    anchor: '.draft-pick-locator-container', viewports: ['desktop', 'mobile'] },
  { name: 'franchise-history', auth: 'public', url: 'modules.php?name=FranchiseHistory&teamid=1',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'franchise-record-book', auth: 'public', url: 'modules.php?name=Records&tab=byfranchise&teamid=1',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'free-agency-preview', auth: 'public', url: 'modules.php?name=FreeAgencyPreview',
    anchor: 'th.fa-preview-pos-col', viewports: ['desktop', 'mobile'] },
  { name: 'gm-contact-list', auth: 'public', url: 'modules.php?name=GMContactList',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'injuries', auth: 'public', url: 'modules.php?name=Injuries',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'last-sim-recap', auth: 'auth', url: 'modules.php?name=News',
    anchor: '.last-sim-recap', viewports: ['desktop', 'mobile'],
    skipContentCheck: true,
    notes: 'Recap card renders within the News module for authenticated GMs (not a standalone module). LastSimRecap is a News sub-component; anonymous News visitors do not see the card.' },
  { name: 'league-starters', auth: 'public', url: 'modules.php?name=LeagueStarters',
    anchor: '#league-starters-tables', viewports: ['desktop', 'mobile'],
    htmxTabs: [
      { key: 'total-s', trigger: 'a.ibl-tab[data-display="total_s"]', swapTarget: '#league-starters-tables' },
      { key: 'avg-s', trigger: 'a.ibl-tab[data-display="avg_s"]', swapTarget: '#league-starters-tables' },
      { key: 'per36mins', trigger: 'a.ibl-tab[data-display="per36mins"]', swapTarget: '#league-starters-tables' },
    ] },
  { name: 'news', auth: 'public', url: 'modules.php?name=News', anchor: 'article',
    extraMask: ['article time'], viewports: ['desktop', 'mobile'],
    sourceGlobs: ['ibl5/modules/News/**', 'ibl5/themes/**'] },
  { name: 'news-categories', auth: 'public',
    url: 'modules.php?name=News&file=categories&op=newindex&catid=15',
    anchor: '.ibl-title', viewports: ['desktop', 'mobile'] },
  { name: 'news-article', auth: 'public', url: 'modules.php?name=News&file=article&sid=1',
    anchor: '.ibl-title', extraMask: ['article time'], viewports: ['desktop', 'mobile'] },
  { name: 'player', auth: 'public', url: 'modules.php?name=Player&pa=showpage&pid=1',
    anchor: '.stats-grid', viewports: ['desktop', 'mobile'] },
  // Baselines are keyed by name, so player-database and player-movement keep their names (not season-roster-changes).
  { name: 'player-database', auth: 'public', url: 'modules.php?name=PlayerSearch',
    anchor: 'form[action*="PlayerSearch"]', viewports: ['desktop', 'mobile'] },
  { name: 'player-movement', auth: 'public', url: 'modules.php?name=SeasonRosterChanges',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'],
    states: [
      { name: 'default', appState: {} },
      { name: 'empty', appState: { 'Current Season Ending Year': '1900' } },
    ],
    dataDriven: true,
    notes: 'empty state forces previousSeasonEndingYear=1899 → zero rows; locks empty-state render.' },
  { name: 'projected-draft-order', auth: 'public', url: 'modules.php?name=DraftInfo&tab=order',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'record-holders', auth: 'public', url: 'modules.php?name=Records&tab=alltime',
    anchor: '.record-section', viewports: ['desktop', 'mobile'] },
  { name: 'record-holders-see-all', auth: 'public', url: 'modules.php?name=Records&tab=alltime',
    anchor: '#site-content a[href*="name=AllStarAppearances"]',
    notes: 'See-all link into the all-star sub-view, below the all-star block.' },
  { name: 'schedule', auth: 'public', url: 'modules.php?name=Schedule',
    anchor: '.schedule-header', extraMask: ['.schedule-today-highlight'],
    viewports: ['desktop', 'mobile'] },
  { name: 'search', auth: 'public', url: 'modules.php?name=Search',
    anchor: '.search-page', viewports: ['desktop', 'mobile'] },
  { name: 'season-archive', auth: 'public', url: 'modules.php?name=SeasonArchive',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'season-highs', auth: 'public', url: 'modules.php?name=Records&tab=thisseason',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'], timeout: 15_000 },
  { name: 'season-leaderboards', auth: 'public', url: 'modules.php?name=Leaderboards&tab=season&submitted=1',
    anchor: '.ibl-data-table', elementScreenshot: true, viewports: ['desktop', 'mobile'] },
  { name: 'head-to-head-records', auth: 'public', url: 'modules.php?name=HeadToHeadRecords',
    anchor: '.h2h-matrix', extraMask: ['.h2h-row-label .ibl-team-cell__logo'],
    viewports: ['desktop', 'mobile'],
    notes: 'Row logos are masked: Chrome shrinks the 250px files to 24px with a few pixels of difference between CI runs, even with --num-raster-threads=1 (PR #4042).' },
  { name: 'rivalries', auth: 'public', url: 'modules.php?name=Rivalries',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'rivalries-teams-pair', auth: 'public', url: 'modules.php?name=Rivalries&op=teams&a=1&b=2',
    anchor: '.rivalries-banner-title', viewports: ['desktop', 'mobile'] },
  { name: 'rivalries-gms-pair', auth: 'public', url: 'modules.php?name=Rivalries&op=gms&a=GM%20TestUser&b=GM%20Stars',
    anchor: '.ibl-title', viewports: ['desktop', 'mobile'] },
  { name: 'standings', auth: 'public', url: 'modules.php?name=Standings',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'strength-of-schedule', auth: 'public', url: 'modules.php?name=Schedule',
    anchor: '.sos-legend', viewports: ['desktop', 'mobile'],
    notes: 'SOS tier legend in the Schedule page (StrengthOfSchedule is not a standalone module; SOS classes render within LeagueScheduleView).' },
  { name: 'team', auth: 'public', url: 'modules.php?name=Team&op=team&teamid=1',
    anchor: '.team-page-layout', viewports: ['desktop', 'mobile'],
    notes: 'current-season view uses TableViewDropdown (not ibl-tab links); htmx-tabs VR not applicable' },
  { name: 'team-contracts', auth: 'public', url: 'modules.php?name=Team&op=team&teamid=1&display=contracts',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'],
    notes: 'contracts tab -- exercises contract-hint.js layout; requires update-baselines on first run' },
  { name: 'team-off-def-stats', auth: 'public', url: 'modules.php?name=TeamOffDefStats',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'topics', auth: 'public', url: 'modules.php?name=Topics',
    anchor: '.topics-page', viewports: ['desktop', 'mobile'] },
  { name: 'search-transactions-preset', auth: 'public', url: 'modules.php?name=Search&preset=transactions',
    anchor: '.search-results', viewports: ['desktop', 'mobile'] },
  { name: 'your-account', auth: 'public', url: 'modules.php?name=YourAccount',
    anchor: '.auth-page', viewports: ['desktop', 'mobile'] },
  { name: 'your-account-register', auth: 'public', url: 'modules.php?name=YourAccount&op=new_user',
    anchor: '.auth-page:has(#register-username)', viewports: ['desktop', 'mobile'],
    notes: 'Registration form (RegistrationView), daisyUI d-card/d-input/d-btn. Logged-out only; a logged-in user is redirected away, so the row is public.' },
  { name: 'your-account-forgot-password', auth: 'public', url: 'modules.php?name=YourAccount&op=pass_lost',
    anchor: '.auth-page:has(#reset-email)', viewports: ['desktop', 'mobile'],
    notes: 'Forgot-password form (PasswordResetView), daisyUI d-card/d-input/d-btn. Logged-out only.' },

  // ── Error pages ──────────────────────────────────────────────
  { name: 'error-invalid-module', auth: 'public', url: 'modules.php?name=NonExistentModule',
    anchor: 'article',
    sourceGlobs: ['ibl5/modules.php', 'ibl5/index.php', 'ibl5/themes/**'],
    notes: 'Invalid module name redirects to index.php; captures post-redirect homepage render.' },
  { name: 'error-nonexistent-file', auth: 'public',
    url: 'modules.php?name=Standings&file=nonexistent', anchor: 'body',
    sourceGlobs: ['ibl5/modules.php', 'ibl5/themes/**'],
    notes: 'Nonexistent file renders error message within page layout.' },

  // ── Auth modules ────────────────────────────────────────────
  { name: 'api-keys', auth: 'auth', url: 'modules.php?name=ApiKeys',
    anchor: 'form[action*="ApiKeys"]', viewports: ['desktop', 'mobile'], skipContentCheck: true },
  { name: 'trade-suggestions-tuning-team', auth: 'auth', url: 'modules.php?name=TradeSuggestionsTuning&team=8&status=all',
    anchor: '#tuning-team-8', extraMask: ['#tuning-sim', '.tuning-created-at'], dataDriven: true },
  { name: 'block-fa-admin', auth: 'auth', url: 'block.php',
    anchor: '.block-fa-day-banner', viewports: ['desktop'],
    notes: 'Admin FA blocking interface; discord link color changed (#7289da → var(--discord)).' },
  { name: 'contracts-teams', auth: 'auth', url: 'modules.php?name=Contracts&tab=teams',
    anchor: '.ibl-data-table', viewports: ['desktop', 'mobile'] },
  { name: 'depth-chart-entry', auth: 'auth', url: 'modules.php?name=DepthChartEntry',
    anchor: 'form[name="DepthChartEntry"]', viewports: ['desktop', 'mobile'] },
  { name: 'draft', auth: 'auth', url: 'modules.php?name=Draft',
    anchor: '.draft-container',
    states: [
      { name: 'default', appState: { 'Show Draft Link': 'Yes' } },
      { name: 'in-phase', appState: { 'Current Season Phase': 'Draft' } },
    ],
    viewports: ['desktop', 'mobile'],
    dataDriven: true,
    notes: 'Default state requires Show Draft Link toggle; in-phase renders natively without it.' },
  { name: 'free-agency', auth: 'auth', url: 'modules.php?name=FreeAgency',
    anchor: '.fa-table',
    states: [
      { name: 'default', appState: { 'Current Season Phase': 'Free Agency' } },
      { name: 'out-of-phase', appState: { 'Current Season Phase': 'Regular Season' } },
    ],
    viewports: ['desktop', 'mobile'],
    dataDriven: true },
  { name: 'free-agency-offer', auth: 'auth', url: 'modules.php?name=FreeAgency&pa=negotiate&pid=11',
    anchor: 'form[name="FAOffer"]:has(input.offer-salary-input)',
    states: [{ name: 'default', appState: { 'Current Season Phase': 'Free Agency' } }],
    viewports: ['desktop', 'mobile'],
    notes: 'Free Agency offer page (FreeAgencyOfferView + FreeAgencyFormView), the second daisyUI pilot. pid=11 is the free agent the FA E2E suites negotiate with; the page renders only during the Free Agency phase. The anchor matches the one FAOffer form holding the salary inputs (the same filter as offerForm in tests/e2e/helpers/free-agency.ts); the quick-offer preset forms share the form name.' },
  { name: 'game-boxscore', auth: 'public', url: 'modules.php?name=GameBoxscore&date=2026-02-20&game=1',
    anchor: '[data-team-panel="home"]', viewports: ['desktop', 'mobile'],
    notes: 'Home-team panel is visible by default (home radio checked); away panel starts hidden. Public page, no auth required.' },
  { name: 'negotiation', auth: 'auth', url: 'modules.php?name=Player&pa=negotiate&pid=30',
    anchor: 'form[name="ExtensionOffer"]',
    states: [{ name: 'default', appState: { 'Current Season Phase': 'Regular Season' } }],
    viewports: ['desktop', 'mobile'],
    notes: 'Player-module contract-extension page (NegotiationOfferView). pid=30 "Extension Vet" (Metros, owned by CI user) is renegotiation-eligible (cy=2, yr3 salary 0); the extension feature is gated off during Free Agency, so this row pins the in-season Regular-Season render. Card 1 now hosts the flippable trading card (PR trading-card-negotiate-rookie-option).' },
  { name: 'rookie-option', auth: 'auth', url: 'modules.php?name=Player&pa=rookieoption&pid=200000032',
    anchor: '.card-flip-container',
    states: [{ name: 'default', appState: { 'Current Season Phase': 'Free Agency', 'Current Season Ending Year': '2026' } }],
    viewports: ['desktop', 'mobile'],
    notes: 'Player-module rookie option page (RookieOptionView). pid=200000032 "Rookie Option Target" (Metros tid=1, exp=2, round-1) is eligible in Free Agency. Locks the flippable trading card placement replacing the old small player image (PR trading-card-negotiate-rookie-option).' },
  { name: 'next-sim', auth: 'auth', url: 'modules.php?name=NextSim',
    anchor: '.next-sim-container', extraMask: ['time.local-time'],
    viewports: ['desktop', 'mobile'],
    notes: 'CI user is on Free Agents — position tabs (SG/SF/PF/C) require an assigned team; htmx-tabs VR not applicable under seed data.' },
  { name: 'one-on-one-game', auth: 'auth', url: 'modules.php?name=OneOnOneGame',
    anchor: 'form[name="OneOnOneGame"]', viewports: ['desktop', 'mobile'],
    notes: 'Admin-only game-runner; baseline reflects empty state under CI seed.' },
  { name: 'api-keys-guide', auth: 'auth-regular', url: 'modules.php?name=ApiKeys',
    anchor: '.ibl-card',
    notes: 'Player Export guide (column reference + tips) renders below the Google Sheets card; the API key card is hidden.' },
  { name: 'voting-admin-results', auth: 'auth', url: 'modules.php?name=Voting',
    anchor: '[data-ibl-target-id="Results"]',
    notes: 'Admin-only results expander; .voting-category alone matches every ballot category.' },
  { name: 'trading', auth: 'auth', url: 'modules.php?name=Trading',
    anchor: '.trading-team-select',
    // Pin the phase via cookie override (Season honors TestCookieOverrides).
    // 'Allow Trades' alone is insufficient: areTradesAllowed() short-circuits to
    // false in Playoffs *before* checking that setting, so a concurrent test that
    // transiently writes DB phase=Playoffs (updater-awards, league-control-panel)
    // would hide .trading-team-select. 'Free Agency' matches the CI seed default,
    // so the screenshot baseline is unchanged while making this row immune.
    states: [{ name: 'default', appState: { 'Current Season Phase': 'Free Agency', 'Allow Trades': 'Yes' } }],
    viewports: ['desktop', 'mobile'] },
  { name: 'training-camp-ratings-diff', auth: 'auth', url: 'modules.php?name=TrainingCampRatingsDiff',
    anchor: '.ratings-diff-page', viewports: ['desktop', 'mobile'],
    notes: 'Admin-only; renders the diff table against the CI seed 2025 finals snapshot.' },
  { name: 'league-control-panel', auth: 'auth', url: 'modules.php?name=LeagueControlPanel',
    anchor: '.updater-section__label', viewports: ['desktop', 'mobile'],
    sourceGlobs: ['ibl5/modules/LeagueControlPanel/**', 'ibl5/classes/LeagueControlPanel/**'],
    notes: 'Admin-only standalone page (own <head>, no theme wrapper). Reads phase settings from the DB, not appState, so no states; the VR job DB is freshly seeded (Free Agency, Trivia Off). Anchor is the recolored section label. Requires update-baselines on first run.' },
  { name: 'voting', auth: 'auth', url: 'modules.php?name=Voting',
    anchor: '.voting-form-container', viewports: ['desktop', 'mobile'],
    states: [
      { name: 'default', appState: {} },
      { name: 'eoy-playoffs', appState: { 'Current Season Phase': 'Playoffs', 'EOY Voting': 'On' } },
      { name: 'eoy-draft', appState: { 'Current Season Phase': 'Draft', 'EOY Voting': 'On' } },
      { name: 'eoy-fa', appState: { 'Current Season Phase': 'Free Agency', 'EOY Voting': 'On' } },
    ],
    dataDriven: true },
  { name: 'waivers', auth: 'auth', url: 'modules.php?name=Waivers',
    anchor: '.waivers-page', viewports: ['desktop', 'mobile'],
    states: [
      { name: 'default', appState: {} },
      { name: 'empty', appState: { 'Allow Waiver Moves': 'No' } },
    ],
    dataDriven: true },

  // ── Auth-regular modules ────────────────────────────────────
  { name: 'team-non-admin', auth: 'auth-regular', url: 'modules.php?name=Team&op=team&teamid=1',
    anchor: '.team-page-layout',
    notes: 'Authenticated non-admin viewing another team — exercises nav/personalization deltas vs. public baseline.' },
  { name: 'next-sim-non-admin', auth: 'auth-regular', url: 'modules.php?name=NextSim',
    anchor: '.next-sim-container',
    notes: 'Free-Agents fallback team path. If PHP errors, assertNoPhpErrors fails loudly in first CI run.' },
];

export function snapshotFilename(
  row: VrRow,
  state: StateVariant,
  viewport: Viewport,
  tab?: HtmxTab,
): string {
  const parts: string[] = [row.name];
  if (state.name !== 'default') parts.push(state.name);
  if (tab) parts.push('tab', tab.key);
  if (viewport === 'mobile') parts.push('mobile');
  return parts.join('-') + '.png';
}

export { DEFAULT_STATE };
