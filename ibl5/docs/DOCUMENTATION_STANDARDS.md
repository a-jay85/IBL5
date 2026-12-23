---
description: Documentation organization, lifecycle rules, and the changelog policy (no CHANGELOG file; where change history lives).
last_verified: 2026-12-22
---

# IBL5 Documentation Standards

**Purpose:** Documentation organization, lifecycle, and standards for the IBL5 codebase.  
**When to reference:** Creating documentation, refactoring modules, archiving docs.

---

## Documentation Locations

### 1. Root Directory (Minimal)
- **Only** `README.md` lives at the repo root
- README.md is the project introduction. Agent instructions live in `.claude/rules/`.
- **DO NOT** place guides, summaries, or technical docs at root

### 2. `ibl5/docs/` (All Project Documentation)
- **Purpose**: Primary home for all project documentation
- **Place here**:
  - Development guides (DEVELOPMENT_GUIDE.md, DATABASE_GUIDE.md, API_GUIDE.md)
  - Strategic planning documents (STRATEGIC_PRIORITIES.md)
  - Consolidated refactoring history (REFACTORING_HISTORY.md)
  - Environment setup (DEVELOPMENT_ENVIRONMENT.md)
  - Documentation standards (this file)
- **DO NOT** place component-specific docs here

### 3. Component READMEs (With Code)
- **Purpose**: Document specific classes, modules, or features
- **Location**: Next to the code they document
- Examples:
  - `ibl5/classes/Player/README.md` - Player module architecture
  - `ibl5/classes/DepthChart/SECURITY.md` - Security patterns (security-refactor exemplar)
  - `ibl5/classes/ComparePlayers/SECURITY.md` - Security patterns (security-refactor exemplar)
  - `ibl5/tests/Trading/README.md` - Trading test documentation
- **`SECURITY.md` is not a per-module requirement.** Only the two modules above carry one, each documenting a dedicated security refactor. Do **not** create a `SECURITY.md` for a module that has not had such a refactor — these two are exemplars, not a repo-wide convention.
- **When to create**: When refactoring a module or creating a new class
- **Keep updated**: Update when module architecture changes

#### Retroactive README coverage policy

The original module refactor is complete, so the "when refactoring" trigger above never fires for the 10 of 100 existing module directories that still lack a `README.md` (counted 2026-12-22). To keep that gap from persisting indefinitely, the policy is **opportunistic backfill**:

- **Any PR making a non-trivial change to a module directory under `ibl5/classes/<Module>/` that has no `README.md` must add one in the same PR.** "Non-trivial" means new methods/classes, a behavior change, or a refactor — not a one-line fix or a comment/typo edit.
- A bulk, immediate backfill of all README-less modules is **explicitly out of scope** — READMEs accrue as modules are touched, so the content is written with the context of real work rather than as low-value boilerplate.
- New modules and class refactors still follow the "when to create" trigger above; this policy only adds the retroactive case.

### 4. `ibl5/docs/archive/` (Recent Historical Documents)
- **Purpose**: Preserve recently completed work and superseded documentation
- **Place here**:
  - Completed optimization guides
  - Superseded guides or plans
  - Individual module refactoring summaries (after consolidating into REFACTORING_HISTORY.md)
- **Freshness scope**: Both `ibl5/docs/archive/` and `.archive/` are intentionally excluded from `bin/check-docs` (see its `EXCLUDED_RELATIVE_FRAGMENTS`). Archived docs are frozen snapshots and are not held to the on-touch freshness rule by design — do not add frontmatter to them expecting CI enforcement.

### 5. `.archive/` (Older Historical Documents)
- **Purpose**: Preserve older historical documentation
- Contains 40+ detailed refactoring summaries and completion reports
- **DO NOT** delete historical docs - archive them for reference

---

## Documentation Lifecycle

### When Creating New Documentation

**1. Refactoring a Module:**
- Create detailed completion summary initially
- After review, consolidate key points into `ibl5/docs/REFACTORING_HISTORY.md`
- Move detailed summary to `.archive/`
- Create component README in module directory (`ibl5/classes/<Module>/README.md`)

**2. Strategic Planning:**
- Create in `ibl5/docs/` directory
- Link from main README.md or DEVELOPMENT_GUIDE.md
- Update `ibl5/docs/README.md` index

**3. Technical Guides:**
- Create in `ibl5/docs/` directory
- Consider if content belongs in existing guide instead
- Update `ibl5/docs/README.md` index and main README.md if needed

**4. Component Documentation:**
- Create README.md in the class/module directory
- Keep focused on that specific component
- Link from root documentation if important

### When Updating Documentation

1. **Check all cross-references** - Update links in related documents
2. **Update the index** - Modify `ibl5/docs/README.md` if adding/moving docs
3. **Verify links** - Test all internal links work correctly
4. **Update timestamps** - Add "Last Updated" date if present

### When Archiving Documentation

1. **Consolidate first** - Extract key information into permanent docs
2. **Move to `.archive/`** - Don't delete, preserve for reference
3. **Update references** - Remove links from active docs, note archive location
4. **Add to archive index** - Document what was archived and why

---

## Documentation Standards

### File Naming
- Use SCREAMING_SNAKE_CASE for guide documents (DEVELOPMENT_GUIDE.md)
- Use README.md for directory/component documentation
- Use descriptive names (REFACTORING_HISTORY.md, not HISTORY.md)

### File Location Rules
- ✅ **DO**: Create consolidated history in `ibl5/docs/`
- ✅ **DO**: Keep component docs with their code
- ✅ **DO**: Archive completed summaries
- ❌ **DON'T**: Scatter completion summaries in root
- ❌ **DON'T**: Create redundant or overlapping docs
- ❌ **DON'T**: Delete historical documentation

### Content Structure
- Start with purpose/overview
- Include "Last Updated" date for living documents
- Use consistent markdown formatting
- Include navigation links to related docs
- Add examples where helpful

### Cross-References
- Use relative paths: `DEVELOPMENT_GUIDE.md` (same directory) or `../classes/Player/README.md`
- Test all links before committing
- Update all references when moving files

---

## Changelog Policy

This repo keeps no `CHANGELOG.md` file, by decision ([backlog#195](https://github.com/a-jay85/IBL5-backlog/issues/195)). The merged history on `master` already serves as the changelog. Four sources answer history questions:

| Question | Source |
|----------|--------|
| What changed, and when? | First-parent commits on `master`. Each merged PR lands as one squash or rebase commit with a conventional title ending in `(#N)`. The title types are defined in `.claude/rules/commit-conventions.md`. |
| What did one PR do, and why? | The `## Merge digest` block in that commit's body, with **What changed:**, **Why:**, and **Watch:** paragraphs. `/post-plan` writes it. |
| Why was a load-bearing decision made? | The ADRs under `ibl5/docs/decisions/`, indexed in `ibl5/docs/decisions/README.md`. |
| What is planned next? | `ibl5/docs/STRATEGIC_PRIORITIES.md`. It is a roadmap and records nothing about past changes. |

`ibl5/docs/REFACTORING_HISTORY.md` is a frozen archive of the completed module-refactoring effort. Do not add new entries to it.

### Querying recent changes

Many first-parent commits on `master` come from bots: coverage and PHPStan baseline snapshots, codebase-map regeneration, and dependabot bumps. Filter them out before reading the list:

```bash
git log --first-parent origin/master --since='14 days ago' \
  --format='%h %s' \
  | grep -vE '\[auto\]|^[0-9a-f]+ chore\(deps'
```

Narrower queries:

```bash
git log -1 --format=%b <sha>    # one PR's merge digest
gh pr view <N>                  # one PR's body and review thread
git log --first-parent origin/master \
  --format='%h %s' -- <path>    # history of one area
```

### What not to do

- Do not create a `CHANGELOG.md` file at the repo root or under `ibl5/`.
- Do not append per-PR entries to any doc. The merge digest in the commit body is the record.
- Write an ADR when a change introduces a decision a later reader needs explained. A plain record of what changed needs no doc edit.

---

## Quick Decision Tree

**Creating new documentation? Ask:**

1. **Is this a completion summary for a refactored module?**
   - Initial: Create detailed summary
   - After review: Consolidate into `ibl5/docs/REFACTORING_HISTORY.md`
   - Move detailed version to `.archive/`

2. **Is this strategic planning or process documentation?**
   - Place in `ibl5/docs/`
   - Update `ibl5/docs/README.md` index

3. **Is this about a specific class or module?**
   - Create README.md in that module's directory
   - Example: `ibl5/classes/<YourModule>/README.md`

4. **Is this an essential technical guide?**
   - Only add to root if truly essential
   - Otherwise, add to `ibl5/docs/` or expand existing guide

5. **Is this superseded or historical?**
   - Move to `.archive/`
   - Update any references

6. **Is this a record of what a PR changed?**
   - Write no doc. The merge digest in the PR's `master` commit body is the record.
   - See [Changelog Policy](#changelog-policy)

---

## Documentation Index

**Always maintain** `ibl5/docs/README.md` as the comprehensive documentation index. When adding documentation:
1. Add entry to appropriate section
2. Include brief description
3. Ensure link works
4. Commit index update with the new doc

---

## Example Workflow: Refactoring "FreeAgency" Module

**1. Initial Summary** (during/after refactoring):
- Create `FREE_AGENCY_REFACTORING_SUMMARY.md` in root (temporary)
- Document all changes, architecture, improvements
- Include in PR for review

**2. After PR Merge**:
- Add key points to `ibl5/docs/REFACTORING_HISTORY.md` under "Completed Refactorings"
- Create a component README at `ibl5/classes/<FreeAgency>/README.md` for component architecture
- Move `FREE_AGENCY_REFACTORING_SUMMARY.md` to `ibl5/docs/archive/` or `.archive/`
- Update `ibl5/docs/README.md` index
- Update `ibl5/docs/DEVELOPMENT_GUIDE.md` to mark FreeAgency as complete

**3. Update References**:
- Verify links in README.md
- Check `.claude/rules/` examples if relevant
- Ensure `ibl5/docs/README.md` is current

---

## Documentation Updates During Refactoring (PR Checklist)

**Documentation MUST be updated incrementally during the refactoring PR, not after merge.**

**After completing each component (Repository/Service/View/etc.):**

1. ✅ Update `STRATEGIC_PRIORITIES.md` - Mark module as complete with brief summary
2. ✅ Update `REFACTORING_HISTORY.md` - Add entry to "Completed Refactorings" section
3. ✅ Create component README.md - In `ibl5/classes/<ModuleName>/README.md`
4. ✅ Update documentation cross-references - Fix any links in related docs
5. ✅ Verify all links work - Test internal documentation links before finalizing

**Verification Checklist Before PR Review:**

- [ ] `STRATEGIC_PRIORITIES.md` updated with module completion summary
- [ ] `REFACTORING_HISTORY.md` updated with detailed refactoring section
- [ ] Component README.md created in `ibl5/classes/<ModuleName>/`
- [ ] `ibl5/docs/DEVELOPMENT_GUIDE.md` updated (refactoring count, status)
- [ ] `ibl5/docs/README.md` updated if new docs created
- [ ] All internal documentation links verified and working
- [ ] No "TODO" comments about documentation left in code or docs
- [ ] Test suite registered in `ibl5/phpunit.xml`
- [ ] All tests passing without warnings or errors

**DO NOT deviate from this structure** - consistency is critical for agent effectiveness.
