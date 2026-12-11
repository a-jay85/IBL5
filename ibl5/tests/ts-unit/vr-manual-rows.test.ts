import { describe, it, expect } from 'vitest';
import {
  parseVrCell,
  parseManualBullets,
  manualShotFile,
  manualShotUrl,
  buildManualSection,
  setupStepsFor,
  manualRowMarkup,
  type ManualRowResult,
} from '../e2e/vr-manual-rows';
import { readFileSync } from 'fs';
import { resolve } from 'path';

const PAGES_URL = 'https://a-jay85.github.io/IBL5/deadbeef/visual-review/';

const FULL_CELL =
  'vr: label=roster-grid; role=admin; url=modules.php?name=Roster&teamID=1; ' +
  'anchor=.ibl-data-table; setup=DELETE test-state.php?action=reset-draft-order';

function bullet(n: number, cell: string): string {
  return `- [ ] **Row ${n}** — does it look right? \`${cell}\``;
}

function body(...bullets: string[]): string {
  return ['# PR', '', '## Manual Testing', '', ...bullets, '', '## Next Section', 'other'].join(
    '\n'
  );
}

describe('parseVrCell', () => {
  it('parses a full vr cell', () => {
    const r = parseVrCell(FULL_CELL);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.row.label).toBe('roster-grid');
    expect(r.row.role).toBe('admin');
    expect(r.row.url).toBe('modules.php?name=Roster&teamID=1');
    expect(r.row.anchor).toBe('.ibl-data-table');
    expect(r.row.setup).toEqual([
      { method: 'DELETE', path: 'test-state.php?action=reset-draft-order' },
    ]);
  });

  it('parses a minimal vr cell', () => {
    const r = parseVrCell('vr: label=home; role=anon; url=index.php');
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.row.anchor).toBe('body');
    expect(r.row.setup).toEqual([]);
  });

  it('strips wrapping backticks', () => {
    const r = parseVrCell('`vr: label=home; role=anon; url=index.php`');
    expect(r.ok).toBe(true);
  });

  it('keeps repeated setup requests in written order', () => {
    const r = parseVrCell(
      'vr: label=home; role=anon; url=index.php; ' +
        'setup=GET test-state.php?action=clear-throttle; ' +
        'setup=POST test-state.php?action=seed-reset-user'
    );
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.row.setup.map((s) => s.method)).toEqual(['GET', 'POST']);
  });

  it('rejects a pipe in the cell', () => {
    const r = parseVrCell('vr: label=home; role=anon|admin; url=index.php');
    expect(r).toEqual({ ok: false, error: 'vr cell must not contain "|"' });
  });

  it('rejects an unknown key', () => {
    const r = parseVrCell('vr: labl=home; role=anon; url=index.php');
    expect(r).toEqual({ ok: false, error: 'unknown key: labl' });
  });

  it('parses a hover clause', () => {
    const r = parseVrCell(
      'vr: label=nav; role=anon; url=index.php; anchor=nav; hover=.nav-dropdown > a'
    );
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.row.hover).toBe('.nav-dropdown > a');
  });

  it('rejects an empty hover', () => {
    const r = parseVrCell('vr: label=nav; role=anon; url=index.php; hover=');
    expect(r).toEqual({ ok: false, error: 'empty value for key: hover' });
  });

  it('rejects a duplicate hover', () => {
    const r = parseVrCell('vr: label=nav; role=anon; url=index.php; hover=.a; hover=.b');
    expect(r).toEqual({ ok: false, error: 'duplicate key: hover' });
  });

  it('rejects the near-miss key hovers', () => {
    const r = parseVrCell('vr: label=nav; role=anon; url=index.php; hovers=.x');
    expect(r).toEqual({ ok: false, error: 'unknown key: hovers' });
  });

  it('omits hover when the cell has none', () => {
    const r = parseVrCell(FULL_CELL);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect('hover' in r.row).toBe(false);
  });

  it('rejects a bad role', () => {
    const r = parseVrCell('vr: label=home; role=owner; url=index.php');
    expect(r).toEqual({ ok: false, error: 'bad role: owner' });
  });

  it('rejects a setup outside test-state.php', () => {
    const r = parseVrCell('vr: label=home; role=anon; url=index.php; setup=GET index.php?action=x');
    expect(r).toEqual({
      ok: false,
      error: 'setup path must start with "test-state.php?action=": index.php?action=x',
    });
  });

  it('rejects a bad setup method', () => {
    const r = parseVrCell(
      'vr: label=home; role=anon; url=index.php; setup=PATCH test-state.php?action=clear-throttle'
    );
    expect(r).toEqual({ ok: false, error: 'bad setup method: PATCH' });
  });

  it('rejects an absolute url', () => {
    const r = parseVrCell('vr: label=home; role=anon; url=http://evil.test/index.php');
    expect(r).toEqual({
      ok: false,
      error: 'url must be BASE_URL-relative (no scheme): http://evil.test/index.php',
    });
  });

  it('rejects a url with a leading slash', () => {
    const r = parseVrCell('vr: label=home; role=anon; url=/index.php');
    expect(r).toEqual({ ok: false, error: 'url must not start with "/": /index.php' });
  });

  it('rejects an uppercase label', () => {
    const r = parseVrCell('vr: label=Home; role=anon; url=index.php');
    expect(r).toEqual({ ok: false, error: 'label is not a kebab slug: Home' });
  });

  it('rejects a missing required key', () => {
    expect(parseVrCell('vr: label=home; role=anon')).toEqual({
      ok: false,
      error: 'missing required key: url',
    });
    expect(parseVrCell('vr: role=anon; url=index.php')).toEqual({
      ok: false,
      error: 'missing required key: label',
    });
  });

  it('rejects a duplicate non-setup key', () => {
    const r = parseVrCell('vr: label=home; label=away; role=anon; url=index.php');
    expect(r).toEqual({ ok: false, error: 'duplicate key: label' });
  });

  it('rejects a cell that does not start with vr:', () => {
    expect(parseVrCell('label=home; role=anon; url=index.php')).toEqual({
      ok: false,
      error: 'vr cell must start with "vr:"',
    });
  });
});

describe('parseManualBullets', () => {
  it('reads only the Manual Testing section', () => {
    const b = [
      '## Other',
      bullet(1, 'vr: label=outside; role=anon; url=index.php'),
      '## Manual Testing',
      bullet(2, 'vr: label=inside; role=anon; url=index.php'),
      '## After',
      bullet(3, 'vr: label=after; role=anon; url=index.php'),
    ].join('\n');
    const { rows, errors } = parseManualBullets(b);
    expect(errors).toEqual([]);
    expect(rows.map((r) => r.label)).toEqual(['inside']);
    expect(rows[0].row).toBe('2');
  });

  it('skips a bullet with no vr token', () => {
    const { rows, errors } = parseManualBullets(
      body('- [ ] **Row 1** — the CSV downloads and opens in Excel')
    );
    expect(rows).toEqual([]);
    expect(errors).toEqual([]);
  });

  it('rejects a duplicate label', () => {
    const { rows, errors } = parseManualBullets(
      body(
        bullet(1, 'vr: label=dup; role=anon; url=index.php'),
        bullet(2, 'vr: label=dup; role=admin; url=other.php')
      )
    );
    expect(rows.map((r) => r.label)).toEqual(['dup']);
    expect(errors).toEqual(['Row 2: duplicate label: dup']);
  });

  it('reports a malformed cell as an error, not a row', () => {
    const { rows, errors } = parseManualBullets(
      body(bullet(1, 'vr: label=home; role=owner; url=index.php'))
    );
    expect(rows).toEqual([]);
    expect(errors).toEqual(['Row 1: bad role: owner']);
  });

  it('accepts a checked box', () => {
    const { rows } = parseManualBullets(
      body('- [x] **Row 4** — looks fine `vr: label=done; role=anon; url=index.php`')
    );
    expect(rows.map((r) => r.label)).toEqual(['done']);
  });

  it('returns empty when there is no Manual Testing section', () => {
    expect(parseManualBullets('# PR\n\n## Summary\n\ntext')).toEqual({ rows: [], errors: [] });
  });
});

describe('manualShotFile / manualShotUrl', () => {
  it('names the PNG after the label', () => {
    expect(manualShotFile('roster-grid')).toBe('roster-grid.png');
  });

  it('builds the pages URL under manual-rows/', () => {
    expect(manualShotUrl(PAGES_URL, 'roster-grid')).toBe(`${PAGES_URL}manual-rows/roster-grid.png`);
  });

  it('buildManualSection normalizes a pages url without a trailing slash', () => {
    const base = 'https://a-jay85.github.io/IBL5/deadbeef/visual-review';
    expect(manualShotUrl(base, 'home')).toBe(`${base}/manual-rows/home.png`);
    const md = buildManualSection([{ label: 'home', row: '1', status: 'ok' }], base);
    expect(md).toContain(`${base}/manual-rows/home.png`);
  });
});

describe('buildManualSection', () => {
  it('buildManualSection emits an image per ok row', () => {
    const results: ManualRowResult[] = [
      { label: 'home', row: '1', status: 'ok' },
      { label: 'roster-grid', row: '2', status: 'ok' },
    ];
    const md = buildManualSection(results, PAGES_URL);
    expect((md.match(/!\[/g) ?? []).length).toBe(2);
    expect(md).toContain(`![home](${PAGES_URL}manual-rows/home.png)`);
    expect(md).toContain('### 📸 Manual-row screenshots');
  });

  it('buildManualSection emits no image for a failed row', () => {
    const md = buildManualSection(
      [{ label: 'broken', row: '3', status: 'failed', error: 'timeout waiting for .x' }],
      PAGES_URL
    );
    expect(md).not.toContain('![');
    expect(md).toContain('**Row 3 — `broken`** — failed: timeout waiting for .x');
  });

  it('buildManualSection emits no image for a skipped row', () => {
    const md = buildManualSection([{ label: 'later', row: '4', status: 'skipped' }], PAGES_URL);
    expect(md).not.toContain('![');
    expect(md).toContain('**Row 4 — `later`** — skipped');
  });

  it('buildManualSection mixes ok and failed rows without cross-contamination', () => {
    // Mutation guard: an image must be tied to its OWN row's status. If the
    // builder ever emitted an image per row regardless of status, the count
    // would be 2 instead of 1 and the failed label would appear inside `![`.
    const md = buildManualSection(
      [
        { label: 'good', row: '1', status: 'ok' },
        { label: 'bad', row: '2', status: 'failed', error: 'nav timeout' },
      ],
      PAGES_URL
    );
    expect((md.match(/!\[/g) ?? []).length).toBe(1);
    expect(md).toContain(`![good](${PAGES_URL}manual-rows/good.png)`);
    expect(md).not.toContain('![bad]');
    expect(md).toContain('**Row 2 — `bad`** — failed: nav timeout');
  });

  it('buildManualSection returns empty for zero rows', () => {
    expect(buildManualSection([], PAGES_URL)).toBe('');
  });
});

describe('manual-row before/after', () => {
  const PINNED_AFTER_ONLY = [
    '### 📸 Manual-row screenshots',
    '',
    '**Row 23 — `team-page`**',
    '',
    `![team-page](${PAGES_URL}manual-rows/team-page.png)`,
    '',
    '_Review aids only — never a gate. See ADR-0126._',
  ].join('\n');

  it('11a buildManualSection without beforeStatus matches the pinned after-only output', () => {
    const md = buildManualSection([{ label: 'team-page', row: '23', status: 'ok' }], PAGES_URL);
    expect(md).toBe(PINNED_AFTER_ONLY);
  });

  it('11b beforeStatus ok places the before image above the after image', () => {
    const md = buildManualSection(
      [{ label: 'team-page', row: '23', status: 'ok', beforeStatus: 'ok' }],
      PAGES_URL
    );
    const before = md.indexOf(`${PAGES_URL}manual-rows/team-page.before.png`);
    const after = md.indexOf(`${PAGES_URL}manual-rows/team-page.png`);
    expect(before).toBeGreaterThan(-1);
    expect(after).toBeGreaterThan(before);
    expect(md.indexOf('**Before (base)**')).toBeLessThan(md.indexOf('**After (PR)**'));
  });

  it('11c beforeStatus failed renders byte-identical to the after-only output', () => {
    const md = buildManualSection(
      [{ label: 'team-page', row: '23', status: 'ok', beforeStatus: 'failed' }],
      PAGES_URL
    );
    expect(md).toBe(PINNED_AFTER_ONLY);
  });

  it('11d manualShotFile maps the before side to <label>.before.png', () => {
    expect(manualShotFile('x', 'before')).toBe('x.before.png');
    expect(manualShotFile('x')).toBe('x.png');
    expect(manualShotUrl(PAGES_URL, 'x', 'before')).toBe(`${PAGES_URL}manual-rows/x.before.png`);
    expect(manualShotUrl(PAGES_URL, 'x', 'side')).toBe(`${PAGES_URL}manual-rows/x.side.png`);
    expect(manualShotUrl(PAGES_URL, 'x', 'stack')).toBe(`${PAGES_URL}manual-rows/x.stack.png`);
  });

  it('11e composed renders one side/stack <picture> linked to itself, then one slider link', () => {
    const md = buildManualSection(
      [{ label: 'team-page', row: '23', status: 'ok', beforeStatus: 'ok', composed: true }],
      PAGES_URL
    );
    // The composite is cropped and boxed, the slider is not, so tapping the picture
    // opens the same picture and the slider gets its own labeled line.
    const link = `[Open the before/after drag slider](${PAGES_URL}compare.html?shot=manual-rows%2Fteam-page)`;
    expect(md.split(link)).toHaveLength(2);
    expect(md.indexOf(link)).toBeGreaterThan(md.indexOf('</picture></a>'));
    expect(md).toContain(
      `<a href="${PAGES_URL}manual-rows/team-page.side.png">` +
        '<picture><source media="(min-width: 768px)" ' +
        `srcset="${PAGES_URL}manual-rows/team-page.side.png">` +
        `<img src="${PAGES_URL}manual-rows/team-page.stack.png" alt="team-page before and after"></picture></a>`
    );
    expect(md).not.toContain('team-page.before.png');
    expect(md).not.toContain(`(${PAGES_URL}manual-rows/team-page.png)`);
    expect(md).not.toContain('**Before (base)**');
  });

  it('11f composed without an ok before renders the after-only output', () => {
    const md = buildManualSection(
      [{ label: 'team-page', row: '23', status: 'ok', beforeStatus: 'failed', composed: true }],
      PAGES_URL
    );
    expect(md).toBe(PINNED_AFTER_ONLY);
  });

  it('11g an ok before without composites adds one slider link', () => {
    const md = buildManualSection(
      [{ label: 'team-page', row: '23', status: 'ok', beforeStatus: 'ok', composed: false }],
      PAGES_URL
    );
    const link = `[Open the before/after drag slider](${PAGES_URL}compare.html?shot=manual-rows%2Fteam-page)`;
    expect(md.split(link)).toHaveLength(2);
  });

  it('11h a failed before pass gets no slider link', () => {
    const md = buildManualSection(
      [{ label: 'team-page', row: '23', status: 'ok', beforeStatus: 'failed', composed: false }],
      PAGES_URL
    );
    expect(md).not.toContain('compare.html');
  });
});

// The after pass runs first and the before pass reuses its DB, so a `setup=`
// mutation re-sent on the before pass would fail or apply twice.
describe('manual-row setup runs on the after pass only', () => {
  const setup = [
    { method: 'POST', path: 'test-state.php?action=toggle-x' },
    { method: 'DELETE', path: 'test-state.php?action=reset-y' },
  ];

  it('12a the after pass gets every setup step', () => {
    expect(setupStepsFor({ setup }, 'after')).toEqual(setup);
  });

  it('12b the before pass gets no setup steps', () => {
    expect(setupStepsFor({ setup }, 'before')).toEqual([]);
  });

  it('12c the capture spec sends setup only through setupStepsFor', () => {
    const spec = readFileSync(resolve(__dirname, '../e2e/manual-rows.spec.ts'), 'utf-8');
    expect(spec).toContain('setupStepsFor(row, SIDE)');
    expect(spec).not.toMatch(/\brow\.setup\b/);
  });
});

describe('vr: media keys', () => {
  const BASE_CELL = 'vr: label=nav; role=anon; url=index.php';

  it('parses the closeup, click and motion keys', () => {
    const r = parseVrCell(`${BASE_CELL}; closeup=.ibl-badge; click=#pop; motion=click`);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.row.closeup).toBe('.ibl-badge');
    expect(r.row.click).toBe('#pop');
    expect(r.row.motion).toBe('click');
  });

  it('names the motion and closeup files', () => {
    expect(manualShotFile('x', 'motion')).toBe('x.motion.mp4');
    expect(manualShotFile('x', 'closeup')).toBe('x.closeup.png');
    expect(manualShotFile('x', 'closeup.before')).toBe('x.closeup.before.png');
    expect(manualShotFile('x', 'closeup.stack')).toBe('x.closeup.stack.png');
  });

  it('refuses a bad motion value', () => {
    expect(parseVrCell(`${BASE_CELL}; motion=zoom`)).toEqual({
      ok: false,
      error: 'bad motion: zoom (want load|hover|click)',
    });
  });

  it('refuses a bad motion case near-miss', () => {
    expect(parseVrCell(`${BASE_CELL}; motion=Load`)).toEqual({
      ok: false,
      error: 'bad motion: Load (want load|hover|click)',
    });
  });

  it('refuses an empty value for a media key', () => {
    expect(parseVrCell(`${BASE_CELL}; closeup=`)).toEqual({
      ok: false,
      error: 'empty value for key: closeup',
    });
  });

  it('refuses a duplicate media key', () => {
    expect(parseVrCell(`${BASE_CELL}; motion=load; motion=load`)).toEqual({
      ok: false,
      error: 'duplicate key: motion',
    });
  });

  it('motion=hover needs hover=', () => {
    expect(parseVrCell(`${BASE_CELL}; motion=hover`)).toEqual({
      ok: false,
      error: 'motion=hover needs hover=<selector>',
    });
  });

  it('motion=click needs click=', () => {
    expect(parseVrCell(`${BASE_CELL}; motion=click`)).toEqual({
      ok: false,
      error: 'motion=click needs click=<selector>',
    });
  });

  it('click= needs motion=click', () => {
    expect(parseVrCell(`${BASE_CELL}; click=#pop; motion=load`)).toEqual({
      ok: false,
      error: 'click= needs motion=click',
    });
  });

  it('adds no new keys to an old cell', () => {
    const r = parseVrCell(BASE_CELL);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(Object.keys(r.row)).toEqual(['label', 'role', 'url', 'anchor', 'setup']);
  });
});

describe('manualRowMarkup media', () => {
  const ok: ManualRowResult = { label: 'x', row: '1', status: 'ok' };

  it('media: puts the video link and close-up above the full-page markup', () => {
    const md = manualRowMarkup({ ...ok, motionStatus: 'ok', closeupStatus: 'ok' }, PAGES_URL);
    const video = md.indexOf(`[x.motion.mp4](${PAGES_URL}manual-rows/x.motion.mp4)`);
    const crop = md.indexOf(`![x close-up](${PAGES_URL}manual-rows/x.closeup.stack.png)`);
    const full = md.indexOf(`![x](${PAGES_URL}manual-rows/x.png)`);
    expect(video).toBeGreaterThanOrEqual(0);
    expect(crop).toBeGreaterThan(video);
    expect(full).toBeGreaterThan(crop);
  });

  it('media: a failed video or close-up renders its reason and no media URL', () => {
    const md = manualRowMarkup(
      {
        ...ok,
        motionStatus: 'failed',
        motionError: 'before: boom',
        closeupStatus: 'failed',
        closeupError: 'no comparison',
      },
      PAGES_URL
    );
    expect(md).toContain('motion failed: before: boom');
    expect(md).toContain('close-up failed: no comparison');
    expect(md).not.toContain('.mp4');
    expect(md).not.toContain('closeup.stack.png');
  });

  it('media: a row with no media fields renders as before', () => {
    expect(manualRowMarkup(ok, PAGES_URL)).toBe(`![x](${PAGES_URL}manual-rows/x.png)`);
  });
});
