// Pure, I/O-free triage + HTML rendering for the change-driven visual-review
// gallery. Mirrors vr-review-comment.ts / vr-coverage-map.ts: no fs, no git, no
// network — every dependency is passed in as a Buffer, so the whole module is
// unit-testable against synthetic PNGs (see tests/ts-unit/vr-gallery.test.ts).
//
// The gallery is CHANGE-driven, not failure-driven: a cell appears only when the
// PR's actual render differs from master's COMMITTED baseline (read by the I/O
// wrapper via `git show <base.sha>:<snapshot>`, so it is immune to a baseline
// regen into the PR branch). Two independent PR renders (A and a post-reload B)
// let us demote self-disagreeing (flaky) cells into an infra section instead of
// reporting them as real changes.

import { countChangedPixels } from './vr-pixel-compare';
import { PNG } from 'pngjs';
import type { Viewport } from './vr-manifest';
import { DEMO_HREF, DEMO_LINK_TEXT } from './vr-compare-page';

// Per-pixel colour-distance threshold for what counts as a "different" pixel. This
// MIRRORS the VR gate: `toHaveScreenshot` in ibl5/playwright.visual.config.ts
// sets only `maxDiffPixelRatio` and leaves `threshold` at Playwright's default
// of 0.2 on its own bundled pixelmatch, which still uses the YIQ metric.
// Our pixelmatch 8 measures OKLab HyAB distance instead, so 0.2 is no longer
// the same cutoff: the #2599 pairs' full-coverage cutoffs moved from
// 0.1848/0.1856/0.2042 (gray/accent/hover) to 0.192/0.206/0.255. 0.22 is the
// pixelmatch-8 equivalent of the gate's 0.2: it keeps the resting-state
// recolors under it and the hover pair over it, as under YIQ. Matching it here
// is the other half of gate parity: with pixelmatch's own stricter 0.1 default
// the gallery would flag MORE anti-aliasing/font pixels per cell than the gate,
// inflating the diff ratio above the gate's and re-surfacing sub-gate noise the
// ratio floor alone can't suppress. See ADR-0074 Consequences for both sync
// points (this threshold and the ratio floor).
export const GATE_PIXEL_THRESHOLD = 0.22;

// Review-only strict pass (ADR 0180, amends ADR-0074). Never gates: it only
// feeds the gallery's changed set. 0.065 sits above the faintest anti-alias
// fringe of a #2599 recolor (quarter coverage, OKLab min-t 0.0425 to 0.0593)
// and below half-coverage and solid glyph pixels (min-t 0.0896 to 0.2547), so
// solid and half-covered text pixels of a one-step palette recolor count.
// (Retuned from 0.05 for pixelmatch 8's OKLab HyAB metric.)
export const STRICT_PIXEL_THRESHOLD = 0.065;
// Absolute floor, replacing the gate's ratio: 0.005 of a 1280x2000 full-page
// shot is 12800 pixels, far more than one recoloured link or label. 25 pixels
// is under a single short word's solid-glyph count and above isolated jitter.
export const STRICT_MIN_CHANGED_PIXELS = 25;

export type CellVerdict = 'changed' | 'unchanged' | 'flake' | 'new' | 'infra';

export interface TriageInput {
  /** master's committed baseline (git show base.sha:snapshot), or null if none. */
  before: Buffer | null;
  /** the PR's first render of this cell, or null if it failed to render. */
  afterA: Buffer | null;
  /** the PR's second (post-reload) render, or null if it failed/was skipped. */
  afterB: Buffer | null;
  /** per-cell ratio tolerance (VrRow.extraMaxDiffPixelRatio); defaults to 0. */
  maxDiffPixelRatio?: number;
  /**
   * Opt-in review-only strict pass; the I/O wrapper decides per row. Defaulting
   * to off keeps every existing caller and test on gate-parity triage.
   */
  strictReview?: boolean;
}

export interface TriageResult {
  verdict: CellVerdict;
  /** PNG bytes to display in the "diff" column; present only for 'changed'. */
  diff?: Buffer;
  /** fraction of pixels that differ from the baseline; present for pixel-diff 'changed'. */
  changedRatio?: number;
  /** set only when the strict pass upgraded a gate-parity 'unchanged' to 'changed'. */
  strict?: true;
}

function decode(buf: Buffer): PNG {
  return PNG.sync.read(buf);
}

function dimsEqual(a: PNG, b: PNG): boolean {
  return a.width === b.width && a.height === b.height;
}

// pixelmatch THROWS when the two images differ in size, so every call site must
// be guarded by a dimsEqual() check first — those guards are load-bearing.
function diffRatio(
  a: PNG,
  b: PNG,
  threshold = GATE_PIXEL_THRESHOLD,
): { ratio: number; diff: PNG; count: number } {
  const { width, height } = a;
  const diff = new PNG({ width, height });
  const changed = countChangedPixels(a.data, b.data, diff.data, width, height, { threshold });
  return { ratio: changed / (width * height), diff, count: changed };
}

/**
 * Triage one cell against master's baseline using two PR renders.
 *
 * Ordered logic (first match wins):
 *   1. afterA missing          → infra   (PR failed to render the cell)
 *   2. before missing          → new     (no committed baseline)
 *   3. dims(afterA) ≠ dims(afterB)   → flake (renders self-disagree)
 *   4. afterA vs afterB ratio > T    → flake
 *   5. dims(before) ≠ dims(afterA)   → changed (show the new render; no pixel diff)
 *   6. before vs afterA ratio ≤ T    → unchanged
 *   7. otherwise                     → changed (with pixelmatch diff + ratio)
 *   8. strictReview && verdict unchanged && afterB present && strict A-vs-B
 *      count < floor && strict before-vs-A count >= floor → changed (strict: true)
 *
 * The strict pass never produces flake, infra, or new, and never alters a
 * non-'unchanged' verdict.
 *
 * When afterB is missing we cannot confirm self-stability, so steps 3–4 are
 * skipped and any would-be 'changed' verdict is demoted to 'infra'; 'unchanged'
 * is safe to keep.
 */
export function triageCell(input: TriageInput): TriageResult {
  const { before, afterA, afterB } = input;
  const T = input.maxDiffPixelRatio ?? 0;

  // 1. The PR produced no render for this cell → infrastructure failure.
  if (afterA === null) return { verdict: 'infra' };

  // 2. No committed baseline on the PR base → brand-new snapshot.
  if (before === null) return { verdict: 'new' };

  const a = decode(afterA);
  const baseline = decode(before);
  const hasB = afterB !== null;

  // 3–4. Self-stability: if the PR's two renders disagree (different size, or
  // pixels beyond tolerance) the cell is flaky — surface it in the infra
  // section, never as a real change.
  const b = afterB !== null ? decode(afterB) : null;
  if (b !== null) {
    if (!dimsEqual(a, b)) return { verdict: 'flake' };
    if (diffRatio(a, b).ratio > T) return { verdict: 'flake' };
  }

  // Resolve the change verdict against master's baseline.
  let result: TriageResult;
  if (!dimsEqual(baseline, a)) {
    // Dimensions changed — can't pixel-diff; surface the new render itself.
    result = { verdict: 'changed', diff: afterA };
  } else {
    const { ratio, diff } = diffRatio(baseline, a);
    result =
      ratio <= T
        ? { verdict: 'unchanged' }
        : { verdict: 'changed', diff: PNG.sync.write(diff), changedRatio: ratio };
  }

  // Without a second render we can't confirm the change is stable, so demote a
  // single-render 'changed' to infra. 'unchanged' stays as-is.
  if (!hasB && result.verdict === 'changed') return { verdict: 'infra' };

  // 8. Review-only strict upgrade (monotonic). Only a gate-parity 'unchanged'
  // with a second render can move, and only to 'changed'. A cell whose two
  // renders disagree under the strict threshold keeps its 'unchanged'.
  if (input.strictReview === true && result.verdict === 'unchanged' && b !== null) {
    const selfDiff = diffRatio(a, b, STRICT_PIXEL_THRESHOLD);
    if (selfDiff.count < STRICT_MIN_CHANGED_PIXELS) {
      const strict = diffRatio(baseline, a, STRICT_PIXEL_THRESHOLD);
      if (strict.count >= STRICT_MIN_CHANGED_PIXELS) {
        return {
          verdict: 'changed',
          diff: PNG.sync.write(strict.diff),
          changedRatio: strict.ratio,
          strict: true,
        };
      }
    }
  }

  return result;
}

export type GalleryCell = {
  module: string;
  viewport: Viewport;
  title: string;
  verdict: CellVerdict;
  isNew?: boolean;
};

const GALLERY_CSS = `
  body { font-family: system-ui, sans-serif; margin: 1.5rem; background: #fafafa; color: #1a1a1a; }
  h1 { font-size: 1.4rem; }
  section.vr-module { margin-bottom: 2rem; }
  section.vr-module > h2 { font-size: 1.1rem; border-bottom: 1px solid #ddd; padding-bottom: .25rem; }
  h3 { font-size: .95rem; margin: 1rem 0 .25rem; scroll-margin-top: 1rem; }
  .vr-viewport { color: #777; font-weight: normal; }
  .vr-cell { display: flex; flex-wrap: wrap; gap: 1rem; }
  figure { margin: 0; }
  figcaption { font-size: .75rem; color: #555; margin-bottom: .25rem; }
  img { max-width: 360px; border: 1px solid #ccc; background: #fff; }
`.trim();

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function escapeAttr(s: string): string {
  return escapeHtml(s).replace(/"/g, '&quot;');
}

function imgFig(caption: string, src: string): string {
  return `<figure><figcaption>${escapeHtml(caption)}</figcaption><img loading="lazy" src="${escapeAttr(src)}" alt="${escapeAttr(caption)}"></figure>`;
}

function cellBlock(cell: GalleryCell): string {
  const isNew = cell.isNew === true || cell.verdict === 'new';
  const figures = isNew
    ? [imgFig('After (new)', `${cell.title}.after.png`)]
    : [
        imgFig('Before (master)', `${cell.title}.before.png`),
        imgFig('After (this PR)', `${cell.title}.after.png`),
        imgFig('Diff', `${cell.title}.diff.png`),
      ];
  return [
    `<h3 id="${escapeAttr(cell.title)}">${escapeHtml(cell.title)} <span class="vr-viewport">(${escapeHtml(cell.viewport)})</span></h3>`,
    '<div class="vr-cell">',
    ...figures,
    '</div>',
  ].join('\n');
}

/**
 * Render the change gallery HTML. Callers pass only the cells worth showing
 * (changed + new); each becomes an anchored `<h3 id="<title>">` so the PR
 * comment's per-cell links (`…/visual-review/#<title>`) jump straight to it.
 */
export function buildGalleryHtml(cells: GalleryCell[]): string {
  const byModule = new Map<string, GalleryCell[]>();
  for (const cell of cells) {
    const list = byModule.get(cell.module) ?? [];
    list.push(cell);
    byModule.set(cell.module, list);
  }

  const sections = [...byModule.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([module, group]) => {
      const blocks = group.map(cellBlock).join('\n');
      return `<section class="vr-module">\n<h2>${escapeHtml(module)}</h2>\n${blocks}\n</section>`;
    });

  return [
    '<!doctype html>',
    '<html lang="en">',
    '<head>',
    '<meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    '<title>Visual review — changed renders</title>',
    `<style>\n${GALLERY_CSS}\n</style>`,
    '</head>',
    '<body>',
    '<h1>Visual review — changed renders</h1>',
    `<p><a href="${DEMO_HREF}">${DEMO_LINK_TEXT}</a></p>`,
    sections.join('\n'),
    '</body>',
    '</html>',
  ].join('\n');
}
