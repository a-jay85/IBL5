/**
 * Delayed-font fixture check for vr-media.ts. Run only through
 * playwright.vr-motion.config.ts inside $PW_IMAGE (needs /usr/bin/ffmpeg).
 */
// eslint-disable-next-line no-restricted-imports -- serves its own page; there is no app console for the base fixture to watch
import { test, expect } from '@playwright/test';
import { execFileSync } from 'child_process';
import { readFileSync, statSync } from 'fs';
import { createServer, type Server } from 'http';
import type { AddressInfo } from 'net';
import { join } from 'path';
import { PNG } from 'pngjs';
import { manualShotFile } from './vr-manual-rows';
import {
  closeupShot,
  composeMotion,
  FFMPEG,
  FFPROBE,
  pngSize,
  recordMotion,
  SLOW_4G,
  VIDEO_MAX_BYTES,
  type Frame,
} from './vr-media';

const SERVER_DELAY_MS = 300;

// F1 reads "text is visible" from dark pixels, so only #hello may paint any
// before a click: the button label and the link are light grey.
const PAGE = `<!doctype html>
<html><head><style>
@font-face { font-family: Slow; src: url(/slow.woff2); font-display: block }
#pop, #away { color: #ccc }
</style></head><body>
<p id="hello" style="font:700 64px Slow, sans-serif;color:#000">Hello font</p>
<button id="pop" type="button" onclick="fetch('/mutate',{method:'POST'});document.getElementById('tip').hidden=false">Open</button>
<div id="tip" hidden>Popup</div>
<a id="away" href="/elsewhere">away</a>
<a href="/elsewhere" hidden><i id="icon">icon</i></a>
<form action="/elsewhere" hidden><button id="bare">Save</button></form>
</body></html>`;

let server: Server;
let url = '';
let posts = 0;

test.beforeAll(async () => {
  server = createServer((req, res) => {
    if (req.url === '/') {
      res.writeHead(200, { 'content-type': 'text/html' }).end(PAGE);
    } else if (req.url === '/slow.woff2') {
      setTimeout(() => res.writeHead(404).end(), SERVER_DELAY_MS);
    } else if (req.url === '/mutate') {
      posts += 1;
      res.writeHead(204).end();
    } else {
      res.writeHead(404).end();
    }
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  url = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
});

test.afterAll(async () => {
  server.closeAllConnections();
  await new Promise((resolve) => server.close(resolve));
});

function greyFrame(video: string, seek: string[]): Buffer {
  return execFileSync(FFMPEG, [
    '-v', 'error', ...seek, '-i', video,
    '-vf', 'scale=64:36,format=gray', '-f', 'rawvideo', '-frames:v', '1', '-',
  ]);
}

function darkPixels(file: string): number {
  const { data } = PNG.sync.read(readFileSync(file));
  let count = 0;
  for (let i = 0; i < data.length; i += 4) {
    if (data[i]! < 100) count += 1;
  }
  return count;
}

test('F1 load video', async ({ context }, testInfo) => {
  const outDir = testInfo.outputPath();
  for (const side of ['before', 'after']) {
    await recordMotion(context, {
      kind: 'load',
      url,
      anchor: '#hello',
      framesDir: join(outDir, 'frames', 'fx', side),
    });
  }
  expect(await composeMotion(context, outDir, 'fx')).toBeNull();

  const video = join(outDir, manualShotFile('fx', 'motion'));
  const codec = execFileSync(
    FFPROBE,
    ['-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', video],
    { encoding: 'utf-8' },
  );
  expect(codec.trim()).toBe('h264');
  const bytes = statSync(video).size;
  console.log(`F1 video size: ${bytes} bytes`);
  expect(bytes).toBeLessThanOrEqual(VIDEO_MAX_BYTES);

  const early = greyFrame(video, ['-ss', '0.1']);
  const late = greyFrame(video, ['-sseof', '-0.3']);
  expect(early.length).toBe(64 * 36);
  expect(late.length).toBe(64 * 36);
  const differing = early.filter((byte, i) => byte !== late[i]).length;
  console.log(`F1 early/late differing bytes: ${differing}`);
  expect(differing).toBeGreaterThan(20);

  const { t0, frames } = JSON.parse(
    readFileSync(join(outDir, 'frames', 'fx', 'after', 'frames.json'), 'utf-8'),
  ) as { t0: number; frames: Frame[] };
  const visible = frames.find((frame) => darkPixels(frame.file) >= 50);
  expect(visible, 'no frame ever showed the text').toBeDefined();
  const appearedMs = (visible!.ts - t0) * 1000;
  console.log(`F1 first text: ${appearedMs.toFixed(0)} ms (${frames.length} after-side frames)`);
  expect(appearedMs).toBeGreaterThanOrEqual(SERVER_DELAY_MS + SLOW_4G.latency);
  expect(appearedMs).toBeLessThanOrEqual(2900);
});

test('F2 closeup', async ({ page }, testInfo) => {
  await page.goto(url);
  // eslint-disable-next-line playwright/no-wait-for-timeout -- outlasts the delayed font; no page state marks its fallback
  await page.waitForTimeout(2000);
  const out = join(testInfo.outputPath(), 'hello.closeup.png');
  await closeupShot(page, '#hello', 'after', out);

  const size = pngSize(readFileSync(out));
  console.log(`F2 close-up: ${size.width}x${size.height}`);
  expect(size.width).toBeLessThan(1280);
  expect(size.height).toBeLessThan(900);
});

test('F3 click safety', async ({ context }, testInfo) => {
  const outDir = testInfo.outputPath();
  await recordMotion(context, {
    kind: 'click',
    url,
    anchor: '#hello',
    target: '#pop',
    framesDir: join(outDir, 'pop'),
  });
  console.log(`F3 posts after click: ${posts}`);
  expect(posts).toBe(0);

  // A link, an icon inside a link, and a form button with no type all leave the page.
  for (const target of ['#away', '#icon', '#bare']) {
    await expect(
      recordMotion(context, { kind: 'click', url, anchor: '#hello', target, framesDir: join(outDir, 'refused') }),
    ).rejects.toThrow('click target would submit or navigate');
  }
});
