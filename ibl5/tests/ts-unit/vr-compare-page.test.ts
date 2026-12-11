import vm from 'node:vm';
import { describe, it, expect } from 'vitest';
import {
  COMPARE_SCRIPT,
  DEMO_AFTER_SRC,
  DEMO_BEFORE_SRC,
  buildCompareHtml,
  changedSpotShot,
  compareShotUrl,
  isCompareShot,
} from '../e2e/vr-compare-page';

const PAGES_URL = 'https://a-jay85.github.io/IBL5/0445da4/visual-review/';

const REJECTED = [
  'changed/..',
  'changed/../index',
  'changed/a..b',
  'changed/.hidden',
  'changed/a.',
  'changed/a/b',
  'changed/',
  'changed',
  'other/a',
  'CHANGED/a',
  'changed/a b',
  'changed/a%2e',
  'changed/a:b',
  '/changed/a',
  'https://x/changed/a',
  '//x/changed/a',
  'changed/' + 'a'.repeat(193),
];
const ACCEPTED = ['changed/schedule.1', 'changed/a_b-c.12', 'manual-rows/team-page', 'changed/' + 'a'.repeat(192)];

type ParseShot = (search: string) => unknown;

function loadParseShot(): ParseShot {
  const ctx: { URLSearchParams: typeof URLSearchParams; vrParseShot?: ParseShot } = { URLSearchParams };
  vm.runInNewContext(COMPARE_SCRIPT, ctx);
  const parse = ctx.vrParseShot!;
  // The vm objects come from another realm, so round-trip them before comparing.
  return (search) => JSON.parse(JSON.stringify(parse(search)));
}

describe('vr-compare-page', () => {
  it('C1: compareShotUrl encodes the shot and targets compare.html', () => {
    const expected = `${PAGES_URL}compare.html?shot=changed%2Fa.1`;
    expect(compareShotUrl(PAGES_URL, 'changed/a.1')).toBe(expected);
    expect(compareShotUrl(PAGES_URL.slice(0, -1), 'changed/a.1')).toBe(expected);
    expect(compareShotUrl(PAGES_URL, 'changed/a b')).toBeNull();
  });

  it('C2: isCompareShot rejects near-miss names', () => {
    expect(REJECTED.at(-1)).toHaveLength(201);
    expect(ACCEPTED.at(-1)).toHaveLength(200);
    for (const s of REJECTED) expect(isCompareShot(s), s).toBe(false);
    for (const s of ACCEPTED) expect(isCompareShot(s), s).toBe(true);
  });

  it('C3: the page script parses shots exactly like isCompareShot', () => {
    const parse = loadParseShot();
    for (const s of [...REJECTED, ...ACCEPTED]) {
      expect(parse('?shot=' + encodeURIComponent(s)) !== null, s).toBe(isCompareShot(s));
    }
    expect(parse('?shot=manual-rows%2Fx')).toEqual({
      shot: 'manual-rows/x',
      before: 'manual-rows/x.before.png',
      after: 'manual-rows/x.png',
    });
    expect(parse('?shot=changed%2Fa.1')).toMatchObject({ after: 'changed/a.1.after.png' });
    expect(parse('')).toBeNull();
  });

  it('C4: the page has no HTML sink and no absolute URL', () => {
    expect(COMPARE_SCRIPT).not.toMatch(/innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function/);
    const html = buildCompareHtml();
    expect(html).not.toMatch(/(src|href)="(https?:)?\/\//);
    expect(html.match(/<script/g)).toHaveLength(1);
  });

  it('C6: the demo pair is two different inline images with no markup break-out', () => {
    for (const src of [DEMO_BEFORE_SRC, DEMO_AFTER_SRC]) {
      expect(src).toMatch(/^data:image\/svg\+xml;charset=utf-8,[^<>"']+$/);
    }
    expect(DEMO_BEFORE_SRC).not.toBe(DEMO_AFTER_SRC);
    expect(decodeURIComponent(DEMO_BEFORE_SRC)).toContain('>BEFORE<');
    expect(decodeURIComponent(DEMO_AFTER_SRC)).toContain('>AFTER<');
    expect(buildCompareHtml()).toContain(JSON.stringify(DEMO_BEFORE_SRC));
  });

  it('C5: changedSpotShot needs a matching before/after pair', () => {
    expect(changedSpotShot({ beforeFile: 'changed/a.1.before.png', afterFile: 'changed/a.1.after.png' })).toBe(
      'changed/a.1',
    );
    expect(changedSpotShot({ beforeFile: 'changed/a.1.before.png', afterFile: 'changed/b.1.after.png' })).toBeNull();
    expect(changedSpotShot({ beforeFile: 'new-screens/a.png', afterFile: 'changed/a.1.after.png' })).toBeNull();
  });
});
