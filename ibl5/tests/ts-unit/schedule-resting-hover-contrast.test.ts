import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const ibl5Root = fileURLToPath(new URL('../../', import.meta.url));
const inputCss = readFileSync(`${ibl5Root}design/input.css`, 'utf8');
const scheduleCss = readFileSync(`${ibl5Root}design/components/schedule.css`, 'utf8');

function parseTokens(css: string): Map<string, string> {
  const tokens = new Map<string, string>();
  const re = /^\s*--color-(gray|accent|warning|navy)-(\d{2,3}):\s*(#[0-9a-fA-F]{6})\s*;/gm;
  for (const m of css.matchAll(re)) {
    tokens.set(`${m[1]}-${m[2]}`, m[3] as string);
  }
  return tokens;
}

const tokens = parseTokens(inputCss);

function tok(key: string): string {
  const hex = tokens.get(key);
  if (hex === undefined) {
    throw new Error(`Token ${key} not found in design/input.css`);
  }
  return hex;
}

function channel(hex: string, offset: number): number {
  const s = parseInt(hex.slice(offset, offset + 2), 16) / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  return 0.2126 * channel(hex, 1) + 0.7152 * channel(hex, 3) + 0.0722 * channel(hex, 5);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

interface CssRule {
  selector: string;
  body: string;
  index: number;
}

/** Innermost `selector { body }` pairs; @layer and @media wrappers are skipped because their bodies hold braces. */
function parseRules(css: string): CssRule[] {
  return [...css.matchAll(/([^{}]*)\{([^{}]*)\}/g)].map((m) => ({
    selector: (m[1] as string).replace(/\/\*[\s\S]*?\*\//g, '').trim(),
    body: m[2] as string,
    index: m.index as number,
  }));
}

function ruleByComment(rules: CssRule[], comment: string): CssRule {
  const hits = rules.filter((r) => r.body.includes(comment));
  if (hits.length !== 1) {
    throw new Error(`Expected one rule marked "${comment}", found ${hits.length}`);
  }
  return hits[0] as CssRule;
}

/** First rule with exactly this selector (the base rule; @media copies sit later in the file). */
function ruleBySelector(rules: CssRule[], selector: string): CssRule {
  const hit = rules.find((r) => r.selector === selector);
  if (hit === undefined) {
    throw new Error(`No rule with selector "${selector}"`);
  }
  return hit;
}

function declToken(body: string, prop: 'color' | 'background'): string {
  const clean = body.replace(/\/\*[\s\S]*?\*\//g, '');
  const m = new RegExp(`(?:^|[;\\s])${prop}:\\s*var\\(--([a-z]+-\\d{2,3})\\)\\s*;`).exec(clean);
  if (m === null) {
    throw new Error(`No ${prop} token in rule body`);
  }
  return m[1] as string;
}

// Grammar of the 2099 cascade resolver: descendant combinators, classes, and :hover only.
const COMPOUND = /^([a-z][a-z0-9]*)?((?:\.[A-Za-z0-9_-]+|:[a-z-]+)*)$/;
const SAFE_PSEUDOS = new Set(['hover']);

function fitsResolverGrammar(selector: string): boolean {
  return selector.split(/\s+/).every((part) => {
    const m = COMPOUND.exec(part);
    if (part === '' || m === null) {
      return false;
    }
    const tail = m[2] ?? '';
    return [...tail.matchAll(/:([a-z-]+)/g)].every((p) => SAFE_PSEUDOS.has(p[1] as string));
  });
}

/** Classes plus pseudo-classes; schedule.css uses no ids. */
function specificity(selector: string): number {
  return [...selector.matchAll(/\.[A-Za-z0-9_-]+|:[a-z-]+/g)].length;
}

// [case, unique trailing comment on the override's color line, selector of the hovered-row background rule]
const OVERRIDES: Array<[string, string, string]> = [
  ['win text on a hovered user-team row', '/* win text on hovered user-team rows (warning-200) */', '.schedule-game.user-team-game:hover'],
  ['record on a hovered upcoming row', '/* record on hovered upcoming rows (accent-300) */', '.schedule-game--upcoming:hover'],
  ['unplayed score on a hovered upcoming row', '/* unplayed score on hovered upcoming rows (accent-300) */', '.schedule-game--upcoming:hover'],
];

const rules = parseRules(scheduleCss);

describe('hovered-row text overrides in schedule.css', () => {
  it.each(OVERRIDES)('contrast: %s clears 4.5:1', (_name, comment, bgSelector) => {
    const fg = declToken(ruleByComment(rules, comment).body, 'color');
    const bg = declToken(ruleBySelector(rules, bgSelector).body, 'background');
    const ratio = contrast(tok(fg), tok(bg));
    expect(ratio, `${fg} on ${bg} is ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
  });

  it.each(OVERRIDES)('specificity: %s override counts exactly three classes and pseudo-classes', (_name, comment) => {
    expect(specificity(ruleByComment(rules, comment).selector)).toBe(3);
  });

  it.each(OVERRIDES)('grammar: %s override parses in the 2099 resolver grammar', (_name, comment) => {
    expect(fitsResolverGrammar(ruleByComment(rules, comment).selector)).toBe(true);
  });

  it('order: every override precedes the team-link hover rule', () => {
    const linkHover = ruleBySelector(rules, '.schedule-game__team-link:hover .schedule-game__team');
    for (const [, comment] of OVERRIDES) {
      expect(ruleByComment(rules, comment).index).toBeLessThan(linkHover.index);
    }
  });
});

describe('test helpers', () => {
  it('grammar near-miss: rejects :where, :not, child combinators and structural pseudos', () => {
    expect(fitsResolverGrammar(':where(.a:hover) .b')).toBe(false);
    expect(fitsResolverGrammar('.a:not(.b)')).toBe(false);
    expect(fitsResolverGrammar('.a > .b')).toBe(false);
    expect(fitsResolverGrammar('.a:first-child .b')).toBe(false);
    expect(fitsResolverGrammar('.a:hover .b')).toBe(true);
  });

  it('color near-miss: background-color is never read as color', () => {
    expect(() => declToken('background-color: var(--gray-50);', 'color')).toThrow(/No color token/);
    expect(declToken('background-color: var(--gray-50); color: var(--gray-700);', 'color')).toBe('gray-700');
  });

  it('lookup near-miss: a comment marking two rules throws', () => {
    const twice = parseRules('.a { color: var(--gray-700); /* m */ } .b { color: var(--gray-700); /* m */ }');
    expect(() => ruleByComment(twice, '/* m */')).toThrow(/found 2/);
  });

  it('token lookup throws on a token missing from input.css', () => {
    expect(() => tok('accent-0')).toThrow(/not found/);
  });
});
