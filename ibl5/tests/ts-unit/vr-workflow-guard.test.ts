import { readFileSync } from 'fs';
import { resolve } from 'path';
import { describe, it, expect } from 'vitest';

// Guards the e2e job's VR publish steps (ADR-0181, decision 3): every step that
// runs on an update-baselines run must
// carry continue-on-error that is true on that run, or a failure there would
// silently skip the baseline regen. Manual-row capture must stay label-gated,
// because its setup= DB mutations would corrupt the regenerated baselines.
const WORKFLOW = resolve(__dirname, '../../../.github/workflows/e2e-tests.yml');
const REAL = readFileSync(WORKFLOW, 'utf-8');
const CALLER = resolve(__dirname, '../../../.github/workflows/update-baselines.yml');
const CALLER_REAL = readFileSync(CALLER, 'utf-8');

const LABEL_GUARD = "!contains(github.event.pull_request.labels.*.name, 'update-baselines')";
const LABEL_COE = "${{ contains(github.event.pull_request.labels.*.name, 'update-baselines') }}";

const UNGATED = [
  'Build VR gallery',
  'Copy new-screen renders into gallery deploy tree',
  'Crop changed-screen pairs into gallery deploy tree',
  'Stamp VR gallery publish time',
  'Checkout VR gallery scripts from the workflow ref',
  'Stage VR gallery in blob-store form',
  'Deploy VR gallery to per-SHA GitHub Pages',
  'Deploy VR gallery to per-SHA GitHub Pages (retry 1)',
  'Deploy VR gallery to per-SHA GitHub Pages (retry 2)',
  'Assert VR gallery deploy succeeded',
  'Re-serve the gh-pages tree (dispatch Pages deploy)',
  'Splice new-screen images into PR body',
  'Splice manual-row screenshots into PR body',
];

const GATED = [
  'Extract manual-row VR specs from PR body',
  'Capture manual-row screenshots',
  'Capture manual-row before screenshots on the base SHA',
];

const CROP = 'Crop changed-screen pairs into gallery deploy tree';
const SPLICE = 'Splice new-screen images into PR body';
const STAMP = 'Stamp VR gallery publish time';
const STAGING = ['Checkout VR gallery scripts from the workflow ref', 'Stage VR gallery in blob-store form'];
const DEPLOY = 'Deploy VR gallery to per-SHA GitHub Pages';
const REGEN = 'Regenerate visual regression baselines';
const MANUAL_COPY = 'Copy manual-row screenshots into gallery deploy tree';

type Step = { name: string; index: number; ifLine: string; coe: string | null; body: string };

function e2eSteps(yaml: string): Step[] {
  const lines = yaml.split('\n');
  const start = lines.findIndex((l) => /^ {2}e2e:\s*$/.test(l));
  if (start === -1) return [];
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i++) {
    if (/^ {2}[A-Za-z0-9_-]+:\s*$/.test(lines[i])) {
      end = i;
      break;
    }
  }
  const steps: Step[] = [];
  let cur: Step | null = null;
  for (let i = start + 1; i < end; i++) {
    const line = lines[i];
    const m = /^ {6}- name: (.+)$/.exec(line);
    if (m) {
      cur = { name: m[1].trim(), index: steps.length, ifLine: '', coe: null, body: '' };
      steps.push(cur);
      continue;
    }
    if (cur === null) continue;
    cur.body += line + '\n';
    const ifM = /^ {8}if: (.*)$/.exec(line);
    if (ifM) cur.ifLine = ifM[1];
    const coeM = /^ {8}continue-on-error: (.*)$/.exec(line);
    if (coeM) cur.coe = coeM[1].trim();
  }
  return steps;
}

function publishStepViolations(yaml: string): string[] {
  const steps = e2eSteps(yaml);
  const byName = new Map(steps.map((s) => [s.name, s]));
  const out: string[] = [];

  for (const name of UNGATED) {
    const s = byName.get(name);
    if (!s) {
      out.push(`missing: ${name}`);
      continue;
    }
    if (s.ifLine.includes(LABEL_GUARD)) out.push(`label-gated: ${name}`);
    if (s.coe !== 'true' && s.coe !== LABEL_COE) out.push(`no-coe: ${name}`);
  }

  for (const name of GATED) {
    const s = byName.get(name);
    if (!s || !s.ifLine.includes(LABEL_GUARD)) out.push(`ungated-manual: ${name}`);
  }

  const at = (name: string) => byName.get(name)?.index ?? -1;
  const regen = at(REGEN);
  for (const name of [SPLICE, CROP]) {
    if (at(name) !== -1 && (regen === -1 || at(name) > regen)) out.push(`order: ${name}`);
  }
  if (at(CROP) !== -1 && (at(DEPLOY) === -1 || at(CROP) > at(DEPLOY))) out.push(`order: ${CROP}`);

  // Manual-row before/after composites must be written into the tree before it deploys.
  const copy = byName.get(MANUAL_COPY);
  if (!copy || !copy.body.includes('--compose-manual=')) out.push(`no-compose: ${MANUAL_COPY}`);
  else if (at(DEPLOY) === -1 || copy.index > at(DEPLOY)) out.push(`order: ${MANUAL_COPY}`);

  return out;
}

// Cut one whole step block (from its `- name:` line up to the next step or
// comment line at step indent) out of the text, returning [text, block].
function cutStep(yaml: string, name: string): [string, string] {
  const startTok = `      - name: ${name}\n`;
  const from = yaml.indexOf(startTok);
  if (from === -1) throw new Error(`step not found: ${name}`);
  const rest = yaml.slice(from + startTok.length);
  const next = rest.search(/\n(?= {6}(- name: |# ))/);
  const to = next === -1 ? yaml.length : from + startTok.length + next + 1;
  return [yaml.slice(0, from) + yaml.slice(to), yaml.slice(from, to)];
}

// Apply `fn` to one step's block only, so a mutant never lands on a sibling
// step that shares the same `if:` text.
function mutateStep(yaml: string, name: string, fn: (block: string) => string): string {
  const [, block] = cutStep(yaml, name);
  const next = fn(block);
  if (next === block) throw new Error(`mutation was a no-op on: ${name}`);
  const at = yaml.indexOf(block);
  return yaml.slice(0, at) + next + yaml.slice(at + block.length);
}

const BEFORE_PASS = 'Capture manual-row before screenshots on the base SHA';

// The base-SHA before pass copies gitignored runtime files into the base tree.
// Copying ibl5/logs/ hands www-data runner-owned log files it cannot append to,
// so the base app's login_success log write threw and every login answered 500
// (demo PR #3586). Copying the gitignored compiled style.css served the PR's CSS
// as the before, so every manual-row before matched its after (demo PR #3586,
// 2026-10-27); the base tree must rebuild it. The pass must also fail loudly,
// never silently after-only.
function beforePassViolations(yaml: string): string[] {
  const s = e2eSteps(yaml).find((x) => x.name === BEFORE_PASS);
  if (!s) return [`missing: ${BEFORE_PASS}`];
  const out: string[] = [];
  const filter = /grep -zvE '([^']+)'/.exec(s.body)?.[1];
  if (filter === undefined) out.push('no-filter');
  else {
    const re = new RegExp(filter);
    if (!re.test('ibl5/logs/ibl5-auth-2026-10-27.log')) out.push('copies-logs');
    if (re.test('ibl5/config.php') || re.test('ibl5/vendor/')) out.push('drops-runtime');
    if (!re.test('ibl5/themes/IBL/style/style.css')) out.push('copies-pr-css');
  }
  if (!/cd "\$BASE\/ibl5" && bunx @tailwindcss\/cli -i design\/input\.css -o themes\/IBL\/style\/style\.css/.test(s.body)) {
    out.push('no-base-css-build');
  }
  if (!s.body.includes('::error::')) out.push('silent-failure');
  return out;
}

describe('beforePassViolations', () => {
  it('13a: the real workflow has no violations', () => {
    expect(beforePassViolations(REAL)).toEqual([]);
  });

  it('13b: dropping the logs/ exclusion is reported', () => {
    const mutant = mutateStep(REAL, BEFORE_PASS, (b) => b.replace('|logs/|', '|'));
    expect(beforePassViolations(mutant)).toEqual(['copies-logs']);
  });

  it('13d: copying the PR\'s compiled style.css is reported', () => {
    const mutant = mutateStep(REAL, BEFORE_PASS, (b) => b.replace('|themes/IBL/style/style\\.css$', ''));
    expect(beforePassViolations(mutant)).toEqual(['copies-pr-css']);
  });

  it('13e: dropping the base-tree CSS build is reported', () => {
    const mutant = mutateStep(REAL, BEFORE_PASS, (b) => b.replace(/^.*bunx @tailwindcss\/cli.*$/m, ''));
    expect(beforePassViolations(mutant)).toEqual(['no-base-css-build']);
  });

  it('13c: dropping the ::error:: line is reported', () => {
    const mutant = mutateStep(REAL, BEFORE_PASS, (b) => b.replace('::error::', '::notice::'));
    expect(beforePassViolations(mutant)).toEqual(['silent-failure']);
  });
});

describe('publishStepViolations', () => {
  it('12a: the real workflow has no violations', () => {
    expect(publishStepViolations(REAL)).toEqual([]);
  });

  it("12b: re-adding !contains(…'update-baselines') to the Splice step is reported", () => {
    const mutant = mutateStep(REAL, SPLICE, (b) => b.replace(/( {8}if: [^\n]*)/, `$1 && ${LABEL_GUARD}`));
    expect(publishStepViolations(mutant)).toEqual([`label-gated: ${SPLICE}`]);
  });

  it('manual-row body splice runs after deploy and never fails the job', () => {
    const steps = e2eSteps(REAL);
    const find = (n: string) => steps.find((s) => s.name === n);
    const splice = find('Splice manual-row screenshots into PR body');
    expect(splice).toBeDefined();
    for (const n of [
      'Run visual regression tests',
      'Deploy VR gallery to per-SHA GitHub Pages',
      'Post sticky manual-row screenshot comment',
    ]) {
      const other = find(n);
      expect(other, n).toBeDefined();
      expect(splice!.index, n).toBeGreaterThan(other!.index);
    }
    expect(splice!.coe).toBe('true');
  });

  it('12c: deleting continue-on-error from Build VR gallery is reported', () => {
    const mutant = mutateStep(REAL, 'Build VR gallery', (b) => b.replace(/ {8}continue-on-error: [^\n]*\n/, ''));
    expect(publishStepViolations(mutant)).toEqual(['no-coe: Build VR gallery']);
  });

  it('12d: continue-on-error: false on the assert step is reported', () => {
    const name = 'Assert VR gallery deploy succeeded';
    const mutant = mutateStep(REAL, name, (b) => b.replace(/( {8}continue-on-error: )[^\n]*/, '$1false'));
    expect(publishStepViolations(mutant)).toEqual([`no-coe: ${name}`]);
  });

  it('12e: stripping the guard from manual-row capture is reported', () => {
    const name = 'Capture manual-row screenshots';
    const mutant = mutateStep(REAL, name, (b) => b.replace(` && ${LABEL_GUARD}`, ''));
    expect(publishStepViolations(mutant)).toEqual([`ungated-manual: ${name}`]);
  });

  it('12f: removing the Crop step is reported', () => {
    const [without] = cutStep(REAL, CROP);
    expect(publishStepViolations(without)).toEqual([`missing: ${CROP}`]);
  });

  it('12g: moving the Splice step after the regen step is reported', () => {
    const [without, block] = cutStep(REAL, SPLICE);
    const [, regenBlock] = cutStep(without, REGEN);
    const mutant = without.replace(regenBlock, regenBlock + block);
    expect(publishStepViolations(mutant)).toEqual([`order: ${SPLICE}`]);
  });

  it('12h: dropping --compose-manual from the manual-row copy step is reported', () => {
    const mutant = mutateStep(REAL, MANUAL_COPY, (b) => b.replace('--compose-manual=', '--no-such-flag='));
    expect(publishStepViolations(mutant)).toEqual([`no-compose: ${MANUAL_COPY}`]);
  });

  it('12i: moving the manual-row copy step after the deploy step is reported', () => {
    const [without, block] = cutStep(REAL, MANUAL_COPY);
    const [, deployBlock] = cutStep(without, DEPLOY);
    const mutant = without.replace(deployBlock, deployBlock + block);
    expect(publishStepViolations(mutant)).toEqual([`order: ${MANUAL_COPY}`]);
  });

  it("12j: re-adding !contains(…'update-baselines') to the Stamp step is reported", () => {
    const mutant = mutateStep(REAL, STAMP, (b) => b.replace(/( {8}if: [^\n]*)/, `$1 && ${LABEL_GUARD}`));
    expect(publishStepViolations(mutant)).toEqual([`label-gated: ${STAMP}`]);
  });

  it('12k: deleting continue-on-error from the Stamp step is reported', () => {
    const mutant = mutateStep(REAL, STAMP, (b) => b.replace(/ {8}continue-on-error: [^\n]*\n/, ''));
    expect(publishStepViolations(mutant)).toEqual([`no-coe: ${STAMP}`]);
  });

  it('12l: removing the Stamp step is reported', () => {
    const [without] = cutStep(REAL, STAMP);
    expect(publishStepViolations(without)).toEqual([`missing: ${STAMP}`]);
  });

  // The deploy steps publish the tree the stage step writes. With either step
  // gated off, a label run deploys a missing directory and all attempts fail.
  it.each(STAGING)('12m: re-adding the label guard to "%s" is reported', (name) => {
    const mutant = mutateStep(REAL, name, (b) => b.replace(/( {8}if: [^\n]*)/, `$1 && ${LABEL_GUARD}`));
    expect(publishStepViolations(mutant)).toEqual([`label-gated: ${name}`]);
  });
});

// Regen wiring (backlog#1707): the update-baselines label starts update-baselines.yml,
// which calls e2e-tests.yml through workflow_call. These properties keep that path
// working without e2e-tests.yml listing `labeled`.
const CALLER_IF = "if: github.event.label.name == 'update-baselines'";
const GATE_NO_REGEN = "github.event.action != 'labeled'";

function regenProblems(caller: string, e2e: string): string[] {
  const problems: string[] = [];

  if (!caller.includes('uses: ./.github/workflows/e2e-tests.yml') || !caller.includes('secrets: inherit')) {
    problems.push('caller: does not call e2e-tests.yml with secrets: inherit');
  }
  if (!caller.includes(CALLER_IF)) {
    problems.push('caller: job if: is not keyed to the update-baselines label');
  }
  const group = /^\s*group:.*$/m.exec(caller)?.[0] ?? '';
  if (!group.includes("github.event.label.name != 'update-baselines'") || !group.includes('github.run_id')) {
    problems.push('caller: concurrency group lacks the per-run suffix for other labels');
  }

  const gate = /\n {2}gate:\n([\s\S]*?)(?=\n {2}[A-Za-z0-9_-]+:\n|$)/.exec(e2e)?.[1] ?? '';
  const gateIf = /^ {4}if:.*$/m.exec(gate)?.[0] ?? '';
  if (!gateIf.includes(GATE_NO_REGEN)) {
    problems.push('e2e: gate if: does not skip in regen mode');
  }

  const callInputs = /\n {2}workflow_call:\n([\s\S]*?)(?=\n {2}[A-Za-z_]+:|\n[A-Za-z]|$)/.exec(e2e)?.[1] ?? '';
  if (/required:\s*true/.test(callInputs)) {
    problems.push('e2e: workflow_call has a required input');
  }

  return problems;
}

describe('regen caller (backlog#1707)', () => {
  it('14a: the real caller and e2e-tests.yml report no regen problems', () => {
    expect(regenProblems(CALLER_REAL, REAL)).toEqual([]);
  });

  it('14b: a caller that stops calling e2e-tests.yml is reported', () => {
    const mutant = CALLER_REAL.replace('secrets: inherit', '');
    expect(mutant).not.toBe(CALLER_REAL);
    expect(regenProblems(mutant, REAL)).toEqual(['caller: does not call e2e-tests.yml with secrets: inherit']);
  });

  it('14c: a caller job if: keyed to another label is reported', () => {
    const mutant = CALLER_REAL.replace(CALLER_IF, "if: github.event.label.name == 'human-approved'");
    expect(mutant).not.toBe(CALLER_REAL);
    expect(regenProblems(mutant, REAL)).toEqual(['caller: job if: is not keyed to the update-baselines label']);
  });

  it('14d: a caller concurrency group without the per-run suffix is reported', () => {
    const mutant = CALLER_REAL.replace(/\$\{\{ github\.event\.label\.name != .*?\}\}/, '');
    expect(mutant).not.toBe(CALLER_REAL);
    expect(regenProblems(mutant, REAL)).toEqual(['caller: concurrency group lacks the per-run suffix for other labels']);
  });

  it('14e: a gate if: that runs in regen mode is reported', () => {
    const mutant = REAL.replace(
      "if: always() && !inputs.refresh_pr && github.event.action != 'labeled'",
      'if: always() && !inputs.refresh_pr',
    );
    expect(mutant).not.toBe(REAL);
    expect(regenProblems(CALLER_REAL, mutant)).toEqual(['e2e: gate if: does not skip in regen mode']);
  });

  it('14f: a required workflow_call input is reported', () => {
    const mutant = REAL.replace('required: false', 'required: true');
    expect(mutant).not.toBe(REAL);
    expect(regenProblems(CALLER_REAL, mutant)).toEqual(['e2e: workflow_call has a required input']);
  });
});

describe('vr-refresh.yml write guard', () => {
  const REFRESH = readFileSync(resolve(__dirname, '../../../.github/workflows/vr-refresh.yml'), 'utf-8');

  function jobBlock(text: string, job: string): string {
    const start = text.search(new RegExp(`^  ${job}:$`, 'm'));
    if (start === -1) {
      throw new Error(`job ${job} not found`);
    }
    const afterKey = text.indexOf('\n', start) + 1;
    const next = text.slice(afterKey).search(/^ {2}[a-z-]+:$/m);
    return next === -1 ? text.slice(start) : text.slice(start, afterKey + next);
  }

  function runBlocks(text: string): string[] {
    const lines = text.split('\n');
    const blocks: string[] = [];
    for (let i = 0; i < lines.length; i++) {
      const m = /^(\s*)(?:- )?run: \|\s*$/.exec(lines[i]);
      if (!m) {
        continue;
      }
      const indent = m[1].length;
      const body: string[] = [];
      for (let j = i + 1; j < lines.length; j++) {
        const lead = lines[j].length - lines[j].trimStart().length;
        if (lines[j].trim() !== '' && lead <= indent) {
          break;
        }
        body.push(lines[j]);
      }
      blocks.push(body.join('\n'));
    }
    return blocks;
  }

  it('vr-refresh tidy job is master-ref only', () => {
    const tidy = jobBlock(REFRESH, 'tidy');
    const cond = tidy.split('\n').find((l) => /^\s*if:/.test(l)) ?? '';
    expect(cond).toContain("github.ref == 'refs/heads/master'");
    expect(cond).toContain("github.event_name != 'pull_request'");
    expect(cond).toContain('!inputs.dry_run');
    expect(tidy).toContain('pull-requests: write');
    expect(tidy).not.toContain('contents: write');
  });

  it('vr-refresh tidy job skips a cancelled run', () => {
    const tidy = jobBlock(REFRESH, 'tidy');
    const cond = tidy.split('\n').find((l) => /^\s*if:/.test(l)) ?? '';
    expect(cond).toContain('!cancelled()');
    expect(cond).not.toContain('always()');
  });

  it('vr-refresh dry-run tidy step cannot skip the rehearsals or leave the fence open', () => {
    const select = jobBlock(REFRESH, 'select');
    const start = select.indexOf('- name: Dry-run stale-screenshot tidy');
    expect(start).toBeGreaterThan(-1);
    const next = select.indexOf('\n      - name: ', start + 1);
    const step = select.slice(start, next === -1 ? undefined : next);
    expect(step).toMatch(/^ {8}continue-on-error: true$/m);
    expect(step).toContain('bin/vr-refresh-targets "${args[@]}" || rc=$?');
    expect(step.indexOf('|| rc=$?')).toBeLessThan(step.lastIndexOf("echo '```'"));
    expect(step).toContain('exit "$rc"');
  });

  it('vr-refresh select job keeps pull-requests read', () => {
    const select = jobBlock(REFRESH, 'select');
    expect(select).toContain('pull-requests: read');
    expect(select).not.toContain('pull-requests: write');
  });

  it('vr-refresh run blocks never interpolate inputs', () => {
    const blocks = runBlocks(REFRESH);
    expect(blocks.length).toBeGreaterThan(0);
    for (const body of blocks) {
      expect(body).not.toContain('${{ inputs.');
      expect(body).not.toContain('${{ github.event.');
    }
  });
});

// A sticky comment or PR-body splice that runs after all three deploy attempts
// failed links to pages that were never published (backlog#2858). The clause
// keys on `failure`, so a fork PR's `skipped` deploys still pass.
const DEPLOY_FAILED_GUARD =
  "!(steps.vr-pages.outcome == 'failure' && steps.vr-pages-retry-1.outcome == 'failure' && steps.vr-pages-retry-2.outcome == 'failure')";

const LINKING_STEPS = [
  'Build visual-review comment',
  'Build manual-row screenshot comment',
  'Post sticky visual-review comment',
  'Post sticky manual-row screenshot comment',
  SPLICE,
  'Splice manual-row screenshots into PR body',
];

function deadLinkViolations(yaml: string): string[] {
  const byName = new Map(e2eSteps(yaml).map((s) => [s.name, s]));
  const out: string[] = [];
  for (const name of LINKING_STEPS) {
    const s = byName.get(name);
    if (!s) out.push(`missing: ${name}`);
    else if (!s.ifLine.includes(`&& ${DEPLOY_FAILED_GUARD}`)) out.push(`links-undeployed: ${name}`);
  }
  return out;
}

describe('deadLinkViolations (backlog#2858)', () => {
  it('15a: the real workflow has no violations', () => {
    expect(deadLinkViolations(REAL)).toEqual([]);
  });

  it.each(LINKING_STEPS)('15b: removing the deploy-failed clause from "%s" is reported', (name) => {
    const mutant = mutateStep(REAL, name, (b) => b.replace(` && ${DEPLOY_FAILED_GUARD}`, ''));
    expect(deadLinkViolations(mutant)).toEqual([`links-undeployed: ${name}`]);
  });
});
