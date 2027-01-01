import type { APIRequestContext } from '@playwright/test';
import { describe, expect, it } from 'vitest';
import { rejectOfferSafe } from '../e2e/helpers/trading';

const CLOSED_PAGE = '<div>Trades are not allowed right now.</div>';

function openPage(offerIds: number[]): string {
  const cards = offerIds.map(
    (id) =>
      `<button data-preview-offer="${id}"></button>` +
      '<form name="tradereject"><input name="_csrf_token" value="abc123"></form>',
  );
  return `<div class="trading-review-wrapper">${cards.join('')}</div>`;
}

/** A server whose database has trading closed: only the override cookie opens it. */
function closedServer(offerIds: number[], location: string) {
  const posts: unknown[] = [];
  const cookies: string[] = [];
  const request = {
    storageState: async () => ({
      cookies: [{ name: 'PHPSESSID', value: 's1' }],
      origins: [],
    }),
    get: async (_path: string, options?: { headers?: Record<string, string> }) => {
      const cookie = options?.headers?.Cookie ?? '';
      cookies.push(cookie);
      const override = /_test_overrides=([^;]+)/.exec(cookie)?.[1];
      const open =
        override !== undefined &&
        JSON.parse(decodeURIComponent(override))['Current Season Phase'] === 'Free Agency';
      return {
        ok: () => true,
        status: () => 200,
        text: async () => (open ? openPage(offerIds) : CLOSED_PAGE),
      };
    },
    post: async (_path: string, options: unknown) => {
      posts.push(options);
      return { status: () => 302, headers: () => ({ location }) };
    },
  };
  return { request: request as unknown as APIRequestContext, posts, cookies };
}

describe('rejectOfferSafe with trading closed in the database', () => {
  it('rejects the offer and keeps the session cookie', async () => {
    const server = closedServer([7], '/x?result=trade_rejected');

    await rejectOfferSafe(server.request, 7);

    expect(server.posts).toHaveLength(1);
    expect(server.cookies.every((cookie) => cookie.startsWith('PHPSESSID=s1; '))).toBe(true);
  });

  it('is a no-op for an offer that is already gone', async () => {
    const server = closedServer([], '');

    await rejectOfferSafe(server.request, 7);

    expect(server.posts).toHaveLength(0);
  });

  it('still throws when the reject fails', async () => {
    const server = closedServer([7], '/x?error=nope');

    await expect(rejectOfferSafe(server.request, 7)).rejects.toThrow(
      'cleanup reject of offer 7 failed',
    );
  });
});
