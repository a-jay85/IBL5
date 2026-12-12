// Browser spec for the VR gallery's before/after drag-slider page
// (vr-compare-page.ts). The page needs no app and no DB: it is served from
// memory on a fake origin with page.route.
import type { Page } from '@playwright/test';
import { test, expect } from './fixtures/base';
import { DEMO_AFTER_SRC, DEMO_BEFORE_SRC, DEMO_TITLE, buildCompareHtml } from './vr-compare-page';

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
  '/v/changed/taller.1.before.png': { body: svg(200, 100, '#c00'), type: 'image/svg+xml' },
  '/v/changed/taller.1.after.png': { body: svg(200, 300, '#0a0'), type: 'image/svg+xml' },
  '/v/changed/shorter.1.before.png': { body: svg(200, 300, '#c00'), type: 'image/svg+xml' },
  '/v/changed/shorter.1.after.png': { body: svg(200, 100, '#0a0'), type: 'image/svg+xml' },
  '/v/changed/huge.1.before.png': { body: svg(1280, 400, '#c00'), type: 'image/svg+xml' },
  '/v/changed/huge.1.after.png': { body: svg(1280, 600, '#0a0'), type: 'image/svg+xml' },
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

test('E13: ?demo=1 loads the built-in red/green pair and fetches nothing', async ({ page }) => {
  const requests: string[] = [];
  await open(page, '?demo=1', requests);
  await expect(page.locator('#vr-title')).toHaveText(DEMO_TITLE);
  await expect(page.locator('#vr-before')).toHaveAttribute('src', DEMO_BEFORE_SRC);
  await expect(page.locator('#vr-after')).toHaveAttribute('src', DEMO_AFTER_SRC);
  await expect(page.locator('#vr-before')).toHaveJSProperty('naturalWidth', 1200);
  await expect(page.locator('#vr-after')).toHaveJSProperty('naturalWidth', 1200);
  await expect(page.locator('#vr-status')).toHaveText('Demo pair: before is red, after is green. Drag the divider to swap them.');
  await expect(page.locator('#vr-links')).toBeHidden();
  await page.locator('#vr-pos').fill('25');
  await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(25));
  expect(requests).toEqual([`${ORIGIN}/v/compare.html?demo=1`]);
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
  await expect(page.locator('#vr-status')).toHaveText('Image missing. The gallery may have been pruned.');
});

test('E8: a size change between before and after is announced', async ({ page }) => {
  await open(page, '?shot=changed%2Fwide.1');
  await expect(page.locator('#vr-status')).toHaveText(
    'Before and after differ in size. The after image is scaled to the before width.'
  );
  // The wider after image must not widen the stage past the before image.
  await expect(page.locator('#vr-stage')).toHaveJSProperty('offsetWidth', 200);
  await expect(page.locator('#vr-after')).toHaveJSProperty('offsetWidth', 200);
});

// Which of the two images a pointer would hit at (xRatio, yPx) inside the stage.
// Hit testing honors clip-path, so a clipped-away image is absent from the list.
async function imagesAt(page: Page, xRatio: number, yPx: number): Promise<string[]> {
  return page.evaluate(
    ([xr, dy]) => {
      const r = document.getElementById('vr-stage')!.getBoundingClientRect();
      return document
        .elementsFromPoint(r.left + r.width * xr, r.top + dy)
        .map((el) => el.id)
        .filter((id) => id === 'vr-before' || id === 'vr-after');
    },
    [xRatio, yPx] as const
  );
}

for (const { shot, beforeHeight, afterHeight } of [
  { shot: 'taller', beforeHeight: 100, afterHeight: 300 },
  { shot: 'shorter', beforeHeight: 300, afterHeight: 100 },
]) {
  test(`E9: a ${shot} after image stays on its own side and off the range input`, async ({ page }) => {
    await open(page, `?shot=changed%2F${shot}.1`);
    for (const id of ['#vr-before', '#vr-after']) {
      await expect(page.locator(id)).toHaveJSProperty('naturalWidth', 200);
    }
    const before = page.locator('#vr-before');
    const after = page.locator('#vr-after');
    await expect(before).toHaveJSProperty('offsetHeight', beforeHeight);
    await expect(after).toHaveJSProperty('offsetHeight', afterHeight);

    // The stage takes the taller height, so the range input starts below both images.
    const box = await stageBox(page);
    expect(box.width).toBe(200);
    expect(box.height).toBe(300);
    const range = await page.locator('#vr-pos').boundingBox();
    expect(range!.y).toBeGreaterThanOrEqual(box.y + 300);

    // Divider at 50: each half shows its own image only, and the strip below the
    // shorter image shows neither one's counterpart.
    expect(await imagesAt(page, 0.25, 50)).toEqual(['vr-before']);
    expect(await imagesAt(page, 0.75, 50)).toEqual(['vr-after']);
    expect(await imagesAt(page, 0.25, 200)).toEqual(beforeHeight > 200 ? ['vr-before'] : []);
    expect(await imagesAt(page, 0.75, 200)).toEqual(afterHeight > 200 ? ['vr-after'] : []);

    // A real click near the left end of the input lands on the input.
    await page.mouse.click(range!.x + range!.width * 0.1, range!.y + range!.height / 2);
    await expect(page.locator('#vr-pos')).toBeFocused();
    expect(Number(await page.locator('#vr-pos').inputValue())).toBeLessThan(20);

    // The outer edges hide one side in full.
    await page.locator('#vr-pos').fill('100');
    expect(await imagesAt(page, 0.75, 50)).toEqual(['vr-before']);
    await page.locator('#vr-pos').fill('0');
    expect(await imagesAt(page, 0.25, 50)).toEqual(['vr-after']);
  });
}

test('E10: a shot wider than the viewport shrinks to fit', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 700 });
  await open(page, '?shot=changed%2Fhuge.1');
  await expect(page.locator('#vr-before')).toHaveJSProperty('naturalWidth', 1280);
  await expect(page.locator('#vr-after')).toHaveJSProperty('naturalWidth', 1280);
  // 375 minus the 12px body margin on each side.
  for (const id of ['#vr-stage', '#vr-before', '#vr-after']) {
    await expect(page.locator(id)).toHaveJSProperty('offsetWidth', 351);
  }
});

// Touch goes through CDP so Chromium runs its real gesture detection: a vertical
// swipe becomes a page scroll and the page gets pointercancel.
type TouchStep = { x: number; y: number };
async function touchSwipe(page: Page, from: TouchStep, to: TouchStep, steps = 10): Promise<void> {
  const cdp = await page.context().newCDPSession(page);
  const send = (type: 'touchStart' | 'touchMove' | 'touchEnd', p?: TouchStep) =>
    cdp.send('Input.dispatchTouchEvent', { type, touchPoints: p === undefined ? [] : [{ x: p.x, y: p.y }] });
  await send('touchStart', from);
  for (let i = 1; i <= steps; i++) {
    await send('touchMove', { x: from.x + ((to.x - from.x) * i) / steps, y: from.y + ((to.y - from.y) * i) / steps });
  }
  await send('touchEnd');
  await cdp.detach();
}

test.describe('touch', () => {
  test.use({ hasTouch: true, viewport: { width: 375, height: 200 } });

  test('E11: a vertical touch swipe scrolls the page and leaves the divider alone', async ({ page }) => {
    await open(page, '?shot=changed%2Ftaller.1');
    const box = await stageBox(page);
    const x = box.x + 60;
    await touchSwipe(page, { x, y: 180 }, { x, y: 40 });
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
    await expect(page.locator('#vr-pos')).toHaveValue('50');
    await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(50));
  });

  test('E12: a sideways touch drag still moves the divider', async ({ page }) => {
    await open(page, '?shot=changed%2Ftaller.1');
    const box = await stageBox(page);
    const y = box.y + 50;
    await touchSwipe(page, { x: box.x + box.width * 0.25, y }, { x: box.x + box.width * 0.75, y });
    await expect(page.locator('#vr-pos')).toHaveValue('75');
    await expect(page.locator('#vr-after')).toHaveCSS('clip-path', clipAt(75));
  });
});
