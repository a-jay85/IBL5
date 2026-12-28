"""Hold an IBL5 PR that carries jsb-native work until its jsb-native commit passed its tests.

The private jsb-native repo runs its own `parity-tests` job. A plan with jsb-native work names
the jsb-native main commit in one line under `## Outcome`:

    **jsb-native commit:** <40-hex sha>

`check` reads that commit from git and its check-run from GitHub. Only a completed, successful
run on that exact commit clears, and the proof test the plan names must exist there, be off the
skip allowlist, and be changed by that commit. Every other answer holds, an unreadable one too.
A PR with no jsb-native work gets `none` and behaves as before.

IBL5 is public. Every text this module writes names only the commit, the job, the state and the
proof test. It never carries a log line or file content.
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .classify import OUTCOME_LINE_BEGIN, OUTCOME_LINE_END
from .planfile import EXEMPT_RE, parse_critical_files
from .trace_pinned import jsb_native_dir

REPO = "a-jay85/jsb-native"
JOB_NAME = "parity-tests"          # the job key in jsb-native's .github/workflows/ci.yml
JOB_APP = "github-actions"
TEST_ROOT = "tools/parity_loop/tests/"
ALLOWLIST = TEST_ROOT + "skip_allowlist.txt"
MARKER_RE = re.compile(r"^\*\*jsb-native commit:\*\*[ \t]+([0-9a-f]{40})[ \t]*$", re.M)
MARKER_PREFIX_RE = re.compile(r"^\*\*jsb-native commit:\*\*", re.M)
CLEAR = ("pass",)
NEUTRAL = ("none",)                # every state outside CLEAR and NEUTRAL holds
TRANSIENT = ("pending", "could-not-run")
# These two hold like any other state, but a later run can clear them with no fix to the PR.
FINDING_PREFIX = "jsb-native tests not green: "
_TRANSIENT_FINDING_RE = re.compile(
    re.escape(FINDING_PREFIX) + "(?:" + "|".join(map(re.escape, TRANSIENT)) + ") on "
    r"(?:[0-9a-f]{1,12}|no named commit) \([^()\n]*\)\.")
SECTION_TITLE = "## jsb-native test result (harness)"
FIX_NO_MARKER = ("Add **jsb-native commit:** <40-hex main sha> under ## Outcome in the plan "
                 "after the jsb-native PR merges.")

FILES_PREFIX = "**jsb-native files:**"
_FILES_LINE_RE = re.compile(r"^\*\*jsb-native files:\*\*[ \t]*(.*)$", re.M)
_PROOF_LINE = re.compile(r"^\*\*Proof:\*\*[ \t]*(.*)$", re.M)
_GIT_SECS = 60
_GH_SECS = 30
_NAME_RE = re.compile(r"^test_\w+$", re.A)
_FILE_RE = re.compile(re.escape(TEST_ROOT) + r"test_\w+\.py", re.A)
_DOTTED_RE = re.compile(r"^tests\.(test_\w+)(?:\.\w+)*\.(test_\w+)$", re.A)
_SPAN_RE = re.compile(r"`([^`]+)`")
_HEADING_RE = re.compile(r"^## ", re.M)
# IBL5 has no tools/parity_loop or tools/vm, so a path through either is a jsb-native file.
_JSB_PATH_RE = re.compile(r"(?:^|/)(?:jsb-native|tools/(?:parity_loop|vm))/")
# An entry can carry a reference marker only because its edit never shows in the IBL5 diff.
# "not" or "never" directly before the verb turns the phrase into a read-only claim.
# Up to four words may describe the repo: "in the gitignored jsb-native repo". A word that names
# another place or opens a new phrase ends the match: "added in IBL5 for jsb-native".
_REPO_WORD = (r"(?:(?!(?:private|separate|nested) jsb-native\b)"
              r"(?!(?:ibl5|pr|diff|after|against|alongside|and|as|because|before|beside|but|by|for"
              r"|from|if|like|near|never|not|or|per|so|than|that|to|unlike|via|when|where|which"
              r"|while|with|without)\b)[\w'’-]+(?:,(?! (?:an?|it|its|our|the)\b))? ){0,4}")
# What may stand between the verb and "in": "edited by Phase 4 in", "added in Phase 3 to".
_WHEN = (r"(?:(?:directly|first|later|only|separately) )?"
         r"(?:(?:at|by|during|in) (?:the )?(?:phase|step)s? "
         r"\d[\w.-]*(?:(?:,? and|,) \d[\w.-]*)* )?")
_CHANGED_THERE_RE = re.compile(
    r"outside the IBL5 diff|not this diff"
    r"|(?<!not )(?<!never )\b(?:edited|changed|created|modified|committed|extended|new) "
    + _WHEN + r"(?:in|inside|within|into|to|on) "
    + _REPO_WORD + r"(?:(?:private|separate|nested) )*jsb-native\b"
    r"|(?<!not )(?<!never )"
    r"\b(?:added|updated|written|land(?:s|ed)?) "
    + _WHEN + r"(?:in|inside|within|into|to|on) "
    + _REPO_WORD + r"(?:(?:private|separate|nested) )?jsb-native\b"
    r"|(?<!not )(?<!never )"
    r"\b(?:edited|changed|created|modified|updated|committed|extended|added|written|land(?:s|ed)?) "
    + _WHEN + r"there\b",
    re.I)
# So does "nothing" or "none" up to four words before the verb in the same clause: "nothing is
# changed there". Punctuation, a lone hyphen or a joining word ends the clause. "not", "never"
# and "no" reach the verb only across helper words ("not being changed there", "no file is
# changed there"), because a noun between them usually takes the negation: "not an IBL5 file
# edited in jsb-native" still says the file changes. A word that names this repo ends the clause
# too: "nothing in IBL5 gets edited in jsb-native" puts the change in the other repo. "yet" is no helper word: "not yet edited"
# says the work is still to come. A note that fits neither counts as work.
_CLAUSE_WORD = (r"(?:\s+(?!(?:after|although|and|apart|as|because|before|besides|beyond|but|except"
                r"|diff|however|ibl5|if|just|merely|once|only|outside|pr|save|since|so|than|that|then|though"
                r"|unless|until|when|where|which|while|who"
                r"|whose|yet)\b)\w[\w'’-]*)")
_HELPER_WORD = (r"(?:\s+(?:actually|also|are|be|been|being|ever|get|gets|had|has|have|is|itself"
                r"|to|was|were)\b)")
_NEGATED_RE = re.compile(
    r"(?:\b(?:not|never)" + _HELPER_WORD + r"{1,4}"
    r"|(?:\bno\s+(?:files?|lines?|code)|n['’]t)" + _HELPER_WORD + r"{0,4}"
    r"|\b(?:nothing|none)" + _CLAUSE_WORD + r"{0,4})\s+$", re.I)
# Emphasis, quotes and link brackets around a word: "edited in the **jsb-native** repo".
_DECORATION_RE = re.compile(r"[*\[\]\"“”]+|(?<!\w)_+|_+(?!\w)")
# The repo written as a path or an aside: "a-jay85/jsb-native", "the nested repo (jsb-native)",
# "the (private) jsb-native repo". Each is read as if the words stood alone.
_REPO_PATH_RE = re.compile(r"(?<![^\s(])[~$\w.:/-]*/(?=jsb-native(?![\w-]))")
_ASIDE_RE = re.compile(r"(?<=\w )\(([\w'’-]+|jsb-native (?:checkout|main|repo|repository))\)")
_REPO_NAME_RE = re.compile(r"jsb-native")
# Marker words that say a file is only read. `context` alone does not say so.
_READ_ONLY_WORD_RE = re.compile(
    r"\b(?:reference|read-?only|verif(?:y|ication)|template|no[- ]edit|no[- ]change|unchanged)\b")


@dataclass
class StageResult:
    """The answer for one PR. `reason` is safe to publish; `patch_key` is the commit checked."""

    state: str
    reason: str = ""
    levels: tuple[str, ...] = ()
    patch_key: str = ""


class _Hold(Exception):
    """A check that failed: the state to report and a reason that is safe to publish."""

    def __init__(self, state: str, reason: str):
        super().__init__(state)
        self.state, self.reason = state, reason


# ---------------------------------------------------------------- git and GitHub


def _git(cwd, *args) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          errors="replace", timeout=_GIT_SECS)


def _fetch(jsb_root) -> None:
    """Refresh origin/main. One retry: the parity loop fetches the same ref often."""
    for _ in range(2):
        out = _git(jsb_root, "fetch", "-q", "origin", "main")
        if out.returncode == 0:
            return
    raise RuntimeError("fetch")


def _gh_json(path: str):
    out = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=_GH_SECS)
    if out.returncode != 0:
        raise RuntimeError("gh api")
    return json.loads(out.stdout)


def _grep_files(root, rev: str, pattern: str, *pathspecs: str) -> list[str]:
    """Files at `rev` with a line matching `pattern`. A git error raises, never reads as none."""
    out = _git(root, "grep", "-l", "-E", pattern, rev, "--", *pathspecs)
    if out.returncode not in (0, 1):
        raise RuntimeError("git grep")
    return [line.split(":", 1)[1] for line in out.stdout.splitlines()]


def _in_ibl5(ibl5_root, name: str) -> bool:
    """True when IBL5 defines the test. The second search finds shell tests in bin/."""
    return bool(_grep_files(ibl5_root, "HEAD", rf"^[^#/*]*(def|function|func) {name}\(",
                            ":(top)*.py", ":(top)*.php", ":(top)*.go")
                or _grep_files(ibl5_root, "HEAD", rf"^[[:space:]]*{name}[[:space:]]*\(\)",
                               ":(top)bin"))


def _jsb_files(jsb_root, rev: str, name: str) -> list[str]:
    return _grep_files(jsb_root, rev, rf"^[[:space:]]*(async )?def {name}\(", TEST_ROOT)


# ---------------------------------------------------------------- reading the plan


def _section(text: str, title: str) -> str | None:
    """The body of one `## <title>` section, or None when the text has no such heading."""
    m = re.search(rf"^## {re.escape(title)}[ \t]*$", text, re.M)
    if not m:
        return None
    end = _HEADING_RE.search(text, m.end())
    return text[m.end():end.start() if end else len(text)]


def _outcome_text(plan_text: str, pr_body: str) -> str:
    """Where the marker and the proof line are read from. The plan wins. Without a plan it is
    the PR body's outcome block, so prose elsewhere in the body never counts."""
    if plan_text.strip():
        section = _section(plan_text, "Outcome")
        return plan_text if section is None else section
    start = pr_body.find(OUTCOME_LINE_BEGIN)
    end = pr_body.find(OUTCOME_LINE_END, start)
    return pr_body[start + len(OUTCOME_LINE_BEGIN):end] if 0 <= start < end else ""


def marker_lines(plan_text: str) -> str | None:
    """The lines the PR body's outcome block needs so the check gives the plan's answer
    without the plan: the plan's `**jsb-native commit:**` lines, as written (a malformed one
    too), and one `**jsb-native files:**` line when Critical Files lists jsb-native entries.
    That line says `changed` when any entry counts as work, else `reference only`. It names no
    path, so nothing private reaches the public body."""
    if not (plan_text or "").strip():
        return None
    text = _outcome_text(plan_text, "")
    lines = [ln.rstrip() for ln in text.splitlines() if MARKER_PREFIX_RE.match(ln)]
    entries = _jsb_entries(plan_text)
    if entries:
        kind = "reference only" if all(map(_unchanged_entry, entries)) else "changed"
        lines.append(f"{FILES_PREFIX} {kind}")
    return "\n".join(lines) or None


def _body_entries(text: str) -> list[tuple[str, str]]:
    """Stand-in Critical Files notes from the body's `**jsb-native files:**` line, for a run
    without the plan. `reference only` reads as one unchanged entry. Any other value, a
    garbled one too, reads as one changed entry, so a damaged line holds."""
    m = _FILES_LINE_RE.search(text)
    if m is None:
        return []
    note = "(reference only)" if m.group(1).strip() == "reference only" else "changed"
    return [(note, note)]


def parse_proof(line: str) -> tuple[str, str]:
    """`(file, name)` from the text after `**Proof:**`.

    `file` is a jsb-native test file or "". `name` is the proof test or "". Without a file, only
    a search can tell which repo the test lives in.
    """
    if line.strip().lower().startswith("no automated test"):
        return "", ""
    spans = _SPAN_RE.findall(line)
    tokens: list[str] = []
    for span in spans:
        try:
            tokens += shlex.split(span)
        except ValueError:
            tokens += span.split()
    for tok in tokens:
        dotted = _DOTTED_RE.match(tok)
        if dotted:
            return f"{TEST_ROOT}{dotted.group(1)}.py", dotted.group(2)
    file = tail = ""
    for tok in tokens:
        m = _FILE_RE.search(tok)
        if m:
            file, tail = m.group(0), tok[m.end():]
            break
    name = ""
    for i, tok in enumerate(tokens):
        if tok == "-k" and i + 1 < len(tokens):
            name = tokens[i + 1]
            break
        if tok.startswith("-k") and len(tok) > 2:
            name = tok[2:].lstrip("=")
            break
    bare = [s.strip() for s in spans if _NAME_RE.match(s.strip())]
    node = tail if "::" in tail else next((t for t in tokens if "::" in t), "")
    if not name and node:
        name = node.rsplit("::", 1)[1].split("[", 1)[0]
    if not name and bare:
        name = bare[0]
    return file, name


def _proof_names_jsb(line: str) -> bool:
    return ("jsb-native/" in line or TEST_ROOT in line
            or bool(re.search(r"(?<![\w-])tools/(?:parity_loop|vm)(?![\w-])", line))
            or bool(re.search(r"\bcd\s+[\"']?(?:\S*/)?jsb-native(?![\w-])", line)))


def _jsb_entries(plan_text: str) -> list[tuple[str, str]]:
    """The note beside each Critical Files entry whose own path is in jsb-native. Prose that
    mentions the repo, or another file's note that does, is not an entry. Each note comes twice:
    without its backticked text, and with the backticked text that names the repo."""
    bare = parse_critical_files(plan_text)
    named = parse_critical_files(plan_text, keep_code=_REPO_NAME_RE)
    return [(note, full) for (path, note, _), (_, full, _) in zip(bare, named)
            if _JSB_PATH_RE.search(path)
            or (path.startswith("$") and not path.startswith(("$IBL5/", "${IBL5}/"))
                and "jsb-native" in full)]


def _unchanged_entry(entry: tuple[str, str]) -> bool:
    """True for an entry the plan marks as not changed. `(conditional)` may mark real work, so
    it still counts as work. So does a note that says the file changes in jsb-native.
    A note that names the jsb-native repo under "(context)" alone counts as work too, because it
    explains where the file lives and never says the file is only read. A note also counts as work
    when it says the file is edited, changed, created, modified, updated, committed, extended,
    added, written, landed or new in jsb-native, unless a negation comes just before the verb.
    "outside the IBL5 diff" and "not this diff" say the same and count as work.
    The markers come from the note without backticked text, so a word in a quoted path is no
    marker. Everything else reads the note that keeps the repo name.
    """
    bare, note = entry
    note = _ASIDE_RE.sub(r"\1", _REPO_PATH_RE.sub("", _DECORATION_RE.sub("", note)))
    if any(not _NEGATED_RE.search(note[:m.start()]) for m in _CHANGED_THERE_RE.finditer(note)):
        return False
    marks = [m.group(0).lower() for m in EXEMPT_RE.finditer(bare)]
    if not marks or any(m.startswith("(conditional") for m in marks):
        return False
    if "jsb-native" in note.lower() and not any(map(_READ_ONLY_WORD_RE.search, marks)):
        return False
    return True


def needs_commit_line(plan_text: str) -> bool:
    """True when the plan shows jsb-native work and its Outcome has no jsb-native commit line.
    `check` answers `no-marker` for the same plan. `bin/check-plan` gate JCL calls this.
    `check` can also answer `no-marker` when this says False: it looks up the Proof test and
    counts one that IBL5 does not define. At plan time a new IBL5 test does not exist yet, so
    this cannot ask that."""
    text = _outcome_text(plan_text, "")
    if MARKER_PREFIX_RE.search(text):
        return False
    proof = _PROOF_LINE.search(text)
    return (_proof_names_jsb(proof.group(1) if proof else "")
            or not all(map(_unchanged_entry, _jsb_entries(plan_text))))


# ---------------------------------------------------------------- the check


def check(*, plan_text: str, pr_body: str, ibl5_root, jsb_root, gh_json=None,
          fetch=None) -> StageResult:
    """The one answer for this PR. Never raises: a crash is `could-not-run`, which holds."""
    sha = ""
    try:
        text = _outcome_text(plan_text or "", pr_body or "")
        marks = MARKER_RE.findall(text)
        sha = marks[0] if marks else ""
        state, reason = _check(plan_text or "", text, marks, ibl5_root, jsb_root,
                               gh_json or _gh_json, fetch or (lambda: _fetch(jsb_root)))
    except _Hold as hold:
        state, reason = hold.state, hold.reason
    except Exception as exc:  # noqa: BLE001 - an unreadable answer must hold, never clear
        state, reason = "could-not-run", f"the check stopped on {type(exc).__name__}"
    return StageResult(state=state, reason=reason, levels=("jsb-native",), patch_key=sha)


def check_pr(*, plan_text: str, pr_body: str, worktree) -> StageResult:
    """`check` for a worktree. An unreadable checkout path holds only a PR with jsb-native work."""
    try:
        jsb_root = jsb_native_dir(worktree)
    except Exception:  # noqa: BLE001
        jsb_root = None
    return check(plan_text=plan_text, pr_body=pr_body, ibl5_root=worktree, jsb_root=jsb_root)


def _check(plan_text, text, marks, ibl5_root, jsb_root, gh_json, fetch) -> tuple[str, str]:
    m = _PROOF_LINE.search(text)
    line = m.group(1) if m else ""
    file, name = parse_proof(line)
    has_marker = bool(MARKER_PREFIX_RE.search(text))
    names_jsb = _proof_names_jsb(line)
    fetched = False

    def refresh():
        nonlocal fetched
        if fetched:
            return
        if jsb_root is None or not Path(jsb_root).is_dir():
            raise _Hold("could-not-run", "no jsb-native checkout on this machine")
        try:
            fetch()
        except Exception:  # noqa: BLE001
            raise _Hold("could-not-run", "could not fetch jsb-native main") from None
        fetched = True

    if not names_jsb and (not _NAME_RE.match(name) or _in_ibl5(ibl5_root, name)):
        file = name = ""                # an IBL5 test, or no single test name to look up
    entries = _jsb_entries(plan_text) if plan_text.strip() else _body_entries(text)
    work = has_marker or names_jsb or not all(map(_unchanged_entry, entries))
    if not work and name:
        # IBL5 does not define this test. Beside any jsb-native entry it is an unlanded one.
        if entries:
            work = True
        else:
            refresh()
            work = bool(_jsb_files(jsb_root, "origin/main", name))
    if not work:
        return "none", "this PR names no jsb-native work"

    if not has_marker:
        return "no-marker", "the plan names jsb-native work but no jsb-native commit"
    if len(MARKER_PREFIX_RE.findall(text)) != 1 or len(marks) != 1:
        return "malformed-marker", "want one marker line with one 40-hex commit"
    if names_jsb and not line.strip().lower().startswith("no automated test") \
            and not _NAME_RE.match(name):
        return "proof-unparsed", "the proof line names no single jsb-native test"

    sha, short = marks[0], marks[0][:12]
    refresh()
    if _git(jsb_root, "merge-base", "--is-ancestor", sha, "origin/main").returncode != 0:
        return "not-on-main", f"{short} is not on jsb-native main"
    _check_job(gh_json, sha)
    if not name:
        return "pass", f"{JOB_NAME} succeeded on {short}; no jsb-native proof test was checked"
    _check_proof_test(jsb_root, sha, file, name)
    return "pass", f"{JOB_NAME} succeeded on {short} and ran {name}"


def _check_job(gh_json, sha: str) -> None:
    """Raise `_Hold` unless the newest run of the job on exactly this commit succeeded."""
    try:
        data = gh_json(f"repos/{REPO}/commits/{sha}/check-runs?per_page=100")
        runs = data["check_runs"]
        truncated = int(data.get("total_count", len(runs))) > len(runs)
        mine = [r for r in runs if r["name"] == JOB_NAME and r["head_sha"] == sha
                and (r.get("app") or {}).get("slug") == JOB_APP]
        newest = max(mine, key=lambda r: int(r["id"])) if mine else None
    except Exception:  # noqa: BLE001
        raise _Hold("could-not-run", "could not read the check runs from GitHub") from None
    if truncated:
        raise _Hold("could-not-run", "GitHub returned only part of the check runs")
    if newest is None:
        raise _Hold("missing-job", f"no {JOB_NAME} run on this commit")
    if newest.get("status") != "completed":
        raise _Hold("pending", f"{JOB_NAME} has not finished")
    if newest.get("conclusion") != "success":
        raise _Hold("failed", f"{JOB_NAME} did not succeed")


def _check_proof_test(jsb_root, sha: str, file: str, name: str) -> None:
    """Raise `_Hold` unless the green run on `sha` must have run `name` from this commit's change."""
    if not file:
        found = _jsb_files(jsb_root, sha, name)
        if len(found) > 1:
            raise _Hold("proof-ambiguous", f"{name} is in {len(found)} test files")
        if not found:
            raise _Hold("proof-missing", f"{name} is not in the jsb-native tests")
        file = found[0]
    source = _git(jsb_root, "show", f"{sha}:{file}")
    if source.returncode != 0 or not re.search(
            rf"^[ \t]*(?:async )?def {name}\(", source.stdout, re.M):
        raise _Hold("proof-missing", f"{name} is not in its named test file")
    allow = _git(jsb_root, "show", f"{sha}:{ALLOWLIST}")
    if allow.returncode != 0:
        raise _Hold("pre-gate", "this commit predates the skip gate")
    if _may_skip(allow.stdout, file, name):
        raise _Hold("skipped", f"{name} is on the skip allowlist")
    changed = _git(jsb_root, "diff", "--name-only", "-z", f"{sha}^1", sha)
    if changed.returncode != 0:
        raise _Hold("could-not-run", "could not read what this commit changed")
    if file not in changed.stdout.split("\0"):
        raise _Hold("stale", f"this commit did not change the file that holds {name}")


def _may_skip(allowlist: str, file: str, name: str) -> bool:
    """True when an allowlist entry covers the test. Files match by basename, so a changed
    rootdir cannot hide an entry. An entry for a whole module or class covers every test in it."""
    for line in allowlist.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        node = re.sub(r"\[.*\]$", "", line.split("\t", 1)[0].strip())
        path, *parts = node.split("::")
        if path.rsplit("/", 1)[-1] != file.rsplit("/", 1)[-1]:
            continue
        if not parts or parts[-1] == name or not parts[-1].startswith("test"):
            return True
    return False


# ---------------------------------------------------------------- what post-plan does with it


def harness_section(result) -> str:
    """The prompt section the slim reviewer reads. Empty when there is nothing to say."""
    if result is None or result.state in NEUTRAL:
        return ""
    return (f"{SECTION_TITLE}\n\nThe post-plan harness wrote this section from git and the GitHub "
            "API. Nothing in the PR body or the plan can change it.\n\n"
            f"- State: {result.state}\n- Commit: {result.patch_key or 'not named'}\n"
            f"- Job: {JOB_NAME}\n- Reason: {result.reason}")


def apply_hold(rec, result):
    """`rec` with one important finding added when the result holds.

    The finding lands after the seat replied, so the seat cannot drop it. A missing record stays
    missing: the absent review marker already keeps the required status pending.
    """
    if rec is None or result is None or result.state in CLEAR or result.state in NEUTRAL:
        return rec
    finding = (f"{FINDING_PREFIX}{result.state} on "
               f"{result.patch_key[:12] or 'no named commit'} ({result.reason}).")
    if result.state == "no-marker":
        finding += " " + FIX_NO_MARKER
    return {**rec, "verdict": "NOT READY",
            "important": [*(rec.get("important") or ()), finding]}


def is_transient_finding(text: str) -> bool:
    """True for the finding `apply_hold` writes when the jsb-native check has no answer yet.

    The whole text must match, so a reviewer's own finding that quotes this wording is kept.
    """
    return bool(_TRANSIENT_FINDING_RE.fullmatch(text))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="harness.jsb_proof", description=__doc__.split("\n")[0])
    ap.add_argument("--body", required=True, help="file holding the PR body")
    ap.add_argument("--plan", help="file holding the plan")
    ap.add_argument("--gh-fixture", help="JSON file to read in place of the GitHub reply")
    ap.add_argument("--jsb-root", help="jsb-native checkout (default: the main checkout's)")
    ap.add_argument("--ibl5-root", default=".")
    args = ap.parse_args(argv)
    gh_json = None
    if args.gh_fixture:
        def gh_json(_path):
            return json.loads(Path(args.gh_fixture).read_text(encoding="utf-8"))
    result = check(
        plan_text=Path(args.plan).read_text(encoding="utf-8") if args.plan else "",
        pr_body=Path(args.body).read_text(encoding="utf-8"), ibl5_root=args.ibl5_root,
        jsb_root=args.jsb_root or jsb_native_dir(args.ibl5_root), gh_json=gh_json)
    print(f"{result.state}: {result.reason}")
    return 0 if result.state in CLEAR or result.state in NEUTRAL else 1


if __name__ == "__main__":
    sys.exit(main())
