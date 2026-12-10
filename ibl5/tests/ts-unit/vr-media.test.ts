import { describe, it, expect } from 'vitest';
import {
  VIDEO_MAX_BYTES,
  buildConcatList,
  capError,
  finalizeMedia,
  mediaPatch,
  motionFfmpegArgs,
  probeFfmpeg,
} from '../e2e/vr-media';

const ffmpegInput = {
  beforeList: '/tmp/m/before.txt',
  afterList: '/tmp/m/after.txt',
  tileToday: '/tmp/m/today.png',
  tileChange: '/tmp/m/change.png',
  out: '/tmp/m/row.motion.mp4',
  windowMs: 6000,
};

describe('vr-media', () => {
  it('M1 concat list keeps the last pre-t0 frame at 0, drops late frames, repeats the final file', () => {
    const list = buildConcatList(
      [
        { file: '/f/late.jpg', ts: 103 },
        { file: '/f/second.jpg', ts: 102 },
        { file: '/f/stale.jpg', ts: 98 },
        { file: '/f/lead.jpg', ts: 99.5 },
        { file: '/f/first.jpg', ts: 100.5 },
      ],
      100,
      3000,
    );
    expect(list).toBe(
      [
        "file '/f/lead.jpg'",
        'duration 0.500',
        "file '/f/first.jpg'",
        'duration 1.500',
        "file '/f/second.jpg'",
        'duration 1.000',
        "file '/f/second.jpg'",
        '',
      ].join('\n'),
    );
  });

  it('M2 concat list with no frame at or before t0 throws the blank-start error', () => {
    expect(() => buildConcatList([{ file: '/f/a.jpg', ts: 100.1 }], 100, 3000)).toThrow(
      'no frame at or before t0: the blank start is missing',
    );
  });

  it('M3 motionFfmpegArgs returns the exact array with -t 12 for windowMs 6000', () => {
    expect(motionFfmpegArgs(ffmpegInput)).toEqual([
      '-hide_banner', '-loglevel', 'error', '-y',
      '-f', 'concat', '-safe', '0', '-i', '/tmp/m/before.txt',
      '-f', 'concat', '-safe', '0', '-i', '/tmp/m/after.txt',
      '-i', '/tmp/m/today.png',
      '-i', '/tmp/m/change.png',
      '-filter_complex',
      '[0:v]fps=25,scale=640:450:force_original_aspect_ratio=decrease,pad=640:450:(ow-iw)/2:(oh-ih)/2:color=white[a0];[a0][2:v]overlay=8:8[a];[1:v]fps=25,scale=640:450:force_original_aspect_ratio=decrease,pad=640:450:(ow-iw)/2:(oh-ih)/2:color=white[b0];[b0][3:v]overlay=8:8[b];[a][b]hstack=inputs=2,setpts=2.0*PTS[v]',
      '-map', '[v]',
      '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '30',
      '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an',
      '-t', '12',
      '/tmp/m/row.motion.mp4',
    ]);
  });

  it('M3 motionFfmpegArgs throws on a path containing ";"', () => {
    expect(() => motionFfmpegArgs({ ...ffmpegInput, out: '/tmp/m/a;b.mp4' })).toThrow('/tmp/m/a;b.mp4');
  });

  it('M4 probeFfmpeg reports a missing binary', () => {
    expect(probeFfmpeg('/nonexistent/ffmpeg')).toBe('ffmpeg missing at /nonexistent/ffmpeg');
  });

  it('M5 capError enforces the PNG side and video byte caps at the boundary', () => {
    expect(capError('png', { width: 1500, height: 40 })).toBeNull();
    expect(capError('png', { width: 1501, height: 40 })).toBe('close-up 1501x40 exceeds 1500 px a side');
    expect(capError('video', VIDEO_MAX_BYTES)).toBeNull();
    expect(capError('video', VIDEO_MAX_BYTES + 1)).toBe(`video ${VIDEO_MAX_BYTES + 1} bytes exceeds 2 MB cap`);
  });

  it('M6 finalizeMedia fails a close-up with no before side', () => {
    const result = finalizeMedia(
      { label: 'roster-grid', closeup: '.x' },
      (file) => file === 'roster-grid.closeup.png',
    );
    expect(result).toEqual({
      composeCloseup: false,
      patch: {
        closeupStatus: 'failed',
        closeupError: 'no comparison: close-up missing on the before side (before pass: did not run)',
      },
    });
  });

  it('M6 finalizeMedia fails requested motion without an ok status', () => {
    const result = finalizeMedia({ label: 'roster-grid', motion: 'load', beforeStatus: 'failed' }, () => true);
    expect(result).toEqual({
      composeCloseup: false,
      patch: { motionStatus: 'failed', motionError: 'no comparison: no video (before pass: failed)' },
    });
  });

  it('M7 mediaPatch never lets a before-side failure overwrite an after-side failure', () => {
    const after = mediaPatch({}, 'after', 'closeup', { ok: false, error: 'selector missing' });
    expect(after).toEqual({ closeupStatus: 'failed', closeupError: 'after: selector missing' });
    expect(mediaPatch(after, 'before', 'closeup', { ok: false, error: 'timeout' })).toEqual({});
  });

  it('M7 mediaPatch marks motion ok on a before-side success only', () => {
    expect(mediaPatch({}, 'before', 'motion', { ok: true })).toEqual({ motionStatus: 'ok' });
    expect(mediaPatch({}, 'after', 'motion', { ok: true })).toEqual({});
  });
});
