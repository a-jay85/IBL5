import type { Locator, Page } from '@playwright/test';
import { test as publicTest, expect } from '../fixtures/public';
import { gotoWithRetry } from '../helpers/navigation';

type Rgb = [number, number, number];

function parseRgb(css: string): Rgb {
  const m = /^rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(css);
  if (m === null) {
    throw new Error(`Unparseable color "${css}"`);
  }
  return [Number(m[1]), Number(m[2]), Number(m[3])];
}

function luminance([r, g, b]: Rgb): number {
  const lin = (c: number): number => {
    const s = c / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrastRatio(fg: Rgb, bg: Rgb): number {
  const [hi, lo] = [luminance(fg), luminance(bg)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

// design/input.css: warning-200 #fde68a, accent-300 #fdba74, gray-50 #f9fafb, accent-700 #c2410c, gray-600 #4b5563.
const WARNING_200 = 'rgb(253, 230, 138)';
const ACCENT_300 = 'rgb(253, 186, 116)';
const GRAY_50 = 'rgb(249, 250, 251)';
const ACCENT_700 = 'rgb(194, 65, 12)';
const GRAY_600 = 'rgb(75, 85, 99)';

const WIN_TEAM = 'span.schedule-game__team.schedule-game__team--win';
const WIN_SCORE = '.schedule-game__score-link.schedule-game__team--win';
const LOSS_SCORE = '.schedule-game__score-link:not(.schedule-game__team--win)';
const RECORD = '.schedule-game__record';

// Copied byte-for-byte from the `Schedule vs-link contrast` block in accessibility.spec.ts.
const URLS = ['modules.php?name=Schedule', 'modules.php?name=Schedule&teamid=1'];

const APP_STATE = {
  'Trivia Mode': 'Off',
  'Current Season Phase': 'Regular Season',
  'Current Season Ending Year': '2026',
};

async function openPinnedRow(page: Page, url: string): Promise<Locator> {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await gotoWithRetry(page, url);
  // ci-seed.sql gives team 1 played rows with a winner and linked scores; the
  // `Schedule vs-link contrast` block relies on the same rows. A seed change that drops them fails here.
  const candidates = page
    .locator('.schedule-game:not(.schedule-game--upcoming)')
    .filter({ has: page.locator(WIN_TEAM) })
    .filter({ has: page.locator(WIN_SCORE) })
    .filter({ has: page.locator(LOSS_SCORE) });
  await expect(candidates.first()).toBeVisible();
  // Pin by attribute: adding --upcoming below would re-point the lazy :not() locator.
  await candidates.first().evaluate((node) => node.setAttribute('data-rest-hover-probe', ''));
  return page.locator('[data-rest-hover-probe]');
}

/** Force the row state, then hover the row's left edge so no link sits under the pointer. */
async function hoverRowEdge(page: Page, row: Locator, classes: string[], rowBg: string): Promise<void> {
  await page.mouse.move(0, 0);
  await row.evaluate((node, add) => {
    node.classList.remove('user-team-game', 'schedule-game--upcoming');
    node.classList.add(...add);
  }, classes);
  await row.scrollIntoViewIfNeeded();
  const box = await row.boundingBox();
  if (box === null) {
    throw new Error('Pinned schedule row has no layout box');
  }
  await page.mouse.move(box.x + 2, box.y + box.height / 2);
  await expect(row.locator('a:hover')).toHaveCount(0);
  await expect.poll(() => row.evaluate((node) => getComputedStyle(node).backgroundColor)).toBe(rowBg);
  await row.evaluate(async (node) => {
    await Promise.all(node.getAnimations({ subtree: true }).map((a) => a.finished.catch(() => undefined)));
  });
}

async function textColor(row: Locator, sel: string): Promise<string> {
  return row.locator(sel).first().evaluate((node) => getComputedStyle(node).color);
}

async function ratioOn(row: Locator, sel: string, rowBg: string): Promise<number> {
  return contrastRatio(parseRgb(await textColor(row, sel)), parseRgb(rowBg));
}

publicTest.describe('Schedule hovered-row text contrast (WCAG 1.4.3)', () => {
  publicTest.use({ viewport: { width: 1280, height: 720 } });
  publicTest.setTimeout(60000);

  for (const url of URLS) {
    publicTest(`user-team row: winner name and winner score clear 4.5:1 on ${url}`, async ({ page, appState }) => {
      await appState(APP_STATE);
      const row = await openPinnedRow(page, url);
      await hoverRowEdge(page, row, ['user-team-game'], WARNING_200);
      expect(await ratioOn(row, WIN_TEAM, WARNING_200), 'winner name').toBeGreaterThanOrEqual(4.5);
      expect(await ratioOn(row, WIN_SCORE, WARNING_200), 'winner score').toBeGreaterThanOrEqual(4.5);
    });

    publicTest(`upcoming row: record and score clear 4.5:1 on ${url}`, async ({ page, appState }) => {
      await appState(APP_STATE);
      const row = await openPinnedRow(page, url);
      await hoverRowEdge(page, row, ['schedule-game--upcoming'], ACCENT_300);
      expect(await ratioOn(row, RECORD, ACCENT_300), 'record').toBeGreaterThanOrEqual(4.5);
      expect(await ratioOn(row, LOSS_SCORE, ACCENT_300), 'score').toBeGreaterThanOrEqual(4.5);
    });

    publicTest(`plain row: hovered winner name and record keep their resting colors on ${url}`, async ({ page, appState }) => {
      await appState(APP_STATE);
      const row = await openPinnedRow(page, url);
      await hoverRowEdge(page, row, [], GRAY_50);
      expect(await textColor(row, WIN_TEAM)).toBe(ACCENT_700);
      expect(await textColor(row, RECORD)).toBe(GRAY_600);
    });
  }
});
