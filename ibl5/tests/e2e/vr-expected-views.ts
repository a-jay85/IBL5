// Playwright reporter for playwright.visual.config.ts. It writes the VR view
// titles this run expects to render into vr-actuals/expected-views.json, so
// bin/vr-build-gallery can list a view that failed before its first
// screenshot (no .a.png) as failed. Backlog#2364.
import { mkdirSync, writeFileSync } from 'node:fs';
import { basename, dirname, resolve } from 'node:path';
import type { FullConfig, Reporter, Suite, TestCase } from '@playwright/test/reporter';

export const EXPECTED_VIEWS_FILE = 'expected-views.json';
export const MISSING_RENDER_ERROR = 'no render captured: the view failed before its first screenshot';
const SPEC_FILE = 'visual-regression.spec.ts';
const VR_PROJECT = 'chromium';

/** Parse expected-views.json. Throws on any shape other than {"titles": [non-empty strings]}. */
export function parseExpectedViews(raw: string): string[] {
  const parsed: unknown = JSON.parse(raw);
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw new Error('expected an object with a "titles" array');
  }
  const titles = (parsed as { titles?: unknown }).titles;
  if (!Array.isArray(titles) || !titles.every((t) => typeof t === 'string' && t.length > 0)) {
    throw new Error('"titles" must be an array of non-empty strings');
  }
  return titles as string[];
}

/**
 * Titles of the VR cells this run selected: chromium project, the VR spec only,
 * minus tests marked skipped (static or runtime test.skip / fixme). A test that
 * never ran because the `setup` dependency failed keeps expectedStatus
 * 'passed', so it stays expected and the builder lists it as failed.
 */
export function expectedViewTitles(tests: TestCase[]): string[] {
  const titles = tests
    .filter((t) => t.parent.project()?.name === VR_PROJECT)
    .filter((t) => basename(t.location.file) === SPEC_FILE)
    .filter((t) => t.expectedStatus !== 'skipped')
    .map((t) => t.title);
  return [...new Set(titles)].sort();
}

export default class ExpectedViewsReporter implements Reporter {
  private readonly outputFile: string;
  private suite: Suite | null = null;

  constructor(options: { outputFile?: string } = {}) {
    // Relative to the run's cwd, like ACTUALS_DIR in visual-regression.spec.ts.
    this.outputFile = resolve(options.outputFile ?? `vr-actuals/${EXPECTED_VIEWS_FILE}`);
  }

  printsToStdio(): boolean {
    return false;
  }

  // Written at onBegin so a run killed mid-way still names every selected view.
  onBegin(_config: FullConfig, suite: Suite): void {
    this.suite = suite;
    this.write();
  }

  // Rewritten at onEnd to drop tests that skipped themselves at runtime.
  onEnd(): void {
    this.write();
  }

  private write(): void {
    if (this.suite === null) return;
    mkdirSync(dirname(this.outputFile), { recursive: true });
    writeFileSync(this.outputFile, JSON.stringify({ titles: expectedViewTitles(this.suite.allTests()) }, null, 2) + '\n');
  }
}
