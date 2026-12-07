"""Phase 5.5: decide what happens to one tagged unplanned-scope fidelity finding.

The fidelity reviewer tags every check-3 (Scope creep) finding `[unplanned-scope]`. This
module maps a tagged finding to `keep`, `remove` or `hold`:

- `hold`: a cited path is both flagged by `bin/lib/deleted-guards` and listed in the plan's
  `## Must preserve`.
- `remove`: every commit that touched every cited path carries a subject the harness itself
  writes, so the code is post-plan's own and the fixer may delete it.
- `keep`: everything else, including every ambiguous case. A kept finding never reaches the
  fixer.

A failing test is no input here. It already holds through meta-check hold 16 and Phase 7 CI.

This module imports `fidelity` only inside functions, so loading it stays free of cycles.
"""
from __future__ import annotations

import argparse
import html
import re
import subprocess
import sys
import unicodedata
from typing import Iterable, Mapping, Optional, Sequence
from urllib.parse import unquote

from . import removed_guards

UNPLANNED_TAG = "[unplanned-scope]"
VR_BASELINE_SUBJECT = "test: update visual regression baselines [auto]"
KEPT_BEGIN = "<!-- kept-unplanned:begin -->"
KEPT_END = "<!-- kept-unplanned:end -->"
_KEPT_VETO = ("Phase 5.5 kept these changes. No plan phase covers them, and they were not "
              "authored by a post-plan fix commit. Veto any of them before merging.")

_TAGGED_RE = re.compile(
    r"^\s*(?:[-*]|\d+[.)])\s+\[(?:BLOCKING|NOTE)\]\s+(?:\[[^\[\]\s][^\[\]]*\]\s+)*\[unplanned-scope\](?=\s|$)"
)
_MP_HEADING_RE = re.compile(r"^## Must preserve\s*$")
_INTENDED_HEADING_RE = re.compile(r"^### Intended removals\s*$")
_BACKTICK_RE = re.compile(r"`([^`]+)`")
# re.escape turns a placeholder like {n} into \{n\}. A subject constant's \{name\} span
# becomes a wildcard below, so its formatted commit subject still matches.
_ESCAPED_PLACEHOLDER_RE = re.compile(r"\\\{\w+\\\}")


def is_unplanned_scope(item_text: str) -> bool:
    """True only when the item's first line carries the tag among the bracketed tags after its severity marker."""
    lines = item_text.splitlines()
    return bool(lines) and _TAGGED_RE.match(lines[0]) is not None


def machine_subject_patterns() -> list[re.Pattern[str]]:
    """One compiled pattern per subject the harness writes, built from its own constants."""
    from . import adr_draft, cifix, conformance_fix, fidelity, prosefix

    subjects = (
        fidelity.REMEDIATION_COMMIT_MSG,
        cifix.CI_FIX_COMMIT_MSG,
        conformance_fix.COMMIT_MSG,
        prosefix.PROSE_FIX_COMMIT_MSG,
        adr_draft.ADR_COMMIT_MSG,
        VR_BASELINE_SUBJECT,
    )
    return [re.compile(_ESCAPED_PLACEHOLDER_RE.sub(".+", re.escape(s))) for s in subjects]


def is_machine_commit(subject: str) -> bool:
    return any(p.fullmatch(subject) for p in machine_subject_patterns())


def cited_paths(item_text: str, changed_paths: Iterable[str]) -> list[str]:
    """The changed paths a finding cites, in `changed_paths` order.

    A path counts when its literal string occurs in the text (`_exact_cited`), or when
    the finding names it by file name, path suffix, `./`, a `b/` diff prefix or an
    absolute path (`_finding_names`). A name that fits two or more changed paths cites
    none of them.
    """
    changed = [p for p in changed_paths if p]
    named, _ = _finding_names(item_text, changed)
    exact = set(_exact_cited(item_text, changed))
    return [path for path in changed if path in exact or path in named]


def _exact_cited(item_text: str, changed_paths: Iterable[str]) -> list[str]:
    """The changed paths whose literal path string occurs in the finding text."""
    return [path for path in changed_paths
            if path and re.search(rf"(?<![\w./-]){re.escape(path)}(?![\w/-])", item_text)]


def must_preserve_paths(plan_text: str) -> set[str]:
    """First backticked token of each `- ` bullet under `## Must preserve`.

    Stops at the next `## ` heading and skips the `### Intended removals` subsection.
    """
    paths: set[str] = set()
    inside = skipping = False
    for line in plan_text.splitlines():
        if not inside:
            inside = _MP_HEADING_RE.match(line) is not None
            continue
        if line.startswith("## "):
            break
        if line.startswith("### "):
            skipping = _INTENDED_HEADING_RE.match(line) is not None
            continue
        if skipping or not line.startswith("- "):
            continue
        token = _BACKTICK_RE.search(line)
        if token:
            paths.add(token.group(1))
    return paths


def classify(
    item_text: str,
    *,
    changed_paths: Iterable[str],
    subjects_by_path: Mapping[str, Sequence[str]],
    must_preserve: Iterable[str],
    removed_guard_paths: Iterable[str],
) -> Optional[str]:
    """`keep`, `remove` or `hold` for a tagged finding, None for an untagged one.

    Only a literal full-path cite (`_exact_cited`) can make a finding removable. When
    every literally cited path is machine-only but a path named by file name, `./`, `b/`
    or absolute form has a user commit, or a name fits two changed paths, the finding is
    held: the fixer must not revert on a guess, and the arming downgrade must not open.
    A wide or ambiguous name of a removed `## Must preserve` path also holds.
    """
    if not is_unplanned_scope(item_text):
        return None
    changed = list(changed_paths)
    exact = _exact_cited(item_text, changed)
    _, ambiguous = _finding_names(item_text, changed)
    paths = cited_paths(item_text, changed)
    preserved, removed = set(must_preserve), set(removed_guard_paths)
    if any(path in removed and path in preserved for path in (*paths, *ambiguous)):
        return "hold"

    def machine_only(group):
        return all(_only_machine_commits(subjects_by_path.get(path, ())) for path in group)

    if exact and machine_only(exact):
        return "remove" if not ambiguous and machine_only(paths) else "hold"
    return "keep"


def _only_machine_commits(subjects: Sequence[str]) -> bool:
    return bool(subjects) and all(is_machine_commit(subject) for subject in subjects)


_MAX_INHERIT_DEPTH = 3


def commit_subjects_for(worktree: str, base_sha: str,
                        paths: Iterable[str]) -> dict[str, list[str]]:
    """Commit subjects on `base_sha..HEAD` per path. A failed lookup maps that path to [].

    A path added by a commit that also deleted another path gets the deleted path's earlier
    subjects too. A rename with a full rewrite reads as add plus delete, and `--follow` does
    not cross it (backlog#1789).
    """
    return {path: _subjects_with_inherited(worktree, base_sha, path) for path in paths}


def _subjects_with_inherited(worktree: str, base_sha: str, path: str) -> list[str]:
    own = _subjects_for(worktree, base_sha, path)
    inherited = _inherited_subjects(worktree, base_sha, path, "HEAD", _MAX_INHERIT_DEPTH, {path})
    if inherited is None:
        return []  # unresolved fold reads as keep
    return own + [s for s in inherited if s not in own]


def _inherited_subjects(worktree: str, base_sha: str, path: str, head: str, depth: int,
                        seen: set[str]) -> Optional[list[str]]:
    """Subjects of each path deleted by a `base_sha..head` commit that adds `path`, recursively.

    None when a git call fails or the chain needs more than `depth` hops.
    """
    adders = _git_out(worktree, "log", "--no-merges", "--no-renames", "--diff-filter=A",
                      "--format=%H", f"{base_sha}..{head}", "--", path)
    if adders is None:
        return None
    found: list[str] = []
    for sha in adders.split():
        deleted = _git_out(worktree, "diff-tree", "-r", "-z", "--no-commit-id", "--no-renames",
                           "--name-only", "--diff-filter=D", sha)
        if deleted is None:
            return None
        for old in [p for p in deleted.split("\0") if p]:
            if old in seen:
                continue
            if depth <= 0:
                return None
            seen.add(old)
            parent = f"{sha}^"
            subjects = _git_out(worktree, "log", "--follow", "--no-merges", "--format=%s",
                                f"{base_sha}..{parent}", "--", old)
            deeper = _inherited_subjects(worktree, base_sha, old, parent, depth - 1, seen)
            if subjects is None or deeper is None:
                return None
            found += subjects.splitlines() + deeper
    return found


def _subjects_for(worktree: str, base_sha: str, path: str) -> list[str]:
    out = _git_out(worktree, "log", "--follow", "--no-merges", "--format=%s",
                   f"{base_sha}..HEAD", "--", path)
    return out.splitlines() if out is not None else []


def _git_out(worktree: str, *args: str) -> Optional[str]:
    """Stdout of `git -C worktree <args>`, or None on any failure."""
    cmd = ["git", "-C", worktree, *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def context_for(worktree: str, base_sha: str, plan_text: str, changed_paths: Iterable[str],
                removed_guard_rows: Iterable[Sequence[str]]) -> dict:
    """The keyword inputs `classify` takes. A removed-guard row's path is its second field."""
    changed = list(changed_paths)
    return {
        "changed_paths": changed,
        "subjects_by_path": commit_subjects_for(worktree, base_sha, changed),
        "must_preserve": must_preserve_paths(plan_text),
        "removed_guard_paths": {row[1] for row in removed_guard_rows},
    }


def partition(items: Iterable[dict], ctx: Optional[dict]) -> tuple[list, list, list]:
    """(work, kept, held). Only a hold-12 item can leave `work`.

    With a ctx, `classify` picks the branch, and a `remove` verdict sends the item to the
    fixer. With no ctx (detector failure, timeout, unreadable input), every tagged hold-12
    item is held: the classifier could not clear it, so the fixer must not delete its code.
    """
    work: list = []
    kept: list = []
    held: list = []
    for item in items:
        branch = None
        if item["hold"] == "12" and ctx is not None:
            branch = classify(item["text"], **ctx)
        elif item["hold"] == "12" and is_unplanned_scope(item["text"]):
            branch = "hold"   # no ctx: the classifier could not clear it
        {"keep": kept, "hold": held}.get(branch, work).append(item)
    return work, kept, held


_TAG_RE = re.compile(r"\[([^\[\]\s][^\[\]]*)\]")
_SEVERITY_TAGS = {"BLOCKING", "NOTE"}


def _same_change_key(item_text: str, changed_paths: Iterable[str]) -> Optional[tuple]:
    """(tags, cited paths) for a finding, or None when it cites no changed path.

    Severity is left out because a re-review may move a finding from BLOCKING to NOTE.
    """
    paths = _exact_cited(item_text, changed_paths)
    if not paths:
        return None
    lines = item_text.splitlines()
    first = lines[0] if lines else ""
    tagged = _TAGGED_RE.match(first)
    tags = _TAG_RE.findall(first[:tagged.end()]) if tagged else []
    return (frozenset(t for t in tags if t not in _SEVERITY_TAGS), frozenset(paths))


def merge_kept(kept_all: list, new_items: Iterable[dict], changed_paths: Iterable[str]) -> None:
    """Add this round's kept items to `kept_all` in place.

    A new item with the same tags and cited paths as an item from an earlier round replaces
    it, so the newest wording is the one declared. That matters because `downgrade_applies`
    looks for the current round's titles in the PR body. Items from the same round never
    replace each other, and an item that cites no changed path is only skipped as an exact
    copy, so two distinct findings are never folded together by accident.
    """
    changed = tuple(changed_paths)
    earlier = len(kept_all)
    replaced: set[int] = set()
    for item in new_items:
        if item in kept_all:
            continue
        key = _same_change_key(item["text"], changed)
        match = None
        if key is not None:
            match = next((i for i in range(earlier) if i not in replaced
                          and _same_change_key(kept_all[i]["text"], changed) == key), None)
        if match is None:
            kept_all.append(item)
        else:
            kept_all[match] = item
            replaced.add(match)


def title_of(item_text: str) -> str:
    """The first line minus bullet, severity marker and tag, cut before `. Next action`."""
    lines = item_text.splitlines()
    first = lines[0] if lines else ""
    tagged = _TAGGED_RE.match(first)
    title = first[tagged.end():] if tagged else first
    return title.split(". Next action", 1)[0].strip()


_LEAD_TAGS_RE = re.compile(r"^(?:\[[^\[\]\s][^\[\]]*\]\s+)+")
_BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+")


def title_key(text: str) -> str:
    """The part of a finding title that stays put across re-reviews.

    The reviewer rewords the explanation after the first `: ` on every run, and it may
    add or drop a bracketed tag such as `[MERGE-RULE]`. The key drops leading tags and
    keeps the words before the first `: `, so the same finding matches its declared line.
    A title with no `: ` stops at its first sentence end (`. ` or a final `.`), because
    the reviewer also rewords the sentences after it (PRs 4202 and 4213).
    """
    title = title_of(text) if is_unplanned_scope(text) else _BULLET_RE.sub("", text.splitlines()[0] if text else "")
    title = _LEAD_TAGS_RE.sub("", title.strip())
    title = title.split(": ", 1)[0].split(". Next action", 1)[0]
    return title.split(". ", 1)[0].strip().rstrip(".").strip()


def _listed_keys(span: str) -> set:
    """The title key of each bullet line in a PR-body kept block."""
    return {title_key(ln) for ln in span.splitlines() if _BULLET_RE.match(ln)}


def _listed(text: str, span: str) -> bool:
    """True when the finding's title, or its stable key, is listed in `span`."""
    title = title_of(text).strip()
    if len(title) >= MIN_TITLE_LEN and title in span:
        return True
    key = title_key(text)
    return len(key) >= MIN_TITLE_LEN and key in _listed_keys(span)


def render_kept_block(kept: Sequence[dict], ctx: Optional[dict]) -> str:
    """The PR-body declaration, or "" when nothing was kept."""
    if not kept:
        return ""
    changed = (ctx or {}).get("changed_paths", ())
    lines = [KEPT_BEGIN, "## Kept unplanned changes", _KEPT_VETO]
    for item in kept:
        paths = _exact_cited(item["text"], changed)
        cited = ", ".join(f"`{path}`" for path in paths) or "no path cited"
        lines.append(f"- {title_of(item['text'])} ({cited})")
    lines.append(KEPT_END)
    return "\n".join(lines)


def upsert_kept_block(body: str, block: str) -> str:
    return removed_guards.upsert_marked_block(body, block, KEPT_BEGIN, KEPT_END)


def downgrade_applies(verdict_path: str, ctx: Optional[dict], body_text: str,
                      payload: Optional[dict] = None) -> bool:
    """True when a NOT READY verdict's blockers are all kept and owner-backed.

    Each blocker is declared in the PR body's kept block and backed by a quoted owner
    phrase found in a captured owner request turn.
    """
    from . import fidelity

    body = body_text or ""
    begin, end = body.find(KEPT_BEGIN), body.find(KEPT_END)
    declared = body[begin:end] if begin != -1 and end >= begin else ""
    if ctx is None or not declared:
        return False
    if fidelity.parse_verdict(verdict_path) != "NOT READY":
        return False
    texts = fidelity.blocking_finding_texts(verdict_path)
    if not texts or len(fidelity.verdict_items(verdict_path)["blocking"]) != len(texts):
        return False   # an unmarked bullet also blocks, and it can never be classified
    kept = [t for t in texts if is_unplanned_scope(t)]
    if len(kept) != len(texts):
        return False   # a bug in kept code is its own blocking finding and blocks
    return all(classify(t, **ctx) == "keep"
               and _listed(t, declared) and owner_evidence_ok(t, payload)
               for t in kept)


# The reviewer copies the owner's words onto a kept-scope finding: owner: "<12+ chars>".
# Straight double quotes only; curly quotes, backticks, or `owner said` never match, so
# a malformed citation reads as no evidence and the verdict stays NOT READY.
OWNER_QUOTE_RE = re.compile(r'\bowner:\s*"([^"\n]{12,400})"')


def owner_quote(text: str) -> Optional[str]:
    m = OWNER_QUOTE_RE.search(text or "")
    return m.group(1) if m else None


def _norm_words(s: str) -> str:
    return " ".join(s.split()).casefold()


MIN_TITLE_LEN = 12


_PATH_TOKEN_RE = re.compile(r"[\w.@+~/-]+")
_FINDING_SPAN_RE = re.compile(r"`([^`\n]+?)(?::\d[\d ,:–-]*)?`")


def _path_parts(path: str) -> tuple:
    return tuple(c for c in path.split("/") if c)


# Finding text and changed paths fold to one form before the path-side search, so a
# decoration, a case change, an entity, a %-escape, an invisible format character or a
# typographic dash cannot hide a changed file's name (backlog#2107).
_DASH_FOLD = str.maketrans({c: "-" for c in "‐‑‒–—―−﹘﹣－"})
_PATH_CHAR_RE = re.compile(r"[\w.@+~/-]")
_WORD_ONLY_RE = re.compile(r"[^\W\d_]+")
_WORD_DECOR = frozenset("`_*~@+#/")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", unquote(html.unescape(text)))
    text = "".join(c for c in text if c != "\\" and unicodedata.category(c) != "Cf")
    return text.translate(_DASH_FOLD).casefold()


def _needles(path: str) -> list:
    """(needle, is_full_path, is_stem) triples: each path suffix down to the file name,
    plus the stem, which is the file name without its last extension."""
    parts = [c for c in _fold(path).split("/") if c]
    out = [("/".join(parts[i:]), i == 0, False) for i in range(len(parts))]
    base = parts[-1]
    stem = base.rsplit(".", 1)[0] if "." in base.strip(".") else ""
    if stem and stem != base:
        out.append((stem, False, True))
    return out


def _exact_edges(left: str, right: str, after: str) -> bool:
    """True when nothing path-like touches the needle, so the finding cites the path itself."""
    return not _PATH_CHAR_RE.match(left) and (
        not _PATH_CHAR_RE.match(right) or (right == "." and not after.isalnum()))


def _occurrences(folded: str, path: str):
    """(start, end, exact) for each place `folded` names `path`. A `.` followed by a
    letter or digit continues the name, so `x.yml.bak` and `x.yaml` name other files. A
    letter-only needle (`run`, `readme`) counts only beside a markup or path character,
    so a prose word names nothing. A stem beside `/` or `-` is a directory or a piece of
    a longer name, so it does not count."""
    for needle, full, is_stem in _needles(path):
        word = bool(_WORD_ONLY_RE.fullmatch(needle))
        start = folded.find(needle)
        while start != -1:
            end = start + len(needle)
            left = folded[start - 1] if start else ""
            right, after = folded[end:end + 1], folded[end + 1:end + 2]
            other_file = right == "." and after.isalnum()
            joined = is_stem and (left in ("/", "-") or right in ("/", "-"))
            if not left.isalnum() and not right.isalnum() and not (other_file or joined) and (
                    not word or left in _WORD_DECOR or right in _WORD_DECOR):
                yield start, end, full and _exact_edges(left, right, after)
            start = folded.find(needle, start + 1)


def _side_named(text: str, paths: Iterable[str]) -> set:
    """Changed paths whose name appears anywhere in the folded finding text.

    The search runs from each changed path's side, so no tokenizer decides where a name
    ends. An occurrence inside a longer occurrence of another changed path's name
    (`x` in `x.sh`, `foo` in `test-foo`) names only the
    longer one, and an exact full-path citation (`README.md`) names only that path.
    """
    folded = _fold(text)
    occ = [(p, s, e, x) for p in paths for s, e, x in _occurrences(folded, p)]
    return {p for p, s, e, _ in occ
            if not any(q != p and ((s2 <= s and e <= e2 and e2 - s2 > e - s) or (x2 and (s2, e2) == (s, e)))
                       for q, s2, e2, x2 in occ)}


def _finding_names(text: str, changed_paths: Iterable[str]) -> tuple[frozenset, frozenset]:
    """(named, ambiguous): the changed paths a finding names in any form.

    For the finding side only. A token names a changed path when the last components
    of one equal all components of the other: a file name, a path suffix, `./`, a `b/`
    diff prefix or an absolute path. In a relative or elided path (`../x`, `.../x`) the
    part after the last dot-only component counts. A token equal to a changed path
    names only that path. A slash-free token counts when it holds a `.` or fills a whole code span, so
    a prose word such as `run` names nothing.
    On top of the tokens, _side_named searches the folded text from each changed path's side.

    `named` holds each path a token names alone. `ambiguous` holds every candidate of a
    token that fits two or more changed paths.
    """
    parts = {p: _path_parts(p) for p in changed_paths if p and _path_parts(p)}
    tokens = [t.rstrip(".") for t in _PATH_TOKEN_RE.findall(text)]
    tokens = [t for t in tokens if "/" in t or "." in t]
    tokens += [s.strip() for s in _FINDING_SPAN_RE.findall(text)
               if _PATH_TOKEN_RE.fullmatch(s.strip())]
    named: set = set()
    ambiguous: set = set()
    for tok in tokens:
        if tok in parts:
            named.add(tok)
            continue
        tp = _path_parts(tok)
        # `.`, `..` and `...` name no directory, so drop through the last one.
        tp = tp[max((i + 1 for i, c in enumerate(tp) if not c.strip(".")), default=0):]
        hits = [p for p, pp in parts.items()
                if tp and (tp[-len(pp):] == pp or pp[-len(tp):] == tp)]
        if len(hits) > 1:
            ambiguous.update(hits)
            continue
        named.update(hits)
    return frozenset(named), frozenset(ambiguous)


def _finding_cited(text: str, changed_paths: Iterable[str]) -> Optional[frozenset]:
    """The changed paths a finding names in any form, or None when a name is ambiguous.

    A token that fits two or more changed paths returns None, and every caller fails
    closed on None. Matching rules: `_finding_names`.
    """
    changed_paths = list(changed_paths)
    named, ambiguous = _finding_names(text, changed_paths)
    if ambiguous:
        return None
    parts = {p: _path_parts(p) for p in changed_paths if p and _path_parts(p)}
    return frozenset(named | _side_named(text, parts))


def owner_evidence_ok(text: str, payload: Optional[dict]) -> bool:
    """True only when the finding's owner quote occurs in one verified owner turn."""
    quote = owner_quote(text)
    if quote is None or not isinstance(payload, dict):
        return False
    turns = payload.get("turns")
    if not isinstance(turns, list):
        return False
    needle = _norm_words(quote)
    return any(isinstance(t, dict) and isinstance(t.get("text"), str)
               and needle in _norm_words(t["text"]) for t in turns)


def owner_scope_word(verdict_path: str) -> str:
    """The posted word once every blocker qualified: notes keep WITH NOTES."""
    from . import fidelity
    return "READY WITH NOTES" if fidelity.verdict_items(verdict_path)["notes"] else "READY"


class _ReadFailed(Exception):
    """A git call or the removed-guards detector could not answer."""


def _git_output(worktree: str, *args: str) -> str:
    cmd = ["git", "-C", worktree, *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise _ReadFailed(f"git {args[0]}: {e}") from e
    if proc.returncode != 0:
        raise _ReadFailed(f"git {args[0]}: {proc.stderr.strip()}")
    return proc.stdout


def _cli_context(args: argparse.Namespace, plan_text: str) -> dict:
    span = f"{args.base}...HEAD"
    changed = _git_output(args.worktree, "diff", "--name-only", span).splitlines()
    diff_text = _git_output(args.worktree, "diff", span)
    ok, rows = removed_guards.run_detector(args.worktree, diff_text, args.plan)
    if not ok:
        raise _ReadFailed("bin/lib/deleted-guards failed")
    return context_for(args.worktree, args.base, plan_text, changed, rows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Skill-engine entry point. 0 ok, 2 usage or unreadable file, 3 git or detector failure."""
    from . import fidelity

    parser = argparse.ArgumentParser(prog="harness.unplanned_scope")
    parser.add_argument("--verdict", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--render-block", action="store_true")
    args = parser.parse_args(argv)

    try:
        with open(args.plan, encoding="utf-8") as fh:
            plan_text = fh.read()
        with open(args.verdict, encoding="utf-8"):
            pass
    except (OSError, ValueError) as e:
        print(f"unplanned_scope: cannot read input: {e}", file=sys.stderr)
        return 2
    try:
        ctx = _cli_context(args, plan_text)
    except _ReadFailed as e:
        print(f"unplanned_scope: {e}", file=sys.stderr)
        return 3

    texts = (fidelity.marked_finding_texts(args.verdict, "BLOCKING")
             + fidelity.marked_finding_texts(args.verdict, "NOTE"))
    tagged = [text for text in texts if is_unplanned_scope(text)]
    if args.render_block:
        kept = [{"hold": "12", "text": t} for t in tagged if classify(t, **ctx) == "keep"]
        block = render_kept_block(kept, ctx)
        if block:
            print(block)
        return 0
    for text in tagged:
        paths = ",".join(cited_paths(text, ctx["changed_paths"]))
        print(f"{classify(text, **ctx).upper()}\t{title_of(text)}\t{paths}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
