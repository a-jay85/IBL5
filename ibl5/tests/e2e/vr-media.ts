// Media helpers for the truly-manual visual rows: labeled close-ups and the
// before/after motion video. No Playwright runtime import (types only), because
// bin/vr-review-comment imports this on the host; the browser exports at the
// bottom take a live Page or BrowserContext from the shooter.
import { execFileSync } from 'child_process';
import { existsSync, mkdirSync, readFileSync, statSync, unlinkSync, writeFileSync } from 'fs';
import { join } from 'path';
import type { BrowserContext, Page } from '@playwright/test';
import {
  manualShotFile,
  type ManualRowResult,
  type ManualShotSide,
  type ManualVrRow,
  type MotionKind,
} from './vr-manual-rows';

export const FFMPEG = '/usr/bin/ffmpeg'; // apt ffmpeg in $PW_IMAGE; never /ms-playwright/ffmpeg-* (stripped)
export const FFPROBE = '/usr/bin/ffprobe';
export const SLOW_4G = { offline: false, latency: 563, downloadThroughput: 180_000, uploadThroughput: 84_375 } as const;
export const MOTION_WINDOW_MS: Record<MotionKind, number> = { load: 6000, hover: 3000, click: 3000 };
export const VIDEO_MAX_BYTES = 2 * 1024 * 1024;
export const PNG_MAX_SIDE = 1500;
export const TILE_TEXT = { today: 'Today', new: 'New', change: 'With this change' } as const;

/** ts = CDP screencast metadata.timestamp, seconds. */
export type Frame = { file: string; ts: number };

const SAFE_PATH = /^[A-Za-z0-9_./-]+$/;
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const REQUIRED_FILTERS = ['hstack', 'overlay', 'setpts', 'fps'];
const REQUIRED_ENCODERS = ['libx264'];

// ffmpeg concat-demuxer list for one side of the video. The lead frame is the
// last one at or before t0, so the clip opens on the blank page.
export function buildConcatList(frames: Frame[], t0: number, windowMs: number): string {
  const sorted = [...frames].sort((a, b) => a.ts - b.ts);
  const lead = sorted.filter((f) => f.ts <= t0).pop();
  if (lead === undefined) throw new Error('no frame at or before t0: the blank start is missing');

  const windowSec = windowMs / 1000;
  const kept = [lead, ...sorted.filter((f) => f.ts > t0 && f.ts < t0 + windowSec)];
  const starts = kept.map((f, i) => (i === 0 ? 0 : f.ts - t0));

  const lines: string[] = [];
  let last = '';
  kept.forEach((frame, i) => {
    if (frame.file.includes("'") || frame.file.includes('\n')) {
      throw new Error(`unsafe frame path: ${frame.file}`);
    }
    const end = starts[i + 1] ?? windowSec;
    last = `file '${frame.file}'`;
    lines.push(last, `duration ${(end - starts[i]!).toFixed(3)}`);
  });
  // The concat demuxer ignores the final duration unless the file is repeated.
  lines.push(last);
  return lines.join('\n') + '\n';
}

// Today on the left, With this change on the right, played at half speed.
export function motionFfmpegArgs(o: {
  beforeList: string;
  afterList: string;
  tileToday: string;
  tileChange: string;
  out: string;
  windowMs: number;
}): string[] {
  for (const path of [o.beforeList, o.afterList, o.tileToday, o.tileChange, o.out]) {
    if (!SAFE_PATH.test(path)) throw new Error(`unsafe ffmpeg path: ${path}`);
  }
  const fit =
    'fps=25,scale=640:450:force_original_aspect_ratio=decrease,pad=640:450:(ow-iw)/2:(oh-ih)/2:color=white';
  const filter =
    `[0:v]${fit}[a0];[a0][2:v]overlay=8:8[a];` +
    `[1:v]${fit}[b0];[b0][3:v]overlay=8:8[b];` +
    '[a][b]hstack=inputs=2,setpts=2.0*PTS[v]';
  return [
    '-hide_banner', '-loglevel', 'error', '-y',
    '-f', 'concat', '-safe', '0', '-i', o.beforeList,
    '-f', 'concat', '-safe', '0', '-i', o.afterList,
    '-i', o.tileToday,
    '-i', o.tileChange,
    '-filter_complex', filter,
    '-map', '[v]',
    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '30',
    '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an',
    '-t', String((2 * o.windowMs) / 1000),
    o.out,
  ];
}

/** Null when `bin` can compose the video, else the reason it cannot. */
export function probeFfmpeg(bin: string = FFMPEG): string | null {
  const run = (flag: string): string =>
    execFileSync(bin, ['-hide_banner', flag], { encoding: 'utf-8', timeout: 10_000 });
  let filters: string;
  let encoders: string;
  try {
    filters = run('-filters');
    encoders = run('-encoders');
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return `ffmpeg missing at ${bin}`;
    throw error;
  }
  const lacks = (names: string[], output: string): string[] =>
    names.filter((name) => !new RegExp(`\\b${name}\\b`).test(output));
  const missing = [...lacks(REQUIRED_FILTERS, filters), ...lacks(REQUIRED_ENCODERS, encoders)];
  return missing.length === 0 ? null : `ffmpeg at ${bin} lacks ${missing.join(', ')}`;
}

export function pngSize(buf: Buffer): { width: number; height: number } {
  if (!buf.subarray(0, PNG_SIGNATURE.length).equals(PNG_SIGNATURE)) throw new Error('not a PNG');
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) };
}

export function capError(kind: 'png', size: { width: number; height: number }): string | null;
export function capError(kind: 'video', bytes: number): string | null;
export function capError(kind: 'png' | 'video', value: { width: number; height: number } | number): string | null {
  if (kind === 'png') {
    const size = value as { width: number; height: number };
    return Math.max(size.width, size.height) > PNG_MAX_SIDE
      ? `close-up ${size.width}x${size.height} exceeds ${PNG_MAX_SIDE} px a side`
      : null;
  }
  const bytes = value as number;
  return bytes > VIDEO_MAX_BYTES ? `video ${bytes} bytes exceeds 2 MB cap` : null;
}

// Result fields one capture pass adds for one media kind. The first failure
// stands, so a later pass never overwrites it.
export function mediaPatch(
  prior: Partial<ManualRowResult>,
  side: ManualShotSide,
  what: 'closeup' | 'motion',
  outcome: { ok: true } | { ok: false; error: string },
): Partial<ManualRowResult> {
  if (prior[`${what}Status`] === 'failed') return {};
  if (!outcome.ok) {
    return { [`${what}Status`]: 'failed', [`${what}Error`]: `${side}: ${outcome.error}` };
  }
  // The before pass composes the video, so only its success marks motion ok.
  return what === 'motion' && side === 'before' ? { motionStatus: 'ok' } : {};
}

// Settles each requested media once both passes ran: a one-sided close-up or a
// missing video is a failure, never a silent omission.
export function finalizeMedia(
  row: Partial<ManualRowResult & ManualVrRow>,
  has: (file: string) => boolean,
): { composeCloseup: boolean; patch: Partial<ManualRowResult> } {
  const label = row.label ?? '';
  const beforePass = `(before pass: ${row.beforeStatus ?? 'did not run'})`;
  const patch: Partial<ManualRowResult> = {};
  let composeCloseup = false;

  if (row.closeup !== undefined && row.closeupStatus !== 'failed') {
    const hasBefore = has(manualShotFile(label, 'closeup.before'));
    if (hasBefore && has(manualShotFile(label, 'closeup'))) {
      composeCloseup = true;
    } else {
      const side: ManualShotSide = hasBefore ? 'after' : 'before';
      patch.closeupStatus = 'failed';
      patch.closeupError = `no comparison: close-up missing on the ${side} side ${beforePass}`;
    }
  }

  if (row.motion !== undefined && !(row.motionStatus === 'ok' && has(manualShotFile(label, 'motion')))) {
    patch.motionStatus = 'failed';
    patch.motionError = row.motionError ?? `no comparison: no video ${beforePass}`;
  }

  return { composeCloseup, patch };
}

const TILE_BAND = { before: '#b91c1c', after: '#15803d' } as const;
const FIRST_FRAME_TIMEOUT_MS = 2000;

// `text` is always a TILE_TEXT value, never cell text, so it needs no escaping.
function tileMarkup(text: string, band: string): string {
  return (
    `<div id="t" style="font:700 18px/1.4 system-ui;color:#fff;background:${band};padding:4px 10px">` +
    `${text}</div>`
  );
}

export async function renderTile(
  context: BrowserContext,
  text: string,
  band: string,
  outPath: string,
): Promise<void> {
  const page = await context.newPage();
  try {
    await page.setContent(tileMarkup(text, band));
    await page.locator('#t').screenshot({ path: outPath });
  } finally {
    await page.close();
  }
}

// One element, with its Today / New label stacked above it by the browser.
export async function closeupShot(
  page: Page,
  selector: string,
  side: ManualShotSide,
  outPath: string,
): Promise<void> {
  const png = await page.locator(selector).first().screenshot({ timeout: 10_000 });
  const text = side === 'before' ? TILE_TEXT.today : TILE_TEXT.new;
  const figure = await page.context().newPage();
  try {
    await figure.setContent(
      '<figure id="f" style="margin:0;display:inline-block">' +
        tileMarkup(text, TILE_BAND[side]) +
        `<img style="display:block" src="data:image/png;base64,${png.toString('base64')}">` +
        '</figure>',
    );
    await figure.locator('#f').screenshot({ path: outPath });
  } finally {
    await figure.close();
  }
}

// Screencasts one load, hover or click into framesDir (f-<n>.png + frames.json).
export async function recordMotion(
  context: BrowserContext,
  o: { kind: MotionKind; url: string; anchor: string; target?: string; framesDir: string },
): Promise<void> {
  const page = await context.newPage();
  try {
    // The shooter config reduces motion, which would kill the fade being recorded.
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    const cdp = await context.newCDPSession(page);
    const target = o.target ?? '';

    if (o.kind === 'load') {
      // No page.route here: route-fulfilled requests skip CDP throttling.
      await cdp.send('Network.enable');
      await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });
      await cdp.send('Network.emulateNetworkConditions', SLOW_4G);
      await page.setContent('<body style="margin:0;background:#fff"></body>');
    } else {
      await page.goto(o.url);
      await page.locator(o.anchor).first().waitFor({ state: 'visible' });
      await page.mouse.move(0, 0);
      // eslint-disable-next-line playwright/no-wait-for-timeout -- lets a hover-out fade settle; no page state marks its end
      await page.waitForTimeout(500);
      if (o.kind === 'click') {
        const unsafe = await page
          .locator(target)
          .first()
          .evaluate((el) => {
            // closest(), so an icon inside a link or button counts too.
            if (el.closest('a[href]:not([href^="#"])') !== null) return true;
            const control = el.closest<HTMLButtonElement | HTMLInputElement>('button, input');
            // .type resolves a <button> with no type attribute to 'submit'.
            return control !== null && control.form !== null && ['submit', 'image'].includes(control.type);
          });
        if (unsafe) throw new Error('click target would submit or navigate');
        // A popup click must never POST into the shared seeded DB.
        await page.route('**/*', (route) =>
          route.request().method() === 'GET' ? route.continue() : route.abort(),
        );
      }
      // Before recording, or the scroll a hover or click does on its own lands in the clip.
      await page.locator(target).first().scrollIntoViewIfNeeded();
    }

    mkdirSync(o.framesDir, { recursive: true });
    const frames: Frame[] = [];
    // A throw inside an event handler would not reject this call, so keep it.
    let frameError: Error | undefined;
    let sawFirstFrame: () => void = () => {};
    const firstFrame = new Promise<void>((resolve) => {
      sawFirstFrame = resolve;
    });
    cdp.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
      if (metadata.timestamp === undefined) {
        frameError ??= new Error('screencast frame has no timestamp');
      } else {
        const file = join(o.framesDir, `f-${frames.length}.png`);
        writeFileSync(file, Buffer.from(data, 'base64'));
        frames.push({ file, ts: metadata.timestamp });
        sawFirstFrame();
      }
      // The ack can lose the race with the page closing; nothing waits on it.
      cdp.send('Page.screencastFrameAck', { sessionId }).catch(() => {});
    });
    await cdp.send('Page.startScreencast', {
      format: 'png',
      maxWidth: 1280,
      maxHeight: 900,
      everyNthFrame: 1,
    });

    // A frame older than t0 must exist, so the clip opens on the blank page.
    let timer: NodeJS.Timeout | undefined;
    await Promise.race([
      firstFrame,
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(frameError ?? new Error('no initial frame')), FIRST_FRAME_TIMEOUT_MS);
      }),
    ]).finally(() => clearTimeout(timer));

    const windowMs = MOTION_WINDOW_MS[o.kind];
    // Chrome's frame clock can run a few ms ahead of Node's. Every frame received
    // so far predates the action, so t0 is never earlier than the newest of them.
    const t0 = Math.max(Date.now() / 1000, ...frames.map((f) => f.ts));
    if (o.kind === 'load') await page.goto(o.url, { waitUntil: 'commit' });
    else if (o.kind === 'hover') await page.locator(target).first().hover();
    else await page.locator(target).first().click();
    // eslint-disable-next-line playwright/no-wait-for-timeout -- the recording window itself, not a page-state wait
    await page.waitForTimeout(windowMs);
    await cdp.send('Page.stopScreencast');
    if (frameError !== undefined) throw frameError;

    writeFileSync(join(o.framesDir, 'frames.json'), JSON.stringify({ t0, windowMs, frames }));
  } finally {
    await page.close();
  }
}

// Joins both recorded sides into <label>.motion.mp4. Null on success.
export async function composeMotion(
  context: BrowserContext,
  shotsDir: string,
  label: string,
): Promise<string | null> {
  const unavailable = probeFfmpeg();
  if (unavailable !== null) {
    console.log(`::error::${unavailable}`);
    return unavailable;
  }

  const framesRoot = join(shotsDir, 'frames', label);
  const lists = {
    before: join(framesRoot, 'concat-before.txt'),
    after: join(framesRoot, 'concat-after.txt'),
  };
  let windowMs = 0;
  // After first: the before pass composes, so a missing after side is the news.
  for (const side of ['after', 'before'] as const) {
    const json = join(framesRoot, side, 'frames.json');
    if (!existsSync(json)) return `no comparison: ${side} side recorded no frames`;
    const recorded = JSON.parse(readFileSync(json, 'utf-8')) as {
      t0: number;
      windowMs: number;
      frames: Frame[];
    };
    windowMs = recorded.windowMs;
    writeFileSync(lists[side], buildConcatList(recorded.frames, recorded.t0, recorded.windowMs));
  }

  const tiles = join(shotsDir, 'tiles');
  mkdirSync(tiles, { recursive: true });
  const tileToday = join(tiles, 'today.png');
  const tileChange = join(tiles, 'change.png');
  await renderTile(context, TILE_TEXT.today, TILE_BAND.before, tileToday);
  await renderTile(context, TILE_TEXT.change, TILE_BAND.after, tileChange);

  const out = join(shotsDir, manualShotFile(label, 'motion'));
  execFileSync(
    FFMPEG,
    motionFfmpegArgs({ beforeList: lists.before, afterList: lists.after, tileToday, tileChange, out, windowMs }),
    { timeout: 60_000, stdio: ['ignore', 'ignore', 'pipe'] },
  );

  const tooBig = capError('video', statSync(out).size);
  if (tooBig !== null) unlinkSync(out);
  return tooBig;
}
