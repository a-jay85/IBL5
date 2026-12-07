/**
 * The approve-button routes were removed on 2026-12-03 (ADR-0262 Addendum).
 * This proves the REAL express app no longer answers them.
 *
 * Uses the real express, a real temp directory and the global fetch. The only
 * mock is ../config.js, which would otherwise throw at load for lack of env vars.
 */
import { describe, it, expect, beforeAll, afterAll, vi } from 'vitest';
import type { Server } from 'http';
import fs from 'fs';
import os from 'os';
import path from 'path';

const { OWNER } = vi.hoisted(() => ({ OWNER: '283183467804491776' }));

vi.mock('../config.js', () => ({
    config: {
        express: { port: 0 },
        planReview: { ownerDiscordId: OWNER },
    },
}));

import { startExpressServer } from './express.js';

let server: Server;
let port: number;
let tmp: string;
let sendSpy: ReturnType<typeof vi.fn>;

beforeAll(async () => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'retired-routes-'));
    sendSpy = vi.fn(async () => undefined);
    server = startExpressServer({ users: { send: sendSpy } } as never, tmp);
    await new Promise<void>((resolve) => {
        if (server.listening) resolve();
        else server.once('listening', () => { resolve(); });
    });
    const addr = server.address();
    if (!addr || typeof addr === 'string') throw new Error('Unexpected server address');
    port = addr.port;
});

afterAll(async () => {
    await new Promise<void>((resolve, reject) => {
        server.close((err) => { if (err) reject(err); else resolve(); });
    });
    fs.rmSync(tmp, { recursive: true, force: true });
});

function url(p: string) {
    return `http://127.0.0.1:${port}${p}`;
}

async function postJson(p: string, body: unknown) {
    return fetch(url(p), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
    });
}

describe('retired approve routes', () => {
    it('returns 404 for POST /discordApproveDM', async () => {
        const res = await postJson('/discordApproveDM', { pr: 1, head_sha: 'd'.repeat(40) });
        expect(res.status).toBe(404);
        expect(sendSpy).not.toHaveBeenCalled();
    });

    it('returns 404 for GET /approveClicks', async () => {
        const res = await fetch(url('/approveClicks'));
        expect(res.status).toBe(404);
        expect(sendSpy).not.toHaveBeenCalled();
    });

    it('returns 404 for POST /approveClicks/claim', async () => {
        const res = await postJson('/approveClicks/claim', {});
        expect(res.status).toBe(404);
        expect(sendSpy).not.toHaveBeenCalled();
    });

    it('still answers the kept POST /discordPlanReviewDM route', async () => {
        const res = await postJson('/discordPlanReviewDM', {});
        expect(res.status).not.toBe(404);
    });
});
