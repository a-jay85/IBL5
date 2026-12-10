// Media helpers for the truly-manual visual rows: labeled close-ups and the
// before/after motion video. Everything here is pure or a host binary probe,
// with no Playwright runtime import, because bin/vr-review-comment imports it
// on the host.
import { execFileSync } from 'child_process';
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
