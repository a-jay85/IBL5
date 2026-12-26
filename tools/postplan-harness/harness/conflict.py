"""Conflict inventory, class gate, per-file resolver, abort/restore contract, and verdict."""
from __future__ import annotations

import glob
import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping, Optional, NoReturn

from . import public_cut
from .adaptations import RESOLVER_ADAPTATION_INSTRUCTIONS, parse_justifications
from .secret_scan import SCAN_CONFIG_FILES

# ── Conflict marker pattern (exact: 7-char leader + space or EOL, not >=7) ───
import re as _re
_CONFLICT_MARKER_PAT = _re.compile(
    r"^(<{7}( |$)|={7}$|>{7}( |$)|\|{7}( |$))", _re.MULTILINE
)

# ── Unresolvable class labels ─────────────────────────────────────────────────
UNRESOLVABLE_MIGRATION = "migration file"
UNRESOLVABLE_LOCKFILE  = "lockfile"
UNRESOLVABLE_SCAN_CONFIG = "secret-scan config"
UNRESOLVABLE_STAGES    = "incomplete merge stages (add/add, no base)"
UNRESOLVABLE_EMPTY     = "no unmerged paths reported"

# A base stage plus exactly one side: one side modified, the other deleted.
MODIFY_DELETE_STAGES = (frozenset({1, 2}), frozenset({1, 3}))

# ── Resolution cap ────────────────────────────────────────────────────────────
MAX_RESOLVE_ROUNDS = 3
DECLINE_RETRY_MODEL = "opus"
MAX_DECLINE_RETRIES = 2        # per harness run, shared by the plain and stacked paths
DECLINE_REASON_CAP = 300       # chars of model text carried into the decline reason
DECLINE_CONTEXT_CAP = 20_000   # chars per side of diff context in the retry prompt
STAGE_NAMES = {1: "base", 2: "ours", 3: "theirs"}
HUNK_CONTEXT_LINES = 3            # unchanged lines shown before and after each hunk
HUNK_MAX_COUNT = 20               # more hunks than this -> whole-file fallback
HUNK_ARTIFACT_MAX_BYTES = 16_000  # rendered artifact larger than this -> whole-file fallback
HUNK_STAGE_MAX_BYTES = 5_000_000  # any stage larger than this -> skip merge-file entirely
MERGE_FILE_TIMEOUT_S = 30
_MF_OPEN, _MF_BASE, _MF_SEP, _MF_CLOSE = (
    "<<<<<<< ours", "||||||| base", "=======", ">>>>>>> theirs")
READ_WINDOW_LINES = 500           # largest window the whole-file prompt lets one Read take
TURN_SLACK = 10                   # spare turns for retried Edits and the final reply


def _whole_file_turns(full_path: str, floor: int) -> int:
    """Turn budget for a whole-file resolve: one Edit per conflict block, plus windowed
    Reads of the target and the three stages. Never below `floor`, which also covers a
    missing file or one with no markers."""
    try:
        with open(full_path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return floor
    blocks = sum(1 for l in lines if l == "<<<<<<<" or l.startswith("<<<<<<< "))
    if not blocks:
        return floor
    reads = 4 * -(-len(lines) // READ_WINDOW_LINES)
    return max(floor, blocks + reads + TURN_SLACK)


@dataclass(frozen=True)
class ConflictInventory:
    files: tuple[str, ...] = ()
    unresolvable_reason: Optional[str] = None
    stage_sets: dict[str, frozenset[int]] = field(default_factory=dict)
    lockfiles: tuple[str, ...] = ()  # registered lockfiles set aside for regen (lockfile_regen.py)


@dataclass(frozen=True)
class ConflictResolutionResult:
    success: bool
    reason: str = ""
    resolved_files: tuple[str, ...] = ()
    adaptations: tuple = ()  # tuple of `Justification` records from the resolver
    decline_retries: int = 0  # Opus decline retries this call spent


def parse_unmerged(text: str) -> dict[str, set[int]]:
    """Parse `git ls-files --unmerged` output. Returns {path: {stages}}."""
    result: dict[str, set[int]] = {}
    # `-z` records are `META<TAB>PATH NUL`; newline text (older fixtures) still parses.
    records = text.split("\0") if "\0" in text else text.splitlines()
    for line in records:
        if not line.strip():
            continue
        if "\t" not in line:
            raise ValueError(f"malformed ls-files --unmerged line: {line!r}")
        left, _, path = line.partition("\t")
        parts = left.split()
        if len(parts) < 3:
            raise ValueError(f"malformed ls-files --unmerged line: {line!r}")
        stage = int(parts[2])
        result.setdefault(path, set()).add(stage)
    return result


def _regen_lockfile_ok(path: str, stages: set[int]) -> bool:
    """A registered lockfile both sides modified. Lazy import: lockfile_regen imports
    this module at load time."""
    from .lockfile_regen import regenerable
    return stages == {1, 2, 3} and regenerable(path) is not None


def classify(path: str, stages: set[int], *, regen_lockfiles: bool = False) -> Optional[str]:
    """Return None when resolvable; reason string when not. Checked in fixed order."""
    if path.startswith("ibl5/migrations/") and path.endswith(".sql"):
        return f"{UNRESOLVABLE_MIGRATION}: {path}"
    # The push scan trusts this file at HEAD, and a resolution keeps the person's subject.
    if path in SCAN_CONFIG_FILES:
        return f"{UNRESOLVABLE_SCAN_CONFIG}: {path}"
    if regen_lockfiles and _regen_lockfile_ok(path, stages):
        return None
    if (os.path.basename(path) in {"composer.lock", "package-lock.json"}
            or path.endswith(".lock")):
        return f"{UNRESOLVABLE_LOCKFILE}: {path}"
    if stages != {1, 2, 3} and frozenset(stages) not in MODIFY_DELETE_STAGES:
        return f"{UNRESOLVABLE_STAGES}: {path} (stages {sorted(stages)})"
    return None


def inventory_conflicts(
    run: Callable[..., str], *, regen_lockfiles: bool = False,
) -> ConflictInventory:
    """Build a ConflictInventory from `git ls-files --unmerged`. With `regen_lockfiles`,
    a registered lockfile both sides modified goes to `lockfiles` instead of bailing."""
    text = run("ls-files", "-z", "--unmerged")
    stages = parse_unmerged(text)
    if not stages:
        return ConflictInventory(unresolvable_reason=UNRESOLVABLE_EMPTY)
    lockfiles: list[str] = []
    for path in sorted(stages):
        if regen_lockfiles and _regen_lockfile_ok(path, stages[path]):
            lockfiles.append(path)
            continue
        reason = classify(path, stages[path])
        if reason:
            return ConflictInventory(files=(), unresolvable_reason=reason)
    files = tuple(p for p in sorted(stages) if p not in lockfiles)
    return ConflictInventory(
        files=files,
        unresolvable_reason=None,
        stage_sets={p: frozenset(stages[p]) for p in files},
        lockfiles=tuple(lockfiles),
    )


def extract_stages(
    run: Callable[..., str],
    key: str,
    path: str,
    present: frozenset[int] = frozenset({1, 2, 3}),
    revs: Optional[Mapping[int, str]] = None,
) -> dict[int, Path]:
    """Extract the present merge stages into /tmp files. Returns {stage_int: Path}.
    A modify/delete conflict passes the two stages it has; an absent stage is skipped."""
    stage_dir = Path(f"/tmp/postplan-conflict-stages-{key}")
    result: dict[int, Path] = {}
    for stage, name in STAGE_NAMES.items():
        if stage not in present:
            continue
        subdir = stage_dir / name
        subdir.mkdir(parents=True, exist_ok=True)
        flat = path.replace("/", "__")
        dest = subdir / flat
        spec = f"{revs[stage]}:{path}" if revs else f":{stage}:{path}"
        content = run("show", spec, check=False)
        if not content:
            raise ValueError(
                f"stage {stage} empty for {path!r} — class gate should have prevented this"
            )
        dest.write_text(content)
        result[stage] = dest
    return result


@dataclass(frozen=True)
class HunkContext:
    path: Path        # the artifact file the resolver Reads
    hunk_count: int
    size_bytes: int


def _parse_diff3_hunks(lines: list[str]) -> Optional[list[dict]]:
    """Parse `git merge-file --diff3` output into hunks. None on any out-of-order marker
    or unclosed hunk (a literal marker line in unchanged text lands here)."""
    hunks: list[dict] = []
    state = "text"
    cur: dict = {}
    for idx, line in enumerate(lines):
        if line == _MF_OPEN:
            if state != "text":
                return None
            cur = {"open": idx, "base": [], "ours": [], "theirs": []}
            state = "ours"
        elif line == _MF_BASE:
            if state != "ours":
                return None
            state = "base"
        elif line == _MF_SEP:
            if state != "base":
                return None
            state = "theirs"
        elif line == _MF_CLOSE:
            if state != "theirs":
                return None
            cur["close"] = idx
            hunks.append(cur)
            state = "text"
        elif state in ("ours", "base", "theirs"):
            cur[state].append(line)
    if state != "text":
        return None
    return hunks


def build_hunk_context(
    path: str,
    stage_paths: Mapping[int, Path],
    *,
    context_lines: int = HUNK_CONTEXT_LINES,
    max_hunks: int = HUNK_MAX_COUNT,
    max_bytes: int = HUNK_ARTIFACT_MAX_BYTES,
) -> Optional[HunkContext]:
    """Write a small per-hunk artifact into the stage dir, or return None.

    None means "keep the whole-file prompt": modify/delete, no detected hunks, too many
    hunks, an oversized artifact, a binary-like or oversized stage, or any merge-file
    failure. Never raises. A stale artifact from an earlier build is deleted on decline."""
    artifact = (
        stage_paths[1].parent.parent / "hunks" / (path.replace("/", "__") + ".md")
        if 1 in stage_paths else None
    )

    def decline() -> None:
        if artifact is not None:
            try:
                artifact.unlink(missing_ok=True)
            except OSError:
                pass
        return None

    try:
        if set(stage_paths) != {1, 2, 3}:
            return decline()
        for stage in (1, 2, 3):
            data = stage_paths[stage].read_bytes()
            if len(data) > HUNK_STAGE_MAX_BYTES or b"\x00" in data:
                return decline()
        proc = subprocess.run(
            ["git", "merge-file", "-p", "--diff3",
             "-L", "ours", "-L", "base", "-L", "theirs",
             str(stage_paths[2]), str(stage_paths[1]), str(stage_paths[3])],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, timeout=MERGE_FILE_TIMEOUT_S, check=False,
        )
        if proc.returncode == 0 or proc.returncode > 127:
            return decline()
        lines = proc.stdout.splitlines()
        hunks = _parse_diff3_hunks(lines)
        if hunks is None:
            return decline()
        count = len(hunks)
        if count == 0 or count > max_hunks:
            return decline()
        if proc.returncode < 127 and count != proc.returncode:
            return decline()

        parts = [
            f"# Hunk context for {path}",
            f"{count} conflict hunk(s). Each hunk lists up to {context_lines} unchanged "
            "lines before and after it,",
            "then the base, ours, and theirs text of the conflicting region.",
            "Text outside these hunks merged cleanly and needs no decision.",
            "Line ranges are the approximate position of each conflict block in the "
            "worktree file",
            "when that file still holds conflict markers.",
            "",
        ]
        removed = 0
        for i, hunk in enumerate(hunks, start=1):
            prev_close = hunks[i - 2]["close"] if i > 1 else -1
            next_open = hunks[i]["open"] if i < count else len(lines)
            before = lines[prev_close + 1:hunk["open"]]
            after = lines[hunk["close"] + 1:next_open]
            before = before[-context_lines:] if context_lines > 0 else []
            after = after[:context_lines]
            start = hunk["open"] + 1 - removed
            end = start + len(hunk["ours"]) + len(hunk["theirs"]) + 2
            removed += 1 + len(hunk["base"])
            parts.append(f"## Hunk {i} of {count} (worktree lines ~{start}-{end})")
            parts.append("--- context before")
            parts.extend(before)
            parts.append("--- base (merge base)")
            parts.extend(hunk["base"])
            parts.append("--- ours (stage 2)")
            parts.extend(hunk["ours"])
            parts.append("--- theirs (stage 3)")
            parts.extend(hunk["theirs"])
            parts.append("--- context after")
            parts.extend(after)
            parts.append("")
        encoded = "\n".join(parts).encode("utf-8")
        if len(encoded) > max_bytes:
            return decline()
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(encoded)
        return HunkContext(artifact, count, len(encoded))
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError):
        return decline()


def master_references(run, *, path, master_sha, merge_base) -> tuple[str, ...]:
    """Files master changed since the fork that newly mention `path` verbatim."""
    changed = [p for p in run("diff", "-z", "--name-only", merge_base, master_sha).split("\0")
               if p and p != path]
    if not changed:
        return ()

    def refs(rev):
        out = run("grep", "-l", "-F", "-e", path, rev, "--", *changed, check=False)
        return {line.split(":", 1)[1] for line in out.splitlines() if ":" in line}
    return tuple(sorted(refs(master_sha) - refs(merge_base)))


_ABSENT = "(absent: this side deleted the file)"


def _decline_reason(path: str, reply: str) -> str:
    """`resolver declined: <path>` plus the model's own words before FAILED, capped.
    Lines are joined with a single space and the last DECLINE_REASON_CAP chars are kept;
    runs of spaces inside a line are not collapsed. A literal `tree proof failed` in the
    model text is rewritten to `tree-proof failed`, so the reason never contains the key
    rebase_cause.py classifies on."""
    # Mask the whole reply first: the lines are joined and cut below.
    lines = [l.strip() for l in public_cut.mask(reply).splitlines() if l.strip()]
    said = " ".join(lines if lines == [public_cut.WITHHELD] else lines[:-1])
    said = said.replace("tree proof failed", "tree-proof failed")[-DECLINE_REASON_CAP:]
    return f"resolver declined: {path}" + (f" (model: {said})" if said else "")


# Both master-sync paths (plain and stacked) replay the branch with a rebase onto master,
# so the branch's copy of a conflicted path sits in index stage 3.
SYNC_BRANCH_STAGE = 3


EARLIER_EDITS_NOTE = (
    "An earlier round already edited this file, and those edits are still in it. "
    "Keep each one that is right and fix any that is wrong. Your final RESOLVED reply "
    "must list an ADAPTED-LINE record for every adaptation now in the file, including "
    "ones an earlier round made. Records from earlier replies are discarded."
)


def _file_bytes(full_path: str) -> Optional[bytes]:
    """The file's bytes, or None when it cannot be read as a file."""
    try:
        with open(full_path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def _status_entries(out: str) -> list[tuple[str, str, str]]:
    """(XY, path, source) per entry of `git status --porcelain -z`. `source` is the old
    path of a rename or copy, else "": git prints it as its own record after the new
    path, with no `XY ` prefix."""
    records = iter(out.split("\0"))
    entries = []
    for record in records:
        if not record:
            continue
        xy = record[:2]
        source = next(records, "") if "R" in xy or "C" in xy else ""
        entries.append((xy, record[3:], source))
    return entries


def _status_line(entry: tuple[str, str, str]) -> str:
    """One `_status_entries` item as a readable porcelain line."""
    xy, path, source = entry
    return f"{xy} {source} -> {path}" if source else f"{xy} {path}"


def _nul_paths(out: str) -> list[str]:
    """Paths from NUL-terminated git output (`diff --name-only -z`, `ls-files -z`)."""
    return [p for p in out.split("\0") if p]


def _unmerged_paths(out: str) -> list[str]:
    """Paths `git ls-files -u -z` lists (`<mode> <sha> <stage>\t<path>` records)."""
    return [rec.partition("\t")[2] for rec in out.split("\0") if "\t" in rec]


def _path_digest(full_path: str) -> Optional[str]:
    """sha256 of the file's bytes, or None when it cannot be read as a file."""
    data = _file_bytes(full_path)
    return None if data is None else hashlib.sha256(data).hexdigest()


def _other_path_digests(run, worktree: str, path: str) -> dict[str, Optional[str]]:
    """Digest of every unmerged, dirty, or untracked path except `path`."""
    out_unmerged = run("ls-files", "-u", "-z")
    out_dirty = run("diff", "--name-only", "--no-renames", "-z", "HEAD")
    out_untracked = run("ls-files", "--others", "--exclude-standard", "-z")
    paths = (set(_unmerged_paths(out_unmerged)) | set(_nul_paths(out_dirty))
             | set(_nul_paths(out_untracked)))
    paths.discard(path)
    return {p: _path_digest(os.path.join(worktree, p)) for p in sorted(paths)}


def _other_path_edits(run, worktree: str, path: str,
                      before: Mapping[str, Optional[str]], before_status: str) -> list[str]:
    """Other paths whose bytes or porcelain entry changed since `before` was taken.
    `before_status` is `git status --porcelain -z` output."""
    now = _other_path_digests(run, worktree, path)
    edited = {p for p in now if p not in before}
    edited |= {p for p, d in before.items()
               if _path_digest(os.path.join(worktree, p)) != d}
    before_entries = set(_status_entries(before_status))
    now_entries = _status_entries(run("status", "--porcelain", "-z"))
    changed = {e[1] for e in now_entries if e not in before_entries}
    edited |= changed - {path}
    return sorted(edited)


def _other_edit_reason(path: str, edited: list[str]) -> str:
    shown = ", ".join(edited[:5])
    more = f" (+{len(edited) - 5} more)" if len(edited) > 5 else ""
    return f"resolver edited other paths: {path}: {shown}{more}"


def resolve_one(
    llm,
    run: Callable[..., str],
    *,
    worktree: str,
    key: str,
    path: str,
    stages: frozenset[int] = frozenset({1, 2, 3}),
    branch_stage: int = 2,
    master_sha: str = "origin/master",
    pre_sha: str = "HEAD",
    adaptations: Optional[list] = None,
    model: str = "sonnet",
    extra_context: str = "",
    max_rounds: int = MAX_RESOLVE_ROUNDS,
    stage_revs: Optional[Mapping[int, str]] = None,
) -> tuple[bool, str]:
    """Resolve a single conflicted path. Returns (success, reason).

    `adaptations` is a sink the caller passes to collect `Justification` records from the
    RESOLVED round.

    `stages` is the path's unmerged stage set. `branch_stage` names the stage holding the
    branch's copy: 3 under the harness's rebase sync (`SYNC_BRANCH_STAGE`), 2 only for a caller
    that merges. The missing stage
    of a modify/delete conflict names the side that deleted the file."""
    from .adapters.llm import TOOLED_MAX_TURNS

    if stages != {1, 2, 3}:
        deleted_side = ({1, 2, 3} - set(stages)).pop()
        if deleted_side == branch_stage:
            # The branch deleted it: keep the deletion unless master newly points at it.
            merge_base = run("merge-base", pre_sha, master_sha).strip()
            refs = master_references(
                run, path=path, master_sha=master_sha, merge_base=merge_base
            )
            if refs:
                return False, (f"deleted on branch but newly referenced on master: {path}"
                               f" <- {', '.join(refs)}")
            run("rm", "-q", "--", path)
            return True, ""

    stage_paths = extract_stages(run, key, path, present=frozenset(stages),
                                 revs=stage_revs)
    base_path = stage_paths[1]
    ours_path = stage_paths.get(2, _ABSENT)
    theirs_path = stage_paths.get(3, _ABSENT)
    stage_dir = str(stage_paths[1].parent.parent)
    hunk_ctx = build_hunk_context(path, stage_paths)
    ours_is, theirs_is = (
        ("the branch", "master") if branch_stage == 2 else ("master", "the branch")
    )

    pre_snapshot = run("status", "--porcelain", "-z")
    other_before = _other_path_digests(run, worktree, path)
    last_error = ""
    target = f"{worktree}/{path}"

    for _round in range(max_rounds):
        if hunk_ctx is None:
            head = (
                f"You are resolving exactly ONE conflicted file: `{path}`.\n"
                f"The three merge stages are already extracted:\n"
                f"  base:   {base_path}\n"
                f"  ours:   {ours_path}\n"
                f"  theirs: {theirs_path}\n"
                f"Read all three before deciding. If a stage file is too large to Read "
                f"whole, Read only the regions that match the conflicts, with offset and "
                f"limit.\n"
                f"The merged result goes in `{worktree}/{path}`: "
                f"fix its conflict hunks in place with Edit.\n"
            )
            locate = ("No line ranges are known, so Read consecutive windows to the end "
                      "of the file to find every block.")
            # This branch also takes files with more than HUNK_MAX_COUNT hunks, where
            # one Edit per block can exhaust TOOLED_MAX_TURNS. _whole_file_turns raises
            # the budget for files too long for the one-shot Write.
            write_rule = ("If the file is under 1,000 lines, you may instead Read all of "
                          "it and Write the complete merged result once, which saves "
                          "turns when it has many blocks. Otherwise do not rewrite it "
                          "with Write.")
        else:
            head = (
                f"You are resolving exactly ONE conflicted file: `{path}`.\n"
                f"The conflicting regions are summarized in a hunk context file:\n"
                f"  hunk context: {hunk_ctx.path} ({hunk_ctx.hunk_count} hunk(s))\n"
                f"It holds the base, ours, and theirs text of every conflicting hunk "
                f"with a few unchanged lines around each. Everything outside those "
                f"hunks already merged cleanly.\n"
                f"Read the hunk context file once.\n"
                f"Never Read a whole stage file under `{stage_dir}`. If one hunk needs "
                f"more surrounding text, Read that one stage file with offset and limit "
                f"(at most 200 lines). Never re-read lines you already read; work from "
                f"what you have.\n"
            )
            locate = ("Start at each hunk's listed line range, and widen or move the "
                      "window if the block is not in it.")
            write_rule = "Do not rewrite the file with Write."
        if stages == {1, 2, 3}:
            head += (
                f"Resolve `{target}` in place with Edit. It may be too large to Read or "
                f"rewrite whole. {write_rule}\n"
                f"A conflict block runs from a `<<<<<<<` line through its `>>>>>>>` "
                f"line. Use the whole block as Edit's old_string and replace it, marker "
                f"lines included, with the merged lines. Change only the conflict hunks "
                f"and leave every other line as it is; the one exception is a line you "
                f"report with ADAPTED-LINE below.\n"
                f"Read that file in windows, always with both offset and limit (at most "
                f"500 lines). {locate} Edit the last block first, so earlier line "
                f"numbers stay valid.\n"
                f"If a conflicting region has no markers, compare it with the sides and "
                f"Edit only the lines that are wrong.\n"
            )
        prompt = head + (
            f"Stage 2 (ours) is {ours_is}; stage 3 (theirs) is {theirs_is}.\n"
            f"Never wholesale-take one side. Touch no other file.\n"
            f"{RESOLVER_ADAPTATION_INSTRUCTIONS}\n"
            f"End your reply with a line that is exactly `RESOLVED` or exactly `FAILED`."
        )
        if stages != {1, 2, 3}:
            prompt += (
                f"\nOne side deleted this file. `{target}` holds no conflict markers: it "
                f"is the surviving side's copy. To keep the file, make that copy the "
                f"merged result and end with RESOLVED (if it needs changes, Edit it, or "
                f"Write it for a full replacement). To keep the deletion, end with DELETED."
            )
        if extra_context:
            prompt += "\n\n" + extra_context
        if _round == 0:
            start_bytes = _file_bytes(target)
        elif _file_bytes(target) != start_bytes:
            prompt += "\n\n" + EARLIER_EDITS_NOTE
        if last_error:
            prompt += f"\n\nPrevious round failed: {last_error}"

        # Counted each round: a failed round can leave fewer blocks behind.
        max_turns = (_whole_file_turns(target, TOOLED_MAX_TURNS)
                     if hunk_ctx is None else TOOLED_MAX_TURNS)

        try:
            reply = llm.call_tooled(
                f"conflict-resolve:{path}",
                model,
                prompt,
                cwd=worktree,
                allowed_tools=("Read", "Write", "Edit"),
                denied_tools=("Bash", "Agent"),
                add_dirs=(stage_dir,),
                max_turns=max_turns,
            )
        except Exception as exc:
            if getattr(exc, "kind", "") == "llm-refusal":
                raise
            reply = None  # call raised; the other-path check still runs
            last_error = f"call_tooled raised: {exc}"
        changed_others = _other_path_edits(run, worktree, path, other_before, pre_snapshot)
        if changed_others:
            return False, _other_edit_reason(path, changed_others)
        if reply is None:
            continue

        last_line = next(
            (l.strip() for l in reversed(reply.splitlines()) if l.strip()), ""
        )
        if last_line == "FAILED":
            return False, _decline_reason(path, reply)
        if last_line == "DELETED":
            if stages == {1, 2, 3}:
                last_error = "DELETED is only valid for a modify/delete conflict"
                continue
            run("rm", "-q", "--", path)
            return True, ""

        full_path = os.path.join(worktree, path)
        if not os.path.exists(full_path) or os.path.getsize(full_path) == 0:
            last_error = "file missing or empty after resolution"
            continue

        with open(full_path, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
        marker_lines = [
            l for l in content.splitlines()
            if _CONFLICT_MARKER_PAT.match(l)
        ]
        if marker_lines:
            last_error = f"conflict markers remain: {marker_lines[0]!r}"
            continue

        found = ()
        if last_line == "RESOLVED":
            found, reason = parse_justifications(reply, path)
            if reason:
                last_error = f"malformed ADAPTED-LINE justification: {reason}"
                continue

        if last_line == "RESOLVED":
            run("add", "--", path)
            if adaptations is not None:
                adaptations.extend(found)
            return True, ""

        last_error = "reply did not end with RESOLVED"

    return False, f"round cap exceeded: {path}"


def decline_retry_context(run, *, path: str, pre_sha: str, master_sha: str,
                          prior_reason: str, replay_base: str = "") -> str:
    """Both sides' whole change to `path` since the merge base, for one Opus retry.

    `replay_base` scopes the branch diff to the replayed range on the stacked --onto
    path, where `pre_sha` also carries the parent branch's commits."""
    mb = run("merge-base", pre_sha, master_sha, check=False).strip()
    branch_base = replay_base or mb
    branch = run("diff", f"{branch_base}..{pre_sha}", "--", path, check=False)[:DECLINE_CONTEXT_CAP]
    master = run("diff", f"{mb}..{master_sha}", "--", path, check=False)[:DECLINE_CONTEXT_CAP]
    return (
        f"A first resolver attempt declined this file. Its words: {prior_reason}\n"
        "The branch's whole change to this file since the merge base. Keep every added "
        f"line verbatim:\n```diff\n{branch}\n```\n"
        f"Master's whole change to this file. Keep it too:\n```diff\n{master}\n```\n"
        "Combine both changes. End with FAILED only if the two changes cannot both hold, "
        "and say why in one line first."
    )


RETRY_RESTORED_NOTE = (
    "\nThat attempt's edits were undone: the file is back to its state before it, "
    "conflict markers included."
)


def _unmerged_stages(ls_files_u: str, path: str) -> frozenset[int]:
    """Stage numbers that `git ls-files -u -z` lists for exactly `path`."""
    stages = set()
    for line in ls_files_u.split("\0"):
        meta, sep, name = line.partition("\t")
        fields = meta.split()
        if sep and name == path and len(fields) == 3 and fields[2].isdigit():
            stages.add(int(fields[2]))
    return frozenset(stages)


def _restore_for_decline_retry(run, *, worktree: str, path: str,
                               stages: frozenset[int], snapshot: Optional[bytes],
                               status_before: str) -> str:
    """Put `path` back to its pre-attempt bytes. Returns "" or why the retry is refused."""
    try:
        if snapshot is None:
            return "no pre-attempt copy of the file"
        found = _unmerged_stages(run("ls-files", "-u", "-z", "--", path), path)
        if found != stages:
            return f"index stages changed: expected {sorted(stages)}, found {sorted(found)}"
        # Backstop: resolve_one refuses other-path byte changes before any decline.
        before = {e for e in _status_entries(status_before) if e[1] != path}
        now = {e for e in _status_entries(run("status", "--porcelain", "-z"))
               if e[1] != path}
        if before != now:
            differs = sorted(map(_status_line, before ^ now))
            return f"first attempt touched other paths: {differs}"
        full_path = os.path.join(worktree, path)
        with open(full_path, "wb") as fh:
            fh.write(snapshot)
        if _file_bytes(full_path) != snapshot:
            return "restored bytes differ from the pre-attempt copy"
    except Exception as exc:
        return f"restore failed: {exc}"
    return ""


def resolve_all(
    llm,
    run: Callable[..., str],
    *,
    worktree: str,
    key: str,
    inventory: ConflictInventory,
    branch_stage: int = 2,
    master_sha: str = "origin/master",
    pre_sha: str = "HEAD",
    model: str = "sonnet",
    extra_context: str = "",
    max_rounds: int = MAX_RESOLVE_ROUNDS,
    decline_retry_model: Optional[str] = None,
    max_decline_retries: int = 0,
    replay_base: str = "",
) -> ConflictResolutionResult:
    """Attempt to resolve all conflicted files. Returns ConflictResolutionResult.

    With `decline_retry_model` set, a file the resolver declined is retried once on that
    model with both sides' whole diffs, at most `max_decline_retries` times per call."""
    sink: list = []
    retries = 0
    for path in inventory.files:
        stages = inventory.stage_sets.get(path, frozenset({1, 2, 3}))
        can_retry = bool(decline_retry_model) and retries < max_decline_retries
        snapshot = _file_bytes(os.path.join(worktree, path)) if can_retry else None
        status_before = run("status", "--porcelain", "-z") if can_retry else ""
        success, reason = resolve_one(
            llm, run, worktree=worktree, key=key, path=path, stages=stages,
            branch_stage=branch_stage, master_sha=master_sha, pre_sha=pre_sha,
            adaptations=sink,
            model=model, extra_context=extra_context, max_rounds=max_rounds,
        )
        if not success and can_retry and reason.startswith("resolver declined: "):
            refused = _restore_for_decline_retry(
                run, worktree=worktree, path=path, stages=stages,
                snapshot=snapshot, status_before=status_before)
            if refused:
                return ConflictResolutionResult(
                    False, f"decline retry refused: {path}: {refused}",
                    decline_retries=retries)
            retries += 1
            ctx = decline_retry_context(run, path=path, pre_sha=pre_sha,
                                        master_sha=master_sha, prior_reason=reason,
                                        replay_base=replay_base)
            ctx += RETRY_RESTORED_NOTE
            success, reason = resolve_one(
                llm, run, worktree=worktree, key=key, path=path, stages=stages,
                branch_stage=branch_stage, master_sha=master_sha, pre_sha=pre_sha,
                adaptations=sink, model=decline_retry_model, max_rounds=1,
                extra_context=(extra_context + "\n\n" + ctx) if extra_context else ctx,
            )
        if not success:
            return ConflictResolutionResult(False, reason, decline_retries=retries)
    return ConflictResolutionResult(True, "", tuple(inventory.files), tuple(sink),
                                    decline_retries=retries)


def _untracked_now(run: Callable[..., str]) -> frozenset:
    """Untracked, non-ignored paths relative to the worktree root. -z keeps spaces and
    quotes intact (the porcelain view quotes `"new dir/"`)."""
    out = run("ls-files", "--others", "--exclude-standard", "-z")
    return frozenset(_nul_paths(out))


def abort_and_restore(
    run: Callable[..., str],
    *,
    worktree: str,
    pre_rebase_sha: str,
    reason: str,
    untracked_before: Optional[frozenset] = None,
) -> NoReturn:
    """Abort any in-progress merge or rebase, hard-reset to pre_rebase_sha, then raise
    HarnessError.

    untracked_before is the untracked snapshot the run took before it started. When
    given, untracked non-ignored files that appeared after it are removed after the
    reset, and any that remain raise RESTORE-FAILED. None means no snapshot exists:
    nothing is removed (backlog#2357)."""
    from .state import HarnessError

    run("merge", "--abort", check=False)
    run("rebase", "--abort", check=False)

    for subdir in ("rebase-merge", "rebase-apply"):
        path = run("rev-parse", "--git-path", subdir, check=False).strip()
        if os.path.exists(path):
            raise HarnessError(
                "rebase-conflict",
                f"RESTORE-FAILED: {subdir} still present after abort; {reason}",
            )
    if run("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).strip():
        raise HarnessError(
            "rebase-conflict",
            f"RESTORE-FAILED: MERGE_HEAD still present after abort; {reason}",
        )

    run("reset", "--hard", pre_rebase_sha)

    leftover: list[str] = []
    if untracked_before is not None:
        for rel in sorted(_untracked_now(run) - untracked_before):
            try:
                os.remove(os.path.join(worktree, rel))
            except OSError:
                pass
        leftover = sorted(_untracked_now(run) - untracked_before)

    head = run("rev-parse", "HEAD").strip()
    entries = _status_entries(run("status", "--porcelain", "-z"))
    tracked_changes = [e for e in entries if e[0] != "??"]
    if head != pre_rebase_sha or tracked_changes:
        porcelain = "".join(f"{_status_line(e)}\n" for e in entries)
        raise HarnessError(
            "rebase-conflict",
            f"RESTORE-FAILED: HEAD={head!r} status={porcelain!r}; {reason}",
        )

    if leftover:
        raise HarnessError(
            "rebase-conflict",
            f"RESTORE-FAILED: new untracked files left after reset: "
            f"{', '.join(leftover[:5])}; {reason}",
        )

    raise HarnessError("rebase-conflict", reason)


def assert_text_only(worktree: str, paths) -> Optional[str]:
    """Plan Phase 3d step 2: every resolved path must decode as UTF-8 after
    `rebase --continue`. A binary payload that slipped past the class gate cannot
    have been three-way merged as text. Returns a reason string on the first
    non-decodable path, or None when every path decodes."""
    for rel in paths:
        full = Path(worktree) / rel
        if not full.exists():
            continue
        try:
            full.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            return f"non-UTF-8 content after resolution in {rel}: {exc}"
    return None


VERDICT_CLEAN = "CONFLICT-REVIEW=CLEAN"
VERDICT_FOUND_PROBLEM = "CONFLICT-REVIEW=FOUND-PROBLEM"
VERDICT_ABSENT = "CONFLICT-REVIEW=ABSENT"
_VERDICT_TOKENS = frozenset((VERDICT_CLEAN, VERDICT_FOUND_PROBLEM))


def parse_verdict(reply: str) -> str:
    """Return the normalized conflict-review verdict for a model reply.

    A line is a verdict token when, after str.strip(), it equals exactly
    CONFLICT-REVIEW=CLEAN or CONFLICT-REVIEW=FOUND-PROBLEM. Any other line is
    ignored, including lines that merely contain a token inside prose.

    - exactly one distinct token anywhere in the reply -> that token
    - both tokens present                               -> FOUND-PROBLEM (fail closed)
    - no token, empty reply                             -> ABSENT
    """
    found = {
        stripped
        for stripped in (line.strip() for line in reply.splitlines())
        if stripped in _VERDICT_TOKENS
    }
    if not found:
        return VERDICT_ABSENT
    if len(found) > 1:
        return VERDICT_FOUND_PROBLEM
    return next(iter(found))


def verdict_ok_path(key: str, sha: str) -> str:
    """The conflict-review verdict file review_resolution writes for `sha`."""
    return f"/tmp/postplan-conflict-verdict-{key}-{sha}.ok"


# Terminal LLM failures: a second ask after any of them only repeats the failure. The
# first two sit in runner._FAIL_CLOSED_KINDS (exit 3); llm-refusal exits 1.
# Everything else (tooled-cli, tooled-empty, a subprocess error, a tokenless reply) gets
# the one re-ask.
_NO_RETRY_KINDS = ("llm-usage-limit", "llm-auth-expired", "llm-refusal")
CONFLICT_REREVIEW_ATTEMPTS = 2


def review_resolution(
    llm,
    run: Callable[..., str],
    *,
    worktree: str,
    key: str,
    resolved_files: tuple[str, ...],
    proof_out: str,
    adaptations: tuple = (),
    retries_out: dict[str, int] | None = None,
) -> str:
    """Run a read-only conflict review. Writes verdict and sidecar files. Returns verdict line.
    A reply with no verdict token (or a non-terminal exception) is re-asked once; when that
    happens and retries_out is given, retries_out["conflict-review"] is set to 1.
    `adaptations` holds the AcceptedAdaptation records the tree proof let through; when
    non-empty they are written to adaptations.txt and named in the prompt."""
    review_dir = Path(f"/tmp/postplan-conflict-review-{key}")
    review_dir.mkdir(parents=True, exist_ok=True)

    manifest_src = Path(f"/tmp/postplan-conflict-files-{key}.txt")
    pre_patch_src = Path(f"/tmp/pr-ready-diff-pre-{key}.patch")
    if manifest_src.exists():
        shutil.copy(manifest_src, review_dir / "manifest.txt")
    if pre_patch_src.exists():
        shutil.copy(pre_patch_src, review_dir / "pre-rebase.patch")
    (review_dir / "proof-output.txt").write_text(proof_out)
    (review_dir / "resolved-files.txt").write_text("\n".join(resolved_files) + "\n")
    adaptations_path = review_dir / "adaptations.txt"
    if adaptations:
        adaptations_path.write_text("".join(
            f"- {a.path}: +{a.original} => +{a.adapted} [{a.old} -> {a.new}]\n"
            for a in adaptations
        ))
    else:
        adaptations_path.unlink(missing_ok=True)

    prompt = (
        "You are reviewing an automated three-way conflict resolution.\n"
        "The pre-rebase diff (pre-rebase.patch) shows what the branch contained before the replay.\n"
        "`resolved-files.txt` names every file a model touched.\n"
        "Read each of those files in the worktree and judge whether the resolution "
        "dropped, duplicated, or invented content relative to the pre-rebase diff.\n"
        "The tree proof already passed, so look for semantically wrong merges the proof cannot see.\n"
        "Your reply MUST begin with the verdict. Line 1 of your reply is exactly "
        "`CONFLICT-REVIEW=CLEAN` or exactly `CONFLICT-REVIEW=FOUND-PROBLEM` and "
        "nothing else: no preamble, no summary sentence, no blank line, no code fence "
        "before it. Put your reasoning on the lines after the verdict. "
        "Write the verdict token exactly once."
    )
    if adaptations:
        prompt += (
            "\nadaptations.txt lists branch-added lines the resolver rewrote to follow a "
            "rename master made in the same file; a separate reviewer confirmed each one. "
            "Treat any you judge wrong as FOUND-PROBLEM."
        )

    reply = ""
    for attempt in range(2):   # one retry, never a loop: attempt 0, then exactly one re-ask
        try:
            reply = llm.call_tooled(
                "conflict-review",
                "sonnet",
                prompt,
                cwd=worktree,
                allowed_tools=("Read",),
                denied_tools=("Bash", "Agent", "Write", "Edit"),
                add_dirs=(str(review_dir),),
            )
        except Exception as exc:
            reply = ""
            if getattr(exc, "kind", "") in _NO_RETRY_KINDS:
                break   # a usage limit, expired login or refusal does not improve on a second ask
        if parse_verdict(reply) != VERDICT_ABSENT:
            break
        if attempt == 0 and retries_out is not None:
            retries_out["conflict-review"] = 1

    verdict_line = parse_verdict(reply)

    post_resolution_sha = run("rev-parse", "HEAD").strip()
    verdict_path = Path(verdict_ok_path(key, post_resolution_sha))
    verdict_path.write_text(verdict_line + "\n" + reply)

    sidecar_path = Path(f"/tmp/postplan-conflict-sha-{key}.txt")
    sidecar_path.write_text(post_resolution_sha)

    return verdict_line


def rereview_absent(llm, run, *, worktree, key, attempts=CONFLICT_REREVIEW_ATTEMPTS) -> tuple[str, int, str]:
    """Ask again for a conflict verdict the first review never gave. Returns (verdict, calls, reason).

    Reads the inputs `review_resolution` saved. A resolution with adaptations stays with
    the first review, because this path passes no adaptations to ask about.
    """
    review_dir = Path(f"/tmp/postplan-conflict-review-{key}")
    try:
        files_text = (review_dir / "resolved-files.txt").read_text()
        proof = (review_dir / "proof-output.txt").read_text()
    except OSError:
        return VERDICT_ABSENT, 0, "artifacts-missing"
    try:
        if (review_dir / "adaptations.txt").read_text().strip():
            return VERDICT_ABSENT, 0, "adaptations-present"
    except OSError:
        pass
    files = tuple(line for line in files_text.splitlines() if line)
    verdict, calls = VERDICT_ABSENT, 0
    for _ in range(attempts):   # bounded: CONFLICT_REREVIEW_ATTEMPTS calls, each with its one inner retry
        verdict = review_resolution(llm, run, worktree=worktree, key=key,
                                    resolved_files=files, proof_out=proof, adaptations=())
        calls += 1
        if verdict != VERDICT_ABSENT:
            break
    return verdict, calls, "reviewed"


def prior_sidecar_path(key: str) -> str:
    """Where purge parks a sidecar whose SHA is the pre-rebase HEAD. conflict_verdict_for never reads it."""
    return f"/tmp/postplan-conflict-sha-{key}.prior"


def purge_verdict_artifacts(key: str, keep_sha: Optional[str] = None) -> None:
    """Remove the sidecar and verdict temp files for key (per-rebase). Never removes the
    conflict flag file, and never removes the auto-resolved list: a BEHIND re-rebase in the
    same run must not drop files an earlier rebase recorded (see purge_autoresolved_list).

    keep_sha is the pre-rebase HEAD. When the live sidecar names exactly that SHA and its
    verdict file exists, the sidecar is parked at prior_sidecar_path and that one verdict
    file is kept, so restore_prior_verdict can bring it back if the rebase leaves HEAD
    unchanged (backlog#1778). Parked state is unreadable by conflict_verdict_for, so any
    path that never restores it reads ABSENT, as before."""
    sidecar = f"/tmp/postplan-conflict-sha-{key}.txt"
    pending = prior_sidecar_path(key)
    if os.path.exists(pending):
        os.unlink(pending)
    kept = None
    if keep_sha:
        try:
            live = Path(sidecar).read_text().strip()
        except OSError:
            live = ""
        if live == keep_sha and os.path.exists(verdict_ok_path(key, keep_sha)):
            kept = keep_sha
    if os.path.exists(sidecar):
        if kept is not None:
            os.replace(sidecar, pending)
        else:
            os.unlink(sidecar)
    for p in glob.glob(f"/tmp/postplan-conflict-verdict-{key}-*.ok"):
        if kept is not None and p == verdict_ok_path(key, kept):
            continue
        os.unlink(p)


def restore_prior_verdict(key: str, head_sha: str) -> bool:
    """Un-park the sidecar purge kept, only when its SHA is head_sha, no fresh sidecar was
    written since, and its verdict file still exists. Otherwise drop the parked file (and
    its verdict file when no live sidecar exists). Returns True only on restore."""
    pending = prior_sidecar_path(key)
    sidecar = f"/tmp/postplan-conflict-sha-{key}.txt"
    try:
        sha = Path(pending).read_text().strip()
    except OSError:
        return False
    os.unlink(pending)
    live_exists = os.path.exists(sidecar)
    ok = bool(sha) and sha == head_sha and not live_exists and os.path.exists(verdict_ok_path(key, sha))
    if ok:
        Path(sidecar).write_text(sha)
        return True
    if sha and not live_exists and os.path.exists(verdict_ok_path(key, sha)):
        os.unlink(verdict_ok_path(key, sha))
    return False


def autoresolved_list_path(key: str) -> str:
    """Path of this run's auto-resolved conflict list (written by gitad.py)."""
    return f"/tmp/postplan-conflict-files-{key}-autoresolved.txt"


def read_autoresolved_list(key: str) -> list[str]:
    """Conflict paths this run's rebases auto-resolved, in file order; [] when none."""
    try:
        with open(autoresolved_list_path(key), encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def purge_autoresolved_list(key: str) -> None:
    """Remove the auto-resolved files list for key. Call exactly once per harness run,
    before the first rebase, so a stale list from a previous run of the same branch is cleared."""
    autoresolved = autoresolved_list_path(key)
    if os.path.exists(autoresolved):
        os.unlink(autoresolved)
