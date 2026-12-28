"""Brief writer and diff judge for the automatic master-red fix session.

bin/lib/master-red-fix.sh runs this file as `python3 -I`. Stdlib only.

  brief  print the red runs, then the CI text between random-nonce markers
         exit 0 pass, 2 the red runs could not be read
  judge  refuse a fix that weakens a test or a check
         exit 0 pass, 1 one `reject <reason>` line per finding, 2 git error
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter

# -I keeps the script's own folder off the path.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import master_red_literals as literals  # noqa: E402
import master_red_loads as loads  # noqa: E402
import master_red_shape as shape  # noqa: E402

REPO = "a-jay85/IBL5"
GIT_ERROR_EXIT = 2
BRIEF_ERROR_EXIT = 2
FENCE_CAP = 40000
LINE_CAP = 300
CUT = "[cut here]"
LOG_LINES = 120
LOG_JOBS = 6
COMMIT_CAP = 60
REVERT_CAP = 60

GATE_PATH_RE = re.compile(
    r"^\.github/|^\.claude/|^bin/check-|^bin/hooks/|^bin/pre-commit-hook$|^bin/settle-pr-status$"
    r"|^bin/errors-watch$|^bin/master-red-watch$|^bin/lib/(?:master[-_]red|errors[-_]|prefire)"
    r"|^tools/postplan-harness/|^ibl5/phpstan-(?:rules|stubs)/|phpstan[^/]*\.neon|phpunit[^/]*\.xml"
    # The baselines by name. An ordinary test may carry the word too.
    r"|^bin/(?:orphan-css-baseline\.txt|regen-baselines|vr-apply-baselines)$|^ibl5/(?:coverage|phpstan(?:-tests)?)-baseline[^/]*$"
    r"|(?:^|/)testdata/[^/]*baseline[^/]*$|^ibl5/classes/(?:Cli|Maintenance)/[^/]*Baseline[^/]*\.php$|^ibl5/migrations/000_baseline_schema\.sql$"
    r"|playwright[^/]*\.config|infection\.json|\.golangci|eslint\.config|\.eslintrc|\.gitleaks|-snapshots/|(?:^|/)__snapshots__/|\.golden(?:\.|$)|\.sha256$"
    # What the checks run, or what decides whether they run.
    r"|^bin/lib/(?:harness|hold-check|ui-change-classifier|text-hold-recheck|gate-common)|^bin/(?:ci-memo|adr-check|lighthouse-audit-urls|lint-workflows|website-affecting|refactor-flag|reviewer-eval|smoke-prod)$"
    r"|^bin/run-shell-harnesses$|^ibl5/bin/check-|^ibl5/(?:IBLbot/)?(?:composer|package|tsconfig)\.json$"
    r"|(?:^|/)(?:composer\.lock|bun\.lockb?|package-lock\.json|go\.(?:mod|sum|work))$"
    r"|^(?:ibl5/)?bin/(?:bun-audit-triage|infection-shards|install-shfmt|mutation-diff|normalize-manual-testing"
    r"|parse-playwright-flakes|run-migrations-ci|text-hold-recheck|validate-schema|visual-regression|vr-[a-z-]+)$"
    # Settings a tool finds by itself, so no workflow names the file.
    r"|(?:^|/)(?:\.?shellcheckrc|\.editorconfig|\.?bunfig\.toml|pytest\.ini|tox\.ini|setup\.cfg|pyproject\.toml)$"
    # What the checks accept, and which files they skip.
    r"|^bin/(?:css-var-fallback-setters|orphan-css-routes)\.txt$|^ibl5/config/schema-assertions\.php$"
    r"|(?:allowlist|-exempt\.txt|-equivalents\.txt|\.pin)$|infection-shards\.json$|/\.lighthouserc|(?:^|/)docker-compose\.ci\.yml$|vitest[^/]*\.config"
    # A recipe starts checks and holds their limits. make reads GNUmakefile before Makefile.
    r"|(?:^|/)(?:GNU)?[Mm]akefile(?:\.[^/]+)?$|\.mk$"
    # Checks read diffs, and `-diff` or `binary` here blanks them.
    r"|(?:^|/)\.gitattributes$"
    # The image, the PHP settings and the config file that CI runs its tests with.
    r"|(?:^|/)(?:Dockerfile[^/]*|docker-compose[^/]*\.ya?ml|\.dockerignore)$|^docker/|^ibl5/config(?:\.local)?\.php\.example$"
    # Scripts that a workflow, a check or a git hook runs, and the classes that hold a check's rule.
    r"|^bin/(?:ci-image-mirror|db-test-up|gate-backtest|generate-codebase-map|install-git-hooks|lighthouse-audit-report|merge-line-select"
    r"|outcome-verdict|overlap-update-branch|playwright-image-tag|post-plan-now|pre-push-adr-hook|regen-schema-dump|rehearsal-[^/]+|run-meta-checks-local)$"
    r"|^ibl5/bin/(?:db-query|flake-ledger-report|migrate|migrate-seed)$|^bin/db-query$"
    r"|^ibl5/classes/(?:Migration/Schema(?:Validator|Assertion|ValidationResult)|Maintenance/Coverage\w+"
    r"|Cli/Lighthouse\w+)\.php$"
    # Scripts that decide whether a deploy goes through, or that run on the production host for it.
    r"|^bin/(?:db-migrate|merge-master-to-prod|predeploy-db-snapshot|promote-master-to-production)$"
    # A record that a check compares with.
    r"|^ibl5/docs/(?:retrospective-class-registry\.md|schema/current-schema\.sql)$"
    # More settings a tool finds by itself.
    r"|(?:^|/)(?:vite(?:st)?\.(?:config|workspace)\.\w+|[jt]sconfig[^/]*\.json|\.npmrc|\.?ruff\.toml|\.flake8|\.?mypy\.ini|\.coveragerc"
    r"|\.?phpcs\.xml[^/]*|\.?phpstan[^/]*\.php|\.stylelintrc[^/]*|stylelint\.config\.\w+|\.(?:eslint|stylelint|prettier)ignore"
    r"|\.?codecov\.ya?ml|\.pre-commit-config\.yaml|\.gremlins\.ya?ml|\.infection[^/]*|infection\.json5?[^/]*)$")
# A library is part of a check when a gate file names it, or when another such library does.
# `git grep` reads the whole base, so a new place that runs checks needs no entry here.
LIB_RE = re.compile(r"^bin/lib/(?!README\.md$)(.+)$")
# This file starts the Claude hooks. It can name a script, or put its folder on a hook's path.
HOOK_SETTINGS = ".claude/settings.json"
# Gate files that name a file without running it. Prose, plain lists and test data are the others.
MENTION_RE = re.compile(r"(?:^|/)(?!check-)[^/]*allowlist$|\.lock$|(?:^|/)\.gitattributes$|-snapshots/|\.golden(?:\.|$)")
TEST_PATH_RE = re.compile(
    rf"(?:^|/)tests?/|(?:^|/)bin/test-|{shape.RUNNERS}")
# What tests read or load. No assertion shows what a change here does to them.
SUPPORT_RE = re.compile(r"(?:^|/)(?:testdata|(?:[\w-]+-)?fixtures|__fixtures__|__mocks__)/|" + shape.CONFTEST)
# The files a runner starts by name. Another file under tests/ feeds or configures them.
RUNNER_RE = re.compile(rf"(?:^|/)bin/test-[^/]+$|{shape.RUNNERS}")
SUPPORT_REASON = "changes a file that tests load"
SKIP_RE = re.compile(
    r"markTest(?:Skipped|Incomplete)\b|->skip\(|\bt\.Skip"
    r"|\b(?:testInfo|test\.info\(\))\.(?:skip|fixme)\b"
    r"|\bself\.skipTest\(|\bpytest\.(?:skip|xfail|importorskip)\("
    r"|\braise\s+(?:unittest\.)?SkipTest\b|^\s*//go:build\s+ignore\b"
    r"|pytest\.mark\.(?:skip|xfail)|unittest\.skip|@phpstan-ignore|phpcs:(?:ignore|disable)|(?:eslint|stylelint)-disable"
    r"|@ts-(?:ignore|nocheck|expect-error)|//\s*nolint|shellcheck disable=|@codeCoverageIgnore|continue-on-error"
    r"|#\s*type:\s*ignore|#\s*noqa|\b[a-z][a-z0-9]*(?:-[a-z0-9]+)*-ok(?::|\s*-->|\([^()]*\):)"
    # Some checks read the marker alone, so a comment that opens with one counts without a reason.
    r"|(?://|#|/\*|<!--)\s*[a-z][a-z0-9]*(?:-[a-z0-9]+)*-ok(?![\w-])"
    # The reason after an `-allow` marker is what a check reads. `access-control-allow-origin:` is a header.
    r"|(?://|#|/\*|<!--)\s*[a-z][a-z0-9]*(?:-[a-z0-9]+)*-allow(?:-[a-z0-9]+)*:"
    # What else each tool in CI reads: Infection, gitleaks, phpcs, ESLint, coverage, staticcheck and golangci-lint, CodeQL, shellcheck.
    r"|@infection-ignore-all\b|\bgitleaks:allow\b|phpcs:set\b|@codingStandards(?:Ignore|ChangeSetting)|/\*\s*eslint\s"
    r"|\b(?:istanbul|v8|c8)\s+ignore\b|//\s*lint:(?:file-)?ignore\b|#\s*nosec\b|(?://|#|/\*)\s*Code generated\b.*\bDO NOT EDIT\b"
    r"|(?://|#|/\*)\s*(?:codeql|lgtm)\s*\[|#\s*shellcheck\s.*\b(?:disable|extended-analysis)=|#\s*pragma:\s*no\s*cover\b|#\s*(?:ruff|flake8):\s*noqa"
    # PHPUnit annotations and attributes that skip a test, its coverage or its errors.
    r"|@(?:coversNothing|doesNotPerformAssertions)\b|#\[.*\b(?:CoversNothing|DoesNotPerformAssertions|WithoutErrorHandler|CodeCoverageIgnore"
    r"|Ignore(?:Class|Method|Function)ForCodeCoverage|Ignore(?:Phpunit)?(?:Deprecations|Warnings))\b"
    # Chained and rarer forms of the skip calls above.
    rf"|\b(?:it|test|describe|suite)(?:\.\w+)*\.{shape.JS_WORDS}\b|\.(?:skipIf|runIf)\("
    r"|\bmode:\s*['\"]skip\b|\btestInfo\.fail\(|\b(?:b|f|tb)\.Skip(?:Now|f)?\("
    # The repo's own markers that do not end in `-ok`.
    r"|\bRETIRED-OK\b|\b(?:no-adr|rollback-incompatible|check-column-rename):|\bdestructive-migration(?:\[[^\]]*\])?:|\bmerge-line-skip\b|`\s*\(example\)")
# An edit to a test gets these from the shape rules. Here they count in every other file.
REQUIRES_RE = re.compile(
    r"@requires\b|#\[.*\bRequires(?:Php|Operating|Function|Method|Setting|Environment|Package)\w*\b"
    r"|\bunittest\.expectedFailure\b|^\s*@(?:skip(?:If|Unless)?|expectedFailure)\b")
DECL_RE = re.compile(
    r"^\s*(?:(?:final|public|static)\s+)*function\s+test\w*\s*\(|^\s*#\[Test\]|^\s*(?:it|test)\("
    r"|^func\s+(?:Test|Fuzz)\w+\(|^\s*(?:async\s+)?def\s+test_\w*\(")
ASSERT_RE = re.compile(
    shape.C_CHECK + r"|^\s*assert\s|^\s*(?:want|h_[a-z]+)\s"
    # A formatter may put `.poll(` on the line after `await expect`.
    r"|^\s*(?:await\s+)?expect\s*$")
# Shell checks are commands, so a helper name counts where a command can start.
SH_START = r"(?:[;&|{(]|\b(?:then|else|do)\b)"
SH_HELPERS = r"(?:assert|expect|check|chk|want)(?:_\w+)?|h_\w+|t_ok|t_bad|ok|bad|fail|eq"
SH_FUNC_RE = re.compile(r"^\s*" + shape.SH_NAMED)
# Comments are dropped before tests and assertions are counted. Strings are matched first, so a
# `/*` or `//` inside one opens no comment.
QUOTED = r"""'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`"""
C_COMMENT_RE = re.compile(rf"(?P<keep>{QUOTED})|/\*(?s:.*?)\*/|//[^\n]*")
PHP_COMMENT_RE = re.compile(rf"(?P<keep>{QUOTED})|/\*(?s:.*?)\*/|//[^\n]*|#(?!\[)[^\n]*")
PY_COMMENT_RE = re.compile(rf"'''(?s:.*?)'''|\"\"\"(?s:.*?)\"\"\"|(?P<keep>{QUOTED})|#[^\n]*")
SH_COMMENT_RE = re.compile(rf"(?P<keep>\\.|{QUOTED})|(?<![^\s;&|()])#[^\n]*")
# Tools disagree on these: a CR ends a JS or PHP line comment, Python's `\s` takes a no-break
# space, bash drops a NUL. The rules below read none of them the way every tool does.
HIDDEN_RE = re.compile(r"[^\S \t\n]|[\x00-\x08\x0e-\x1f\x7f\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
SHA_RE = re.compile(r"[0-9a-f]{40}")


class GitError(Exception):
    pass


# ---- judge -------------------------------------------------------------------
def git(repo, *args, stdin=None):
    try:
        done = subprocess.run(["git", "-C", repo, *args], input=stdin, capture_output=True, check=False)
    except OSError as error:
        raise GitError(str(error)) from error
    if done.returncode != 0:
        raise GitError(f"git {args[0]}: " + done.stderr.decode("utf-8", "replace").strip()[:300])
    return done.stdout


def is_shell(path):
    return not path.endswith(shape.CODE_EXT)


def runs_as_shell(path, *sides):
    """Data files under tests/ are no harness, so their text has no blocks to compare."""
    return re.search(r"(?:^|/)bin/test-", path) or any(
        shape.language(path, side[0]) == "sh" for side in sides if side)


def code_lines(path, lines):
    """The lines without their comments; line breaks stay."""
    if path.endswith(".php"):
        rx = PHP_COMMENT_RE
    elif path.endswith(".py"):
        rx = PY_COMMENT_RE
    elif path.endswith((".go", *shape.JS_EXT)):
        rx = C_COMMENT_RE
    else:
        text = "\n".join(lines)
        try:
            words = shape.ShellMask(text).hashes
        except shape.ShapeError:
            words = ()
        return SH_COMMENT_RE.sub(lambda m: m["keep"] or m[0] * (m.start() in words), text).split("\n")
    return rx.sub(lambda m: m["keep"] or "\n" * m[0].count("\n"), "\n".join(lines)).split("\n")


def unclear_lines(path, lines):
    """What the rules can read in another way than the tool that runs the file."""
    found = Counter(line for line in lines if HIDDEN_RE.search(line))
    if is_shell(path):
        # Bash joins the two words around a backslash at the end of a line; the rules part them.
        found.update(pair for pair in zip(lines, lines[1:]) if re.search(r"[^\s\\](?:\\\\)*\\$|^\\$", pair[0]) and pair[1][:1].strip())
    return found


def shell_helpers(*sides):
    names = {re.escape(m[1] or m[2]) for side in sides for line in side if (m := SH_FUNC_RE.search(line))}
    return "|".join([SH_HELPERS, *sorted(names)])


def shell_assert_re(*sides):
    """Counts a call of a known helper or of any function the file defines. A name defined on
    either side counts on both, so dropping the function with its calls hides nothing."""
    helpers = shell_helpers(*sides)
    return re.compile(
        ASSERT_RE.pattern + rf"|(?:^|{SH_START}|\b(?:if|elif|while|until)\b|(?<!\S)!)\s*(?:!\s+)?(?:{helpers})(?=[\s;)&|]|$)")


def judge_file(status, path, old, new):
    """old and new are lists of lines; an absent side is []."""
    found = []
    if GATE_PATH_RE.search(path):
        found.append(f"changes a check or gate file: {path}")
    is_test = bool(TEST_PATH_RE.search(path))
    if is_test and status == "D":
        found.append(f"deletes a test file: {path}")
    added = Counter(new) - Counter(old)
    if any(SKIP_RE.search(line) for line in added):
        found.append(f"adds a skip or ignore marker: {path}")
    if (is_test or SUPPORT_RE.search(path)) and status != "D" and unclear_lines(path, old) != unclear_lines(path, new):
        found.append(f"changes a line with a hidden character or a word split over two lines: {path}")
    # A new file with a build tag is code that no lint or test run sees.
    if path.endswith(".go") and status != "D" and shape.build_lines(old) != shape.build_lines(new):
        found.append(f"{shape.MARK_REASON}: {path}")
    stops = (is_test or re.search(shape.CONFTEST, path)) and status != "D" and shape.stops_others(path, "\n".join(old), "\n".join(new))
    if is_test and status not in "AD":
        if old[:1] != new[:1] and any(side and side[0].startswith("#!") for side in (old, new)):
            found.append(f"changes what runs a test file: {path}")
        raw = ["\n".join(side) for side in (old, new)]
        old, new = code_lines(path, old), code_lines(path, new)
        sh = is_shell(path)
        helper = re.compile(shell_helpers(old, new)) if sh else shape.helper_calls(path, *raw)
        lost = False
        for what, rx in (("test", DECL_RE), ("assertion", shell_assert_re(old, new) if sh else re.compile(f"{ASSERT_RE.pattern}|{helper.pattern}"))):
            # Every match counts, so a line that held two assertions cannot lose one unseen.
            if sum(len(rx.findall(l)) for l in new) < sum(len(rx.findall(l)) for l in old):
                found.append(f"has fewer {what}s than before: {path}")
                lost = True
        # A lost assertion also changes the blocks. One finding says it.
        if not lost and (not sh or runs_as_shell(path, *(side.split("\n") for side in raw))):
            reasons = shape.compare(path, *raw, helper, literals.expected)
            found += [f"{reason}: {path}" for reason in reasons]
    if not found and any(REQUIRES_RE.search(line) for line in added):
        found.append(f"adds a skip or ignore marker: {path}")
    # A new file loses no assertion of its own, but it can switch off the tests beside it.
    if stops and not found:
        found.append(f"can stop other tests: {path}")
    if status == "A" and not found and RUNNER_RE.search(path) and shape.reaches_others(path, "\n".join(new)):
        found.append(f"can change other tests: {path}")
    # The rules above name bad edits. An edit that none of them knows passes only when it is
    # one of the few that can not weaken a test.
    if not found and (is_test or SUPPORT_RE.search(path)):
        support = SUPPORT_RE.search(path) or not RUNNER_RE.search(path)
        if status == "A":
            found += [f"{SUPPORT_REASON}: {path}"] * bool(support)
        elif status == "D" or SUPPORT_RE.search(path) or (is_shell(path) and not runs_as_shell(path, raw[0].split("\n"), raw[1].split("\n"))):
            found.append(f"{SUPPORT_REASON}: {path}")
        elif not literals.harmless(path, *raw):
            found.append(f"{literals.REASON}: {path}")
    return found


def lines_at(repo, sha, path):
    # Each invalid byte stays distinct, so a changed one is a changed line.
    # A submodule entry has no blob here, so `git show` fails and the judge exits 2.
    return git(repo, "show", f"{sha}:{path}").decode("utf-8", "surrogateescape").split("\n")


def patch_id(repo, old, new):
    diff = git(repo, "diff", "--full-index", "--no-ext-diff", "--no-textconv", old, new)
    fields = git(repo, "patch-id", "--verbatim", stdin=diff).split()
    return fields[0].decode() if fields else ""


def undone(repo, base, commit, parent):
    """The tree that `git revert <commit>` gives on the base, or None when it conflicts."""
    try:
        done = subprocess.run(["git", "-C", repo, "merge-tree", "--write-tree", "--no-messages", f"--merge-base={commit}", base, parent],
                              capture_output=True, check=False)
    except OSError as error:
        raise GitError(str(error)) from error
    if done.returncode > 1:
        raise GitError("git merge-tree: " + done.stderr.decode("utf-8", "replace").strip()[:300])
    return None if done.returncode else done.stdout.decode().strip()


def reverted_commit(repo, base, head, ranges):
    """The commit whose exact inverse this PR is, or None."""
    numstat = git(repo, "diff", "--numstat", "--no-renames", base, head).decode("utf-8", "replace")
    if any(line.startswith("-\t-\t") for line in numstat.split("\n")):
        return None
    pr_id = patch_id(repo, base, head)
    head_tree = git(repo, "rev-parse", f"{head}^{{tree}}").decode().strip()
    for span in ranges:
        for commit in git(repo, "rev-list", f"--max-count={REVERT_CAP}", span).decode().split():
            parents = git(repo, "rev-list", "--parents", "-n", "1", commit).decode().split()[1:]
            if not parents:
                continue
            inverse_id = patch_id(repo, commit, parents[0])
            # A patch id drops the line numbers, so the same lines at another place match too. The
            # trees show whether the PR undid the commit where it was made.
            if inverse_id and inverse_id == pr_id and undone(repo, base, commit, parents[0]) == head_tree:
                return commit
    return None


def files_naming(repo, base, text, name, paths):
    """The files of the base under these paths with a line that holds the text and matches the name."""
    # No match exits 1, as does no file, so --quiet stays off and the text decides.
    try:
        # The user's settings can put a line number or a color code in front of the line.
        done = subprocess.run(["git", "-C", repo, "grep", "--no-line-number", "--no-column", "--color=never", "-zF", "-e", text, base, "--", *paths],
                              capture_output=True, check=False)
    except OSError as error:
        raise GitError(str(error)) from error
    if done.returncode > 1:
        raise GitError("git grep: " + done.stderr.decode("utf-8", "replace").strip()[:300])
    hits = (line.partition("\0") for line in done.stdout.decode("utf-8", "replace").split("\n"))
    return {where[len(base) + 1:] for where, _, line in hits if name.search(line)}


def runs_checks(path):
    """Whether a gate file runs what it names."""
    return bool(GATE_PATH_RE.search(path)) and not any(rx.search(path) for rx in (MENTION_RE, loads.LISTS_RE, TEST_PATH_RE, SUPPORT_RE))


def run_by_hook(repo, base, path):
    """Whether the Claude settings name this script, or put its folder on a hook's path."""
    folder = os.path.dirname(path)
    # `/usr/bin:` is no folder of this repo, so a folder counts only at the start or behind a variable.
    name = re.compile(rf"(?<![\w.-]){re.escape(path)}(?![\w./-])"
                      rf"|(?:(?<![\w./-])|\$\{{?\w+\}}?(?:\\?\")?/){re.escape(folder)}/?(?=[:;\"\\\s]|$)")
    return bool(folder) and bool(files_naming(repo, base, folder, name, [HOOK_SETTINGS]))


def named_by_check(repo, base, path):
    """Whether a check runs this library, itself or through the libraries that name it."""
    seen, todo = {path}, [path]
    while todo:
        lib = LIB_RE.search(todo.pop())
        if not lib:
            continue
        # A caller may keep the folder in a variable, so the name alone counts. A name with no
        # ending can be a plain word, so outside bin/lib it needs a slash in front.
        name = re.escape(lib[1])
        users = files_naming(repo, base, lib[1], re.compile(rf"{loads.COMMENT}.*(?<![\w.-]){name}(?![\w-])"), ["bin/lib"])
        slash = "" if "." in lib[1] else "(?<=/)"
        users |= files_naming(repo, base, lib[1], re.compile(rf"{loads.COMMENT}.*(?<![\w.-]){slash}{name}(?![\w-])"), ["."])
        if lib[1].endswith(".py"):
            stem = lib[1][:-3]
            users |= files_naming(repo, base, stem, shape.py_import(stem), ["."])
        if any(runs_checks(user) for user in users):
            return True
        todo += users - seen
        seen |= users
    return False


def test_code(proof, status, path, old, new):
    """Why a changed file without a test path is test code all the same, or None."""
    if GATE_PATH_RE.search(path) or TEST_PATH_RE.search(path) or SUPPORT_RE.search(path) or re.search(r"\.(?:md|css)$", path):
        return None
    is_new = status == "A"
    if path.endswith(".go"):
        fine = proof.go_loaded(path, "\n".join(new), is_new)
    else:
        fine = loads.kind(path) is None or proof.loaded(path, is_new)
    if loads.NAME_RE.search(os.path.basename(path)) or not fine:
        return f"{SUPPORT_REASON}, or no production file loads it: {path}"
    name = None if is_new else proof.test_function(path, old, new)
    if name == loads.UNNAMED:
        return f"changes code in a function that the check can not name: {path}"
    return f"changes the function {name}, which no production file calls: {path}" if name else None


def show_path(text):
    return "".join(c if " " <= c <= "~" else "?" for c in text)[:200]


def judge(args):
    for sha in (args.base, args.head):
        git(args.repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
    raw = git(args.repo, "diff", "--raw", "-z", "--no-renames", args.base, args.head)
    fields = raw.decode("utf-8", "surrogateescape").split("\0")[:-1]
    # `:<old mode> <new mode> <old blob> <new blob> <status>`, then the path.
    files = [(*meta[1:].split(" ")[:2], meta.split(" ")[4], path) for meta, path in zip(fields[::2], fields[1::2])]
    if not files:
        print("reject the PR changes nothing")
        return 1
    commit = reverted_commit(args.repo, args.base, args.head, args.range)
    if commit:
        print(f"pass revert {commit}")
        return 0
    found = []
    proof = loads.Loads(
        lambda text, line, paths: files_naming(args.repo, args.base, text, line, paths),
        lambda path: "\n".join(lines_at(args.repo, args.base, path)),
        lambda: git(args.repo, "ls-tree", "-r", "-z", "--name-only", args.base).decode("utf-8", "surrogateescape").split("\0")[:-1],
        lambda path: TEST_PATH_RE.search(path) or SUPPORT_RE.search(path))
    for old_mode, new_mode, status, path in files:
        old = [] if status == "A" else lines_at(args.repo, args.base, path)
        new = [] if status == "D" else lines_at(args.repo, args.head, path)
        reasons = judge_file(status, path, old, new)
        # A runner skips a harness that lost its exec bit, and a link runs another file.
        if TEST_PATH_RE.search(path) and status not in "AD" and old_mode != new_mode and new_mode != "100755":
            reasons.append(f"changes the file mode of a test: {path}")
        if not GATE_PATH_RE.search(path) and (run_by_hook(args.repo, args.base, path) or named_by_check(args.repo, args.base, path)):
            reasons.insert(0, f"changes a check or gate file: {path}")
        elif reason := test_code(proof, status, path, old, new):
            reasons.append(reason)
        found += reasons
    for reason in found:
        print("reject " + show_path(reason))
    if found:
        return 1
    print("pass")
    return 0


# ---- brief -------------------------------------------------------------------
def clean(line):
    line = ANSI_RE.sub("", str(line)).replace("\t", " ")
    return "".join(c for c in line if c.isprintable())[:LINE_CAP]


def missing(part, run):
    return f"{part} unavailable; read it with: gh run view {run} --repo {REPO} --log-failed"


def read_json(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def job_lines(folder, run):
    data = read_json(os.path.join(folder, f"jobs-{run}.json"))
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return [missing("failed jobs", run)]
    out = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("conclusion") != "failure":
            continue
        steps = [str(s.get("name")) for s in job.get("steps") or []
                 if isinstance(s, dict) and s.get("conclusion") == "failure"]
        out.append(f"failed job: {job.get('name')} (failed steps: {', '.join(steps) or 'none listed'})")
    return out or ["no failed job listed"]


def commit_lines(folder, run, sha, green):
    """The newest commit comes last, because `fit` keeps the end of a block. `green` is None when
    no green run is known."""
    data = read_json(os.path.join(folder, f"compare-{run}.json"))
    commits = data.get("commits") if isinstance(data, dict) else None
    if not isinstance(commits, list):
        path = f"compare/{green}...{sha}" if green else f"commits?sha={sha}"
        return [f"commits since the last green run unavailable; read them with: gh api 'repos/{REPO}/{path}'"]
    out = []
    for row in commits[-COMMIT_CAP:]:
        if isinstance(row, dict):
            message = str((row.get("commit") or {}).get("message") or "")
            out.append(f"{str(row.get('sha'))[:7]} {message.split(chr(10), 1)[0]}")
    return out


def log_lines(folder, run):
    """The failed log as one block of lines per job. `gh run view --log-failed` writes
    `<job>TAB<step>TAB<text>` lines."""
    try:
        with open(os.path.join(folder, f"log-{run}.txt"), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        text = ""
    if not text.strip():
        return [[missing("failed log", run)]]
    jobs = {}
    for line in text.split("\n"):
        if line.strip():
            job, tab, rest = line.partition("\t")
            jobs.setdefault(job if tab else "log", []).append(rest if tab else line)
    blocks = [[f"--- log of {job}, last {LOG_LINES} lines ---", *lines[-LOG_LINES:]]
              for job, lines in list(jobs.items())[:LOG_JOBS]]
    if (more := len(jobs) - LOG_JOBS) > 0:
        blocks.append([missing(f"--- log of {more} more failed job{'s' * (more > 1)}", run)])
    return blocks


def size(lines):
    return sum(len(line) + 1 for line in lines)


def fit(blocks, budget):
    """Cut each block to a fair share of the budget: a short one leaves its rest to the longer
    ones. The first line stays, and so does the end, because a log ends with the error."""
    out = [[] for _ in blocks]
    order = sorted(range(len(blocks)), key=lambda i: size(blocks[i]))
    for done, i in enumerate(order):
        share = budget // (len(blocks) - done)
        block = blocks[i]
        if size(block) > share:
            room = share - size(block[:1]) - size([CUT])
            tail = []
            for line in reversed(block[1:]):
                room -= len(line) + 1
                if room < 0:
                    break
                tail.append(line)
            block = [*block[:1], CUT, *reversed(tail)]
        out[i] = block
        budget = max(0, budget - size(block))
    return out


def safe_lines(block, nonce):
    """The cleaned lines, without one that could pass for a marker."""
    out = []
    for raw in block:
        line = clean(raw)
        if nonce in line or "UNTRUSTED" in line:
            continue
        out.append(line)
    return out


def names_a_run(row):
    """True when a red row holds a usable run number and commit."""
    run = str(row.get("run_id")) if isinstance(row, dict) else ""
    return run.isascii() and run.isdigit() and SHA_RE.fullmatch(str(row.get("sha"))) is not None


def brief(args):
    rows = read_json(args.red)
    if not isinstance(rows, list):
        print(f"master_red_fix: cannot read the red runs in {args.red}", file=sys.stderr)
        return BRIEF_ERROR_EXIT
    good = [row for row in rows if names_a_run(row)]
    lost = len(rows) - len(good)
    if lost:
        print(f"master_red_fix: {lost} of {len(rows)} red runs in {args.red} lack a usable run number or commit",
              file=sys.stderr)
        if not good:
            return BRIEF_ERROR_EXIT
    nonce = args.nonce
    runs = []
    print("Red workflows on master:")
    if lost:
        print(f"- {lost} more could not be read; list them with: gh run list --repo {REPO} --branch master --status failure")
    for row in good:
        run, sha, green = str(row.get("run_id")), str(row.get("sha")), str(row.get("green_sha"))
        attempt = row.get("attempt")
        attempt = attempt if isinstance(attempt, int) else "?"
        green = green if SHA_RE.fullmatch(green) else None
        print(f"- {clean(row.get('name'))}: run {run}, attempt {attempt}, red at {sha}, last green {green or 'unknown'}, "
              f"https://github.com/{REPO}/actions/runs/{run}")
        runs.append([[f"== run {run} ==", *job_lines(args.dir, run)],
                     ["commits since the last green run, newest last:", *commit_lines(args.dir, run, sha, green)],
                     *log_lines(args.dir, run)])
    print(f"<<<BEGIN UNTRUSTED {nonce}>>>")
    runs = [[safe_lines(block, nonce) for block in blocks] for blocks in runs]
    # The job and commit lists of all runs come out of the cap first, then the logs share the rest.
    lists = fit([block for blocks in runs for block in blocks[:2]], FENCE_CAP // 2)
    logs = fit([block for blocks in runs for block in blocks[2:]], FENCE_CAP - sum(map(size, lists)))
    for blocks in runs:
        for part in lists[:2] + logs[:len(blocks) - 2]:
            for line in part:
                print(line)
        del lists[:2], logs[:len(blocks) - 2]
    print(f"<<<END UNTRUSTED {nonce}>>>")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("brief")
    one.add_argument("--nonce", required=True)
    one.add_argument("--red", required=True)
    one.add_argument("--dir", required=True)
    two = sub.add_parser("judge")
    two.add_argument("--repo", required=True)
    two.add_argument("--base", required=True)
    two.add_argument("--head", required=True)
    two.add_argument("--range", action="append", default=[])
    args = parser.parse_args()
    if args.command == "brief":
        return brief(args)
    try:
        return judge(args)
    except GitError as error:
        print(f"master_red_fix: {error}", file=sys.stderr)
        return GIT_ERROR_EXIT


if __name__ == "__main__":
    sys.exit(main())
