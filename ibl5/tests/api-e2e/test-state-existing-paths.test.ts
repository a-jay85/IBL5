/**
 * Characterization tests for ibl5/test-state.php — verifies the existing
 * GET, POST, and `DELETE action=clear-throttle` paths keep responding with
 * the same shapes after PR-A adds new DELETE actions
 * (reset-extension, reset-draft-order, delete-test-user).
 *
 * Verification row 12 of the Tier 2 E2E hardening plan.
 *
 * Path note: the plan literally said `tests/api/test-state-existing-paths.spec.ts`,
 * but `vitest.api.config.ts` only includes `tests/api-e2e/**!/!*.test.ts`. Placed
 * under api-e2e/ with the .test.ts suffix so the existing vitest job picks it up.
 */

import { describe, test, expect } from 'vitest';

const BASE_URL = process.env.BASE_URL ?? 'http://main.localhost/ibl5/';
const stateUrl = `${BASE_URL.replace(/\/$/, '')}/test-state.php`;

describe('test-state.php existing endpoints', () => {
  test('GET returns the ibl_settings dictionary', async () => {
    const res = await fetch(stateUrl);
    expect(res.status).toBe(200);
    expect(res.headers.get('content-type')).toContain('application/json');
    const body = await res.json();
    expect(body).toBeTypeOf('object');
    expect(body).not.toBeNull();
  });

  test('POST with an allow-listed setting returns previous + applied', async () => {
    const res = await fetch(stateUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 'Allow Trades': 'Yes' }),
    });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('previous');
    expect(body).toHaveProperty('applied');
    expect(body.applied).toEqual({ 'Allow Trades': 'Yes' });
  });

  test('POST with an unknown setting returns 400', async () => {
    const res = await fetch(stateUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 'Not A Real Setting': 'x' }),
    });
    expect(res.status).toBe(400);
    const body = await res.json();
    expect(body).toHaveProperty('error');
  });

  test('DELETE action=clear-throttle returns cleared count', async () => {
    const res = await fetch(`${stateUrl}?action=clear-throttle`, { method: 'DELETE' });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('cleared');
    expect(typeof body.cleared).toBe('number');
  });

  test('unsupported method returns 405', async () => {
    const res = await fetch(stateUrl, { method: 'PUT' });
    expect(res.status).toBe(405);
  });

  test('saved-rows returns the seeded demand rows', async () => {
    const res = await fetch(`${stateUrl}?action=saved-rows&of=demands`);
    expect(res.status).toBe(200);
    const body = (await res.json()) as { rows: Array<Record<string, number | string>> };
    expect(body.rows.map((r) => Number(r.pid))).toEqual([10, 11, 12]);
    expect(body.rows.map((r) => Number(r.dem1))).toEqual([800, 500, 400]);
  });

  test('saved-rows rejects an unknown key', async () => {
    const res = await fetch(`${stateUrl}?action=saved-rows&of=ibl_plr`);
    expect(res.status).toBe(400);
  });

  test('saved-rows rejects a missing or non-numeric id', async () => {
    const missing = await fetch(`${stateUrl}?action=saved-rows&of=player`);
    expect(missing.status).toBe(400);
    const injected = await fetch(
      `${stateUrl}?action=saved-rows&of=player&pid=${encodeURIComponent('1 OR 1=1')}`,
    );
    expect(injected.status).toBe(400);
  });

  test('saved-rows binds string values', async () => {
    const res = await fetch(
      `${stateUrl}?action=saved-rows&of=player-by-name&name=${encodeURIComponent("' OR '1'='1")}`,
    );
    expect(res.status).toBe(200);
    const body = (await res.json()) as { rows: unknown[] };
    expect(body.rows).toEqual([]);
  });

  test('saved-rows rejects a missing schedule date or username', async () => {
    const noEnd = await fetch(`${stateUrl}?action=saved-rows&of=schedule-between&from=2026-01-01`);
    expect(noEnd.status).toBe(400);
    const noName = await fetch(`${stateUrl}?action=saved-rows&of=auth-user`);
    expect(noName.status).toBe(400);
  });

  test('falsify-standings refuses without a database snapshot and changes nothing', async () => {
    const readStandings = async () =>
      (await (await fetch(`${stateUrl}?action=saved-rows&of=standings`)).json()) as {
        rows: Array<Record<string, number | string>>;
      };
    const before = await readStandings();
    expect(before.rows.length).toBeGreaterThan(0);
    const res = await fetch(`${stateUrl}?action=falsify-standings`, { method: 'POST' });
    expect(res.status).toBe(409);
    expect(await readStandings()).toEqual(before);
  });
});
