import type { APIRequestContext } from '@playwright/test';

/**
 * Setup and cleanup for specs that press "Update All The Things" across a season
 * change. Call them in this order:
 *
 *   restoreRollover -> snapshotRollover -> plantNextSeasonSave -> press -> restoreRollover
 *
 * Call restoreRollover in afterEach, and once more at the start of the test. CI
 * retries a failed test, and a killed worker never reaches afterEach.
 *
 * `year` is always the season ending year BEFORE the rollover. All file work runs
 * in test-state.php as the web user, because the updater creates folders that only
 * that user can remove.
 *
 * The snapshot copies every table, so use this only in the `mutators` project
 * (one worker, its own database).
 */

export interface RolloverStatus {
  /** Files in backups/<season before the rollover>/. */
  current_folder: string[];
  /** Files in backups/<season after the rollover>/. */
  next_folder: string[];
  /** Saved league config teams for the season after the rollover. */
  next_season_config_teams: string[];
}

/** The one made-up team inside every planted save. */
export const PLANTED_TEAM = 'E2E Rollover Team';

async function callTestState<T>(
  request: APIRequestContext,
  method: 'get' | 'delete',
  query: string,
): Promise<T> {
  const response = await request[method](`test-state.php?action=${query}`);
  if (!response.ok()) {
    throw new Error(
      `test-state.php ${query} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as T;
}

/** Copy every table aside. Fails if an earlier copy was never restored. */
export async function snapshotRollover(
  request: APIRequestContext,
): Promise<void> {
  await callTestState(request, 'delete', 'rollover-snapshot');
}

/**
 * Put a made-up save for the season after `year` into a backups folder and return
 * its file name. `folder: 'next'` plants it where it belongs. `withLge: false`
 * makes an archive with no league file in it.
 */
export async function plantNextSeasonSave(
  request: APIRequestContext,
  year: number,
  options: { folder?: 'current' | 'next'; withLge?: boolean } = {},
): Promise<string> {
  const folder = options.folder ?? 'current';
  const lge = (options.withLge ?? true) ? 1 : 0;
  const planted = await callTestState<{ file: string }>(
    request,
    'delete',
    `rollover-plant-save&year=${year}&folder=${folder}&lge=${lge}`,
  );
  return planted.file;
}

export async function getRolloverStatus(
  request: APIRequestContext,
  year: number,
): Promise<RolloverStatus> {
  return callTestState<RolloverStatus>(
    request,
    'get',
    `rollover-status&year=${year}`,
  );
}

/** Put every table back and remove the planted saves and their folders. */
export async function restoreRollover(
  request: APIRequestContext,
  year: number,
): Promise<void> {
  await callTestState(request, 'delete', `rollover-restore&year=${year}`);
}
