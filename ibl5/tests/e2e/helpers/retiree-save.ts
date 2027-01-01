import type { APIRequestContext } from '@playwright/test';

/**
 * Setup and cleanup for specs that import retired players from a made-up save.
 * The file work runs in test-state.php, which refuses to touch a real save.
 */

export interface RetireeRow {
  jsb_pid: number;
  player_name: string;
  retirement_year: number;
}

export interface Retirees {
  /** Every stored row for the made-up players, under any year. */
  planted: RetireeRow[];
  /** All retired players stored under the requested year. */
  year_total: number;
}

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

/**
 * Plant a save for season `year` that lists two made-up retirees. `hisYear` is
 * the last season the save has closed. `listed` is 1 to leave the second retiree
 * out of the .ret.
 */
export async function plantRetireeSave(
  request: APIRequestContext,
  year: number,
  hisYear: number,
  listed: 1 | 2 = 2,
): Promise<void> {
  await callTestState(
    request,
    'delete',
    `plant-retiree-save&year=${year}&his_year=${hisYear}&present=1&listed=${listed}`,
  );
}

/** Remove the planted save and every row the updater stored from it. */
export async function removeRetireeSave(
  request: APIRequestContext,
  year: number,
): Promise<void> {
  await callTestState(
    request,
    'delete',
    `plant-retiree-save&year=${year}&present=0`,
  );
}

export async function getRetirees(
  request: APIRequestContext,
  year: number,
): Promise<Retirees> {
  return callTestState<Retirees>(request, 'get', `get-retirees&year=${year}`);
}
