import type { Page } from '@playwright/test';

/** True for google.com / googleapis.com and their subdomains only. */
export function isGoogleHost(hostname: string): boolean {
  return /(^|\.)(google\.com|googleapis\.com)$/.test(hostname);
}

/**
 * Counts requests the BROWSER sends to Google. The theme self-hosts its fonts, so no page makes an exempt call.
 * PHP's server-side Google calls are invisible here; PHPUnit pins those.
 * The listener reads the request URL only. It never asks request.frame(), so a
 * request from any frame of the page counts.
 * Attach before the first navigation.
 */
export function countGoogleRequests(page: Page): () => number {
  let count = 0;
  page.on('request', (request) => {
    const { hostname } = new URL(request.url());
    if (isGoogleHost(hostname)) {
      count++;
    }
  });
  return () => count;
}
