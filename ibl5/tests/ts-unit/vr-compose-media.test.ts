import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { PNG } from 'pngjs';
import { spawnSync } from 'child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs';
import { tmpdir } from 'os';
import { dirname, join, resolve } from 'path';
import { fileURLToPath } from 'url';

// Drives the real bin/vr-review-comment --compose-manual as a subprocess, so the
// rewritten rows file and the close-up composite are pinned end to end.
const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
const script = join(repoRoot, 'bin/vr-review-comment');

type Row = {
  label: string;
  closeupStatus?: string;
  closeupError?: string;
  motionStatus?: string;
  motionError?: string;
};

function solid(width: number, height: number): Buffer {
  const img = new PNG({ width, height });
  img.data.fill(255);
  return PNG.sync.write(img);
}

describe('bin/vr-review-comment --compose-manual media', () => {
  let tmp: string;
  let dir: string;
  let json: string;

  beforeEach(() => {
    tmp = mkdtempSync(join(tmpdir(), 'vrcm-'));
    dir = join(tmp, 'manual-rows');
    json = join(tmp, 'rows.json');
    mkdirSync(dir, { recursive: true });
  });

  afterEach(() => {
    rmSync(tmp, { recursive: true, force: true });
  });

  function run(rows: Record<string, unknown>[]): { stdout: string; rows: Row[] } {
    const base = { row: '1', status: 'ok', beforeStatus: 'ok' };
    writeFileSync(json, JSON.stringify({ rows: rows.map((r) => ({ ...base, ...r })) }));
    const res = spawnSync(script, [`--manual-gallery=${json}`, `--compose-manual=${dir}`], {
      cwd: repoRoot,
      encoding: 'utf-8',
    });
    expect(res.status, res.stderr).toBe(0);
    return { stdout: res.stdout, rows: JSON.parse(readFileSync(json, 'utf-8')).rows as Row[] };
  }

  const shot = (name: string, width: number, height: number): void =>
    writeFileSync(join(dir, name), solid(width, height));

  it('stacks a two-sided close-up of unequal widths and marks it ok', () => {
    shot('x.closeup.before.png', 100, 40);
    shot('x.closeup.png', 120, 40);

    const { stdout, rows } = run([{ label: 'x', closeup: '.x' }]);

    expect(rows[0]!.closeupStatus).toBe('ok');
    const stack = PNG.sync.read(readFileSync(join(dir, 'x.closeup.stack.png')));
    expect(stack.width).toBeLessThanOrEqual(1500);
    expect(stack.height).toBeLessThanOrEqual(1500);
    expect(stdout).toContain('1 close-up(s)');
  });

  it('fails an after-only close-up as no comparison', () => {
    shot('y.closeup.png', 100, 40);

    const { rows } = run([{ label: 'y', closeup: '.y' }]);

    expect(rows[0]!.closeupStatus).toBe('failed');
    expect(rows[0]!.closeupError).toMatch(/^no comparison/);
    expect(existsSync(join(dir, 'y.closeup.stack.png'))).toBe(false);
  });

  it('fails a close-up over the size cap and writes no stack file', () => {
    shot('z.closeup.before.png', 1600, 40);
    shot('z.closeup.png', 1600, 40);

    const { stdout, rows } = run([{ label: 'z', closeup: '.z' }]);

    expect(rows[0]!.closeupStatus).toBe('failed');
    expect(rows[0]!.closeupError).toContain('exceeds 1500 px');
    expect(existsSync(join(dir, 'z.closeup.stack.png'))).toBe(false);
    expect(stdout).toContain('0 close-up(s)');
  });

  it('fails a requested video that the before pass never produced', () => {
    const { rows } = run([{ label: 'm', motion: 'load' }]);

    expect(rows[0]!.motionStatus).toBe('failed');
    expect(rows[0]!.motionError).toMatch(/^no comparison/);
  });
});
