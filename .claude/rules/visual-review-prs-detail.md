---
description: Lazy detail companion to visual-review-prs.md. Covers reading the VR comment, manual-row screenshots, self-stability (flake) triage and the strict review-only pass, cropped before/after changed-screen pairs in the PR body, publishing agent shots, how an `update-baselines` label run treats an in-flight E2E run, and the one-time Pages source setting.
last_verified: 2026-12-20
paths:
  - ".github/workflows/e2e-tests.yml"
  - ".github/workflows/update-baselines.yml"
  - ".github/workflows/pages-deploy.yml"
  - "ibl5/tests/e2e/vr-manifest.ts"
  - "ibl5/tests/e2e/vr-coverage-map.ts"
  - "ibl5/tests/e2e/vr-gallery.ts"
  - "ibl5/tests/e2e/vr-review-comment.ts"
  - "ibl5/tests/e2e/vr-pr-body.ts"
  - "ibl5/tests/e2e/vr-crop.ts"
  - "ibl5/tests/e2e/vr-crop-png.ts"
  - "bin/vr-changed-coverage"
  - "bin/vr-build-gallery"
  - "bin/vr-apply-baselines"
  - "bin/vr-review-comment"
  - "ibl5/tests/e2e/vr-manual-rows.ts"
  - "ibl5/tests/e2e/manual-rows.spec.ts"
  - "ibl5/playwright.manual-rows.config.ts"
---

# Visual Review PRs Detail

Companion to `.claude/rules/visual-review-prs.md`, which points here.

## Reading the comment

- The comment makes **no claim about the check's red/green color.** In the regen-into-branch steady
  state the VR gate can be **green** while the gallery still shows **changed** cells (the in-branch
  baseline was refreshed, but the render still differs from master's committed baseline). The prose
  is true in both states and never says the check "stays red until then."
- Diffing views are grouped per module in `<details>` blocks; each link points into the static
  side-by-side gallery (the `<title>` anchor) where the master-vs-PR before/after shows desktop +
  mobile. The Playwright report (traces) is preserved under `…/playwright-report/`.
- A **"🆕 New views (no prior baseline — review the render)"** section lists cells whose baseline was
  never committed (a brand-new VR row). These have no before — the link shows the first render; <!-- slop-ok -->
  sanity-check it, then `update-baselines` commits it as the baseline. NEW cells are excluded from the
  "changed view(s)" count so a first-render never reads as a regression. The NEW-vs-CHANGED split
  (ADR-0069) is computed in `bin/vr-build-gallery` from master's committed baseline set, not from <!-- slop-ok -->
  disk.
- The per-SHA Pages URL shape is `https://a-jay85.github.io/IBL5/<sha>/visual-review/`.
- A **"⚠️ Changed but NOT covered by the VR manifest"** section lists changed website paths
  that match no manifest row — review those by hand or add a `vr-manifest.ts` row. A <!-- slop-ok -->
  **global-change banner** appears as a standalone coverage heads-up whenever a shared
  CSS/theme/class file changed, independent of whether any row diffed.
- A **screenshot result** line sits above the global-change banner. It reads
  `N views compared: X changed, Y new, Z failed or unstable`, counted from the gallery JSON
  (`renderedCells`, `changedCells`, `newCells`, `flakeCells`). A banner over `0 changed`, `0 new`
  and `0 failed or unstable` means no screenshot moved. When the gallery recorded no rendered views, the line says the result is unknown.
  A view that failed before writing any screenshot is counted under `failed or unstable` when the
  run's `expected-views.json` names it (see Self-stability below). Without that file it is in none
  of these counts, so also read the visual-regression check result.

## Self-stability (flake) vs real change

Each cell is captured twice: render A (`.a.png`) and a reload render B (`.b.png`). A cell is a real
**changed** cell only when A ≈ B but both differ from master's committed baseline. If A ≠ B
(differing dimensions or pixels) the render is self-unstable; the cell is demoted to an
**infra/flake** cell surfaced in a separate `⚠️ … failed to render` section whose remedy is
**re-run the VR job**, NOT `update-baselines` (which cannot fix a flaky render). A `changed` cell
whose reload `.b.png` is missing is likewise demoted to infra. See ADR-0073 for the
infra-vs-pixel-diff labeling this reuses.

A view the run expected but that wrote no render A is listed as infra too. That happens when
the view fails before its first screenshot: a navigation timeout, a missing anchor, or a failed
`beforeEach` or auth setup. At run start the reporter in `ibl5/tests/e2e/vr-expected-views.ts`
writes the selected view titles to `vr-actuals/expected-views.json`. It leaves out tests marked
skipped. `bin/vr-build-gallery` lists each title with no `.a.png` under `flakeCells` with the
error `no render captured: the view failed before its first screenshot`. `renderedCells` still
counts only real renders, so a run where every view failed keeps it at 0 and the human-signoff
hold stays on. Without the file (hand-built actuals) the builder lists only what it finds on
disk. A malformed file exits 4 and fails the `Build VR gallery` step.

A second, review-only strict pass (ADR-0180) runs after this triage. It uses per-pixel threshold `STRICT_PIXEL_THRESHOLD` (0.065) and an absolute floor `STRICT_MIN_CHANGED_PIXELS` (25), both in `ibl5/tests/e2e/vr-gallery.ts`. It can only upgrade an `unchanged` cell to `changed`, and only when the reload render exists and A and B agree under the strict threshold. It never creates a flake cell and never touches the VR check, whose 0.2 threshold and 0.005 ratio are unchanged. Rows that set `extraMaxDiffPixelRatio` skip it.

## The update-baselines label and in-flight runs

A label applied while an `E2E Tests` run is in flight no longer cancels it. The label run starts from
`.github/workflows/update-baselines.yml` in its own concurrency group, so the PR's required `E2E Tests`
run keeps going and keeps its result (ADR-0225).

## Changed screens in the PR body

Changed cells get cropped before/after pairs in the same block (ADR-0181). `--crop-changed` runs
pixelmatch at the gate threshold (0.22) with `diffMask`. A height change is aligned as one inserted
or removed band, so content that only shifted is not marked. Changed pixels become red boxes (#e11d48,
3 px) drawn at the same spot on both halves. Each box is padded by 56 px into a crop window, at most
three windows per cell. A width change or a sub-threshold change publishes uncropped, labelled.
Manual-row and agent-shot composites get one window holding every box. Output: `changed/<title>.<i>.{before,after,side,stack}.png` plus
`changed/spots.json`. One `###` per spot (module, cell, region), desktop first, mobile in one
`<details>` per module. Each spot is one `<picture>`: on screens 768 px and wider it shows the
`side` composite (before left, after right), and narrower screens get `stack` (before above
after). A red band tops the before and a green band tops the after. GitHub's sanitizer keeps
`<source media>` (probed on PR #2950). A spot whose composite failed shows separate before and
after images. Agent shots with a before and manual rows with an ok before use the same
`<picture>`. A short-SHA and UTC stamp opens the block. Cap: 40 spots or 40,000 chars,
then a gallery link. Code: `ibl5/tests/e2e/vr-crop.ts`, `ibl5/tests/e2e/vr-crop-png.ts`,
`ibl5/tests/e2e/vr-pr-body.ts`.

## Publishing agent shots

`bin/vr-review-comment --publish-agent-shots=<PR#> --agent-shots=<shots.json> [--dry-run]`.
JSON: 1 to 20 of `{"label": "nav-bar", "before": "a.png", "after": "b.png"}` (`before` optional,
PNG under 5 MB). Files go to `<head-sha>/visual-review/agent-shots/` on `gh-pages`, then an
agent-shot sub-block is upserted, which the CI refresh keeps. Never put a local file path in a PR
body. Labels are sanitized to `[a-z0-9-]`. `bin/prune-vr-galleries` prunes the per-SHA tree.

## Manual-row screenshots

A **Truly-manual** Verification-Matrix row about look and feel carries a `vr:` cell in its location
column (`bin/check-plan` gate `[Q]`; ADR-0126), so CI can screenshot the thing the human is being
asked to judge:

```
vr: label=team-page-header; role=anon; url=modules.php?name=Team&op=view&teamID=1; anchor=.ibl-title; setup=DELETE test-state.php?action=clear-throttle
```

`label=` is a kebab slug, `role=` is `anon|regular|admin`, `url=` is relative to the app root, and
`anchor=` is the selector waited on before the shot. An optional `hover=<selector>` clause hovers that element once the anchor is visible, then shoots the viewport (a full-page capture can drop :hover). Zero or more `setup=<GET|POST|DELETE> test-state.php?action=…`
clauses drive `ibl5/test-state.php` into the state the shot needs. An unknown `action=` answers
**400**, so a typo surfaces in the PR comment as a failed row instead of a wrong screenshot. Clauses are `;`-separated because `|` would break the matrix table. A row that
cannot be shot (print CSS, an email render) uses `no-vr: <reason ≥ 15 chars>` instead. A hover state is shootable with `hover=`, and gate `[Q]` rejects a `no-vr:` reason that cites hover.

Use `closeup=<selector>` for a row about one element. It posts a crop of that element, with Today above and New below. The file is `<label>.closeup.stack.png`, at most 1500px per side.

Use `motion=load|hover|click` for a change that moves or loads over time. It posts a half-speed side-by-side video, `<label>.motion.mp4`, at most 2 MB.

- `load` records 6 s from navigation start under emulated Slow 4G.
- `hover` and `click` record 3 s.
- `motion=hover` needs `hover=`.
- `motion=click` needs `click=<selector>`. A `click=` without `motion=click` is rejected.
- A `click` recording aborts non-GET requests. It refuses navigating links and any form button that submits, including one with no `type`.

A failed or one-sided close-up or video shows as a `failed` or `no comparison` line on the row.

Pick a `url=` a passing E2E spec already visits. Gate `[Q]` rejects a `vr:` cell whose module
`bin/lib/vr-closed-modules.tsv` lists as closed in
`ibl5/tests/e2e/fixtures/ci-seed.sql` (Waivers), even with `setup=`. Use `no-vr:`. A `no-vr:` row naming
an `.ibl-*` class a spec asserts `toBeVisible` gets an advisory warning.

The pipeline is a **review aid**. Every step below is `continue-on-error: true` and
runs in its own config so a bad `vr:` cell can never turn the baseline-diff step red:

| Stage | Where |
|---|---|
| Parse the PR body's `## Manual Testing` bullets | `bin/vr-review-comment --manual-rows-from-pr=N --out-json=ibl5/vr-manual-rows.json` |
| Capture one PNG per row | `ibl5/playwright.manual-rows.config.ts` + `ibl5/tests/e2e/manual-rows.spec.ts` → `ibl5/vr-manual-shots/<label>.png` |
| Publish | copied into the gallery deploy tree, served at `<pages-url>manual-rows/<label>.png` |
| Post | `bin/vr-review-comment --manual-gallery=…` under sticky header `manual-row-screenshots` |
| Body | `bin/vr-review-comment --update-pr-body-manual=N` splices a `vr-manual-shots` block right after `## Manual Testing` |

Capture runs **after** the baseline diff has shot its actuals, so a `setup=` mutation cannot
invalidate a baseline; the pure grammar/markup helpers live in `ibl5/tests/e2e/vr-manual-rows.ts`
(unit-tested in `ibl5/tests/ts-unit/vr-manual-rows.test.ts`). Both output paths are gitignored.

A base-SHA pass (ADR-0181) serves the base from a second PHP container, runs with
`VR_MANUAL_SIDE=before`, writes `<label>.before.png` and sets `beforeStatus`. With `ok`, the row shows
the `<picture>` composite (`--compose-manual`); otherwise it stays after-only.

## One-time deployment prerequisite

GitHub Pages must use source = **GitHub Actions** (`build_type: workflow`). The owner sets it once
in Repo Settings → Pages → Build and deployment → Source, or:

```bash
gh api --method PUT repos/a-jay85/IBL5/pages -f build_type=workflow
```

Until then, `Deploy VR gallery to Pages` runs fail at the deploy step (expected, self-clears once flipped). After the flip, re-serve
once via the workflow's `workflow_dispatch`.
