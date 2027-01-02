/**
 * E2E Test State Control helper.
 *
 * Wraps HTTP calls to test-state.php so Playwright tests can set
 * application state (season phase, trades, waivers, trivia, etc.)
 * and restore it after each test.
 */
import type { APIRequestContext } from '@playwright/test';

export type Settings = Record<string, string>;

export interface SetStateResult {
  previous: Settings;
  applied: Settings;
}

export async function getState(
  request: APIRequestContext,
): Promise<Settings> {
  const response = await request.get('test-state.php');
  if (!response.ok()) {
    throw new Error(
      `test-state.php GET failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as Settings;
}

export async function setState(
  request: APIRequestContext,
  settings: Settings,
): Promise<SetStateResult> {
  const response = await request.post('test-state.php', {
    data: settings,
  });
  if (!response.ok()) {
    throw new Error(
      `test-state.php POST failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as SetStateResult;
}

export async function setEoyVotes(
  request: APIRequestContext,
  count: number,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=set-eoy-votes&count=${count}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-eoy-votes failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export async function setLeadersHtm(
  request: APIRequestContext,
  present: boolean,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=set-leaders-htm&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-leaders-htm failed: ${response.status()} ${await response.text()}`,
    );
  }
}

/** Plant a Leaders.htm with stat leader rows, their player, and one filled spot. */
export async function setLeadersHtmWithStatLeader(
  request: APIRequestContext,
  year: number,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=set-leaders-htm&present=1&stat_leader=1&year=${year}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-leaders-htm failed: ${response.status()} ${await response.text()}`,
    );
  }
}

/**
 * Plant a full awards Leaders.htm, plus a voted player it lists without their apostrophe.
 * Pass oldRowsYear to also save the player's All-Rookie spots that year under both spellings.
 */
export async function setLeadersHtmWithAwardTeams(
  request: APIRequestContext,
  oldRowsYear?: number,
): Promise<void> {
  const oldRows = oldRowsYear === undefined ? '' : `&old_rows=1&year=${oldRowsYear}`;
  const response = await request.delete(
    `test-state.php?action=set-leaders-htm&present=1&award_teams=1${oldRows}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-leaders-htm failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export async function setChampion(
  request: APIRequestContext,
  year: number,
  present: boolean,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=set-champion&year=${year}&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-champion failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export async function setAward(
  request: APIRequestContext,
  year: number,
  award: string,
  present: boolean,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=set-award&year=${year}&award=${encodeURIComponent(award)}&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-award failed: ${response.status()} ${await response.text()}`,
    );
  }
}

/** Resets offer 9103 (Stars cash to the Metros) and returns what the last press left behind. */
export async function setCashLegOffer(
  request: APIRequestContext,
  state: 'off' | 'good' | 'no-cash-row',
): Promise<{
  ledger: { team: string; salary_yr1: number }[];
  approvals: string[];
  /** The players `no-cash-row` put in the offer: one from the Stars, then one from the Metros. */
  players: { pid: number; name: string; teamid: number }[];
}> {
  const response = await request.delete(`test-state.php?action=cash-leg-offer&state=${state}`);
  if (!response.ok()) {
    throw new Error(`cash-leg-offer failed: ${response.status()} ${await response.text()}`);
  }
  return response.json();
}

export async function setSeasonDraftPick(
  request: APIRequestContext,
  year: number,
  present: boolean | 'open',
): Promise<void> {
  const value = present === 'open' ? 'open' : present ? '1' : '0';
  const response = await request.delete(
    `test-state.php?action=set-season-draft-pick&year=${year}&present=${value}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-season-draft-pick failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export interface DraftClassRow {
  name: string;
  pos: string;
  age: number;
  college: string;
  drafted: number;
}

export async function getDraftClass(
  request: APIRequestContext,
): Promise<DraftClassRow[]> {
  const response = await request.get('test-state.php?action=get-draft-class');
  if (!response.ok()) {
    throw new Error(
      `test-state.php get-draft-class failed: ${response.status()} ${await response.text()}`,
    );
  }
  return ((await response.json()) as { rows: DraftClassRow[] }).rows;
}

/** Copy ibl_draft_class aside, or put the copy back. An import replaces the whole table. */
export async function setDraftClassSnapshot(
  request: APIRequestContext,
  step: 'snapshot' | 'restore',
): Promise<void> {
  const response = await request.delete(`test-state.php?action=${step}-draft-class`);
  if (!response.ok()) {
    throw new Error(
      `test-state.php ${step}-draft-class failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export async function setStaleTradeOffer(
  request: APIRequestContext,
  present: boolean,
): Promise<{ offer: string; teamid: number | null }> {
  const response = await request.delete(
    `test-state.php?action=stale-trade-offer&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(`stale-trade-offer failed: ${response.status()} ${await response.text()}`);
  }
  return response.json();
}

export interface CashLedgerRow {
  team: string;
  salary_yr1: number;
  cyt: number;
}

export async function setCashTradeOffer(
  request: APIRequestContext,
  present: boolean,
): Promise<{ ledger: CashLedgerRow[] }> {
  const response = await request.delete(
    `test-state.php?action=cash-trade-offer&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(`cash-trade-offer failed: ${response.status()} ${await response.text()}`);
  }
  return response.json();
}

export async function setWaivedTradeOffer(
  request: APIRequestContext,
  present: boolean,
): Promise<{ offer: string; teams: { waived: number | null; other: number | null } }> {
  const response = await request.delete(
    `test-state.php?action=waived-trade-offer&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(`waived-trade-offer failed: ${response.status()} ${await response.text()}`);
  }
  return response.json();
}

export interface AwardRow {
  table_id: number;
  award: string;
  name: string;
  pid?: number | null;
}

export interface SeasonAwards {
  awards: AwardRow[];
  gm_awards: AwardRow[];
}

export async function getAwards(
  request: APIRequestContext,
  year: number,
): Promise<SeasonAwards> {
  const response = await request.get(
    `test-state.php?action=get-awards&year=${year}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php get-awards failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as SeasonAwards;
}

export async function deleteAwardsAfter(
  request: APIRequestContext,
  year: number,
  awardId: number,
  gmId: number,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=delete-awards-after&year=${year}&award_id=${awardId}&gm_id=${gmId}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php delete-awards-after failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export interface PlantedStatLeader {
  /** The player's name in ibl_plr. */
  full_name: string;
  /** The same name as the .car file holds it: cut to 16 characters. */
  car_name: string;
}

/**
 * Plant (or remove) one made-up stat leader with the IBL5.awa and IBL5.car files the
 * season-end import reads. The player is 1st in scoring and in rebounding, and the
 * rebounding spot already holds their cut-off name. Fails if a real file is there.
 */
export async function setStatLeaderFiles(
  request: APIRequestContext,
  year: number,
  present: boolean,
): Promise<PlantedStatLeader> {
  const response = await request.delete(
    `test-state.php?action=set-stat-leader-files&year=${year}&present=${present ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-stat-leader-files failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as PlantedStatLeader;
}

export interface PlrSnapshots {
  /** Phases saved for this player, in alphabetical order. */
  phases: string[];
  /** Snapshot rows for every player in the year. */
  year_total: number;
}

export async function getPlrSnapshots(
  request: APIRequestContext,
  pid: number,
  year: number,
): Promise<PlrSnapshots> {
  const response = await request.get(
    `test-state.php?action=get-plr-snapshots&pid=${pid}&year=${year}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php get-plr-snapshots failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as PlrSnapshots;
}

/** Deletes a player a spec planted. The endpoint accepts only pids 990000-999999. */
export async function deletePlantedPlayer(
  request: APIRequestContext,
  pid: number,
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=delete-planted-player&pid=${pid}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php delete-planted-player failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export async function setPlayerName(
  request: APIRequestContext,
  pid: number,
  name: string,
): Promise<string> {
  const response = await request.delete(
    `test-state.php?action=set-player-name&pid=${pid}&name=${encodeURIComponent(name)}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-player-name failed: ${response.status()} ${await response.text()}`,
    );
  }
  const body = (await response.json()) as { previous: string };
  return body.previous;
}

export async function setDraftPickNotes(
  request: APIRequestContext,
  year: number,
  round: number,
  teampick: string,
  notes: string,
): Promise<string> {
  const response = await request.delete(
    `test-state.php?action=set-draft-pick-notes&year=${year}&round=${round}&teampick=${encodeURIComponent(teampick)}&notes=${encodeURIComponent(notes)}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php set-draft-pick-notes failed: ${response.status()} ${await response.text()}`,
    );
  }
  const body = (await response.json()) as { previous: string };
  return body.previous;
}

export type SavedRowsKey =
  | 'player'
  | 'player-by-name'
  | 'draft-pick'
  | 'demands'
  | 'trade-items'
  | 'pick-owner'
  | 'cash-considerations'
  | 'trade-stories'
  | 'draft-class-row'
  | 'asg-ballot'
  | 'eoy-ballot'
  | 'tradition'
  | 'standings'
  | 'schedule-between'
  | 'auth-user'
  | 'schedule-date'
  | 'box-score-teams-date'
  | 'box-score-players-date'
  | 'player-hist';

export type SavedRow = Record<string, string | number | null>;

/** Reads back the rows a control saved (test-state.php `saved-rows`). */
export async function getSavedRows(
  request: APIRequestContext,
  of: SavedRowsKey,
  params: Record<string, string | number> = {},
): Promise<SavedRow[]> {
  const query = new URLSearchParams({ action: 'saved-rows', of });
  for (const [key, value] of Object.entries(params)) {
    query.set(key, String(value));
  }
  const res = await request.get(`test-state.php?${query.toString()}`);
  if (!res.ok()) {
    throw new Error(`saved-rows ${of} failed: ${res.status()} ${await res.text()}`);
  }
  const body = (await res.json()) as { rows: SavedRow[] };
  return body.rows;
}

/**
 * Overwrites every saved standings record with 0-99, so a spec can prove the next
 * updater press saved new ones. Call snapshotRollover first: restoreRollover puts
 * the old rows back.
 */
export async function falsifyStandings(request: APIRequestContext): Promise<void> {
  const res = await request.post('test-state.php?action=falsify-standings');
  if (!res.ok()) {
    throw new Error(`falsify-standings failed: ${res.status()} ${await res.text()}`);
  }
}

export interface ReadbackTrade {
  offerId: number;
  pid: number;
  pickId: number;
  partnerTeamid: number;
  cash: number;
  cashMaxId: number;
  storyMaxId: number;
}

/** Plants offer 9050 (player, pick and cash) for the accept read-back. */
export async function plantReadbackTrade(request: APIRequestContext): Promise<ReadbackTrade> {
  const res = await request.post('test-state.php?action=trade-readback-plant');
  if (!res.ok()) {
    throw new Error(`trade-readback-plant failed: ${res.status()} ${await res.text()}`);
  }
  return (await res.json()) as ReadbackTrade;
}

/**
 * Undoes plantReadbackTrade. Deletes the offer's cash rows newer than `cashAfterId`, and
 * the accept's news story only when `storyAfterId` (the plant's `storyMaxId`) is given.
 */
export async function restoreReadbackTrade(
  request: APIRequestContext,
  cashAfterId: number,
  storyAfterId: number | null = null,
): Promise<void> {
  const story = storyAfterId === null ? '' : `&storyAfterId=${storyAfterId}`;
  const res = await request.delete(
    `test-state.php?action=trade-readback-restore&cashAfterId=${cashAfterId}${story}`,
  );
  if (!res.ok()) {
    throw new Error(`trade-readback-restore failed: ${res.status()} ${await res.text()}`);
  }
}

/** Adds a trade story naming pid 6, as older trade history would. Returns its sid. */
export async function plantOlderTradeStory(request: APIRequestContext): Promise<number> {
  const res = await request.post('test-state.php?action=trade-readback-story');
  if (!res.ok()) {
    throw new Error(`trade-readback-story failed: ${res.status()} ${await res.text()}`);
  }
  return ((await res.json()) as { sid: number }).sid;
}

/** Deletes the story plantOlderTradeStory added. */
export async function removeOlderTradeStory(request: APIRequestContext, sid: number): Promise<void> {
  const res = await request.delete(`test-state.php?action=trade-readback-story&sid=${sid}`);
  if (!res.ok()) {
    throw new Error(`trade-readback-story delete failed: ${res.status()} ${await res.text()}`);
  }
}

export interface TeamVoteStatus {
  asg_vote: string;
  eoy_vote: string;
  asg_voted: boolean;
  eoy_voted: boolean;
}

export async function getVotes(
  request: APIRequestContext,
  team: string,
): Promise<TeamVoteStatus> {
  const response = await request.get(
    `test-state.php?action=get-votes&team=${encodeURIComponent(team)}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php get-votes failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as TeamVoteStatus;
}

/**
 * Resets the vote flag. Pass `blankBallot` only from a test that submits a new ballot:
 * it wipes the saved one.
 */
export async function resetVote(
  request: APIRequestContext,
  team: string,
  type: 'asg' | 'eoy',
  { blankBallot = false }: { blankBallot?: boolean } = {},
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=reset-vote&team=${encodeURIComponent(team)}&type=${type}${blankBallot ? '&ballot=1' : ''}`,
  );
  if (!response.ok()) {
    throw new Error(
      `test-state.php reset-vote failed: ${response.status()} ${await response.text()}`,
    );
  }
}

export interface SeedResetUser {
  username: string;
  email: string;
  selector: string;
  token: string;
  oldPassword: string;
}

export interface SeedConfirmUser {
  username: string;
  email: string;
  selector: string;
  token: string;
}

/**
 * Seed a VERIFIED `e2e_reset_*` account and return a usable password-reset
 * selector/token pair (minted by delight-auth, since the reset row stores a
 * password_hash digest a raw INSERT cannot reproduce). Clean up with
 * deleteTestUser(request, result.username).
 */
export async function seedResetUser(
  request: APIRequestContext,
): Promise<SeedResetUser> {
  const response = await request.post(
    'test-state.php?action=seed-reset-user',
    { data: {} },
  );
  if (!response.ok()) {
    throw new Error(
      `seed-reset-user failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as SeedResetUser;
}

/**
 * Seed an UNVERIFIED `e2e_confirm_*` account and return the confirmation
 * selector/token pair so the confirm_email success round-trip can run.
 * Clean up with deleteTestUser(request, result.username).
 */
export async function seedConfirmUser(
  request: APIRequestContext,
): Promise<SeedConfirmUser> {
  const response = await request.post(
    'test-state.php?action=seed-confirm-user',
    { data: {} },
  );
  if (!response.ok()) {
    throw new Error(
      `seed-confirm-user failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as SeedConfirmUser;
}

/**
 * Put a contract fixture player on waivers, or take him off, keeping his team.
 * `changed` is 1 when the row moved and 0 when it was already in that state.
 */
export async function setWaivedContractPlayer(
  request: APIRequestContext,
  pid: number,
  waived: boolean,
): Promise<{ changed: number }> {
  const response = await request.delete(
    `test-state.php?action=waived-contract-player&pid=${pid}&waived=${waived ? 1 : 0}`,
  );
  if (!response.ok()) {
    throw new Error(
      `waived-contract-player failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as { changed: number };
}

export type SetStateFn = (settings: Settings) => Promise<SetStateResult>;

/**
 * Creates the legacy DB-mutating appState fixture.
 * Retained for test-state.spec.ts and future DB-mutation use cases.
 */
export function createAppStateFixture() {
  return async ({ request }: { request: APIRequestContext }, use: (fn: SetStateFn) => Promise<void>) => {
    const restoreStack: Settings[] = [];

    const setStateFn: SetStateFn = async (settings) => {
      const result = await setState(request, settings);
      restoreStack.push(result.previous);
      return result;
    };

    await use(setStateFn);

    // Teardown: restore previous values in reverse order
    for (const previous of restoreStack.reverse()) {
      const toRestore: Settings = {};
      for (const [key, value] of Object.entries(previous)) {
        if (value !== null) {
          toRestore[key] = value;
        }
      }
      if (Object.keys(toRestore).length > 0) {
        await setState(request, toRestore);
      }
    }
  };
}

/**
 * Creates a cookie-based appState fixture that eliminates DB race conditions.
 *
 * Instead of mutating ibl_settings rows (which parallel tests can overwrite),
 * this sets a `_test_overrides` cookie that PHP reads per-request. State travels
 * with the request — zero race window, no cleanup needed.
 */
export function createCookieStateFixture() {
  return async (
    { context }: { context: import('@playwright/test').BrowserContext },
    use: (fn: SetStateFn) => Promise<void>,
  ) => {
    let mergedOverrides: Settings = {};

    const setStateFn: SetStateFn = async (settings) => {
      mergedOverrides = { ...mergedOverrides, ...settings };
      const encoded = encodeURIComponent(JSON.stringify(mergedOverrides));
      const baseUrl = process.env.BASE_URL ?? 'http://main.localhost/ibl5/';
      await context.addCookies([{
        name: '_test_overrides',
        value: encoded,
        domain: new URL(baseUrl).hostname,
        path: '/',
      }]);
      return { previous: {}, applied: settings };
    };

    await use(setStateFn);
    // No teardown needed — cookies are scoped to the browser context
  };
}

export interface TraditionAverages {
  teamid: number;
  contract_avg_w: number;
  contract_avg_l: number;
}

export interface PlantedTradition {
  previous: TraditionAverages[];
  /** Highest box score id before the plant. The restore deletes only above it. */
  boxMaxId: number;
}

/** Plant two Metros-Stars seasons of `games` games; returns what restoreTradition needs. */
export async function plantTradition(
  request: APIRequestContext,
  games: 81 | 82,
): Promise<PlantedTradition> {
  const res = await request.post(`test-state.php?action=tradition-plant&games=${games}`);
  if (!res.ok()) {
    throw new Error(`tradition-plant failed: ${res.status()} ${await res.text()}`);
  }
  return (await res.json()) as PlantedTradition;
}

/** Delete the planted seasons and write the saved averages back. */
export async function restoreTradition(
  request: APIRequestContext,
  planted: PlantedTradition,
): Promise<void> {
  const query = new URLSearchParams({
    action: 'tradition-restore',
    boxAfterId: String(planted.boxMaxId),
  });
  for (const row of planted.previous) {
    query.set(`w${row.teamid}`, String(row.contract_avg_w));
    query.set(`l${row.teamid}`, String(row.contract_avg_l));
  }
  const res = await request.delete(`test-state.php?${query.toString()}`);
  if (!res.ok()) {
    throw new Error(`tradition-restore failed: ${res.status()} ${await res.text()}`);
  }
}

export interface TradeNoteOffer {
  offerId: number;
  pid: number;
  name: string;
}

export interface TradeNoteState {
  offerRows: number;
  playerTeamId: number | null;
  noteTeams: string[];
}

async function tradeNoteAction<T>(
  request: APIRequestContext,
  method: 'get' | 'delete',
  query: string,
): Promise<T> {
  const response = await request[method](`test-state.php?action=trade-note-${query}`);
  if (!response.ok()) {
    throw new Error(
      `test-state.php trade-note-${query} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as T;
}

/** Plants a temp player on `sender` and an offer that sends him to `receiver`. */
export async function createTradeNoteOffer(
  request: APIRequestContext,
  sender: string,
  receiver: string,
  waived: boolean,
): Promise<TradeNoteOffer> {
  return tradeNoteAction<TradeNoteOffer>(
    request,
    'delete',
    `create-offer&sender=${sender}&receiver=${receiver}&waived=${waived ? 1 : 0}`,
  );
}

/** A second pending offer for a player who is already in another offer. */
export interface RivalOffer extends TradeNoteOffer {
  /** The sending team, then the receiving team. */
  teams: string[];
}

/** Offers a player from `offerId` to a team outside that offer too. */
export async function createRivalOffer(
  request: APIRequestContext,
  offerId: number,
): Promise<RivalOffer> {
  return tradeNoteAction<RivalOffer>(request, 'delete', `create-rival&offer=${offerId}`);
}

export async function waiveTradeNotePlayer(
  request: APIRequestContext,
  pid: number,
): Promise<void> {
  await tradeNoteAction(request, 'delete', `waive-player&pid=${pid}`);
}

export async function getTradeNoteState(
  request: APIRequestContext,
  offer: TradeNoteOffer,
): Promise<TradeNoteState> {
  return tradeNoteAction<TradeNoteState>(
    request,
    'get',
    `state&offer=${offer.offerId}&pid=${offer.pid}`,
  );
}

export async function cleanUpTradeNoteOffer(
  request: APIRequestContext,
  offer: TradeNoteOffer,
): Promise<void> {
  await tradeNoteAction(request, 'delete', `cleanup&offer=${offer.offerId}&pid=${offer.pid}`);
}
