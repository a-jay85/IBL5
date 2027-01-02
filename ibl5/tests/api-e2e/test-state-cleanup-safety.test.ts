/**
 * Safety-gate tests for the new test-state.php DELETE cleanup endpoints.
 * The delete-test-user endpoint must refuse to wipe accounts whose
 * username does not start with the `e2e_` prefix — a defense-in-depth
 * check in case E2E_TESTING leaks into a non-test environment.
 *
 * Verification row 13 of the Tier 2 E2E hardening plan.
 */

import { describe, test, expect } from 'vitest';

const BASE_URL = process.env.BASE_URL ?? 'http://main.localhost/ibl5/';
const stateUrl = `${BASE_URL.replace(/\/$/, '')}/test-state.php`;

describe('test-state.php cleanup safety gates', () => {
  test('delete-test-user refuses usernames without e2e_ prefix', async () => {
    for (const evil of ['admin', 'A-Jay', 'commish', 'root', '']) {
      const url = `${stateUrl}?action=delete-test-user&username=${encodeURIComponent(evil)}`;
      const res = await fetch(url, { method: 'DELETE' });
      expect(res.status, `username "${evil}" must be refused`).toBe(400);
      const body = await res.json();
      expect(body).toHaveProperty('error');
    }
  });

  test('delete-test-user accepts e2e_ prefix and returns deleted count', async () => {
    // No row with this username exists — endpoint should succeed with deleted=0.
    const url = `${stateUrl}?action=delete-test-user&username=e2e_nonexistent_user`;
    const res = await fetch(url, { method: 'DELETE' });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('deleted');
    expect(body.deleted).toBe(0);
  });

  test('reset-extension refuses pids other than 30', async () => {
    for (const pid of [0, 1, 29, 31, 100]) {
      const res = await fetch(`${stateUrl}?action=reset-extension&pid=${pid}`, { method: 'DELETE' });
      expect(res.status, `pid=${pid} must be refused`).toBe(400);
    }
  });

  test('reset-extension accepts pid=30 and reports reset status', async () => {
    const res = await fetch(`${stateUrl}?action=reset-extension&pid=30`, { method: 'DELETE' });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('reset');
    expect([0, 1]).toContain(body.reset);
  });

  test('reset-draft-order refuses out-of-range years', async () => {
    for (const year of [0, 1899, 2201, 9999]) {
      const res = await fetch(`${stateUrl}?action=reset-draft-order&year=${year}`, { method: 'DELETE' });
      expect(res.status, `year=${year} must be refused`).toBe(400);
    }
  });

  test('reset-draft-order accepts a plausible season year', async () => {
    const res = await fetch(`${stateUrl}?action=reset-draft-order&year=2026`, { method: 'DELETE' });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toHaveProperty('cleared');
    expect(typeof body.cleared).toBe('number');
  });

  test('tradition-plant rejects any game count except 81 and 82', async () => {
    for (const games of [0, 83, 999999]) {
      const res = await fetch(`${stateUrl}?action=tradition-plant&games=${games}`, { method: 'POST' });
      expect(res.status, `games=${games} must be refused`).toBe(400);
      expect(await res.json()).toHaveProperty('error');
    }
  });

  test('trade-readback-restore keeps stories and cash the fixture did not plant', async () => {
    const call = async (method: string, query: string) => {
      const res = await fetch(`${stateUrl}?action=${query}`, { method });
      expect(res.status, `${method} ${query}`).toBe(200);
      return (await res.json()) as Record<string, number> & { rows: Array<Record<string, unknown>> };
    };
    const stories = async () => (await call('GET', 'saved-rows&of=trade-stories&pid=6')).rows;
    const cash = async () => (await call('GET', 'saved-rows&of=cash-considerations')).rows;

    const cashBefore = await cash();
    expect(cashBefore.length, 'the seed holds a cash row').toBeGreaterThan(0);
    const older = (await call('POST', 'trade-readback-story')).sid;
    let newer = 0;
    try {
      const planted = await call('POST', 'trade-readback-plant');
      newer = (await call('POST', 'trade-readback-story')).sid;
      const both = await stories();
      expect(both.map((r) => Number(r.sid))).toEqual(expect.arrayContaining([older, newer]));

      // No planted story id on record, and a cash floor of 0.
      await call('DELETE', 'trade-readback-restore&cashAfterId=0');
      expect(await stories()).toEqual(both);
      expect(await cash()).toEqual(cashBefore);

      await call('POST', 'trade-readback-plant');
      await call('DELETE', `trade-readback-restore&cashAfterId=0&storyAfterId=${planted.storyMaxId}`);
      expect(await stories()).toEqual(both.filter((r) => Number(r.sid) !== newer));
    } finally {
      await call('DELETE', 'trade-readback-restore&cashAfterId=0');
      await call('DELETE', `trade-readback-story&sid=${older}`);
      await call('DELETE', `trade-readback-story&sid=${newer}`);
    }
  });

  test('trade-readback-restore rejects a story id that is not a number', async () => {
    const res = await fetch(`${stateUrl}?action=trade-readback-restore&cashAfterId=0&storyAfterId=x`, { method: 'DELETE' });
    expect(res.status).toBe(400);
  });

  test('tradition-restore keeps box scores from before the plant', async () => {
    const del = (query: string) => fetch(`${stateUrl}?action=${query}`, { method: 'DELETE' });
    const plantRes = await fetch(`${stateUrl}?action=tradition-plant&games=82`, { method: 'POST' });
    expect(plantRes.status).toBe(200);
    const planted = (await plantRes.json()) as {
      previous: Array<{ contract_avg_w: number; contract_avg_l: number }>;
      boxMaxId: number;
    };
    const averages = planted.previous
      .map((row, i) => `w${i + 1}=${row.contract_avg_w}&l${i + 1}=${row.contract_avg_l}`)
      .join('&');
    try {
      expect((await del(`tradition-restore&${averages}`)).status, 'no floor').toBe(400);
      // With a floor above them, the planted games stand in for games that were there first.
      const kept = await del(`tradition-restore&${averages}&boxAfterId=999999999`);
      expect(await kept.json()).toEqual({ deleted: 0 });
    } finally {
      // Two seasons of 82 games, two rows each.
      const gone = await del(`tradition-restore&${averages}&boxAfterId=${planted.boxMaxId}`);
      expect(await gone.json()).toEqual({ deleted: 328 });
    }
  });

  test('clear-shadow-rows refuses without a database snapshot', async () => {
    const res = await fetch(`${stateUrl}?action=clear-shadow-rows`, { method: 'DELETE' });
    expect(res.status).toBe(409);
  });

  test('reset-vote keeps the saved ballot unless asked to blank it', async () => {
    const ballot = async () => (await fetch(`${stateUrl}?action=saved-rows&of=eoy-ballot&team=Stars`)).json();
    const before = (await ballot()) as { rows: Array<Record<string, unknown>> };
    expect(String(before.rows[0]?.mvp_1 ?? ''), 'the seed holds a Stars ballot').not.toBe('');
    const res = await fetch(`${stateUrl}?action=reset-vote&team=Stars&type=eoy`, { method: 'DELETE' });
    expect(res.status).toBe(200);
    expect(await ballot()).toEqual(before);
  });

  test('sim-save-remove deletes only its own archive', async (ctx) => {
    // ci-seed.sql sets the current season ending year to 2026. The rollover
    // actions for 2025 with folder=next write into that same season folder.
    const post = (query: string) => fetch(`${stateUrl}?action=${query}`, { method: 'POST' });
    const del = (query: string) => fetch(`${stateUrl}?action=${query}`, { method: 'DELETE' });
    const folder = async (): Promise<string[]> => {
      const res = await fetch(`${stateUrl}?action=rollover-status&year=2025`);
      return ((await res.json()) as { next_folder: string[] }).next_folder;
    };

    const writableRes = await fetch(`${stateUrl}?action=rollover-backups-writable&year=2025`);
    const { writable } = (await writableRes.json()) as { writable: boolean };
    // A worktree stack mounts backups read-only, so nothing can be planted there.
    // CI grants the write access, so there an unwritable folder is a failure.
    if (process.env.CI) expect(writable, 'CI must be able to write backups').toBe(true);
    if (!writable) ctx.skip();

    try {
      expect((await post('sim-save-plant&year=2026')).status).toBe(200);
      expect(await folder()).toHaveLength(1);
      expect((await del('sim-save-remove&year=2026')).status).toBe(200);
      expect(await folder()).toEqual([]);

      expect((await del('rollover-plant-save&year=2025&folder=next')).status).toBe(200);
      const foreign = await folder();
      expect(foreign).toHaveLength(1);
      expect((await post('sim-save-plant&year=2026')).status).toBe(409);
      expect((await del('sim-save-remove&year=2026')).status).toBe(200);
      expect(await folder()).toEqual(foreign);
    } finally {
      await del('sim-save-remove&year=2026');
      await del('rollover-restore&year=2025');
    }
  });
});
