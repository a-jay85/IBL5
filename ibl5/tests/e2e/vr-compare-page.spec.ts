// Browser spec for the VR gallery's before/after drag-slider page
// (vr-compare-page.ts). The page needs no app and no DB: it is served from
// memory on a fake origin with page.route.
import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/base';
import { buildCompareHtml } from './vr-compare-page';

test.use({ storageState: { cookies: [], origins: [] } });

const ORIGIN = 'https://vr-compare.test';
const svg = (w: number, h: number, fill: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="100%" height="100%" fill="${fill}"/></svg>`;
const FILES: Record<string, { body: string; type: string }> = {
  '/v/compare.html': { body: buildCompareHtml(), type: 'text/html' },
  '/v/changed/a.1.before.png': { body: svg(200, 100, '#c00'), type: 'image/svg+xml' },
  '/v/changed/a.1.after.png': { body: svg(200, 100, '#0a0'), type: 'image/svg+xml' },
  '/v/changed/wide.1.before.png': { body: svg(200, 100, '#c00'), type: 'image/svg+xml' },
  '/v/changed/wide.1.after.png': { body: svg(300, 100, '#0a0'), type: 'image/svg+xml' },
  '/v/manual-rows/team-page.before.png': { body: svg(200, 100, '#c00'), type: 'image/svg+xml' },
  '/v/manual-rows/team-page.png': { body: svg(200, 100, '#0a0'), type: 'image/svg+xml' },
};

async function open(page: Page, query: string, requests: string[] = []): Promise<void> {
  await page.route(`${ORIGIN}/**`, (route) => {
    const f = FILES[new URL(route.request().url()).pathname];
    return f ? route.fulfill({ status: 200, contentType: f.type, body: f.body }) : route.fulfill({ status: 404, body: '' });
  });
  page.on('request', (r) => requests.push(r.url()));
  await page.goto(`${ORIGIN}/v/compare.html${query}`);
}

const clipAt = (percent: number) => `inset(0px 0px 0px ${percent}%)`;

// The stage has no width until the before image loads, so a drag must wait for it.
async function stageBox(page: Page): Promise<{ x: number; y: number; width: number; height: number }> {
  await expect(page.locator('#vr-before')).toHaveJSProperty('naturalWidth', 200);
  const box = await page.locator('#vr-stage').boundingBox();
  if (box === null) throw new Error('#vr-stage has no bounding box');
  return box;
}

test('E1: a valid changed shot loads both sides with the divider at 50', async ({ page }) => {
  await open(page, '?shot=changed%2Fa.1');
  await expect(page.locator('#vr-before')).toHaveAttribute('src', 'changed/a.1.before.png');
  await expect(page.locator('#vr-after')).toHaveAttribute('src', 'changed/a.1.after.png');
  await expect(page.locator('#vr-pos')).toHaveValue('50');
  await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(50));
  await expect(page.locator('#vr-title')).toHaveText('changed/a.1');
});

test('E2: dragging on the image moves the divider', async ({ page }) => {
  await open(page, '?shot=changed%2Fa.1');
  const box = await stageBox(page);
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * 0.25, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.75, y, { steps: 10 });
  await page.mouse.up();
  await expect(page.locator('#vr-pos')).toHaveValue('75');
  await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(75));
});

test('E3: dragging past the right edge clamps at 100', async ({ page }) => {
  await open(page, '?shot=changed%2Fa.1');
  const box = await stageBox(page);
  const y = box.y + box.height / 2;
  await page.mouse.move(box.x + box.width * 0.5, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width + 40, y, { steps: 10 });
  await page.mouse.up();
  await expect(page.locator('#vr-pos')).toHaveValue('100');
  await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(100));
});

test('E4: the range input moves the divider from the keyboard', async ({ page }) => {
  await open(page, '?shot=changed%2Fa.1');
  await page.locator('#vr-pos').focus();
  await page.keyboard.press('ArrowLeft');
  await expect(page.locator('#vr-pos')).toHaveValue('49');
  await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(49));
});

test('E5: a hostile or missing shot renders nothing', async ({ context }) => {
  const shots = [
    'javascript:alert(1)',
    '../index',
    'changed/../../index',
    'https://evil.test/x',
    '//evil.test/x',
    'changed/<img src=x onerror=alert(1)>',
    'changed/a.1#x',
    '',
  ];
  const queries = [...shots.map((s) => `?shot=${encodeURIComponent(s)}`), ''];
  for (const query of queries) {
    const page = await context.newPage();
    const dialogs: string[] = [];
    page.on('dialog', (d) => {
      dialogs.push(d.message());
      void d.dismiss();
    });
    const requests: string[] = [];
    await open(page, query, requests);
    await expect(page.locator('#vr-status'), query).toHaveText(
      'No valid shot in this link. Open this page from a pull request link.'
    );
    await expect(page.locator('#vr-view'), query).toBeHidden();
    await expect(page.locator('#vr-before'), query).not.toHaveAttribute('src');
    await expect(page.locator('#vr-title'), query).toHaveText('Before/after slider');
    expect(requests, query).toEqual([`${ORIGIN}/v/compare.html${query}`]);
    expect(dialogs, query).toEqual([]);
    await page.close();
  }
});

test('E6: a manual-row shot maps after to <label>.png', async ({ page }) => {
  await open(page, '?shot=manual-rows%2Fteam-page');
  await expect(page.locator('#vr-after')).toHaveAttribute('src', 'manual-rows/team-page.png');
  await expect(page.locator('#vr-before')).toHaveJSProperty('naturalWidth', 200);
  await expect(page.locator('#vr-after')).toHaveJSProperty('naturalWidth', 200);
  await expect(page.locator('#vr-status')).toHaveText('');
});

test('E7: a missing image says the gallery may be pruned', async ({ page }) => {
  await open(page, '?shot=changed%2Fgone.1');
  await expect(page.locator('#vr-status')).toHaveText('Image missing. Galleries are pruned 7 days after publishing.');
});

test('E8: a size change between before and after is announced', async ({ page }) => {
  await open(page, '?shot=changed%2Fwide.1');
  await expect(page.locator('#vr-status')).toHaveText(
    'Before and after differ in size. The after image is scaled to the before width.'
  );
});
