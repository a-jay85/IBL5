// Runs the real bin/vr-refresh-targets with stub `gh` and `git` on PATH, so the
// author filter is proven where comments are read (ADR-0365, backlog#2598).
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { MANUAL_ROW_MARKER, VISUAL_REVIEW_MARKER } from '../e2e/vr-refresh';

const SCRIPT = fileURLToPath(new URL('../../../bin/vr-refresh-targets', import.meta.url));
const SHA_OWNER = 'a'.repeat(40);
const SHA_BOT = 'b'.repeat(40);
const SHA_STRANGER = 'c'.repeat(40);
const SHA_GHOST = 'd'.repeat(40);
const SHA_HEAD = 'e'.repeat(40);
const SHA_MASTER = 'f'.repeat(40);
const TIMEOUT_MS = 20_000;

const BOT = { author_association: 'CONTRIBUTOR', user: { login: 'github-actions[bot]', type: 'Bot' } };
const OWNER = { author_association: 'OWNER', user: { login: 'a-jay85', type: 'User' } };
const STRANGER = { author_association: 'NONE', user: { login: 'mallory', type: 'User' } };
const GHOST = { author_association: 'NONE', user: null };

const link = (sha: string): string => `https://a-jay85.github.io/IBL5/${sha}/visual-review/index.html`;
const visual = (sha: string): string => `${link(sha)}\n${VISUAL_REVIEW_MARKER}`;

const BOT_VISUAL = { id: 1, body: visual(SHA_BOT), ...BOT };
const BOT_MANUAL = { id: 2, body: MANUAL_ROW_MARKER, ...BOT };
const OWNER_LINK = { id: 3, body: link(SHA_OWNER), ...OWNER };
const GHOST_VISUAL = { id: 4, body: visual(SHA_GHOST), ...GHOST };
const STRANGER_MANUAL = { id: 5, body: MANUAL_ROW_MARKER, ...STRANGER };
const STRANGER_VISUAL = { id: 6, body: visual(SHA_STRANGER), ...STRANGER };
// The stranger posts last, because the readers take the last marked comment.
const ALL = [BOT_VISUAL, BOT_MANUAL, OWNER_LINK, GHOST_VISUAL, STRANGER_MANUAL, STRANGER_VISUAL];

const GH_STUB = `#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_DIR/gh.log"
case "$*" in
  'pr list '*) cat "$STUB_DIR/prs.json" ;;
  'api --paginate --slurp '*'/issues/7/comments') cat "$STUB_DIR/comments.json" || exit 1 ;;
  'api -X PATCH '*|'api -X DELETE '*) ;;
  *'/commits/master --jq .sha') printf '%s\\n' '${SHA_MASTER}' ;;
  *'/compare/master...'*) printf '0\\n' ;;
  *'/pulls/7 --jq '*) printf '\\n' ;;
  *) printf 'unexpected gh call: %s\\n' "$*" >&2; exit 97 ;;
esac
`;
const GIT_STUB = `#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_DIR/git.log"
printf '1800000000\\n'
`;

let dir = '';

function writeStub(name: string, text: string): void {
  writeFileSync(join(dir, name), text);
  chmodSync(join(dir, name), 0o755);
}
function seed(baseRefName: string, comments: unknown[]): void {
  writeFileSync(
    join(dir, 'prs.json'),
    JSON.stringify([
      { number: 7, headRefOid: SHA_HEAD, baseRefName, isCrossRepository: false, isDraft: false, labels: [], body: '' },
    ])
  );
  // Two pages, the shape `--paginate --slurp` returns.
  writeFileSync(join(dir, 'comments.json'), JSON.stringify([comments.slice(0, 1), comments.slice(1)]));
}
function runScript(...args: string[]): { status: number | null; stdout: string; stderr: string } {
  return spawnSync('bun', [SCRIPT, ...args], {
    encoding: 'utf-8',
    env: { ...process.env, STUB_DIR: dir, PATH: `${dir}:${process.env.PATH ?? ''}` },
  });
}
function log(name: string): string[] {
  const file = join(dir, name);
  return existsSync(file) ? readFileSync(file, 'utf-8').trim().split('\n') : [];
}
// "PATCH repos/{owner}/{repo}/issues/comments/1" for each write call.
function writes(): string[] {
  return log('gh.log')
    .filter((l) => l.startsWith('api -X '))
    .map((l) => l.split(' ').slice(2, 4).join(' '));
}

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), 'vr-authors-'));
  writeStub('gh', GH_STUB);
  writeStub('git', GIT_STUB);
});
afterEach(() => {
  rmSync(dir, { recursive: true, force: true });
});

describe('bin/vr-refresh-targets comment authors', () => {
  it('keep mode lists only galleries linked by trusted authors', () => {
    seed('master', ALL);
    const res = runScript('--mode=keep');
    expect(res.status, res.stderr).toBe(0);
    expect(res.stdout).toBe(`${SHA_OWNER}\n${SHA_BOT}\n${SHA_HEAD}\n`);
  }, TIMEOUT_MS);

  it('select mode reads the bot gallery when a stranger posts last', () => {
    seed('master', ALL);
    const res = runScript('--mode=select', '--all', `--pages-dir=${dir}`);
    expect(res.status, res.stderr).toBe(0);
    expect(log('git.log')).toEqual([`-C ${dir} log -1 --format=%ct -- ${SHA_BOT}`]);
  }, TIMEOUT_MS);

  it('tidy mode edits the bot comments and leaves the others alone', () => {
    seed('parent-branch', ALL);
    const res = runScript('--mode=tidy');
    expect(res.status, res.stderr).toBe(0);
    expect(writes()).toEqual([
      'PATCH repos/{owner}/{repo}/issues/comments/1',
      'DELETE repos/{owner}/{repo}/issues/comments/2',
    ]);
  }, TIMEOUT_MS);

  it('tidy mode writes nothing when only strangers carry markers', () => {
    seed('parent-branch', [GHOST_VISUAL, STRANGER_MANUAL, STRANGER_VISUAL]);
    const res = runScript('--mode=tidy');
    expect(res.status, res.stderr).toBe(0);
    expect(writes()).toEqual([]);
  }, TIMEOUT_MS);

  it('still fails closed when the comment read fails', () => {
    seed('master', ALL);
    rmSync(join(dir, 'comments.json'));
    const res = runScript('--mode=keep');
    expect(res.status).toBe(1);
    expect(res.stdout).toBe('');
  }, TIMEOUT_MS);
});
