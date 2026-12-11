import { describe, it, expect } from 'vitest';
import { PNG } from 'pngjs';
import {
  triageCell,
  buildGalleryHtml,
  type GalleryCell,
} from '../e2e/vr-gallery';

// Build a solid-color PNG of the given size as encoded bytes. The triage logic
// runs the real pixelmatch/pngjs path against these synthetic images — no mocks.
function solidPng(width: number, height: number, rgb: [number, number, number]): Buffer {
  const png = new PNG({ width, height });
  for (let i = 0; i < width * height; i++) {
    const o = i * 4;
    png.data[o] = rgb[0];
    png.data[o + 1] = rgb[1];
    png.data[o + 2] = rgb[2];
    png.data[o + 3] = 255;
  }
  return PNG.sync.write(png);
}

const RED: [number, number, number] = [255, 0, 0];
const BLUE: [number, number, number] = [0, 0, 255];

function hexRgb(hex: string): [number, number, number] {
  return [
    parseInt(hex.slice(1, 3), 16),
    parseInt(hex.slice(3, 5), 16),
    parseInt(hex.slice(5, 7), 16),
  ];
}

// A white canvas with one solid, fully-opaque rectangle. A solid block keeps
// pixelmatch's anti-alias detector from excluding any block pixel, so the
// changed-pixel counts stay deterministic. Default: 50 px of 20000 (0.0025).
function blockPng(
  fg: string,
  block = { x: 10, y: 10, w: 10, h: 5 },
  width = 200,
  height = 100,
): Buffer {
  const png = new PNG({ width, height });
  const [r, g, b] = hexRgb(fg);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const o = (y * width + x) * 4;
      const inside =
        x >= block.x && x < block.x + block.w && y >= block.y && y < block.y + block.h;
      png.data[o] = inside ? r : 255;
      png.data[o + 1] = inside ? g : 255;
      png.data[o + 2] = inside ? b : 255;
      png.data[o + 3] = 255;
    }
  }
  return PNG.sync.write(png);
}

describe('triageCell', () => {
  it('V3a: afterA missing → infra', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: null,
      afterB: solidPng(4, 4, RED),
    });
    expect(res.verdict).toBe('infra');
  });

  it('V3b: no committed baseline → new', () => {
    const res = triageCell({
      before: null,
      afterA: solidPng(4, 4, RED),
      afterB: solidPng(4, 4, RED),
    });
    expect(res.verdict).toBe('new');
  });

  it('V3c: PR renders disagree on size → flake', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, RED),
      afterB: solidPng(8, 8, RED),
    });
    expect(res.verdict).toBe('flake');
  });

  it('V3d: PR renders disagree on pixels (> T) → flake', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, RED),
      afterB: solidPng(4, 4, BLUE),
    });
    expect(res.verdict).toBe('flake');
  });

  it('V3e: baseline dims ≠ render dims → changed, diff is the render itself', () => {
    const afterA = solidPng(8, 8, RED);
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA,
      afterB: solidPng(8, 8, RED),
    });
    expect(res.verdict).toBe('changed');
    expect(res.diff).toEqual(afterA);
    expect(res.changedRatio).toBeUndefined();
  });

  it('V3f: render matches baseline within T → unchanged', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, RED),
      afterB: solidPng(4, 4, RED),
    });
    expect(res.verdict).toBe('unchanged');
  });

  it('V3g: render differs from baseline → changed with diff + ratio', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, BLUE),
      afterB: solidPng(4, 4, BLUE),
    });
    expect(res.verdict).toBe('changed');
    expect(res.diff).toBeInstanceOf(Buffer);
    expect(res.changedRatio).toBeCloseTo(1, 5);
  });

  it('V3h: afterB missing + would-be-changed → demoted to infra', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, BLUE),
      afterB: null,
    });
    expect(res.verdict).toBe('infra');
  });

  it('V3i: afterB missing + unchanged → kept as unchanged', () => {
    const res = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, RED),
      afterB: null,
    });
    expect(res.verdict).toBe('unchanged');
  });

  it('honors a per-cell maxDiffPixelRatio tolerance', () => {
    // One differing pixel out of 16 = ratio 0.0625. With T just above that, it
    // is within tolerance → unchanged; with the default T=0 it would be changed.
    const before = solidPng(4, 4, RED);
    const after = new PNG({ width: 4, height: 4 });
    for (let i = 0; i < 16; i++) {
      const o = i * 4;
      after.data[o] = 255;
      after.data[o + 1] = 0;
      after.data[o + 2] = 0;
      after.data[o + 3] = 255;
    }
    // flip a single pixel to blue
    after.data[0] = 0;
    after.data[2] = 255;
    const afterBuf = PNG.sync.write(after);
    expect(
      triageCell({ before, afterA: afterBuf, afterB: afterBuf, maxDiffPixelRatio: 0.1 }).verdict,
    ).toBe('unchanged');
    expect(
      triageCell({ before, afterA: afterBuf, afterB: afterBuf }).verdict,
    ).toBe('changed');
  });
});

describe('triageCell: #2599 gate-parity characterization', () => {
  it('C1: gray-400→gray-500 text recolor is invisible to gate-parity triage even at T=0', () => {
    const res = triageCell({
      before: blockPng('#9ca3af'),
      afterA: blockPng('#6b7280'),
      afterB: blockPng('#6b7280'),
      maxDiffPixelRatio: 0,
    });
    expect(res.verdict).toBe('unchanged');
  });

  it('C2: accent-500→accent-700 recolor is invisible to gate-parity triage even at T=0', () => {
    const res = triageCell({
      before: blockPng('#f97316'),
      afterA: blockPng('#c2410c'),
      afterB: blockPng('#c2410c'),
      maxDiffPixelRatio: 0,
    });
    expect(res.verdict).toBe('unchanged');
  });

  it('C3: accent-600→accent-800 hover pair clears 0.2 but the 0.005 ratio still swallows a small run', () => {
    const input = {
      before: blockPng('#ea580c'),
      afterA: blockPng('#9a3412'),
      afterB: blockPng('#9a3412'),
    };
    const strictRatio = triageCell({ ...input, maxDiffPixelRatio: 0 });
    expect(strictRatio.verdict).toBe('changed');
    expect(strictRatio.changedRatio).toBeCloseTo(0.0025, 6);
    expect(triageCell({ ...input, maxDiffPixelRatio: 0.005 }).verdict).toBe('unchanged');
  });
});

describe('triageCell: strict review pass', () => {
  const strictInput = (fromHex: string, toHex: string, block?: { x: number; y: number; w: number; h: number }) => ({
    before: blockPng(fromHex, block),
    afterA: blockPng(toHex, block),
    afterB: blockPng(toHex, block),
    maxDiffPixelRatio: 0.005,
    strictReview: true,
  });

  it('S1: gray-400→gray-500 recolor upgrades to changed', () => {
    const res = triageCell(strictInput('#9ca3af', '#6b7280'));
    expect(res.verdict).toBe('changed');
    expect(res.strict).toBe(true);
    expect(res.diff).toBeInstanceOf(Buffer);
    expect(res.changedRatio).toBeCloseTo(0.0025, 6);
  });

  it('S2: accent-500→accent-700 recolor upgrades to changed', () => {
    const res = triageCell(strictInput('#f97316', '#c2410c'));
    expect(res.verdict).toBe('changed');
    expect(res.strict).toBe(true);
  });

  it('S3: accent-600→accent-800 small run swallowed by the ratio upgrades to changed', () => {
    const res = triageCell(strictInput('#ea580c', '#9a3412'));
    expect(res.verdict).toBe('changed');
    expect(res.strict).toBe(true);
  });

  it('S4: strict pass is off by default', () => {
    const { strictReview: _strictReview, ...input } = strictInput('#9ca3af', '#6b7280');
    const res = triageCell(input);
    expect(res.verdict).toBe('unchanged');
    expect(res.strict).toBeUndefined();
  });

  it('S5: half-coverage anti-alias pair is caught', () => {
    expect(triageCell(strictInput('#ced1d7', '#b5b9c0')).verdict).toBe('changed');
  });

  it('S6: quarter-coverage fringe stays below the strict threshold', () => {
    expect(triageCell(strictInput('#e6e8eb', '#dadcdf')).verdict).toBe('unchanged');
  });

  it('S7: sub-threshold jitter stays unchanged', () => {
    expect(triageCell(strictInput('#9ca3af', '#9ba2ae')).verdict).toBe('unchanged');
  });

  it('S8: absolute floor boundary', () => {
    const below = triageCell(strictInput('#9ca3af', '#6b7280', { x: 10, y: 10, w: 4, h: 6 }));
    expect(below.verdict).toBe('unchanged');
    const at = triageCell(strictInput('#9ca3af', '#6b7280', { x: 10, y: 10, w: 5, h: 5 }));
    expect(at.verdict).toBe('changed');
  });

  it('S9: strict-unstable A-vs-B keeps the loose verdict and never becomes flake', () => {
    const res = triageCell({
      before: blockPng('#9ca3af'),
      afterA: blockPng('#6b7280'),
      afterB: blockPng('#9ca3af'),
      maxDiffPixelRatio: 0.005,
      strictReview: true,
    });
    expect(res.verdict).toBe('unchanged');
    expect(res.strict).toBeUndefined();
  });

  it('S10: no second render means no strict upgrade', () => {
    const res = triageCell({ ...strictInput('#9ca3af', '#6b7280'), afterB: null });
    expect(res.verdict).toBe('unchanged');
  });

  it('S11: strict never rewrites a loose changed or flake', () => {
    const changed = triageCell({
      before: solidPng(4, 4, RED),
      afterA: solidPng(4, 4, BLUE),
      afterB: solidPng(4, 4, BLUE),
      strictReview: true,
    });
    expect(changed.verdict).toBe('changed');
    expect(changed.strict).toBeUndefined();
    expect(changed.changedRatio).toBeCloseTo(1, 5);

    expect(
      triageCell({
        before: solidPng(4, 4, RED),
        afterA: solidPng(4, 4, RED),
        afterB: solidPng(4, 4, BLUE),
        strictReview: true,
      }).verdict,
    ).toBe('flake');
    expect(
      triageCell({
        before: solidPng(4, 4, RED),
        afterA: solidPng(4, 4, RED),
        afterB: solidPng(8, 8, RED),
        strictReview: true,
      }).verdict,
    ).toBe('flake');
    expect(
      triageCell({
        before: solidPng(4, 4, RED),
        afterA: solidPng(4, 4, BLUE),
        afterB: null,
        strictReview: true,
      }).verdict,
    ).toBe('infra');
  });
});

describe('buildGalleryHtml', () => {
  const cells: GalleryCell[] = [
    { module: 'Standings', viewport: 'desktop', title: 'standings', verdict: 'changed' },
    { module: 'Team', viewport: 'mobile', title: 'team-roster-mobile', verdict: 'new', isNew: true },
  ];

  it('emits an anchored h3 per cell so comment links can jump to it', () => {
    const html = buildGalleryHtml(cells);
    expect(html).toContain('<h3 id="standings">');
    expect(html).toContain('<h3 id="team-roster-mobile">');
  });

  it('shows before/after/diff for a changed cell, after-only for a new cell', () => {
    const html = buildGalleryHtml(cells);
    expect(html).toContain('src="standings.before.png"');
    expect(html).toContain('src="standings.after.png"');
    expect(html).toContain('src="standings.diff.png"');
    expect(html).toContain('src="team-roster-mobile.after.png"');
    expect(html).not.toContain('src="team-roster-mobile.before.png"');
  });

  it('links the compare page demo pair', () => {
    expect(buildGalleryHtml(cells)).toContain('<a href="compare.html?demo=1">Try the before/after drag slider on a demo pair</a>');
  });

  it('groups cells under a module heading', () => {
    const html = buildGalleryHtml(cells);
    expect(html).toContain('<h2>Standings</h2>');
    expect(html).toContain('<h2>Team</h2>');
  });
});
