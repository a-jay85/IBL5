import type { APIRequestContext } from '@playwright/test';

/**
 * Setup and cleanup for a spec that presses "Run Offseason Export".
 *
 * Planting moves the real IBL5 save files aside, changes the season year row and
 * adds a few made-up rows, so use this only in the `mutators` project. Call
 * restoreOffseasonExport before planting and again in afterEach. CI retries a
 * failed test, and a killed worker never reaches afterEach.
 */

export interface PlantedOffseason {
  /** A draft-class player nobody drafted. */
  undrafted_name: string;
  /** A free agent already in the planted .plr. */
  veteran_pid: number;
  /** Two drafted rookies with one name, each with his own draft class row. */
  namesake_pids: [number, number];
  /** An undrafted prospect whose name a different player holds. */
  held_name: string;
}

async function callTestState<T>(
  request: APIRequestContext,
  action: string,
): Promise<T> {
  const response = await request.delete(`test-state.php?action=${action}`);
  if (!response.ok()) {
    throw new Error(
      `test-state.php ${action} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return (await response.json()) as T;
}

export async function plantOffseasonExport(
  request: APIRequestContext,
): Promise<PlantedOffseason> {
  return callTestState<PlantedOffseason>(request, 'offseason-export-plant');
}

export async function restoreOffseasonExport(
  request: APIRequestContext,
): Promise<void> {
  await callTestState(request, 'offseason-export-restore');
}
