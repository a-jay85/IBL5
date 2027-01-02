import { test, expect } from '../fixtures/auth';
import type { APIRequestContext } from '@playwright/test';
import { triggerUpdater } from '../helpers/updater';
import { assertNoPhpErrors } from '../helpers/php-errors';
import { falsifyStandings, getSavedRows } from '../helpers/test-state';
import type { SavedRow } from '../helpers/test-state';
import {
  canWriteBackups,
  plantSimSave,
  removeSimSave,
  restoreRollover,
  snapshotRollover,
} from '../helpers/season-rollover';
import type { SimSave } from '../helpers/season-rollover';

/** ci-seed.sql's current season ending year. */
const YEAR = 2026;

/**
 * The updater loading a new game, and the engine shadow run it spawns.
 *
 * `sim-save-plant` puts a save with one newly played game (Stars 103 at Metros
 * 117) and one unplayed game into backups. The specs set every saved record to
 * 0-99, press "Update All The Things", read the saved schedule and box score, check
 * the results pages, work out each team's record from the saved games and compare it
 * with the saved standings and the page, then follow the shadow run.
 *
 * The shadow run goes OUT-OF-BAND (ADR-0037): the updater fires a detached
 * process (ShadowProcessLauncher → runEngineShadow.php) that writes the droppable
 * shadow box-score tables. The unplayed game gives it something to simulate, so
 * the run must end in `N games shadow-simmed`. A `locked` line means an earlier
 * run still holds the lock, and only then does the test press again. A press that
 * starts no run, or whose run dies before its last line, fails the test.
 *
 * In CI a missing binary, a flag that is off or a read-only backups folder fails
 * the run. Only a local *.localhost stack may skip: a worktree stack mounts
 * backups read-only and only docker-compose.ci.yml sets ENGINE_SHADOW_ENABLED.
 *
 * Serial because the updater mutates shared global tables. The describe block
 * snapshots every table first and restores it at the end.
 */
test.describe.configure({ mode: 'serial', timeout: 240_000 });

// The CI job runs Playwright in a container that does not get the CI variable, so
// the host is checked too.
function isLocalStack(baseURL: string | undefined): boolean {
  return !process.env.CI && new URL(baseURL ?? '').hostname.endsWith('.localhost');
}

interface ShadowCounts {
  players: number;
  teams: number;
}

async function countShadowRows(request: APIRequestContext): Promise<ShadowCounts> {
  const resp = await request.get('test-state.php?action=count-shadow-rows');
  expect(resp.ok()).toBeTruthy();
  return (await resp.json()) as ShadowCounts;
}

interface ShadowLog {
  enabled: boolean;
  size: number;
  tail: string;
}

type ShadowOutcome = 'pending' | 'failed' | 'simmed' | 'nothing-to-do' | 'locked';

// Terminal lines written by scripts/runEngineShadow.php (:78 lock, :108 success on
// STDOUT with no prefix, :117 nothing to do, :122 failed). A PHP fatal before the
// script's try block writes none of these, so it is classed as failed too. Order
// matters: the first match wins, and failed is checked first.
const OUTCOME_PATTERNS: ReadonlyArray<readonly [Exclude<ShadowOutcome, 'pending'>, RegExp]> = [
  ['failed', /runEngineShadow: shadow run failed:|PHP (?:Fatal|Parse) error|Uncaught /],
  ['simmed', /^\d+ games shadow-simmed \(seed \d+\) for season \d+$/m],
  ['nothing-to-do', /runEngineShadow: nothing to do:/],
  ['locked', /runEngineShadow: another run holds the lock/],
];

function classifyShadowLog(tail: string): ShadowOutcome {
  return OUTCOME_PATTERNS.find(([, pattern]) => pattern.test(tail))?.[0] ?? 'pending';
}

async function readShadowLog(request: APIRequestContext, offset: number): Promise<ShadowLog> {
  const resp = await request.get(`test-state.php?action=shadow-log&offset=${offset}`);
  expect(resp.ok()).toBeTruthy();
  return (await resp.json()) as ShadowLog;
}

/** Wait for a terminal line among the bytes logged after `from`, and return them. */
async function waitForShadowRun(
  request: APIRequestContext,
  from: number,
  press: string,
): Promise<string> {
  let tail = '';
  await expect
    .poll(
      async () => {
        tail = (await readShadowLog(request, from)).tail;
        return classifyShadowLog(tail);
      },
      {
        timeout: 15_000,
        intervals: [250, 500, 1_000],
        message: `no terminal runEngineShadow line within 15 s of ${press}: the spawn never ran, or its run died`,
      },
    )
    .not.toBe('pending');
  return tail;
}

test.describe('Engine shadow: out-of-band spawn on admin update', () => {
  test('classifies each terminal shadow-log line', () => {
    expect(classifyShadowLog('')).toBe('pending');
    expect(classifyShadowLog('3 games shadow-simmed (seed 42) for season 2026\n')).toBe('simmed');
    expect(
      classifyShadowLog(
        'runEngineShadow: nothing to do: No unplayed games to simulate for season 2026 in the given window.\n',
      ),
    ).toBe('nothing-to-do');
    expect(classifyShadowLog('runEngineShadow: another run holds the lock; skipping.\n')).toBe('locked');
    expect(classifyShadowLog('runEngineShadow: shadow run failed: boom\n')).toBe('failed');
    expect(classifyShadowLog('PHP Fatal error:  Uncaught Error: boom in /x.php:1\n')).toBe('failed');
    expect(
      classifyShadowLog('runEngineShadow: nothing to do: x\nrunEngineShadow: shadow run failed: y\n'),
    ).toBe('failed');
  });

  test('shadow-log serialises the spawn gate and rejects a bad offset', async ({ request }) => {
    const resp = await request.get('test-state.php?action=shadow-log&offset=0');
    expect(resp.status()).toBe(200);
    const raw = await resp.text();
    const log = JSON.parse(raw) as ShadowLog;
    expect(typeof log.enabled).toBe('boolean');
    expect(typeof log.size).toBe('number');
    expect(log.tail.length).toBeLessThanOrEqual(8192);
    // The gate must reach the wire as a JSON boolean: an unset or empty flag is "enabled":false.
    expect(raw).toContain(log.enabled ? '"enabled":true' : '"enabled":false');

    const bad = await request.get('test-state.php?action=shadow-log&offset=abc');
    expect(bad.status()).toBe(400);
  });

  test.describe('with a planted sim save', () => {
    let save: SimSave;
    let planted = false;
    // Log size before the load test's press. Null when that test did not run (--grep).
    let loadPressFrom: number | null = null;
    // Standings rows just before the load test's press. Empty when that test did not run.
    let standingsBefore: SavedRow[] = [];

    test.beforeAll(async ({ request, baseURL }) => {
      // Hooks do not inherit the file timeout, and the table copy is slow.
      test.setTimeout(240_000);
      const writable = await canWriteBackups(request, YEAR);
      const reason = 'backups is read-only on this stack, so no save can be planted';
      // e2e-hygiene-allow: stack-config skip, a local worktree stack mounts backups read-only and CI fails on the next line
      test.skip(!writable && isLocalStack(baseURL), reason);
      expect(writable, reason).toBe(true);
      // A retried run or a killed worker can leave an earlier copy behind.
      await restoreRollover(request, YEAR);
      await snapshotRollover(request);
      planted = true;
      save = await plantSimSave(request, YEAR);
    });

    test.afterAll(async ({ request }) => {
      if (!planted) return;
      test.setTimeout(240_000);
      await removeSimSave(request, YEAR);
      await restoreRollover(request, YEAR);
    });

    test('the updater loads a new game from a save and the results pages show it', async ({
      page,
      request,
    }) => {
      const date = save.playedDate;
      // The seed records could match a real season, so make every one of them wrong.
      await falsifyStandings(request);
      standingsBefore = await getSavedRows(request, 'standings');
      expect(standingsBefore.length).toBeGreaterThan(0);
      expect(new Set(standingsBefore.map((row) => row.league_record))).toEqual(new Set(['0-99']));
      expect(await getSavedRows(request, 'schedule-date', { date })).toHaveLength(0);
      expect(await getSavedRows(request, 'box-score-teams-date', { date })).toHaveLength(0);
      expect(await getSavedRows(request, 'box-score-players-date', { date })).toHaveLength(0);

      loadPressFrom = (await readShadowLog(request, 0)).size;
      await triggerUpdater(request);

      const games = await getSavedRows(request, 'schedule-date', { date });
      expect(games).toHaveLength(1);
      expect(games[0]).toMatchObject({
        visitor_teamid: 2,
        visitor_score: 103,
        home_teamid: 1,
        home_score: 117,
      });
      const boxes = await getSavedRows(request, 'box-score-teams-date', { date });
      expect(boxes.length).toBeGreaterThan(0);
      expect(boxes[0]).toMatchObject({
        visitor_q1_points: 25,
        visitor_q2_points: 25,
        visitor_q3_points: 25,
        visitor_q4_points: 28,
        home_q1_points: 30,
        home_q2_points: 29,
        home_q3_points: 28,
        home_q4_points: 30,
      });
      // The planted player lines of each team add up to that team's score.
      const lines = await getSavedRows(request, 'box-score-players-date', { date });
      const pointsOf = (teamid: number): number =>
        lines
          .filter((line) => Number(line.teamid) === teamid)
          .reduce((sum, line) => sum + Number(line.calc_points), 0);
      expect(pointsOf(2)).toBe(103);
      expect(pointsOf(1)).toBe(117);
      expect(new Set(lines.map((line) => Number(line.game_min)))).toEqual(new Set([48]));

      await page.goto(`modules.php?name=GameBoxscore&date=${date}&game=1`);
      const scoreboard = page.locator('.game-boxscore__scoreboard');
      await expect(scoreboard).toContainText('Stars');
      await expect(scoreboard).toContainText('Metros');
      await expect(scoreboard).toContainText('103');
      await expect(scoreboard).toContainText('117');
      await assertNoPhpErrors(page, 'boxscore of the planted game');

      await page.goto('modules.php?name=Schedule');
      const game = page
        .locator('.schedule-game')
        .filter({ has: page.locator(`a[href*="date=${date}&game=1"]`) });
      await expect(game.locator('.schedule-game__score-link')).toHaveText(['103', '117']);
      await assertNoPhpErrors(page, 'schedule with the planted game');
    });

    test('standings show the records the updater saved, best record first', async ({
      page,
      request,
    }) => {
      expect(
        standingsBefore.length,
        'The load test above saves these rows. Run the whole file instead of this test alone.',
      ).toBeGreaterThan(0);
      const rows = await getSavedRows(request, 'standings');
      expect(rows.map((row) => row.teamid)).toEqual(standingsBefore.map((row) => row.teamid));

      // Work out every record from the played games. The updater counts games from
      // 1 November to 30 May. The press set every record to 0-99 first, so a row it
      // did not save cannot match.
      const games = await getSavedRows(request, 'schedule-between', {
        from: `${YEAR - 1}-11-01`,
        to: `${YEAR}-05-30`,
      });
      const records = new Map(rows.map((row) => [Number(row.teamid), { wins: 0, losses: 0 }]));
      for (const game of games) {
        const visitorScore = Number(game.visitor_score);
        const homeScore = Number(game.home_score);
        const visitor = records.get(Number(game.visitor_teamid));
        const home = records.get(Number(game.home_teamid));
        if (visitorScore === 0 || homeScore === 0 || !visitor || !home) continue;
        const [winner, loser] = visitorScore > homeScore ? [visitor, home] : [home, visitor];
        winner.wins += 1;
        loser.losses += 1;
      }
      const recordOf = (row: SavedRow) => records.get(Number(row.teamid)) ?? { wins: 0, losses: 0 };
      const pctOf = (row: SavedRow): number => {
        const { wins, losses } = recordOf(row);
        return wins / (wins + losses);
      };
      // Games behind the team with the best record of the same conference or division.
      const gamesBehind = (row: SavedRow, grouping: 'conference' | 'division'): number => {
        const leader = rows
          .filter((other) => other[grouping] === row[grouping])
          .reduce((best, other) => (pctOf(other) > pctOf(best) ? other : best));
        const [top, own] = [recordOf(leader), recordOf(row)];
        return (top.wins - top.losses - (own.wins - own.losses)) / 2;
      };
      expect(
        rows.map((row) => ({
          teamid: row.teamid,
          wins: Number(row.wins),
          losses: Number(row.losses),
          record: row.league_record,
          pct: Number(row.pct).toFixed(3),
          conf_gb: Number(row.conf_gb),
          div_gb: Number(row.div_gb),
        })),
        'saved standings equal the records from the played games',
      ).toEqual(
        rows.map((row) => {
          const { wins, losses } = recordOf(row);
          return {
            teamid: row.teamid,
            wins,
            losses,
            record: `${wins}-${losses}`,
            pct: pctOf(row).toFixed(3),
            conf_gb: gamesBehind(row, 'conference'),
            div_gb: gamesBehind(row, 'division'),
          };
        }),
      );
      // Teams with different records are what make the order check below mean something.
      expect(new Set(rows.map((row) => String(row.pct))).size).toBeGreaterThan(1);

      await page.goto('modules.php?name=Standings');
      const regions: ReadonlyArray<readonly [string, 'conference' | 'division', string]> = [
        ['Eastern', 'conference', 'conf_gb'],
        ['Western', 'conference', 'conf_gb'],
        ['Atlantic', 'division', 'div_gb'],
        ['Central', 'division', 'div_gb'],
        ['Midwest', 'division', 'div_gb'],
        ['Pacific', 'division', 'div_gb'],
      ];
      for (const [region, grouping, gbColumn] of regions) {
        const title = `${region} ${grouping === 'conference' ? 'Conference' : 'Division'}`;
        const table = page.locator(`xpath=//h2[normalize-space()="${title}"]/following::table[1]`);
        const inRegion = rows.filter((row) => row[grouping] === region);
        const teamRows = table.locator('tbody tr[data-team-id]');
        await expect(teamRows).toHaveCount(inRegion.length);

        const headers = (await table.locator('thead th').allTextContents()).map((h) => h.trim());
        const recordColumn = headers.indexOf('W-L');
        expect(recordColumn).toBeGreaterThan(0);

        const shown: SavedRow[] = [];
        for (const teamRow of await teamRows.all()) {
          const teamid = Number(await teamRow.getAttribute('data-team-id'));
          const saved = inRegion.find((row) => row.teamid === teamid);
          expect(saved, `team ${teamid} in ${title}`).toBeDefined();
          await expect(teamRow.locator('td').nth(recordColumn)).toHaveText(
            String(saved?.league_record),
          );
          shown.push(saved as SavedRow);
        }

        // Compare sort keys, not team ids: head-to-head may reorder teams that tie
        // on every key.
        const key = (row: SavedRow): number[] => [
          Number(row[gbColumn]),
          -Number(row.pct),
          -(
            Number(row.clinched_league) * 4 +
            Number(row.clinched_conference) * 3 +
            Number(row.clinched_division) * 2 +
            Number(row.clinched_playoffs)
          ),
          -Number(row.wins),
        ];
        const expected = inRegion
          .map(key)
          .sort((x, y) => x.map((v, i) => v - y[i]).find((d) => d !== 0) ?? 0);
        expect(shown.map(key), `order of ${title}`).toEqual(expected);
      }
      await assertNoPhpErrors(page, 'standings after the update');
    });

    test('hitting updateAllTheThings spawns the detached run and it reaches a terminal outcome', async ({
      request,
      baseURL,
    }) => {
      // Skip fast when the engine binary is not installed in this image.
      const readyResp = await request.get('test-state.php?action=engine-binary-ready');
      expect(readyResp.ok()).toBeTruthy();
      const { ready } = (await readyResp.json()) as { ready: boolean };
      // e2e-hygiene-allow: stack-config skip on a local stack only, a local image may predate the engine binary
      test.skip(!ready && isLocalStack(baseURL), 'jsbsim binary not installed in this image');
      expect(ready).toBe(true);

      const start = await readShadowLog(request, 0);
      // e2e-hygiene-allow: stack-config skip, ENGINE_SHADOW_ENABLED is set only by docker-compose.ci.yml so local worktree stacks never spawn the shadow run
      test.skip(
        !start.enabled && isLocalStack(baseURL),
        'ENGINE_SHADOW_ENABLED is off on this stack (only docker-compose.ci.yml sets it), so no shadow run is spawned',
      );
      expect(start.enabled).toBe(true);

      // Trigger the admin update via a CSRF-validated POST (token fetched from the
      // LCP form). We POST rather than click the phase-gated button so this spec
      // never mutates the shared season-phase row. The detached shadow spawn fires
      // at the end of the pipeline.
      //
      // The load test's press spawned a run too. Check how it ended first, so a failed
      // run cannot hide behind this press and its late line cannot count for this press.
      if (loadPressFrom !== null) {
        const loadTail = await waitForShadowRun(request, loadPressFrom, 'the load press');
        expect(['simmed', 'locked'], loadTail).toContain(classifyShadowLog(loadTail));
      }

      // The load press filled the shadow tables, so empty them before each press.
      const pressOnce = async (): Promise<string> => {
        const cleared = await request.delete('test-state.php?action=clear-shadow-rows');
        expect(cleared.ok()).toBeTruthy();
        const from = (await readShadowLog(request, 0)).size;
        await triggerUpdater(request);
        return waitForShadowRun(request, from, 'the updater press');
      };

      // Press again only while the log says another run holds the lock. Any other
      // failure, such as a press that starts no run, throws out of this loop.
      const deadline = Date.now() + 120_000;
      let tail = await pressOnce();
      while (classifyShadowLog(tail) === 'locked' && Date.now() < deadline) {
        tail = await pressOnce();
      }

      const outcome = classifyShadowLog(tail);
      expect(outcome, `shadow run did not sim; log tail:\n${tail}`).toBe('simmed');
      expect(tail.trim().split('\n').pop() ?? '').toMatch(/^1 games shadow-simmed/);

      // The success line prints after the loader writes rows, so one read is enough.
      const after = await countShadowRows(request);
      expect(after.players).toBeGreaterThan(0);
      expect(after.teams).toBeGreaterThan(0);
    });
  });
});
