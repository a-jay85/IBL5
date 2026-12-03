import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const ibl5Root = fileURLToPath(new URL('../../', import.meta.url));
const inputCss = readFileSync(`${ibl5Root}design/input.css`, 'utf8');
const scheduleCss = readFileSync(`${ibl5Root}design/components/schedule.css`, 'utf8');

function parseTokens(css: string): Map<string, string> {
  const tokens = new Map<string, string>();
  const re = /^\s*--color-(gray|accent|warning)-(\d{2,3}):\s*(#[0-9a-fA-F]{6})\s*;/gm;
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

/** Body of the top-level rule whose selector starts at column 0 (media-query rules are indented and skipped). */
function ruleBody(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const m = new RegExp(`^${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(css);
  if (m === null) {
    throw new Error(`Rule ${selector} not found in schedule.css`);
  }
  return m[1] as string;
}

/** Token key of `<prop>: var(--<key>)` inside a rule body; `color` never matches `background-color`. */
function tokenOf(selector: string, prop: 'color' | 'background', css: string = scheduleCss): string {
  const body = ruleBody(css, selector);
  const m = new RegExp(`(?:^|[;{\\s])${prop}:\\s*var\\(--([a-z]+-\\d{2,3})\\)`).exec(body);
  if (m === null) {
    throw new Error(`${prop}: var(--*) not found in ${selector}`);
  }
  return m[1] as string;
}

const ROW_PLAIN = '.schedule-game:hover';
const ROW_UPCOMING = '.schedule-game--upcoming:hover';
const ROW_USER_TEAM = '.schedule-game.user-team-game:hover';
const VS_HOVER = '.schedule-game__vs:hover';
const VS_HOVER_UPCOMING = '.schedule-game--upcoming .schedule-game__vs:hover';

describe('contrast helper', () => {
  it('reproduces the WCAG reference ratio', () => {
    expect(contrast('#ffffff', '#000000')).toBeCloseTo(21, 2);
  });
});

// Hovering the "@" always hovers its row, so the only backgrounds under a hovered "@"
// are the three row hover colors. A row carrying both --upcoming and user-team-game
// paints warning-200 (higher specificity) while the upcoming "@" override still applies.
const cases: Array<[string, string, string]> = [
  ['"@" hover on a plain row hover', VS_HOVER, ROW_PLAIN],
  ['"@" hover on a user-team row hover', VS_HOVER, ROW_USER_TEAM],
  ['upcoming "@" hover on an upcoming row hover', VS_HOVER_UPCOMING, ROW_UPCOMING],
  ['upcoming "@" hover on an upcoming user-team row hover', VS_HOVER_UPCOMING, ROW_USER_TEAM],
];

describe('schedule "@" hover meets WCAG AA 4.5:1', () => {
  it.each(cases)('%s', (_name, fgSel, bgSel) => {
    const fgKey = tokenOf(fgSel, 'color');
    const bgKey = tokenOf(bgSel, 'background');
    const ratio = contrast(tok(fgKey), tok(bgKey));
    expect(ratio, `${fgKey} on ${bgKey} is ${ratio.toFixed(2)}:1`).toBeGreaterThanOrEqual(4.5);
  });
});

describe('schedule "@" hover token lookup', () => {
  it('throws for a hover rule naming a token absent from input.css', () => {
    const css = `${VS_HOVER} {\n    color: var(--accent-900);\n}\n`;
    const key = tokenOf(VS_HOVER, 'color', css);
    expect(() => tok(key)).toThrow('Token accent-900 not found in design/input.css');
  });
});
