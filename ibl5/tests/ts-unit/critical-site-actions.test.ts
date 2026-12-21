import { describe, it, expect } from 'vitest';
import { existsSync, readFileSync } from 'fs';
import { resolve } from 'path';

// docs/CRITICAL_SITE_ACTIONS.md lists the site actions the league owner says
// matter most, each with the E2E test that proves it. This test fails when a
// named test disappears, is skipped, or is commented out.

const ibl5Root = resolve(__dirname, '../..');
const DOC_PATH = resolve(ibl5Root, 'docs/CRITICAL_SITE_ACTIONS.md');
const E2E_ROOT = resolve(ibl5Root, 'tests/e2e');

// The owner's list. Do not add or drop an action without asking the owner.
const REQUIRED_ACTIONS = [
  'Site updater (updateAllTheThings)',
  'League Control Panel',
  'Depth chart entry',
  'Trading',
  'Draft',
  'Free agency',
  'Waivers',
  'Rookie and contract extensions',
  'Sim results',
  'Standings',
  'Voting',
  'Signing in, signing up and password reset',
  'Team and player pages',
  'Offseason files',
];

interface Row {
  action: string;
  spec: string;
  title: string;
}

const HEADER = ['Action', 'What must work', 'Spec', 'Test title'];

function splitCells(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => c.trim());
}

/** Parse the first markdown table. Problems come back as strings. */
function parseTable(markdown: string): { rows: Row[]; problems: string[] } {
  const lines = markdown.split('\n');
  const start = lines.findIndex((l) => l.trim().startsWith('|'));
  if (start === -1) return { rows: [], problems: ['no table found'] };

  const problems: string[] = [];
  const header = splitCells(lines[start]);
  if (header.join('|') !== HEADER.join('|')) {
    problems.push(`header must be ${HEADER.join(' | ')}, got ${header.join(' | ')}`);
    return { rows: [], problems };
  }
  if (!/^\|[\s:|-]+\|?$/.test((lines[start + 1] ?? '').trim())) {
    problems.push('header is not followed by a separator line');
    return { rows: [], problems };
  }

  const rows: Row[] = [];
  for (let i = start + 2; i < lines.length && lines[i].trim().startsWith('|'); i++) {
    const cells = splitCells(lines[i]);
    if (cells.length !== HEADER.length) {
      problems.push(`row ${i + 1} has ${cells.length} cells, expected ${HEADER.length}`);
      continue;
    }
    const [action, , spec, titleCell] = cells;
    const m = /^`([^`]+)`$/.exec(titleCell);
    if (!m) {
      problems.push(`row ${i + 1}: title must be wrapped in backticks`);
      continue;
    }
    if (action === '' || spec === '') {
      problems.push(`row ${i + 1}: action and spec must not be empty`);
      continue;
    }
    rows.push({ action, spec, title: m[1] });
  }
  if (rows.length === 0 && problems.length === 0) problems.push('table has no rows');
  return { rows, problems };
}

/** Blank out line and block comments. String contents stay untouched. */
function stripComments(src: string): string {
  let out = '';
  let i = 0;
  let quote: string | null = null;
  while (i < src.length) {
    const c = src[i];
    const next = src[i + 1];
    if (quote !== null) {
      out += c;
      if (c === '\\') {
        out += next ?? '';
        i += 2;
        continue;
      }
      if (c === quote) quote = null;
      i++;
    } else if (c === '/' && next === '/') {
      while (i < src.length && src[i] !== '\n') i++;
    } else if (c === '/' && next === '*') {
      const end = src.indexOf('*/', i + 2);
      i = end === -1 ? src.length : end + 2;
      out += ' ';
    } else {
      if (c === '"' || c === "'" || c === '`') quote = c;
      out += c;
      i++;
    }
  }
  return out;
}

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * True when the title is the first argument of a plain call to test(, authTest(,
 * publicTest( or another *Test( alias. test.skip( and test.fixme( do not match,
 * and neither does commented-out code.
 */
function hasLiveTest(source: string, title: string): boolean {
  const code = stripComments(source);
  for (const q of ['"', "'", '`']) {
    const body = title
      .split('')
      .map((ch) => (ch === q ? `\\\\?${escapeRegex(ch)}` : escapeRegex(ch)))
      .join('');
    const re = new RegExp(`\\b[A-Za-z]*[tT]est\\s*\\(\\s*${escapeRegex(q)}${body}${escapeRegex(q)}`);
    if (re.test(code)) return true;
  }
  return false;
}

/** Everything wrong with the doc: table problems, missing actions, specs, titles. */
function findProblems(
  markdown: string,
  readSpec: (spec: string) => string | null,
): string[] {
  const { rows, problems } = parseTable(markdown);
  const found = [...problems];
  for (const action of REQUIRED_ACTIONS) {
    if (!rows.some((r) => r.action === action)) found.push(`no row for action: ${action}`);
  }
  for (const row of rows) {
    const source = readSpec(row.spec);
    if (source === null) {
      found.push(`missing spec: ${row.spec}`);
    } else if (!hasLiveTest(source, row.title)) {
      found.push(`no live test titled "${row.title}" in ${row.spec}`);
    }
  }
  return found;
}

const readRealSpec = (spec: string): string | null => {
  const path = resolve(E2E_ROOT, spec);
  return existsSync(path) ? readFileSync(path, 'utf-8') : null;
};

describe('critical site actions doc', () => {
  const markdown = readFileSync(DOC_PATH, 'utf-8');

  it('names a row for each required action', () => {
    const { rows, problems } = parseTable(markdown);
    expect(problems).toEqual([]);
    for (const action of REQUIRED_ACTIONS) {
      expect(rows.filter((r) => r.action === action).length, action).toBeGreaterThanOrEqual(1);
    }
  });

  it('lists only the required actions', () => {
    const { rows } = parseTable(markdown);
    const extras = [...new Set(rows.map((r) => r.action))].filter(
      (a) => !REQUIRED_ACTIONS.includes(a),
    );
    expect(extras).toEqual([]);
  });

  it('points every row at a live E2E test', () => {
    expect(findProblems(markdown, readRealSpec)).toEqual([]);
  });
});

describe('critical site actions checker (negative cases)', () => {
  const docWith = (rows: string[]): string =>
    [
      '| Action | What must work | Spec | Test title |',
      '|---|---|---|---|',
      ...rows,
    ].join('\n');
  const allActions = (spec: string, title: string): string[] =>
    REQUIRED_ACTIONS.map((a) => `| ${a} | does it | ${spec} | \`${title}\` |`);
  const spec = (body: string) => (name: string) => (name === 'a.spec.ts' ? body : null);

  it('accepts a complete doc with live tests', () => {
    const src = "test('works', async () => {});";
    expect(findProblems(docWith(allActions('a.spec.ts', 'works')), spec(src))).toEqual([]);
  });

  it('reports a title missing from the spec', () => {
    const src = "test('other', async () => {});";
    const found = findProblems(docWith(allActions('a.spec.ts', 'works')), spec(src));
    expect(found[0]).toContain('no live test titled "works"');
  });

  it('reports a skipped test', () => {
    const src = "test.skip('works', async () => {});\ntest.fixme('works', async () => {});";
    const found = findProblems(docWith(allActions('a.spec.ts', 'works')), spec(src));
    expect(found[0]).toContain('no live test titled "works"');
  });

  it('reports a commented-out test', () => {
    const src = "// test('works', async () => {});\n/* authTest('works', async () => {}); */";
    const found = findProblems(docWith(allActions('a.spec.ts', 'works')), spec(src));
    expect(found[0]).toContain('no live test titled "works"');
  });

  it('reports a missing spec file', () => {
    const found = findProblems(docWith(allActions('gone.spec.ts', 'works')), spec(''));
    expect(found[0]).toBe('missing spec: gone.spec.ts');
  });

  it('reports a malformed table', () => {
    expect(parseTable('no table here').problems).toEqual(['no table found']);
    expect(parseTable('| A | B |\n|---|---|\n| x | y |').problems[0]).toContain('header must be');
    const bad = docWith(['| Trading | does it | a.spec.ts |', '| Draft | does it | a.spec.ts | works |']);
    expect(parseTable(bad).problems).toHaveLength(2);
  });

  it('reports an action with no row', () => {
    const src = "test('works', async () => {});";
    const rows = allActions('a.spec.ts', 'works').slice(1);
    expect(findProblems(docWith(rows), spec(src))).toEqual([
      `no row for action: ${REQUIRED_ACTIONS[0]}`,
    ]);
  });

  it('finds live tests through aliases, line breaks and any quote style', () => {
    expect(hasLiveTest("authTest(\n  'a b',\n  async () => {});", 'a b')).toBe(true);
    expect(hasLiveTest('publicTest("a b", async () => {});', 'a b')).toBe(true);
    expect(hasLiveTest('isolatedTest(`a b`, async () => {});', 'a b')).toBe(true);
    expect(hasLiveTest("test('it\\'s fine', async () => {});", "it's fine")).toBe(true);
    expect(hasLiveTest("// not a comment: 'x'\ntest('a b', () => {});", 'a b')).toBe(true);
  });
});
