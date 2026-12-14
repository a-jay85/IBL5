/**
 * The approve-button routes were removed on 2026-12-03 (ADR-0262 Addendum).
 * The plan-review routes and the plan Queue/Discard buttons were removed once plans stopped waiting for owner review.
 * This proves the REAL express app no longer answers them and the button router ignores a plan button press.
 *
 * Uses the real express and the global fetch. The mocks are ../config.js, which would otherwise throw at load
 * for lack of env vars, and the trade button handler, so a routed press is observable.
 */
import { describe, it, expect, beforeAll, afterAll, vi } from 'vitest';
import type { Server } from 'http';
import type { ButtonInteraction } from 'discord.js';

const { handleTradeButton } = vi.hoisted(() => ({ handleTradeButton: vi.fn() }));

vi.mock('../config.js', () => ({ config: { express: { port: 0 } } }));
vi.mock('../interactions/trade-buttons.js', () => ({ handleTradeButton }));

import { startExpressServer } from './express.js';
import { routeButton } from '../interactions/button-router.js';

let server: Server;
let port: number;
let sendSpy: ReturnType<typeof vi.fn>;

beforeAll(async () => {
    sendSpy = vi.fn(async () => undefined);
    server = startExpressServer({ users: { send: sendSpy } } as never);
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
});

describe('retired plan-review routes', () => {
    it('returns 404 for POST /discordPlanReviewDM', async () => {
        const res = await postJson('/discordPlanReviewDM', { slug: 'x' });
        expect(res.status).toBe(404);
        expect(sendSpy).not.toHaveBeenCalled();
    });
    it('returns 404 for GET /planDecisions', async () => {
        const res = await fetch(url('/planDecisions'));
        expect(res.status).toBe(404);
    });
    it('returns 404 for POST /planDecisions/ack', async () => {
        const res = await postJson('/planDecisions/ack', { ids: [] });
        expect(res.status).toBe(404);
        expect(sendSpy).not.toHaveBeenCalled();
    });
});

describe('kept routes', () => {
    it('still answers the kept GET / route', async () => {
        const res = await fetch(url('/'));
        expect(res.status).toBe(200);
        expect(await res.text()).toBe('ok');
    });
    it('still answers the kept POST /simRecapPublish route', async () => {
        const res = await postJson('/simRecapPublish', {});
        expect(res.status).toBe(202);
    });
});

describe('retired plan buttons', () => {
    it('does not handle a plan_queue_x press', async () => {
        const handled = await routeButton({ customId: 'plan_queue_x' } as unknown as ButtonInteraction);
        expect(handled).toBe(false);
        expect(handleTradeButton).not.toHaveBeenCalled();
    });
});
