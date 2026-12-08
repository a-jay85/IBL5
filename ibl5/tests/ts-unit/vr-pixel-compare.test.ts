import { describe, it, expect } from 'vitest';
import { PNG } from 'pngjs';
import { readdirSync, readFileSync } from 'fs';
import { dirname, join, resolve } from 'path';
import { fileURLToPath } from 'url';
import {
  COMPARER_SELFTEST_FIELD,
  COMPARER_SELFTEST_PASS,
  comparerSelfTest,
  galleryComparerSelfTestError,
} from '../e2e/vr-pixel-compare';
import { GATE_PIXEL_THRESHOLD, STRICT_PIXEL_THRESHOLD } from '../e2e/vr-gallery';

// Pins the comparer self-test that bin/vr-build-gallery runs before it trusts
// a single cell verdict (ADR-0062 Update 2026-12-06).
const ibl5Dir = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
const repoRoot = resolve(ibl5Dir, '..');

describe('vr-pixel-compare', () => {
  it('passes with the real comparer at the gate and strict thresholds', () => {
    expect(comparerSelfTest(GATE_PIXEL_THRESHOLD)).toBeNull();
    expect(comparerSelfTest(STRICT_PIXEL_THRESHOLD)).toBeNull();
  });

  it('fails the planted check when the comparer always reports zero', () => {
    const reason = comparerSelfTest(GATE_PIXEL_THRESHOLD, { compare: () => 0 });
    expect(reason).toMatch(/^planted block/);
  });

  it('fails the identical check when the comparer flags every pixel', () => {
    const reason = comparerSelfTest(GATE_PIXEL_THRESHOLD, {
      compare: (_a, _b, _o, w, h) => w * h,
    });
    expect(reason).toMatch(/^identical images/);
  });

  it('fails when the pngjs round trip alters pixel data', () => {
    const reason = comparerSelfTest(GATE_PIXEL_THRESHOLD, {
      roundTrip: (png) => {
        const decoded = PNG.sync.read(PNG.sync.write(png));
        decoded.data[0] = 0;
        return decoded;
      },
    });
    expect(reason).toMatch(/round trip/);
  });

  it('single pixelmatch import under tests/e2e', () => {
    const e2eDir = join(ibl5Dir, 'tests/e2e');
    const importers: string[] = [];
    for (const entry of readdirSync(e2eDir, { recursive: true }) as string[]) {
      if (!entry.endsWith('.ts')) continue;
      const rel = join('tests/e2e', entry);
      if (/from 'pixelmatch'/.test(readFileSync(join(ibl5Dir, rel), 'utf-8'))) importers.push(rel);
    }
    if (/from 'pixelmatch'/.test(readFileSync(join(repoRoot, 'bin/vr-build-gallery'), 'utf-8'))) {
      importers.push('../bin/vr-build-gallery');
    }
    expect(importers.sort()).toEqual(['tests/e2e/vr-pixel-compare.ts']);
  });

  it('classifier jq literal matches the marker constants', () => {
    const classifier = readFileSync(join(repoRoot, 'bin/lib/ui-change-classifier.sh'), 'utf-8');
    expect(classifier).toContain(`.${COMPARER_SELFTEST_FIELD} == "${COMPARER_SELFTEST_PASS}"`);
  });

  it('galleryComparerSelfTestError accepts only the pass string', () => {
    expect(galleryComparerSelfTestError({ comparerSelfTest: 'pass' })).toBeNull();
    for (const bad of [
      {},
      { comparerSelfTest: true },
      { comparerSelfTest: 'fail' },
      { comparerSelfTest: 'pass ' },
      null,
    ]) {
      expect(galleryComparerSelfTestError(bad), JSON.stringify(bad)).toMatch(/^comparerSelfTest is /);
    }
  });
});
