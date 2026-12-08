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

/** Resolve a token key (e.g. `accent-800`) to hex; a missing key throws. */
function tok(key: string): string {
  const hex = tokens.get(key);
  if (hex === undefined) {
    throw new Error(`Token ${key} not found in design/input.css`);
  }
  return hex;
}

// toChannels / luminance / contrast: copied verbatim from navy-contrast.test.ts.

type Rgb = [number, number, number];
type Color = string | Rgb;

function toChannels(c: Color): Rgb {
  if (typeof c !== 'string') return c;
  const h = c.replace('#', '');
  return [
    parseInt(h.slice(0, 2), 16),
    parseInt(h.slice(2, 4), 16),
    parseInt(h.slice(4, 6), 16),
  ];
}

function luminance(c: Color): number {
  const [r, g, b] = toChannels(c).map((v) => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  }) as Rgb;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: Color, b: Color): number {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

interface El {
  tag: string;
  classes: string[];
  hover: boolean;
}

interface Rule {
  selectors: string[];
  decls: Map<string, string>;
  order: number;
}

interface Compound {
  tag: string | null;
  classes: string[];
  pseudos: string[];
}

/** Rules in source order. Comments are stripped; `@layer` blocks are entered, other @-rule blocks (e.g. @media) are skipped whole. */
function parseRules(css: string): Rule[] {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const rules: Rule[] = [];
  collectRules(text, rules);
  return rules;
}

function collectRules(text: string, rules: Rule[]): void {
  let i = 0;
  while (i < text.length) {
    const open = text.indexOf('{', i);
    if (open === -1) {
      break;
    }
    const raw = text.slice(i, open);
    const prelude = raw.slice(raw.lastIndexOf(';') + 1).trim();
    let depth = 1;
    let j = open + 1;
    while (j < text.length && depth > 0) {
      if (text[j] === '{') {
        depth++;
      } else if (text[j] === '}') {
        depth--;
      }
      j++;
    }
    if (depth !== 0) {
      throw new Error('Unbalanced braces in stylesheet');
    }
    // schedule.css wraps every rule in `@layer components`.
    if (prelude.startsWith('@layer')) {
      collectRules(text.slice(open + 1, j - 1), rules);
    }
    if (!prelude.startsWith('@')) {
      const decls = new Map<string, string>();
      for (const part of text.slice(open + 1, j - 1).split(';')) {
        const colon = part.indexOf(':');
        if (colon !== -1) {
          decls.set(part.slice(0, colon).trim(), part.slice(colon + 1).trim());
        }
      }
      rules.push({ selectors: prelude.split(',').map((s) => s.trim()), decls, order: rules.length });
    }
    i = j;
  }
}

const SUPPORTED_PSEUDOS = new Set(['hover', 'link', 'visited']);

/** One compound selector such as `a.x.y:hover`; null for any syntax the resolver does not model. */
function parseCompound(src: string): Compound | null {
  if (src === '') {
    return null;
  }
  const m = /^([a-z][a-z0-9]*)?((?:\.[A-Za-z0-9_-]+|:[a-z-]+)*)$/.exec(src);
  if (m === null) {
    return null;
  }
  const tail = m[2] ?? '';
  const pseudos = [...tail.matchAll(/:([a-z-]+)/g)].map((p) => p[1] as string);
  if (pseudos.some((p) => !SUPPORTED_PSEUDOS.has(p))) {
    return null;
  }
  const classes = [...tail.matchAll(/\.([A-Za-z0-9_-]+)/g)].map((c) => c[1] as string);
  return { tag: m[1] ?? null, classes, pseudos };
}

function compoundMatches(c: Compound, el: El): boolean {
  if (c.tag !== null && c.tag !== el.tag) {
    return false;
  }
  if (!c.classes.every((cls) => el.classes.includes(cls))) {
    return false;
  }
  for (const p of c.pseudos) {
    if (p === 'hover' && !el.hover) {
      return false;
    }
    if (p === 'link' && el.tag !== 'a') {
      return false;
    }
    if (p === 'visited') {
      return false;
    }
  }
  return true;
}

/** Descendant combinators only. `chain` lists the outermost element first and the target last. */
function selectorMatches(compounds: Compound[], chain: El[]): boolean {
  let ci = compounds.length - 1;
  if (!compoundMatches(compounds[ci] as Compound, chain[chain.length - 1] as El)) {
    return false;
  }
  ci--;
  for (let ni = chain.length - 2; ni >= 0 && ci >= 0; ni--) {
    if (compoundMatches(compounds[ci] as Compound, chain[ni] as El)) {
      ci--;
    }
  }
  return ci < 0;
}

/** [classes + pseudo-classes, type selectors]; this stylesheet uses no id selectors. */
function specificity(compounds: Compound[]): [number, number] {
  let a = 0;
  let b = 0;
  for (const c of compounds) {
    a += c.classes.length + c.pseudos.length;
    b += c.tag === null ? 0 : 1;
  }
  return [a, b];
}

function compareSpec(x: [number, number], y: [number, number]): number {
  return x[0] !== y[0] ? x[0] - y[0] : x[1] - y[1];
}

/** Token key the cascade assigns to `props` on the last element of `chain`. */
function resolve(rules: Rule[], chain: El[], props: string[]): string {
  const target = chain[chain.length - 1] as El;
  let best: { spec: [number, number]; order: number; value: string } | null = null;
  for (const rule of rules) {
    const value = props.map((p) => rule.decls.get(p)).find((v) => v !== undefined);
    if (value === undefined) {
      continue;
    }
    for (const sel of rule.selectors) {
      const compounds = sel.split(/\s+/).map(parseCompound);
      if (compounds.some((c) => c === null)) {
        const last = sel.split(/[\s>+~]+/).pop() ?? '';
        if (target.classes.some((cls) => new RegExp(`\\.${cls}(?![\\w-])`).test(last))) {
          throw new Error(`Unsupported selector "${sel}" declares ${props.join('/')}`);
        }
        continue;
      }
      const parsed = compounds as Compound[];
      if (!selectorMatches(parsed, chain)) {
        continue;
      }
      const spec = specificity(parsed);
      const cmp = best === null ? 1 : compareSpec(spec, best.spec);
      if (best === null || cmp > 0 || (cmp === 0 && rule.order >= best.order)) {
        best = { spec, order: rule.order, value };
      }
    }
  }
  if (best === null) {
    throw new Error(`No ${props.join('/')} rule matches .${target.classes.join('.')}`);
  }
  const m = /^var\(--([a-z]+-\d{2,3})\)$/.exec(best.value);
  if (m === null) {
    throw new Error(`Winning ${props.join('/')} "${best.value}" is not a design token`);
  }
  return m[1] as string;
}

const el = (classes: string[], hover = false, tag = 'a'): El => ({ tag, classes, hover });

describe('cascade resolver', () => {
  it('lets a later rule of equal specificity win', () => {
    const r = parseRules('.x { color: var(--gray-100); } .x { color: var(--gray-200); }');
    expect(resolve(r, [el(['x'])], ['color'])).toBe('gray-200');
  });
  it('lets higher specificity beat a later rule', () => {
    const r = parseRules('.p .x { color: var(--gray-300); } .x { color: var(--gray-400); }');
    expect(resolve(r, [el(['p'], false, 'div'), el(['x'])], ['color'])).toBe('gray-300');
  });
  it('lets a later compound rule beat an earlier hover rule of equal specificity', () => {
    const r = parseRules('.x:hover { color: var(--gray-500); } .x.y { color: var(--gray-600); }');
    expect(resolve(r, [el(['x', 'y'], true)], ['color'])).toBe('gray-600');
  });
  it('ignores a commented-out rule', () => {
    const r = parseRules('.x { color: var(--gray-100); } /* .x { color: var(--gray-900); } */');
    expect(resolve(r, [el(['x'])], ['color'])).toBe('gray-100');
  });
  it('skips rules inside @media blocks', () => {
    const r = parseRules('.x { color: var(--gray-100); }\n@media (max-width: 640px) {\n    .x { color: var(--gray-900); }\n}');
    expect(r.flatMap((rule) => rule.selectors)).toEqual(['.x']);
    expect(resolve(r, [el(['x'])], ['color'])).toBe('gray-100');
  });
  it('reads rules inside an @layer block and still skips a nested @media', () => {
    const r = parseRules('@layer components {\n    .x { color: var(--gray-100); }\n    @media (max-width: 640px) { .x { color: var(--gray-900); } }\n}');
    expect(resolve(r, [el(['x'])], ['color'])).toBe('gray-100');
  });
  it('throws on a child combinator in a color rule for the target', () => {
    const r = parseRules('.p > .x { color: var(--gray-100); }');
    expect(() => resolve(r, [el(['p'], false, 'div'), el(['x'])], ['color'])).toThrow(/Unsupported selector/);
  });
  it('throws on :not() in a color rule for the target', () => {
    const r = parseRules('.x:not(.y) { color: var(--gray-100); }');
    expect(() => resolve(r, [el(['x'])], ['color'])).toThrow(/Unsupported selector/);
  });
  it('skips an unsupported selector that declares only another property', () => {
    const r = parseRules('.x:first-of-type { text-align: right; } .x { color: var(--gray-100); }');
    expect(resolve(r, [el(['x'])], ['color'])).toBe('gray-100');
  });
  it('does not match a class that only shares a prefix', () => {
    const r = parseRules('.x { color: var(--gray-100); }');
    expect(() => resolve(r, [el(['x-y'])], ['color'])).toThrow(/No color rule/);
  });
  it('throws when the winning value is not a design token', () => {
    const r = parseRules('.x { color: inherit; }');
    expect(() => resolve(r, [el(['x'])], ['color'])).toThrow(/not a design token/);
  });
});

describe('token lookup', () => {
  it('throws on a token missing from input.css', () => {
    expect(() => tok('accent-0')).toThrow(/not found/);
  });
  it('fails loudly when a hover rule names a token missing from input.css', () => {
    const r = parseRules('.x:hover { color: var(--accent-900); }');
    const key = resolve(r, [el(['x'], true)], ['color']);
    expect(() => tok(key)).toThrow(/Token accent-900 not found/);
  });
});

const rules = parseRules(scheduleCss);

// Hovering a link always hovers its row, so the row is hovered in every case.
const row = (extra: string[]): El => ({ tag: 'div', classes: ['schedule-game', ...extra], hover: true });

const ROWS: Array<[string, El]> = [
  ['plain row', row([])],
  ['user-team row', row(['user-team-game'])],
  ['upcoming row', row(['schedule-game--upcoming'])],
  ['upcoming user-team row', row(['schedule-game--upcoming', 'user-team-game'])],
];

const teamLink: El = { tag: 'a', classes: ['schedule-game__team-link'], hover: true };

// Each path runs from just below the row to the element whose color is read.
const TARGETS: Array<[string, El[]]> = [
  ['team name', [teamLink, { tag: 'span', classes: ['schedule-game__team'], hover: true }]],
  ['win team name', [teamLink, { tag: 'span', classes: ['schedule-game__team', 'schedule-game__team--win'], hover: true }]],
  ['score link', [{ tag: 'a', classes: ['schedule-game__score-link'], hover: true }]],
  ['unplayed score span', [{ tag: 'span', classes: ['schedule-game__score-link'], hover: true }]],
  ['win score link', [{ tag: 'a', classes: ['schedule-game__score-link', 'schedule-game__team--win'], hover: true }]],
];

const cases: Array<[string, El, El[]]> = ROWS.flatMap(([rowName, rowEl]) =>
  TARGETS.map(([targetName, path]): [string, El, El[]] => [`${targetName} hover on a hovered ${rowName}`, rowEl, path]),
);

describe('schedule link hovers meet WCAG AA 4.5:1', () => {
  it.each(cases)('%s', (_name, rowEl, path) => {
    const fgKey = resolve(rules, [rowEl, ...path], ['color']);
    const bgKey = resolve(rules, [rowEl], ['background', 'background-color']);
    const ratio = contrast(tok(fgKey), tok(bgKey));
    expect(ratio, `${fgKey} on ${bgKey} is ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
  });
});
