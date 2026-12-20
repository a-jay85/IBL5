import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';
import type { FullConfig, Suite, TestCase } from '@playwright/test/reporter';
import ExpectedViewsReporter, { parseExpectedViews } from '../e2e/vr-expected-views';

type Status = 'passed' | 'skipped';

function fakeTest(
  title: string,
  { project = 'chromium', file = '/x/smoke/visual-regression.spec.ts', status = 'passed' as Status } = {},
): TestCase {
  return {
    title,
    expectedStatus: status,
    location: { file },
    parent: { project: () => ({ name: project }) },
  } as unknown as TestCase;
}

const config = {} as unknown as FullConfig;
const fakeSuite = (tests: TestCase[]): Suite => ({ allTests: () => tests }) as unknown as Suite;

describe('vr-expected-views', () => {
  let dir: string;
  let outputFile: string;

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), 'vrev-'));
    outputFile = join(dir, 'expected-views.json');
  });

  afterEach(() => {
    rmSync(dir, { recursive: true, force: true });
  });

  const begin = (tests: TestCase[], file = outputFile): ExpectedViewsReporter => {
    const reporter = new ExpectedViewsReporter({ outputFile: file });
    reporter.onBegin(config, fakeSuite(tests));
    return reporter;
  };

  const written = (): string[] => parseExpectedViews(readFileSync(outputFile, 'utf-8'));

  it('writes the chromium visual-regression titles sorted and deduped at onBegin', () => {
    begin([fakeTest('standings-mobile'), fakeTest('standings'), fakeTest('standings')]);

    expect(readFileSync(outputFile, 'utf-8')).toBe(
      JSON.stringify({ titles: ['standings', 'standings-mobile'] }, null, 2) + '\n',
    );
  });

  it('leaves out setup-project tests and other spec files', () => {
    begin([
      fakeTest('standings'),
      fakeTest('authenticate', { project: 'setup', file: '/x/auth.setup.ts' }),
      fakeTest('unrelated', { file: '/x/smoke/other.spec.ts' }),
      // Right spec file, wrong project: only the project filter can drop it.
      fakeTest('other-project', { project: 'setup' }),
    ]);

    expect(written()).toEqual(['standings']);
  });

  it('drops a deliberately skipped view at onEnd and keeps a view that never ran', () => {
    const skipped = fakeTest('skips-itself');
    const reporter = begin([skipped, fakeTest('never-ran')]);
    expect(written()).toEqual(['never-ran', 'skips-itself']);

    (skipped as { expectedStatus: Status }).expectedStatus = 'skipped';
    reporter.onEnd();

    expect(written()).toEqual(['never-ran']);
  });

  it('creates the output directory when it is absent', () => {
    const nested = join(dir, 'nested', 'dir', 'expected-views.json');
    begin([fakeTest('standings')], nested);

    expect(existsSync(nested)).toBe(true);
  });

  it('parseExpectedViews returns the titles of a well-formed file', () => {
    expect(parseExpectedViews('{"titles":["a","b"]}')).toEqual(['a', 'b']);
  });

  it.each([
    '["standings"]',
    '{"titles":[1]}',
    '{"title":["standings"]}',
    '{"titles":[""]}',
    '{"titles":"standings"}',
    'not json',
  ])('parseExpectedViews rejects near-miss shapes: %s', (raw) => {
    expect(() => parseExpectedViews(raw)).toThrow();
  });
});
