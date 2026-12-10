import { existsSync, readFileSync, writeFileSync } from 'fs';
import { dirname, resolve } from 'path';
import { fileURLToPath } from 'url';
import { test } from './fixtures/base';
import {
  manualShotFile,
  setupStepsFor,
  type ManualRowResult,
  type ManualShotSide,
  type ManualRowStatus,
  type ManualVrRow,
  type VrRole,
} from './vr-manual-rows';
import { closeupShot, composeMotion, mediaPatch, recordMotion } from './vr-media';

/**
 * Capture spec for the truly-manual visual-row screenshot pipeline (ADR-0126).
 *
 * Input:  ibl5/vr-manual-rows.json — written by
 *         `bin/vr-review-comment --manual-rows-from-pr=N` (shipped in #2216).
 * Output: ibl5/vr-manual-shots/<label>.png per `ok` row, plus the SAME
 *         vr-manual-rows.json rewritten in place with a `status` (and `error`)
 *         merged onto every row. That merged file is what
 *         `bin/vr-review-comment --manual-gallery=…` reads to build the
 *         sticky PR comment.
 *         With VR_MANUAL_SIDE=before (the base-SHA pass) it writes
 *         <label>.before.png and merges `beforeStatus` (and `beforeError`)
 *         instead, leaving the after pass's fields intact. It skips `setup`:
 *         the after pass already applied it to the shared DB (setupStepsFor).
 *         A row with hover=<selector> hovers that element after the anchor is
 *         visible and shoots the viewport instead of the full page.
 *         closeup= / motion= rows also write <label>.closeup[.before].png,
 *         recordings under frames/, and (before pass) <label>.motion.mp4.
 *
 * These screenshots are one-shot review aids, never a gate: nothing is compared
 * against a baseline, and the workflow step runs under `continue-on-error`.
 * Every row therefore records a status instead of throwing — one broken `vr:`
 * cell must not suppress the other rows' screenshots.
 *
 * DB safety: this runs inside the isolated `Visual Regression` job, AFTER the
 * baseline diff has already shot its actuals, so a `setup` mutation cannot
 * invalidate a baseline. The `vr:` grammar restricts `setup` to
 * `test-state.php?action=…`, whose actions are individually idempotent.
 */

const __specDir = dirname(fileURLToPath(import.meta.url));
const IBL5_DIR = resolve(__specDir, '..', '..');
const ROWS_JSON = resolve(IBL5_DIR, 'vr-manual-rows.json');
const SHOTS_DIR = resolve(IBL5_DIR, 'vr-manual-shots');

const AUTH_STATE: Record<Exclude<VrRole, 'anon'>, string> = {
  admin: resolve(IBL5_DIR, 'playwright/.auth/user.json'),
  regular: resolve(IBL5_DIR, 'playwright/.auth/regular.json'),
};

const ANON_STATE = { cookies: [], origins: [] };

type RowsFile = { rows?: ManualVrRow[]; errors?: string[] };

function loadRows(): { file: RowsFile; rows: ManualVrRow[] } {
  if (!existsSync(ROWS_JSON)) return { file: {}, rows: [] };
  try {
    const parsed = JSON.parse(readFileSync(ROWS_JSON, 'utf-8')) as RowsFile;
    return { file: parsed, rows: Array.isArray(parsed.rows) ? parsed.rows : [] };
  } catch {
    // A corrupt input file means zero rows, never a crashed capture step.
    return { file: {}, rows: [] };
  }
}

// VR_MANUAL_SIDE=before is the base-SHA pass: it writes <label>.before.png and
// merges `beforeStatus` onto rows the after pass already recorded. Unset or
// empty means `after` (today's CI path); anything else fails at load.
function readSide(): ManualShotSide {
  const raw = process.env.VR_MANUAL_SIDE ?? '';
  if (raw === '' || raw === 'after') return 'after';
  if (raw === 'before') return 'before';
  throw new Error(`VR_MANUAL_SIDE must be before|after (got "${raw}")`);
}

const SIDE = readSide();

const { file: rowsFile, rows } = loadRows();

// Statuses accumulate across tests; afterAll merges them back into the file.
const statuses = new Map<string, { status: ManualRowStatus; error?: string }>();
// Per-media outcomes, merged over the row's fields; they never change `status`.
const media = new Map<string, Partial<ManualRowResult>>();

function patchMedia(label: string, p: Partial<ManualRowResult>): void {
  media.set(label, { ...(media.get(label) ?? {}), ...p });
}

function record(label: string, status: ManualRowStatus, error?: string): void {
  statuses.set(label, error === undefined ? { status } : { status, error });
}

if (rows.length > 0) {
  test.afterAll(() => {
    const merged = rows.map((r) => {
      const s = statuses.get(r.label) ?? { status: 'failed' as ManualRowStatus, error: 'not captured' };
      if (SIDE === 'before') {
        // Keep the after pass's fields; only the before outcome is ours.
        const prior = r as ManualVrRow & Partial<ManualRowResult>;
        return {
          ...prior,
          beforeStatus: s.status,
          ...(s.error ? { beforeError: s.error } : {}),
          ...(media.get(r.label) ?? {}),
        };
      }
      // Spread the input row so the before pass can re-read url/role/anchor.
      const result: ManualVrRow & ManualRowResult = {
        ...r,
        status: s.status,
        ...(s.error ? { error: s.error } : {}),
        ...(media.get(r.label) ?? {}),
      };
      return result;
    });
    writeFileSync(ROWS_JSON, JSON.stringify({ ...rowsFile, rows: merged }, null, 2) + '\n');
  });

  for (const row of rows) {
    // Fall back to ANON_STATE when regular.json is absent so test.use() doesn't
    // throw before the body guard can record 'skipped' (Playwright resolves a
    // path-string storageState in the context fixture, before the test body runs).
    const storageState =
      row.role === 'anon'
        ? ANON_STATE
        : row.role === 'regular' && !existsSync(AUTH_STATE.regular)
          ? ANON_STATE
          : AUTH_STATE[row.role];

    test.describe(`manual row ${row.row} — ${row.label}`, () => {
      test.use({ storageState });

      test(`capture ${row.label}`, async ({ page, request }) => {
        if (row.closeup !== undefined || row.motion !== undefined) test.setTimeout(120_000);
        // A `regular` row is skipped rather than failed when regular.json is
        // absent — auth-regular.setup.ts skips itself when
        // IBL_TEST_USER_REGULAR is unset, which is the documented local default.
        if (row.role === 'regular' && !existsSync(AUTH_STATE.regular)) {
          record(row.label, 'skipped', 'playwright/.auth/regular.json missing (IBL_TEST_USER_REGULAR unset)');
          return;
        }

        try {
          for (const s of setupStepsFor(row, SIDE)) {
            const method = s.method.toUpperCase();
            const resp =
              method === 'POST'
                ? await request.post(s.path)
                : method === 'DELETE'
                  ? await request.delete(s.path)
                  : await request.get(s.path);
            if (!resp.ok()) {
              // Abandon the row — never retried, never fixed up.
              record(row.label, 'failed', `setup ${method} ${s.path} -> HTTP ${resp.status()}`);
              return;
            }
          }

          await page.goto(row.url);
          await page.locator(row.anchor).first().waitFor({ state: 'visible' });
          if (row.hover) {
            const target = page.locator(row.hover).first();
            await target.waitFor({ state: 'visible', timeout: 10_000 });
            await target.scrollIntoViewIfNeeded();
            await target.hover();
            const hovered = await target.evaluate((el) => el.matches(':hover'));
            if (!hovered) {
              record(row.label, 'failed', `hover=${row.hover} did not take :hover`);
              return;
            }
          }
          await page.screenshot({
            path: resolve(SHOTS_DIR, manualShotFile(row.label, SIDE)),
            // A full-page capture resizes the page under a parked mouse and can
            // drop :hover, so a hover row shoots the viewport the target sits in.
            fullPage: !row.hover,
          });
          record(row.label, 'ok');

          // The before pass reads the after pass's merged fields from the file.
          const prior = row as ManualVrRow & Partial<ManualRowResult>;
          if (row.closeup !== undefined && prior.closeupStatus !== 'failed') {
            try {
              await closeupShot(
                page,
                row.closeup,
                SIDE,
                resolve(SHOTS_DIR, manualShotFile(row.label, SIDE === 'after' ? 'closeup' : 'closeup.before')),
              );
            } catch (err) {
              const error = err instanceof Error ? err.message : String(err);
              patchMedia(row.label, mediaPatch(prior, SIDE, 'closeup', { ok: false, error }));
            }
          }
          if (row.motion !== undefined && prior.motionStatus !== 'failed') {
            try {
              await recordMotion(page.context(), {
                kind: row.motion,
                url: row.url,
                anchor: row.anchor,
                target: row.motion === 'hover' ? row.hover : row.click,
                framesDir: resolve(SHOTS_DIR, 'frames', row.label, SIDE),
              });
              if (SIDE === 'before') {
                const err = await composeMotion(page.context(), SHOTS_DIR, row.label);
                patchMedia(
                  row.label,
                  mediaPatch(prior, SIDE, 'motion', err ? { ok: false, error: err } : { ok: true }),
                );
              }
            } catch (err) {
              const error = err instanceof Error ? err.message : String(err);
              patchMedia(row.label, mediaPatch(prior, SIDE, 'motion', { ok: false, error }));
            }
          }
        } catch (err) {
          record(row.label, 'failed', err instanceof Error ? err.message : String(err));
        }
      });
    });
  }
}
