---
allowed-tools: Bash(gh pr diff:*), Bash(gh pr view:*), Bash(gh pr comment:*),
  Bash(gh api:*), Bash(git rev-parse:*), Bash(source:*), Bash(tr:*)
name: security-audit
description: Token-efficient security audit for pull requests
disable-model-invocation: true
model: claude-sonnet-5-6
last_verified: 2026-12-26
---

Perform a security audit on the given pull request. This command optimizes token usage by fetching the diff once and passing it to a single merged security agent.

## Step 1: Eligibility check

Use a **Haiku** agent to check if the pull request:
(a) is closed, (b) is a draft, (c) has zero PHP files changed, or (d) already has a `### Security audit` from you in a PR issue comment OR a PR **review** body (`gh pr view --json comments,reviews`). Findings post as a review with inline threads as well as issue comments.

If any of these are true, do not proceed. Tell the user why.

## Step 2: Fetch all data once (parent context; do NOT delegate this to agents)

Run these commands yourself (not via agents) and store the results:

### 2a. Get PR metadata
```bash
gh pr view --json number,headRefOid,headRefName,baseRefName
```

### 2b. Get the PHP file list
```bash
gh pr diff --name-only | grep '\.php$'
```

### 2c. Get the PHP-only diff and measure its size
```bash
# gh exits 1 on a diff that holds terminal escape codes unless told to allow them.
# An older gh lacks that flag. Any other gh failure keeps its stderr and exit code.
fetch_pr_diff() {
  local err rc=0
  { err="$(gh pr diff --allow-escape-sequences 2>&1 1>&3 3>&-)" || rc=$?; } 3>&1
  case "$err" in
    *'unknown flag: --allow-escape-sequences'*) gh pr diff; return ;;
  esac
  [ -z "$err" ] || printf '%s\n' "$err" >&2
  return "$rc"
}
# tr deletes raw control bytes (tab, newline and CR stay) so none reaches a posted comment.
DIFF=$(set -o pipefail; fetch_pr_diff | LC_ALL=C tr -d '\000-\010\013\014\016-\037\177' \
  | awk '/^diff --git/{found=0} /^diff --git.*\.php/{found=1} found{print}') \
  || { echo "gh pr diff failed. Stop: do not audit an empty or partial diff." >&2; exit 1; }
DIFF_SIZE=$(printf '%s\n' "$DIFF" | wc -c)
echo "Diff size: $DIFF_SIZE bytes"
printf '%s\n' "$DIFF"  # not echo: zsh echo turns a literal \033 in the diff into a raw ESC byte
```

Use `$DIFF` for all subsequent steps. Do NOT call `gh pr diff` again.

**If the PHP diff is larger than 100,000 bytes:** Instead of the full diff, use the GitHub API to get per-file patches (excluding test files):
```bash
gh api "repos/a-jay85/IBL5/pulls/{N}/files" --paginate --jq '.[] | select(.filename | test("\\.php$")) | select(.filename | test("tests/") | not) | "--- " + .filename + " ---\n" + (.patch // "(binary or too large)")'
```

Store all of these results. You pass them as context to the agents below.

## Step 3: Pattern detection and agent launch

**Read** `.claude/review-shared/_security-agents.md` for the canonical pattern-detection bash block and agent definition. Findings close with the metadata line from `.claude/review-shared/_review-agents.md` § Per-finding fields (pre-existing, bug class, other instances; severity is always important for security).

Run the pattern-detection block from that file to get SQL and Forms category counts. Build the `CATEGORIES:` line (always include Auth/Authz; add SQL Injection if SQL > 0; add CSRF Protection if Forms > 0). Launch a **single Sonnet 5.6 agent** (`subagent_type: "sonnet-5-6"`, omit `model`) with the categories line and the PHP-only diff from Step 2c. Do not forward CLAUDE.md content (auto-loaded).

XSS and Input Validation are NOT audited here. `RequireEscapedOutputRule` and `BanRawSuperglobalsRule` enforce them deterministically. Any finding those rules would catch is out of scope.

The agent does not call `gh pr diff`, because Step 2 already fetched the diff.

## Step 4: Confidence scoring

**Read** `.claude/review-shared/_review-rubric.md` for the canonical rubric, thresholds, Automatic-Zero rule list, and IBL5 false-positive list.

Collect all findings from Step 3 into a numbered list. Launch a **single Haiku agent**, pass it the findings plus the **Scoring scale and Thresholds sections** from `_review-rubric.md` (not the full Automatic Zero or false-positive lists, because review agents have already filtered those). Instruct it to return JSON scores per the rubric.

Shape: `[{"n": 1, "score": 75, "preexisting": false}]`.

Parse the JSON response and assign scores back to each finding.

## Step 5: Filter

Classify per `_review-rubric.md` § Pre-existing defects and labels (Important at `>= 75`; Pre-existing only when reviewer, scorer, and a context-line anchor all agree; security findings are Important or Pre-existing, never Nit). If nothing remains, skip to Step 7 with "no issues found".

## Step 6: Re-check eligibility

**Read** `.claude/review-shared/_posting-procedure.md`. It carries this step's eligibility re-check plus the dispositioning and link-format rules cited below. Use the PR number from Step 2a wherever it says `<PR_NUMBER>`. Follow its **Re-check eligibility** section now.

## Step 7: Post findings

Each call block below sources the shared posting helper `bin/lib/post-review-findings.sh` on its first line, because every bash block runs in its own shell. Run the blocks from the repo root and write the real PR number in place of `<PR_NUMBER>`.

**If findings survived Step 5,** build a findings JSON array (write it to a temp file and keep it out of shell arguments). Each element:
```json
{ "path": "repo/relative/path.php",
  "line": 17,
  "body": "**[SEVERITY]** Vulnerability type in `Class::method()` — description\n\n<full-SHA range link>",
  "score": 88, "label": "important", "bug_class": "...", "other_instances": [] }
```
- `path` is the repo-relative file path.
- `line` is a single anchor line on the new-file (right) side.
- `body` is the finding description in the format below, followed by the full-SHA link. Do NOT add the footer. The helper adds it.
- `score` is the Haiku score from Step 4.
- `label`, `bug_class`, `other_instances` come from Step 4 classification and the agent's metadata line; a missing label posts as Important.

Then call:
```bash
source bin/lib/post-review-findings.sh
HEAD_SHA="<headRefOid of the PR head>"
post_review_findings "<PR_NUMBER>" "$HEAD_SHA" "Security audit" "<findings file>"
```

An `important` finding on a diff line becomes an inline review thread. Every other finding goes in one plain PR comment: `important` findings off the diff, and every `nit` or `pre-existing` finding wherever it sits. That comment ends with the reviewed-head marker unless the reviews POST failed.

**If no findings survived Step 5,** call:
```bash
source bin/lib/post-review-findings.sh
post_review_summary "<PR_NUMBER>" "Security audit" \
    "No security issues found. <brief evidence per category> (XSS and input validation are enforced by PHPStan custom rules.)"
```

### Dispositioning open threads:

See `.claude/review-shared/_posting-procedure.md` § Dispositioning open threads (read in Step 6). Use `list_open_review_findings` for the COMMENT_ID, then `resolve_review_finding` to reply in-thread and resolve. Never `gh pr comment`.

### Per-finding body format:

```
**[SEVERITY]** Vulnerability type in `Class::method()` — description

https://github.com/a-jay85/IBL5/blob/FULL_SHA/path/to/file.php#L13-L17
```

(The heading `### Security audit`, the found-N summary line, and the footer are emitted by the helper. Do NOT include them in individual finding bodies.)

### Severity mapping:
- **CRITICAL:** SQL injection, command injection
- **HIGH:** Missing auth on state-changing endpoints, open redirect
- **MEDIUM:** Missing CSRF token, missing auth on non-critical endpoints
- **LOW:** Best practice deviations

(XSS and input validation are not in this list because `RequireEscapedOutputRule` and `BanRawSuperglobalsRule` catch them in CI before this audit runs.)

### Link format rules:

See `.claude/review-shared/_posting-procedure.md` § Link format rules (read in Step 6).

### Notes:
- Do not check build signal or attempt to build or typecheck the app. These will run separately.
- Use `gh` to interact with GitHub, not web fetch.
- Make a todo list first.
