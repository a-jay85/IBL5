import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { PNG } from 'pngjs';
import { execFileSync, spawnSync } from 'child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs';
import { tmpdir } from 'os';
import { dirname, join, resolve } from 'path';
import { fileURLToPath } from 'url';
import { buildCompareHtml } from '../e2e/vr-compare-page';
import { MISSING_RENDER_ERROR } from '../e2e/vr-expected-views';

// Drives the real bin/vr-build-gallery as a subprocess (it runs top-level code
// on import), so the gallery.json bytes and the stderr summary line are pinned
// end to end. Every output path is absolute under the OS temp dir, so nothing
// lands in the repo tree.
const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const script = join(repoRoot, 'bin/vr-build-gallery');
const baselinePath = 'ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots/standings.png';

const headSha = execFileSync('git', ['rev-parse', 'HEAD'], {
  cwd: repoRoot,
  encoding: 'utf-8',
}).trim();
const baseline = execFileSync('git', ['show', `HEAD:${baselinePath}`], {
  cwd: repoRoot,
  maxBuffer: 64 * 1024 * 1024,
});

// Subtract `delta` from R, G and B inside the region. A uniform 40-step luma
// shift has min-t of about 0.1515: invisible at the gate's 0.2, visible at the
// strict 0.05, and its 400 pixels clear the 25-pixel floor.
function shiftRegion(png: Buffer, delta = 40, x = 0, y = 0, w = 20, h = 20): Buffer {
  const img = PNG.sync.read(png);
  for (let row = y; row < y + h; row++) {
    for (let col = x; col < x + w; col++) {
      const o = (row * img.width + col) * 4;
      img.data[o] = Math.max(0, img.data[o] - delta);
      img.data[o + 1] = Math.max(0, img.data[o + 1] - delta);
      img.data[o + 2] = Math.max(0, img.data[o + 2] - delta);
    }
  }
  return PNG.sync.write(img);
}

describe('bin/vr-build-gallery', () => {
  let tmp: string;
  let act: string;
  let out: string;
  let json: string;

  beforeEach(() => {
    tmp = mkdtempSync(join(tmpdir(), 'vrbg-'));
    act = join(tmp, 'actuals');
    out = join(tmp, 'gallery');
    json = join(tmp, 'gallery.json');
    mkdirSync(act, { recursive: true });
  });

  afterEach(() => {
    rmSync(tmp, { recursive: true, force: true });
  });

  // Every subprocess env starts from process.env with the self-test stub
  // removed, so a stray VR_SELFTEST_STUB_COMPARER in the caller's shell never
  // leaks into a test that expects the real comparer.
  function run(stub?: string): { stderr: string; status: number | null } {
    const env: NodeJS.ProcessEnv = { ...process.env };
    delete env.VR_SELFTEST_STUB_COMPARER;
    if (stub !== undefined) env.VR_SELFTEST_STUB_COMPARER = stub;
    const res = spawnSync(
      'bun',
      [script, `--base-sha=${headSha}`, `--actuals=${act}`, `--out-dir=${out}`, `--gallery-json=${json}`],
      { cwd: repoRoot, encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'], env },
    );
    return { stderr: res.stderr, status: res.status };
  }

  const writeCell = (suffix: 'a' | 'b', buf: Buffer): void => {
    writeFileSync(join(act, `standings.${suffix}.png`), buf);
  };

  const writeExpected = (body: string): void => {
    writeFileSync(join(act, 'expected-views.json'), body);
  };

  it('G1: identical renders produce an empty gallery and the unchanged summary line', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    const res = run();
    expect(res.status).toBe(0);
    expect(res.stderr).toBe('vr-build-gallery: 0 changed, 0 new, 0 infra/flake\n');
    expect(readFileSync(json, 'utf-8')).toBe(
      JSON.stringify({ changedCells: [], newCells: [], flakeCells: [], renderedCells: 1, comparerSelfTest: 'pass' }, null, 2) + '\n',
    );
  });

  it('writes the comparer self-test marker', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    const res = run();
    expect(res.status).toBe(0);
    expect(JSON.parse(readFileSync(json, 'utf-8')).comparerSelfTest).toBe('pass');
  });

  it('exits 3 with no gallery when the comparer is stubbed to zero', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    const res = run('zero');
    expect(res.status).toBe(3);
    expect(res.stderr).toContain('comparer self-test failed');
    expect(existsSync(json)).toBe(false);
  });

  it('empty VR_SELFTEST_STUB_COMPARER runs the real comparer', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    const res = run('');
    expect(res.status).toBe(0);
    expect(JSON.parse(readFileSync(json, 'utf-8')).comparerSelfTest).toBe('pass');
  });

  it('G5: writes compare.html beside index.html even for an empty gallery', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    const res = run();
    expect(res.status).toBe(0);
    expect(existsSync(join(out, 'compare.html'))).toBe(true);
    expect(readFileSync(join(out, 'compare.html'), 'utf-8')).toBe(buildCompareHtml());
  });

  it('G1b: no actuals records zero rendered cells', () => {
    const res = run();
    expect(res.status).toBe(0);
    expect(JSON.parse(readFileSync(json, 'utf-8')).renderedCells).toBe(0);
  });

  it('G2: a sub-gate recolor surfaces as a changed cell with the lean gallery.json shape', () => {
    const shifted = shiftRegion(baseline);
    writeCell('a', shifted);
    writeCell('b', shifted);
    const res = run();
    expect(res.status).toBe(0);
    expect(res.stderr).toContain('vr-build-gallery: 1 changed, 0 new, 0 infra/flake');
    const parsed = JSON.parse(readFileSync(json, 'utf-8'));
    expect(Object.keys(parsed).sort()).toEqual(['changedCells', 'comparerSelfTest', 'flakeCells', 'newCells', 'renderedCells']);
    expect(Object.keys(parsed.changedCells[0]).sort()).toEqual(['module', 'strict', 'title', 'viewport']);
    expect(parsed.changedCells[0].title).toBe('standings');
    expect(parsed.changedCells[0].viewport).toBe('desktop');
    for (const suffix of ['before', 'after', 'diff']) {
      expect(existsSync(join(out, `standings.${suffix}.png`))).toBe(true);
    }
  });

  it('G3: a strict-unstable cell stays out of the gallery and out of flakeCells', () => {
    writeCell('a', shiftRegion(baseline));
    writeCell('b', baseline);
    const res = run();
    expect(res.stderr).toContain('vr-build-gallery: 0 changed, 0 new, 0 infra/flake');
  });

  it('G4: a missing reload render blocks the strict upgrade', () => {
    writeCell('a', shiftRegion(baseline));
    const res = run();
    expect(res.stderr).toContain('vr-build-gallery: 0 changed, 0 new, 0 infra/flake');
  });

  it('emits strict: true for a strict-only changed cell', () => {
    // standings: a sub-gate recolor only the strict pass sees.
    const strictOnly = shiftRegion(baseline);
    writeCell('a', strictOnly);
    writeCell('b', strictOnly);
    // activity-tracker: a 400x400 block driven to black fails the gate itself.
    const gateTitle = 'activity-tracker';
    const gateBaseline = execFileSync('git', ['show', `HEAD:${dirname(baselinePath)}/${gateTitle}.png`], {
      cwd: repoRoot,
      maxBuffer: 64 * 1024 * 1024,
    });
    const gateChanged = shiftRegion(gateBaseline, 255, 0, 0, 400, 400);
    writeFileSync(join(act, `${gateTitle}.a.png`), gateChanged);
    writeFileSync(join(act, `${gateTitle}.b.png`), gateChanged);
    const res = run();
    expect(res.status).toBe(0);
    const parsed = JSON.parse(readFileSync(json, 'utf-8'));
    const byTitle = new Map<string, Record<string, unknown>>(
      parsed.changedCells.map((c: Record<string, unknown>) => [c.title as string, c]),
    );
    expect(byTitle.get('standings')?.strict).toBe(true);
    expect(byTitle.has(gateTitle)).toBe(true);
    expect(Object.keys(byTitle.get(gateTitle) ?? {})).not.toContain('strict');
  }, 30_000);

  it('G6: an expected view with no render A is listed as failed and renderedCells stays 0', () => {
    writeExpected('{"titles":["standings"]}');
    const res = run();
    expect(res.status).toBe(0);
    expect(res.stderr).toBe('vr-build-gallery: 0 changed, 0 new, 1 infra/flake\n');
    const parsed = JSON.parse(readFileSync(json, 'utf-8'));
    expect(parsed.renderedCells).toBe(0);
    expect(parsed.changedCells).toEqual([]);
    expect(parsed.newCells).toEqual([]);
    expect(Object.keys(parsed).sort()).toEqual(['changedCells', 'comparerSelfTest', 'flakeCells', 'newCells', 'renderedCells']);
    expect(parsed.flakeCells).toHaveLength(1);
    expect(parsed.flakeCells[0].title).toBe('standings');
    expect(parsed.flakeCells[0].viewport).toBe('desktop');
    expect(parsed.flakeCells[0].error).toBe(MISSING_RENDER_ERROR);
    expect(Object.keys(parsed.flakeCells[0]).sort()).toEqual(['error', 'module', 'title', 'viewport']);
  });

  it('G7: expected views that all rendered leave gallery.json byte-identical', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    writeExpected('{"titles":["standings"]}');
    const res = run();
    expect(res.status).toBe(0);
    expect(readFileSync(json, 'utf-8')).toBe(
      JSON.stringify({ changedCells: [], newCells: [], flakeCells: [], renderedCells: 1, comparerSelfTest: 'pass' }, null, 2) + '\n',
    );
  });

  it('G8: one missing view of two is listed as failed beside the rendered one', () => {
    writeCell('a', baseline);
    writeCell('b', baseline);
    writeExpected('{"titles":["standings","api-keys-guide"]}');
    const res = run();
    expect(res.status).toBe(0);
    const parsed = JSON.parse(readFileSync(json, 'utf-8'));
    expect(parsed.renderedCells).toBe(1);
    expect(parsed.changedCells).toEqual([]);
    expect(parsed.flakeCells.map((c: { title: string }) => c.title)).toEqual(['api-keys-guide']);
    expect(parsed.flakeCells[0].error).toBe(MISSING_RENDER_ERROR);
  });

  it.each(['["standings"]', 'not json'])('G9: a malformed expected-views file exits 4 and writes no gallery: %s', (body) => {
    writeExpected(body);
    const res = run();
    expect(res.status).toBe(4);
    expect(res.stderr).toContain('is malformed');
    expect(existsSync(json)).toBe(false);
  });

  it('G10: an expected title outside the manifest is skipped', () => {
    writeExpected('{"titles":["not-a-vr-row"]}');
    const res = run();
    expect(res.status).toBe(0);
    const parsed = JSON.parse(readFileSync(json, 'utf-8'));
    expect(parsed.flakeCells).toEqual([]);
    expect(parsed.renderedCells).toBe(0);
  });
});
