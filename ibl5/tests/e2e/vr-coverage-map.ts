// Pure changed-files → VR-manifest coverage mapper. No I/O, no git — all inputs
// are passed in so the logic is unit-testable in isolation (tests/ts-unit/vr-coverage-map.test.ts).
// The bin/vr-changed-coverage wrapper supplies the manifest, the changed-file
// list, and the global-change glob set; this module decides which VR rows a
// change touches and which changed paths fall into the silent-coverage gap.
//
// Mirrors the module→URL mapping concept of Cli\LighthouseUrls::moduleUrl() and
// the sweeping/global fallback of Cli\LighthouseUrls::representativeUrls().
import type { VrRow } from './vr-manifest';

/**
 * Translate a glob into an anchored RegExp.
 *   `**`  matches any characters including `/` (and the following `/` is optional,
 *         so `a/**` matches `a/b/c` and `**\/*.css` matches `x/y.css` and `y.css`).
 *   `*`   matches any characters except `/` (a single path segment).
 */
function globToRegExp(glob: string): RegExp {
  let re = '';
  for (let i = 0; i < glob.length; i++) {
    const c = glob[i];
    if (c === '*') {
      if (glob[i + 1] === '*') {
        re += '.*';
        i++;
        // Consume a following slash so `dir/**` matches `dir/x` and `**/x` matches `x`.
        if (glob[i + 1] === '/') i++;
      } else {
        re += '[^/]*';
      }
    } else if ('\\^$.|?+()[]{}'.includes(c)) {
      re += '\\' + c;
    } else {
      re += c;
    }
  }
  return new RegExp('^' + re + '$');
}

function matchesGlob(path: string, glob: string): boolean {
  return globToRegExp(glob).test(path);
}

/**
 * Derive the default source glob from a VR row's `url`.
 *   `modules.php?name=Standings` → `ibl5/modules/Standings/**`
 *   `index.php` (no `name=`)     → null (the row must declare `sourceGlobs`)
 */
export function deriveModuleGlob(url: string): string | null {
  const m = url.match(/[?&]name=([A-Za-z0-9_]+)/);
  return m ? `ibl5/modules/${m[1]}/**` : null;
}

/**
 * The globs whose change implies a row's page changed: an explicit `sourceGlobs`
 * override wins; otherwise the glob derived from the URL (empty when none derives).
 */
export function rowGlobs(row: VrRow): string[] {
  if (row.sourceGlobs && row.sourceGlobs.length > 0) return row.sourceGlobs;
  const derived = deriveModuleGlob(row.url);
  return derived ? [derived] : [];
}

/** True when any changed path matches a global glob (CSS / design / themes / shared classes). */
export function isGlobalChange(changedPaths: string[], globalGlobs: string[]): boolean {
  return changedPaths.some((p) => globalGlobs.some((g) => matchesGlob(p, g)));
}

/**
 * A changed path is "website-affecting" (so an uncovered one must be reported,
 * never silently un-reviewed) unless it cannot change a production page.
 *
 * This list answers "could this file change what a visitor sees?", so it is
 * wider than the deny-set of `bin/website-affecting`. That script answers
 * "should E2E run?" and keeps test specs and CI workflows as website. This
 * list only decides what the "Changed but NOT covered" section of the sticky
 * comment shows. It does not change the human-signoff hold, which
 * `bin/lib/ui-change-classifier.sh` decides on its own.
 *
 * Still flagged on purpose: runtime dependencies (`ibl5/composer.*`,
 * `ibl5/package.json` and `ibl5/bun.lock` for the Tailwind build), migrations,
 * `Dockerfile` and `docker/`.
 */
const NON_WEBSITE_PATTERNS: RegExp[] = [
  /\.md$/,
  /^docs\//,
  /^ibl5\/docs\//,
  /^\.claude\//,
  /^bin\//,
  // CI config: workflows, local actions, CI-only compose file.
  /^\.github\//,
  /^docker-compose\.ci\.yml$/,
  // Repo tooling and the Go sim engine (own CI; E2E runs the prebaked binary).
  /^tools\//,
  /^engine\//,
  /^\.archive\//,
  // A .gitignore at any depth (root, ibl5/, ibl5/IBLbot/).
  /(^|\/)\.gitignore$/,
  /^\.(gitattributes|gitleaks\.toml|e2e-hygiene-skip-allowlist|phpunit-source-read-allowlist)$/,
  /^skills-lock\.json$/,
  // Every test tree: unit, integration, E2E specs, VR harness, snapshot baselines, fixtures.
  /^ibl5\/tests\//,
  // The Discord bot is a separate Node service; it renders no website page.
  /^ibl5\/IBLbot\//,
  // Static analysis, test runner and lint config.
  /^ibl5\/phpstan[^/]*\.(neon|json)$/,
  /^ibl5\/phpstan-(rules|stubs)\//,
  /^ibl5\/phpunit[^/]*\.xml$/,
  /^ibl5\/infection[^/]*\.json5?$/,
  /^ibl5\/coverage-baseline\.json$/,
  /^ibl5\/(playwright|vitest)[^/]*\.config\.ts$/,
  /^ibl5\/eslint\.config\.js$/,
  /^ibl5\/\.lighthouserc\.json$/,
  /^ibl5\/\.env\.test\.example$/,
  /^ibl5\/tsconfig\.json$/,
  /^\.env\.example$/,
  // One-off JSB .lge parser, run by hand; no page loads it.
  /^ibl5\/parse_lge\.py$/,
  // Dev and CI scripts in ibl5/bin/, named one by one. Scripts like
  // `migrate`, `validate-schema` and `warm-cache` run in production or the
  // container, so they stay website.
  /^ibl5\/bin\/(analyse-diff|e2e-local|visual-regression|infection-shards|flake-ledger-report|parse-playwright-flakes|test-db-sync-now|test-flake-ledger)$/,
  /^ibl5\/bin\/check-(baseline-drift|boxscore-schedule-run|config-example|coverage|coverage-regression|csrf-field-name|infection-excludes|infection-ran|new-class-coverage|phpstan-bin-coverage|seed-id-uniqueness|th-aria-label|xml-class-refs)$/,
];

export function isWebsiteAffecting(path: string): boolean {
  return !NON_WEBSITE_PATTERNS.some((re) => re.test(path));
}

export type CoverageResult = {
  coveredRows: string[];
  uncoveredChangedPaths: string[];
  globalChange: boolean;
};

/**
 * Map a changed-file list onto VR-manifest coverage.
 *
 * In the change-driven gallery (ADR-0074) the gallery is built from rows whose PR
 * render actually differs from master's committed baseline — NOT from this coverage
 * result. So `coveredRows` is no longer consumed to fan the gallery out, and a
 * global change no longer forces every row into the gallery. `globalChange` now
 * feeds ONLY the standalone "global change detected" banner in the PR comment (a
 * coverage heads-up shown whenever a shared CSS/theme/class file changed,
 * independent of whether any row diffed). Note `ibl5/classes/**` in `GLOBAL_GLOBS`
 * (`bin/vr-changed-coverage`) therefore no longer fans the gallery — it only trips
 * the banner.
 *
 *  - A global change ⇒ `globalChange: true` (banner only; `coveredRows` retained for
 *    callers/tests but not used to select gallery cells).
 *  - Otherwise each changed path is intersected against every row's globs; a
 *    website-affecting path that matches no row lands in `uncoveredChangedPaths`
 *    (the silent-coverage gap a reviewer must be told about).
 */
export function classifyChangedFiles({
  manifest,
  changedPaths,
  globalGlobs,
}: {
  manifest: VrRow[];
  changedPaths: string[];
  globalGlobs: string[];
}): CoverageResult {
  if (isGlobalChange(changedPaths, globalGlobs)) {
    return {
      coveredRows: manifest.map((r) => r.name),
      uncoveredChangedPaths: [],
      globalChange: true,
    };
  }

  const covered = new Set<string>();
  const uncovered = new Set<string>();

  for (const path of changedPaths) {
    let matched = false;
    for (const row of manifest) {
      if (rowGlobs(row).some((g) => matchesGlob(path, g))) {
        covered.add(row.name);
        matched = true;
      }
    }
    if (!matched && isWebsiteAffecting(path)) {
      uncovered.add(path);
    }
  }

  return {
    coveredRows: [...covered],
    uncoveredChangedPaths: [...uncovered],
    globalChange: false,
  };
}
