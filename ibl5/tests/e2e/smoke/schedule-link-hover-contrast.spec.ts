import type { Locator } from '@playwright/test';
import { test as publicTest, expect } from '../fixtures/public';
import { gotoWithRetry } from '../helpers/navigation';

// Rgb / parseCssRgb / relativeLuminance / contrastRatio: copied verbatim from accessibility.spec.ts.

type Rgb = [number, number, number];

function parseCssRgb(value: string): { rgb: Rgb; alpha: number } {
  const match = value.match(/^rgba?\(\s*(\d+(?:\.\d+)?)[,\s]+(\d+(?:\.\d+)?)[,\s]+(\d+(?:\.\d+)?)(?:[,\s/]+(\d+(?:\.\d+)?%?))?\s*\)$/);
  if (!match) {
    throw new Error(`Unparseable CSS color: ${value}`);
  }
  const alphaRaw = match[4];
  const alpha =
    alphaRaw === undefined
      ? 1
      : alphaRaw.endsWith('%')
        ? parseFloat(alphaRaw) / 100
        : parseFloat(alphaRaw);
  return { rgb: [Number(match[1]), Number(match[2]), Number(match[3])], alpha };
}

function relativeLuminance([r, g, b]: Rgb): number {
  const [lr, lg, lb] = [r, g, b].map((channel) => {
    const c = channel / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * lr! + 0.7152 * lg! + 0.0722 * lb!;
}

function contrastRatio(foreground: Rgb, background: Rgb): number {
  const [lighter, darker] = [relativeLuminance(foreground), relativeLuminance(background)].sort(
    (a, b) => b - a,
  );
  return (lighter! + 0.05) / (darker! + 0.05);
}

// CI runs logged out. jslib/user-team-highlighter.js adds user-team-game only for the logged-in
// user's team, and a played row never carries --upcoming, so the test sets both classes itself.
// [state, classes to add, hovered row background that proves the classes took effect]
const ROW_STATES: Array<[string, string[], string]> = [
  ['plain', [], 'rgb(249, 250, 251)'],
  ['user-team', ['user-team-game'], 'rgb(253, 230, 138)'],
  ['upcoming', ['schedule-game--upcoming'], 'rgb(253, 186, 116)'],
  ['upcoming user-team', ['schedule-game--upcoming', 'user-team-game'], 'rgb(253, 230, 138)'],
];

const SCORE = 'a.schedule-game__score-link:not(.schedule-game__team--win)';
const WIN_SCORE = 'a.schedule-game__score-link.schedule-game__team--win';

// [label, hovered element, element whose color is read]; both selectors are relative to the row.
const TARGETS: Array<[string, string, string]> = [
  [
    'team name',
    'a.schedule-game__team-link:has(.schedule-game__team:not(.schedule-game__team--win))',
    'a.schedule-game__team-link .schedule-game__team:not(.schedule-game__team--win)',
  ],
  [
    'win team name',
    'a.schedule-game__team-link:has(.schedule-game__team--win)',
    'a.schedule-game__team-link .schedule-game__team--win',
  ],
  ['score link', SCORE, SCORE],
  ['win score link', WIN_SCORE, WIN_SCORE],
];

/** Wait for running transitions on the element and its row to finish. */
async function settle(target: Locator): Promise<void> {
  await target.evaluate(async (node) => {
    const rowEl = node.closest('.schedule-game');
    const animations = [...node.getAnimations(), ...(rowEl ? rowEl.getAnimations() : [])];
    await Promise.all(animations.map((a) => a.finished.catch(() => undefined)));
  });
}

publicTest.describe('Schedule link hover contrast (WCAG 1.4.3)', () => {
  publicTest.use({ viewport: { width: 1280, height: 720 } });
  // The league schedule renders every team and is slow under parallel CI shard load.
  publicTest.setTimeout(60000);

  for (const url of ['modules.php?name=Schedule', 'modules.php?name=Schedule&teamid=1']) {
    publicTest(`hovered team-name and score links meet 4.5:1 in every row state on ${url}`, async ({
      page,
      appState,
    }) => {
      await appState({
        'Trivia Mode': 'Off',
        'Current Season Phase': 'Regular Season',
        'Current Season Ending Year': '2026',
      });
      await page.emulateMedia({ reducedMotion: 'reduce' });
      await gotoWithRetry(page, url);

      // ci-seed.sql: played team 1 rows render linked scores and team links (the sibling
      // `Schedule vs-link contrast` block relies on the same rows). A seed change that drops them fails here.
      let candidates = page.locator('.schedule-game:not(.schedule-game--upcoming)');
      for (const [, hoverSel] of TARGETS) {
        candidates = candidates.filter({ has: page.locator(hoverSel) });
      }
      await expect(candidates.first()).toBeVisible();

      // Pin one row by attribute. Locators are lazy: adding --upcoming below would otherwise
      // re-point a `:not(.schedule-game--upcoming)` locator at a different, untouched row.
      await candidates.first().evaluate((node) => node.setAttribute('data-hover-probe', ''));
      const row = page.locator('[data-hover-probe]');

      for (const [state, classes, rowBackground] of ROW_STATES) {
        await row.evaluate((node, add) => {
          node.classList.remove('user-team-game', 'schedule-game--upcoming');
          node.classList.add(...add);
        }, classes);

        for (const [label, hoverSel, readSel] of TARGETS) {
          const hovered = row.locator(hoverSel).first();
          const read = row.locator(readSel).first();
          await page.mouse.move(0, 0);
          await settle(read);
          const resting = await read.evaluate((node) => getComputedStyle(node).color);

          await hovered.hover();
          await expect
            .poll(() => read.evaluate((node) => getComputedStyle(node).color), {
              message: `${label} color changes on hover (${state} row)`,
            })
            .not.toBe(resting);
          await settle(read);

          await expect
            .poll(
              async () => {
                const { fg, bg } = await read.evaluate((node) => ({
                  fg: getComputedStyle(node).color,
                  bg: getComputedStyle(node.closest('.schedule-game')!).backgroundColor,
                }));
                // Wait for this state's solid hover color. A wrong or half-faded row background
                // scores 0, so a class toggle that did not take effect fails here.
                const ratio = contrastRatio(parseCssRgb(fg).rgb, parseCssRgb(bg).rgb);
                return bg === rowBackground ? ratio : 0;
              },
              { message: `${label} hover contrast (${state} row)`, timeout: 5000 },
            )
            .toBeGreaterThanOrEqual(4.5);
        }
      }
    });
  }
});
