import { describe, it, expect } from 'vitest';
import type { VrRow } from '../e2e/vr-manifest';
import {
  classifyChangedFiles,
  deriveModuleGlob,
  isWebsiteAffecting,
} from '../e2e/vr-coverage-map';

// Small inline fixture manifest — deliberately NOT the live 49-row manifest, so
// these contract tests don't drift when rows are added/removed in vr-manifest.ts.
const FIXTURE: VrRow[] = [
  { name: 'standings', auth: 'public', url: 'modules.php?name=Standings', anchor: '.t' },
  { name: 'index', auth: 'public', url: 'index.php', anchor: 'article',
    sourceGlobs: ['ibl5/index.php', 'ibl5/themes/**'] },
  // Cross-cutting row whose derived glob (ibl5/modules/News/**) would also match,
  // but the explicit override must take precedence.
  { name: 'news', auth: 'public', url: 'modules.php?name=News', anchor: 'article',
    sourceGlobs: ['ibl5/modules/News/templates/**'] },
];

const GLOBAL_GLOBS = ['ibl5/design/**', 'ibl5/classes/**', '**/*.css'];

describe('classifyChangedFiles', () => {
  it('row 1: a changed module file marks its row covered', () => {
    const r = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/modules/Standings/Standings.php'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(r.coveredRows).toContain('standings');
    expect(r.globalChange).toBe(false);
    expect(r.uncoveredChangedPaths).toEqual([]);
  });

  it('row 2: a changed module file with no manifest row lands in uncoveredChangedPaths', () => {
    const r = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/modules/Ghost/Ghost.php'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(r.coveredRows).toEqual([]);
    expect(r.uncoveredChangedPaths).toContain('ibl5/modules/Ghost/Ghost.php');
    expect(r.globalChange).toBe(false);
  });

  it('row 3: a global change sets globalChange and fans out to all rows', () => {
    const r = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/design/foo.css'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(r.globalChange).toBe(true);
    expect(r.coveredRows).toEqual(['standings', 'index', 'news']);
    expect(r.uncoveredChangedPaths).toEqual([]);
  });

  it('row 3 (classes): a changed ibl5/classes file is global too', () => {
    const r = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/classes/Foo/Bar.php'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(r.globalChange).toBe(true);
    expect(r.coveredRows).toHaveLength(FIXTURE.length);
  });

  it('row 4: deriveModuleGlob maps a module URL and returns null for index.php', () => {
    expect(deriveModuleGlob('modules.php?name=Standings')).toBe('ibl5/modules/Standings/**');
    expect(deriveModuleGlob('modules.php?name=Team&op=team&teamid=1')).toBe('ibl5/modules/Team/**');
    expect(deriveModuleGlob('index.php')).toBeNull();
  });

  it('row 5: an explicit sourceGlobs override wins over the derived glob', () => {
    // A change inside ibl5/modules/News/ but OUTSIDE the override (templates/) must
    // NOT mark the news row covered — proving the derived glob is not consulted.
    const outside = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/modules/News/News.php'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(outside.coveredRows).not.toContain('news');
    expect(outside.uncoveredChangedPaths).toContain('ibl5/modules/News/News.php');

    // A change matching the override DOES mark it covered.
    const inside = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/modules/News/templates/list.php'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(inside.coveredRows).toContain('news');
  });

  it('ignores non-website changes (docs / rules) — not covered, not uncovered', () => {
    const r = classifyChangedFiles({
      manifest: FIXTURE,
      changedPaths: ['ibl5/docs/foo.md', '.claude/rules/bar.md', 'README.md'],
      globalGlobs: GLOBAL_GLOBS,
    });
    expect(r.coveredRows).toEqual([]);
    expect(r.uncoveredChangedPaths).toEqual([]);
    expect(r.globalChange).toBe(false);
  });
});

describe('isWebsiteAffecting', () => {
  // Paths that were flagged on real PRs (e.g. #4707, #4644, #4654) but cannot change a page.
  it.each([
    '.github/workflows/promote-to-production.yml',
    '.github/workflows/e2e-tests.yml',
    '.github/workflows/harness-legs.txt',
    '.github/actions/setup-docker-e2e/action.yml',
    'docker-compose.ci.yml',
    'tools/jsb-re/trace.py',
    'engine/sim/game.go',
    '.gitignore',
    'ibl5/.gitignore',
    'ibl5/IBLbot/.gitignore',
    '.gitleaks.toml',
    'ibl5/tests/PHPStanRules/FooRuleTest.php',
    'ibl5/tests/ts-unit/vr-gallery.test.ts',
    'ibl5/tests/e2e/vr-manual-rows.ts',
    'ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots/team.png',
    'ibl5/tests/e2e/fixtures/shared-fixture-manifest.txt',
    'ibl5/IBLbot/src/server/express.ts',
    'ibl5/IBLbot/package.json',
    'ibl5/phpstan.neon',
    'ibl5/phpstan-tests.neon',
    'ibl5/phpstan-rules/RequireMockSignatureMatchesRule.php',
    'ibl5/phpstan-stubs/phpstan-rules-bootstrap.php',
    'ibl5/phpunit.xml',
    'ibl5/infection.json5',
    'ibl5/playwright.vr-motion.config.ts',
    'ibl5/vitest.unit.config.ts',
    'ibl5/tsconfig.json',
    'ibl5/parse_lge.py',
    '.env.example',
    'ibl5/bin/analyse-diff',
    'ibl5/bin/e2e-local',
    'ibl5/bin/visual-regression',
    'ibl5/bin/check-coverage',
    'ibl5/bin/check-th-aria-label',
    'ibl5/bin/infection-shards',
    'ibl5/bin/flake-ledger-report',
    'ibl5/bin/parse-playwright-flakes',
    'ibl5/bin/test-db-sync-now',
    'ibl5/bin/test-flake-ledger',
  ])('%s is not website-affecting', (path) => {
    expect(isWebsiteAffecting(path)).toBe(false);
  });

  it.each([
    'ibl5/modules/Ghost/Ghost.php',
    'ibl5/composer.lock',
    'ibl5/composer.json',
    'ibl5/package.json',
    'ibl5/bun.lock',
    'ibl5/migrations/228_purge_spam_auth_users.sql',
    'ibl5/api.php',
    'ibl5/bin/run-migrations-ci',
    // Production / container scripts stay website.
    'ibl5/bin/migrate',
    'ibl5/bin/validate-schema',
    'ibl5/bin/warm-cache',
    // A new check-* script is not excluded until it is named.
    'ibl5/bin/check-something-new',
    'Dockerfile',
    'docker/php/php.ini',
    // Anchoring: a nested tests/ or .github/ dir inside the app stays website.
    'ibl5/modules/Foo/tests/view.php',
  ])('%s is website-affecting', (path) => {
    expect(isWebsiteAffecting(path)).toBe(true);
  });
});
