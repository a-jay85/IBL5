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

export interface CollegeLookupState {
  /** ibl_college_lookups.status, or null when the row is gone. */
  status: string | null;
  /** The saved college of each draft class row with the name, in id order. */
  colleges: string[];
  /** The saved college of each planted player with the name, in pid order. */
  player_colleges: string[];
}

async function collegeLookupCall(
  request: APIRequestContext,
  method: 'POST' | 'GET' | 'DELETE',
  query: string,
): Promise<unknown> {
  const response = await request.fetch(`test-state.php?action=${query}`, {
    method,
  });
  if (!response.ok()) {
    throw new Error(
      `test-state.php ${query} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return response.json();
}

/**
 * Seed one 'Duke' suggestion with blank-college prospects and ibl_plr players, all
 * named `name`. The suggestion and the players are for the draft `yearsAgo` years
 * before the current one. `playerCollege` is the college the players already hold.
 */
export async function seedCollegeLookup(
  request: APIRequestContext,
  name: string,
  prospects: 0 | 1 | 2,
  {
    yearsAgo = 0,
    players = 0,
    playerCollege = '',
  }: { yearsAgo?: number; players?: 0 | 1 | 2; playerCollege?: string } = {},
): Promise<void> {
  await collegeLookupCall(
    request,
    'POST',
    `seed-college-lookup&name=${encodeURIComponent(name)}&prospects=${prospects}&years_ago=${yearsAgo}&players=${players}&player_college=${encodeURIComponent(playerCollege)}`,
  );
}

export async function getCollegeLookup(
  request: APIRequestContext,
  name: string,
): Promise<CollegeLookupState> {
  return (await collegeLookupCall(
    request,
    'GET',
    `get-college-lookup&name=${encodeURIComponent(name)}`,
  )) as CollegeLookupState;
}

export async function deleteCollegeLookup(
  request: APIRequestContext,
  name: string,
): Promise<void> {
  await collegeLookupCall(
    request,
    'DELETE',
    `delete-college-lookup&name=${encodeURIComponent(name)}`,
  );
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

export async function resetVote(
  request: APIRequestContext,
  team: string,
  type: 'asg' | 'eoy',
): Promise<void> {
  const response = await request.delete(
    `test-state.php?action=reset-vote&team=${encodeURIComponent(team)}&type=${type}`,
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

export interface CollegeFill {
  approved_college: string;
  /** Saved colleges in pid order: two namesakes, then a uniquely named player. */
  colleges: string[];
}

async function fixtureCall<T>(
  request: APIRequestContext,
  method: 'GET' | 'DELETE',
  action: string,
): Promise<T> {
  const response = await request.fetch(`test-state.php?action=${action}`, {
    method,
  });
  if (!response.ok()) {
    throw new Error(
      `test-state.php ${action} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as T;
}

/** Plant drafted players with blank colleges and approved lookups for their names. */
export async function plantCollegeFill(
  request: APIRequestContext,
): Promise<CollegeFill> {
  return fixtureCall<CollegeFill>(request, 'DELETE', 'college-fill-plant');
}

export async function getCollegeFill(
  request: APIRequestContext,
): Promise<CollegeFill> {
  return fixtureCall<CollegeFill>(request, 'GET', 'get-college-fill');
}

export async function removeCollegeFill(
  request: APIRequestContext,
): Promise<void> {
  await fixtureCall(request, 'DELETE', 'college-fill-restore');
}

export interface DraftClassColleges {
  approved_college: string;
  rows: { name: string; college: string }[];
}

/** Save ibl_draft_class and plant approved lookups for a unique and a shared name. */
export async function plantDraftClassImport(
  request: APIRequestContext,
): Promise<void> {
  await fixtureCall(request, 'DELETE', 'draft-class-plant');
}

export async function getDraftClassColleges(
  request: APIRequestContext,
): Promise<DraftClassColleges> {
  return fixtureCall<DraftClassColleges>(
    request,
    'GET',
    'get-draft-class-colleges',
  );
}

/** Put the saved draft class back. Safe to call at any time. */
export async function restoreDraftClass(
  request: APIRequestContext,
): Promise<void> {
  await fixtureCall(request, 'DELETE', 'draft-class-restore');
}
