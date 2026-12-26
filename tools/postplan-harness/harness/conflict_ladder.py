"""Conflict escalation ladder for `LiveGit._rebase_onto`.

Runs only after the first-pass resolution produced a merge commit that fails the
lost-work proof. Each rung edits files in place on top of that merge commit; the ladder
folds the edits in with `git commit --amend --no-edit` (parents unchanged), then
`post_rung_guard` checks parents, markers, text-only and finally the harness's own proof.
A rung's own claim (RESOLVED, a citation, a self-run proof) never counts. Only
`ctx.prove()` on the amended HEAD can make a rung succeed.
"""
from __future__ import annotations

import dataclasses
import fnmatch
import glob
import os
import subprocess
from dataclasses import dataclass, replace as _dc_replace
from pathlib import Path
from typing import Callable, Mapping, Optional

from .state import HarnessError
from . import public_cut, snapshot_regen
from .secret_scan import SCAN_CONFIG_FILES

RUNG_REGEN = "regen"          # Phase 3
RUNG_OPUS = "opus-retry"      # Phase 4
RUNG_SESSION = "session"      # Phase 5

_STRUCTURAL_PREFIXES = (
    "LOST: file missing at HEAD: ",
    "LOST: deletion lost, still at HEAD: ",
)


@dataclass(frozen=True)
class LadderContext:
    llm: object                                # ClaudeCli or FixtureLlm
    run: Callable[..., str]                    # LiveGit._run
    run_out: Callable[..., tuple[int, str]]    # LiveGit._run_out
    prove: Callable[[], tuple[bool, str]]      # wraps LiveGit._run_proof(lostwork_path, key)
    worktree: str
    key: str
    master_sha: str
    pre_rebase_sha: str
    conflicted_files: tuple[str, ...]
    trail: tuple[str, ...] = ()
    state_dir: str = ""                                         # cost-guard marker dir; "" = guard unavailable, rung skips
    extend_pre_patch: Optional[Callable[[tuple[str, ...]], None]] = None  # gitad._rewrite_pre_patch_for_regen wrapper
    expected_parents: tuple[str, ...] = ()   # () = merge pair (pre_rebase_sha, master_sha); the stacked path passes HEAD's parents
    stage_sets: Mapping[str, frozenset[int]] = dataclasses.field(default_factory=dict)  # ConflictInventory.stage_sets


@dataclass(frozen=True)
class RungAttempt:
    applied: bool                     # False = rung had nothing to do; ladder skips the guard
    touched: tuple[str, ...]          # repo-relative paths the rung wrote
    note: str = ""
    # Runs once the ladder has amended the rung's edits into the merge commit. Returns an
    # undo callable (or None) the ladder calls if the rung is then discarded.
    after_amend: Optional[Callable[[], Optional[Callable[[], None]]]] = None


@dataclass(frozen=True)
class LadderOutcome:
    rung: str                         # "" when no rung passed
    resolved_files: tuple[str, ...]
    proof_out: str                    # full proof stdout of the final state
    trail: tuple[str, ...]            # one "<rung>: <reason>" per rung tried
    refusal: Optional[HarnessError] = None  # a rung's model call was refused


@dataclass(frozen=True)
class GuardVerdict:
    ok: bool
    structural_ok: bool
    reason: str
    proof_out: str


Rung = tuple[str, Callable[[LadderContext, str], RungAttempt]]


def parse_lost_lines(proof_out: str) -> tuple[dict[str, list[str]], list[str]]:
    """Split the proof's LOST lines into {path: [+line/-line, ...]} and the raw
    structural lines (file missing, deletion lost), which carry no line content."""
    lost: dict[str, list[str]] = {}
    structural: list[str] = []
    for raw in proof_out.splitlines():
        if not raw.startswith("LOST: "):
            continue
        if raw.startswith(_STRUCTURAL_PREFIXES):
            structural.append(raw)
            continue
        rest = raw[len("LOST: "):]
        if ": " not in rest:
            structural.append(raw)
            continue
        path, line = rest.split(": ", 1)
        lost.setdefault(path, []).append(line)
    return lost, structural


def lost_count(proof_out: str) -> int:
    return sum(1 for l in proof_out.splitlines() if l.startswith("LOST: "))


def _parents(ctx: LadderContext) -> list[str]:
    return ctx.run("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]


def _parents_reason(ctx: LadderContext) -> str:
    parents = _parents(ctx)
    want = list(ctx.expected_parents) or [ctx.pre_rebase_sha, ctx.master_sha]
    if parents != want:
        return f"merge parents changed: {parents!r}"
    return ""


def _untracked(ctx: LadderContext) -> set[str]:
    out = ctx.run("ls-files", "--others", "--exclude-standard", "-z")
    return {p for p in out.split("\0") if p}


def _reset(ctx: LadderContext, sha: str, untracked_before: set[str]) -> None:
    """Hard-reset to `sha` and delete untracked files the rung created. Files that
    were untracked before the rung are left alone."""
    ctx.run("reset", "--hard", sha)
    for rel in _untracked(ctx) - untracked_before:
        try:
            os.remove(os.path.join(ctx.worktree, rel))
        except OSError:
            pass


def amend_merge(ctx: LadderContext, touched) -> str:
    """Fold the rung's edits into the merge commit. Returns "" on success or a reason."""
    reason = _parents_reason(ctx)
    if reason:
        return reason
    ctx.run("add", "-u")
    if touched:
        ctx.run("add", "-A", "--", *touched)
    rc, _ = ctx.run_out("diff", "--cached", "--quiet")
    if rc == 0:
        return "rung made no change"
    # The amended commit keeps a person's subject, so the push scan would trust the edit.
    rc, _ = ctx.run_out("diff", "--cached", "--quiet", "--", *SCAN_CONFIG_FILES)
    if rc != 0:
        return "rung changed the secret-scan config"
    env = {**os.environ, "GIT_EDITOR": "true"}
    proc = subprocess.run(
        ["git", "-C", ctx.worktree, "-c", "core.editor=true",
         "commit", "--amend", "--no-edit"],
        capture_output=True, text=True, errors="replace", env=env,
    )
    if proc.returncode != 0:
        return f"amend failed: {public_cut.cut((proc.stderr or proc.stdout).strip(), 400)}"
    return ""


def _is_master_bytes(ctx: LadderContext, path: str) -> bool:
    """True when the worktree file at `path` equals master's blob byte for byte."""
    proc = subprocess.run(["git", "-C", ctx.worktree, "show", f"{ctx.master_sha}:{path}"],
                          capture_output=True)
    if proc.returncode != 0:
        return False
    try:
        return Path(ctx.worktree, path).read_bytes() == proc.stdout
    except OSError:
        return False


def post_rung_guard(ctx: LadderContext, touched) -> GuardVerdict:
    """Parents, markers, text-only, then the proof. The first failure is structural."""
    from .adapters.gitad import conflict_marker_sweep
    from .conflict import assert_text_only

    reason = _parents_reason(ctx)
    if reason:
        return GuardVerdict(False, False, reason, "")
    checked = tuple(dict.fromkeys(tuple(touched) + tuple(ctx.conflicted_files)))
    sweep_rc, sweep_out = conflict_marker_sweep(ctx.run_out, checked)
    if sweep_rc == 0:
        return GuardVerdict(False, False,
                            f"conflict markers survive: {public_cut.cut(sweep_out.strip(), 200)}", "")
    if sweep_rc != 1:
        return GuardVerdict(False, False,
                            f"marker sweep failed rc={sweep_rc}: {public_cut.cut(sweep_out.strip(), 200)}", "")
    # A both-modified glob-matched copy-only path (a VR PNG) is binary, so the UTF-8 guard
    # skips it, but only while its bytes are still master's. A PNG that never conflicted,
    # conflicted as modify/delete, or holds any other bytes gets no exemption, so a rung
    # that writes one is rejected here (backlog#1553).
    binary_exempt = {g.path for g in match_generated(ctx.conflicted_files)
                     if g.command is None and _is_glob_match(g.path)
                     and frozenset(ctx.stage_sets.get(g.path, ())) == BOTH_MODIFIED
                     and _is_master_bytes(ctx, g.path)}
    text_reason = assert_text_only(
        ctx.worktree, [p for p in checked if p not in binary_exempt])
    if text_reason:
        return GuardVerdict(False, False, text_reason, "")
    ok, out = ctx.prove()
    return GuardVerdict(ok, True, "" if ok else "proof still failed", out)


def run_ladder(ctx: LadderContext, proof_out: str, rungs) -> LadderOutcome:
    """Try each rung in order. Returns at the first rung whose amended HEAD passes the
    guard. A rung that passes the structural checks and lowers the LOST count becomes
    the next rung's base. `UsagePause` is a BaseException and escapes untouched."""
    if rungs is None:
        raise ValueError("run_ladder needs an explicit rungs tuple (default_rungs(branch))")
    base_sha = ctx.run("rev-parse", "HEAD").strip()
    current_proof = proof_out
    carried: list[str] = []
    trail: list[str] = []
    refusal = None

    for name, fn in rungs:
        rung_ctx = dataclasses.replace(ctx, trail=tuple(trail))
        untracked_before = _untracked(ctx)
        try:
            attempt = fn(rung_ctx, current_proof)
        except HarnessError as exc:
            if exc.kind in ("llm-usage-limit", "llm-refusal"):
                trail.append(f"{name}: {exc.kind}: {exc.detail}")
                _reset(ctx, base_sha, untracked_before)
                refusal = exc if exc.kind == "llm-refusal" else None
                break
            trail.append(f"{name}: {exc.kind}: {exc.detail}")
            _reset(ctx, base_sha, untracked_before)
            continue
        except Exception as exc:
            trail.append(f"{name}: {exc}")
            _reset(ctx, base_sha, untracked_before)
            continue

        if ctx.run("rev-parse", "HEAD").strip() != base_sha:
            # The rung committed, reset or rebased on its own.
            trail.append(f"{name}: merge parents changed: rung moved HEAD")
            _reset(ctx, base_sha, untracked_before)
            continue

        if not attempt.applied:
            trail.append(f"{name}: skipped ({attempt.note})")
            _reset(ctx, base_sha, untracked_before)
            continue

        reason = amend_merge(ctx, attempt.touched)
        if reason:
            trail.append(f"{name}: {reason}")
            _reset(ctx, base_sha, untracked_before)
            continue

        undo = None
        if attempt.after_amend is not None:
            try:
                undo = attempt.after_amend()
            except Exception as exc:
                trail.append(f"{name}: post-amend step failed: {exc}")
                _reset(ctx, base_sha, untracked_before)
                continue

        verdict = post_rung_guard(ctx, attempt.touched)
        if verdict.ok:
            trail.append(f"{name}: passed")
            return LadderOutcome(
                name,
                tuple(dict.fromkeys([*ctx.conflicted_files, *carried, *attempt.touched])),
                verdict.proof_out, tuple(trail))
        if verdict.structural_ok and lost_count(verdict.proof_out) < lost_count(current_proof):
            base_sha = ctx.run("rev-parse", "HEAD").strip()
            current_proof = verdict.proof_out
            carried.extend(attempt.touched)
            trail.append(f"{name}: partial ({lost_count(current_proof)} LOST left)")
            continue
        trail.append(f"{name}: {verdict.reason or 'proof still failed'}")
        if callable(undo):
            undo()
        _reset(ctx, base_sha, untracked_before)

    return LadderOutcome("", (), current_proof, tuple(trail), refusal)


LADDER_TRAIL_CAP = 800
LADDER_TRAIL_ELISION = " ...; "


def _trail_text(trail) -> str:
    """Join the trail within LADDER_TRAIL_CAP chars, always keeping the last entry.

    A trail that fits is returned unchanged, so short reasons stay byte-identical.
    Otherwise the earlier entries are cut from their end and the last entry (capped at
    half the budget) follows an elision marker."""
    entries = tuple(trail)
    joined = "; ".join(entries)
    if len(joined) <= LADDER_TRAIL_CAP or len(entries) < 2:
        return public_cut.cut(joined, LADDER_TRAIL_CAP)
    # Entries carry exception text: mask each whole before any of them is cut.
    entries = tuple(public_cut.mask(e) for e in entries)
    last = entries[-1][:LADDER_TRAIL_CAP // 2]
    head_room = LADDER_TRAIL_CAP - len(LADDER_TRAIL_ELISION) - len(last)
    head = "; ".join(entries[:-1])[:head_room]
    return head + LADDER_TRAIL_ELISION + last


def ladder_failure_reason(first_proof: str, trail) -> str:
    """Same `tree proof failed: ` prefix and 400-char cut as `_prove_tree_equivalent`,
    so rebase_cause.py classifies the block unchanged. The trail keeps its last entry."""
    return (f"tree proof failed: {public_cut.cut(first_proof.strip(), 400)}"
            f" | ladder: {_trail_text(trail)}")


# --- Rung 1: generated-file regeneration (no model call) -------------------------


@dataclass(frozen=True)
class GeneratedFile:
    path: str                                # repo-relative
    command: Optional[tuple[str, ...]]       # run from the worktree root; None = master-copy-only
    requires: tuple[str, ...] = ()           # repo-relative paths that must exist to run `command`
    why_copy_only: str = ""
    regen_on_conflict: bool = False          # regenerate before the LLM resolver (gitad._rebase_onto)


_BASELINES = ("bin/regen-baselines",)
_VENDOR = ("ibl5/vendor/autoload.php",)
VR_SNAPSHOT_GLOB = "ibl5/tests/e2e/smoke/visual-regression.spec.ts-snapshots/*.png"
BOTH_MODIFIED = frozenset({1, 2, 3})   # git ls-files --unmerged stages for modify/modify
GENERATED_FILES: tuple[GeneratedFile, ...] = (
    GeneratedFile("ibl5/phpstan-baseline.neon", _BASELINES, _VENDOR, regen_on_conflict=True),
    GeneratedFile("ibl5/phpstan-tests-baseline.neon", _BASELINES, _VENDOR),
    GeneratedFile("ibl5/phpstan-baseline-counts.json", _BASELINES, _VENDOR),
    GeneratedFile(".claude/rules/codebase-map.md", ("bin/generate-codebase-map",)),
    GeneratedFile("ibl5/docs/schema/current-schema.sql", None,
                  why_copy_only="needs a MariaDB with every migration applied"),
    GeneratedFile("ibl5/coverage-baseline.json", None,
                  why_copy_only="needs the CI clover artifact"),
    GeneratedFile(VR_SNAPSHOT_GLOB, None,
                  why_copy_only="CI update-baselines regenerates VR PNGs",
                  regen_on_conflict=True),
)
REGEN_TIMEOUT = 900   # bin/regen-baselines runs two PHPStan passes, about 2-3 min


def is_pattern(path: str) -> bool:
    """True for a registry path written as a glob (`*`, `?` or `[`)."""
    return glob.has_magic(path)


def path_matches(pattern: str, path: str) -> bool:
    """An exact entry matches only itself. A pattern entry matches a path with the same
    number of `/` segments (so `*` never crosses a directory) under fnmatchcase."""
    if not is_pattern(pattern):
        return pattern == path
    return pattern.count("/") == path.count("/") and fnmatch.fnmatchcase(path, pattern)


def match_generated(paths, *, registry=None) -> tuple["GeneratedFile", ...]:
    """Registry entries involved in `paths`, in registry order. A pattern entry yields
    one concrete copy per matching path with `path` replaced, so regenerate(),
    command_outputs() and every gitad/conflict_fix consumer keep seeing exact paths."""
    registry = GENERATED_FILES if registry is None else registry
    wanted = sorted(set(paths))
    out: list[GeneratedFile] = []
    for g in registry:
        if is_pattern(g.path):
            out.extend(_dc_replace(g, path=p) for p in wanted if path_matches(g.path, p))
        elif g.path in wanted:
            out.append(g)
    return tuple(out)


def _is_glob_match(path: str) -> bool:
    """True when `path` is covered by a pattern (glob) registry entry."""
    return any(is_pattern(g.path) and path_matches(g.path, path) for g in GENERATED_FILES)


def matching_paths(paths, *, registry=None) -> frozenset[str]:
    """The subset of `paths` that is a registered generated file (exact or by glob)."""
    return frozenset(g.path for g in match_generated(paths, registry=registry))


def regenerate(run, run_out, *, worktree: str, master_sha: str,
               candidates, timeout: int = REGEN_TIMEOUT) -> tuple[str, ...]:
    """Take master's copy of each candidate, then run each distinct generator command
    once from the worktree root. Returns the copy-only notes. Raises RuntimeError on a
    non-zero generator exit; subprocess.TimeoutExpired propagates unchanged."""
    for g in candidates:
        rc, _ = run_out("cat-file", "-e", f"{master_sha}:{g.path}")
        if rc == 0:
            run("checkout", master_sha, "--", g.path)
    notes: list[str] = []
    commands: list[tuple[str, ...]] = []
    for g in candidates:
        if g.command is None:
            notes.append(f"{g.path}: master copy only ({g.why_copy_only})")
            continue
        missing = [r for r in g.requires
                   if not os.path.exists(os.path.join(worktree, r))]
        if missing:
            notes.append(f"{g.path}: master copy only (missing {missing[0]})")
            continue
        if g.command not in commands:
            commands.append(g.command)
    for command in commands:
        proc = subprocess.run(list(command), cwd=worktree, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
        if proc.returncode != 0:
            tail = public_cut.cut((proc.stderr or proc.stdout).strip(), 300, tail=True)
            raise RuntimeError(f"regen {command[0]} exit {proc.returncode}: {tail}")
    return tuple(notes)


def pre_resolve_targets(files, *, worktree: str, registry=None,
                        stage_sets=None) -> tuple[GeneratedFile, ...]:
    """Registry entries to resolve before the LLM resolver: path matches `files`
    (exact or glob) and regen_on_conflict is set. A generator entry also needs every
    `requires` path to exist; one whose requirement is missing is NOT returned, so that
    file falls through to the ordinary LLM resolver exactly as before. A copy-only entry
    (command None) is returned only when `stage_sets` marks the path both-modified
    ({1,2,3}); with no stage_sets, or a modify/delete set, it also falls through."""
    registry = GENERATED_FILES if registry is None else registry
    out: list[GeneratedFile] = []
    for g in match_generated(files, registry=registry):
        if not g.regen_on_conflict:
            continue
        if g.command is None:
            if stage_sets is None or frozenset(stage_sets.get(g.path, ())) != BOTH_MODIFIED:
                continue
        elif not all(os.path.exists(os.path.join(worktree, r)) for r in g.requires):
            continue
        out.append(g)
    return tuple(out)


# A copy-only entry (command None) owns no generator output; a glob entry is always copy-only.
def command_outputs(targets, *, registry=None) -> frozenset[str]:
    """Every registry path whose command equals some target's command. These are the
    only paths a generator run may change (bin/regen-baselines owns three files)."""
    registry = GENERATED_FILES if registry is None else registry
    commands = {t.command for t in targets if t.command is not None}
    return frozenset(g.path for g in registry if g.command in commands)


def make_regen_rung(registry=GENERATED_FILES, timeout: int = REGEN_TIMEOUT,
                    snapshot_runner=None) -> Rung:
    def fn(ctx: LadderContext, proof_out: str) -> RungAttempt:
        lost, structural = parse_lost_lines(proof_out)
        involved = (set(ctx.conflicted_files) | set(lost)
                    | {line.rsplit(": ", 1)[1] for line in structural if ": " in line})
        # A glob (VR PNG) entry applies only to a file both sides modified, the same rule
        # as pre_resolve_targets. A modify/delete PNG, or one merely named in LOST lines,
        # keeps its resolver outcome.
        candidates = [g for g in match_generated(involved, registry=registry)
                      if not _is_glob_match(g.path)
                      or frozenset(ctx.stage_sets.get(g.path, ())) == BOTH_MODIFIED]
        # Golden snapshots regenerate by rerunning their owning PHPUnit test
        # (harness/snapshot_regen.py). Runs first, while the tree is still clean.
        # A LOST renderer/source file means the first-pass tree is broken. A snapshot
        # rebuilt from it would pass its own verify run and ship a stale golden once a
        # later rung restores that file, so decline snapshot regen in that case.
        code_lost = sorted(p for p in lost
                           if not snapshot_regen.is_snapshot_path(p)
                           and not match_generated([p], registry=registry))
        if code_lost and any(snapshot_regen.is_snapshot_path(p)
                             for p in ctx.conflicted_files):
            snap = snapshot_regen.SnapshotRegen(
                decline="snapshot regen declined: non-snapshot files lost work: "
                        + ", ".join(code_lost))
        else:
            snap = snapshot_regen.regenerate_conflicted(ctx, frozenset(lost),
                                                        runner=snapshot_runner)
        if not candidates and not snap.paths:
            return RungAttempt(False, (), snap.decline or "no generated file involved")
        notes = list(snap.notes)
        if snap.decline:
            notes.append(snap.decline)
        if candidates:
            notes.extend(regenerate(ctx.run, ctx.run_out, worktree=ctx.worktree,
                                    master_sha=ctx.master_sha, candidates=candidates,
                                    timeout=timeout))
        touched = tuple(p for p in ctx.run("diff", "-z", "--name-only", "HEAD").split("\0") if p)
        return RungAttempt(True, touched, "; ".join(notes), after_amend=snap.after_amend)
    return (RUNG_REGEN, fn)


# --- Rung 2: one Opus resolver retry carrying the exact LOST lines ---------------

OPUS_MAX_FILES = 5
OPUS_MAX_LOST_LINES_PER_FILE = 400


def _stage_dir(key: str) -> str:
    return f"/tmp/postplan-conflict-stages-{key}"


def _read_citations(key: str) -> str:
    path = Path(_stage_dir(key)) / "citations.txt"
    if path.exists():
        return path.read_text(errors="replace").strip()
    return ""


def _opus_context(ctx: LadderContext, path: str, lines) -> str:
    from .conflict import READ_WINDOW_LINES

    lost_block = "\n".join(f"LOST: {path}: {line}" for line in lines)
    return (
        "ESCALATION. An earlier resolution of this file failed the lost-work proof.\n"
        f"The file currently at {ctx.worktree}/{path} is that failed resolution. "
        "Read it in windows around where the LOST lines belong, always with offset and "
        f"limit (at most {READ_WINDOW_LINES} lines), and read each window once. "
        "Take the three sides from the hunk context file named above, "
        "or from the stage files when the prompt lists them.\n"
        "The proof reported these lines from the branch's own change as LOST:\n"
        f"{lost_block}\n"
        "Requirements:\n"
        '- Every LOST line starting with "+" must appear as a whole, unchanged line in your result.\n'
        '- Every LOST line starting with "-" was deleted by the branch. Remove it unless '
        "master's side also has it.\n"
        "- Keep master's changes too. Never wholesale-take one side.\n"
        "If you conclude a line must NOT be restored because master already carries it "
        f"elsewhere, write one line per such case to {_stage_dir(ctx.key)}/citations.txt as "
        "`CITED: <LOST line> -> <master path>:<line number>`, and end your reply with FAILED.\n"
        "The harness re-runs the proof after you finish. It is the only judge."
    )


def make_opus_rung() -> Rung:
    def fn(ctx: LadderContext, proof_out: str) -> RungAttempt:
        from .conflict import SYNC_BRANCH_STAGE, resolve_one

        # Cleared before any early return, so a stale file never feeds rung 3's prompt.
        citations = Path(_stage_dir(ctx.key)) / "citations.txt"
        if citations.exists():
            citations.unlink()
        lost, _structural = parse_lost_lines(proof_out)
        if not lost:
            return RungAttempt(False, (), "no line-level LOST")
        merge_base = ctx.run("merge-base", ctx.pre_rebase_sha, ctx.master_sha).strip()
        # Index stages under the rebase sync: 2 is master (the base being replayed onto),
        # 3 is the replayed branch commit.
        revs = {1: merge_base, 2: ctx.master_sha, 3: ctx.pre_rebase_sha}
        eligible: list[str] = []
        notes: list[str] = []
        for path, lines in lost.items():
            has_all = all(ctx.run("show", f"{rev}:{path}", check=False)
                          for rev in revs.values())
            if has_all and len(lines) <= OPUS_MAX_LOST_LINES_PER_FILE:
                eligible.append(path)
            else:
                notes.append(f"{path}: left for session")
        if not eligible:
            return RungAttempt(False, (), "; ".join(notes) or "no eligible file")
        if len(eligible) > OPUS_MAX_FILES:
            return RungAttempt(False, (), f"{len(eligible)} files exceed the cap "
                                          f"OPUS_MAX_FILES={OPUS_MAX_FILES}")
        for path in eligible:
            ok, reason = resolve_one(
                ctx.llm, ctx.run, worktree=ctx.worktree, key=ctx.key, path=path,
                stages=frozenset({1, 2, 3}), branch_stage=SYNC_BRANCH_STAGE,
                master_sha=ctx.master_sha, pre_sha=ctx.pre_rebase_sha,
                model="opus", max_rounds=1, stage_revs=revs,
                extra_context=_opus_context(ctx, path, lost[path]),
            )
            if not ok:
                text = _read_citations(ctx.key)
                raise RuntimeError(f"opus-retry {path}: {reason}"
                                   + (f"; citations: {public_cut.cut(text, 600)}" if text else ""))
        return RungAttempt(True, tuple(eligible), "; ".join(notes))
    return (RUNG_OPUS, fn)


# --- Rung 3: one capped headless claude session ---------------------------------

SESSION_MODEL = "opus"
SESSION_BUDGET_USD = 5.0
SESSION_TIMEOUT = 1200
SESSION_MAX_TURNS = 80
SESSION_PROOF_CAP = 60_000
SESSION_ALLOWED = ("Read", "Write", "Edit", "Glob", "Grep", "Bash")
PUSH_WRAPPER_DENIED = (
    "Bash(*/git push:*)", "Bash(git * push)", "Bash(git * push *)",
    "Bash(*/git * push)", "Bash(*/git * push *)",
    "Bash(*/gh:*)", "Bash(*/curl:*)", "Bash(*/wget:*)", "Bash(*/ssh:*)", "Bash(*/scp:*)",
    # Live probe with user settings off: a leading `*` before `/git push:*` or `/gh:*`
    # never matched, but the space-glob form does. The colon entries above stay for
    # Claude Code versions that honor them.
    "Bash(*/git push *)", "Bash(*/git push)",
    "Bash(*/gh *)", "Bash(*/gh)", "Bash(*/curl *)", "Bash(*/curl)",
    "Bash(*/wget *)", "Bash(*/wget)", "Bash(*/ssh *)", "Bash(*/ssh)",
    "Bash(*/scp *)", "Bash(*/scp)",
    # Probe showed `bash -c '...; git push ...'` slips past the matcher, which only unwraps
    # a lone simple command. A fix session has no need for a nested shell.
    # This list only reduces risk. It cannot be complete: the prompt tells the session to
    # run `bash /tmp/postplan-lostwork-<key>.sh`, so script execution stays allowed, and
    # a script written with Write can still push. The push guard is the harness, which
    # re-checks the tree and does the only push; the session gets no push authority.
    "Bash(bash -c:*)", "Bash(sh -c:*)", "Bash(zsh -c:*)",
    "Bash(bash -*c:*)", "Bash(sh -*c:*)", "Bash(zsh -*c:*)",
    "Bash(*/bash -*c:*)", "Bash(*/sh -*c:*)", "Bash(*/zsh -*c:*)",
    "Bash(env:*)", "Bash(eval:*)", "Bash(python3 -c:*)", "Bash(python -c:*)",
)
SESSION_DENIED = (
    "Agent", "WebFetch", "WebSearch",
    "Bash(git push:*)", "Bash(git commit:*)", "Bash(git reset:*)",
    "Bash(git rebase:*)", "Bash(git merge:*)", "Bash(git cherry-pick:*)",
    "Bash(git fetch:*)", "Bash(git pull:*)", "Bash(git branch:*)",
    "Bash(git switch:*)", "Bash(git tag:*)", "Bash(git remote:*)",
    "Bash(gh:*)", "Bash(curl:*)", "Bash(wget:*)", "Bash(ssh:*)", "Bash(scp:*)",
    "Bash(bin/post-plan-now:*)", "Bash(bin/discord-dm:*)",
    # Forms the prefix entries above miss (headless probe, 2026-10-21): an absolute-path
    # binary, git global options before the subcommand (`git -c k=v push`), and nested
    # `bash -c`, `sh -c` and `zsh -c` shells. PUSH_WRAPPER_DENIED lists them.
    # `Bash(git * push *)` also blocks read-only calls like `git log --grep push`; accepted.
    *PUSH_WRAPPER_DENIED,
)


def _session_prompt(ctx: LadderContext, proof_out: str, citations: str) -> str:
    proof = proof_out
    if len(proof.encode()) > SESSION_PROOF_CAP:
        proof = (proof.encode()[:SESSION_PROOF_CAP].decode(errors="ignore")
                 + "\n[proof output truncated]")
    citations_block = (f"Citations from the Opus retry:\n{citations}\n" if citations else "")
    return (
        "You are finishing a rebase of this branch onto origin/master, in the worktree "
        "that is your cwd.\n"
        f"HEAD is already the replayed branch commit on top of master {ctx.master_sha} "
        f"(the branch tip before the rebase was {ctx.pre_rebase_sha}). Earlier automated\n"
        "attempts left the tree failing the lost-work proof. Conflicted files: "
        f"{', '.join(ctx.conflicted_files)}.\n"
        "Proof output (every LOST line is branch work missing from HEAD):\n"
        f"{proof}\n"
        f"Earlier attempts: {'; '.join(ctx.trail) or 'none'}\n"
        f"{citations_block}"
        "Edit files in place so every LOST line is satisfied while keeping master's changes. "
        "Rerun generators where a\n"
        "file is generated (bin/regen-baselines, bin/generate-codebase-map). You may check "
        "yourself with\n"
        f"`bash /tmp/postplan-lostwork-{ctx.key}.sh {ctx.key}`; the harness re-runs it after "
        "you exit and only that run counts.\n"
        "Do NOT commit, reset, rebase, merge, push, fetch, switch branches, run gh, or use "
        "the network.\n"
        "End your reply with a line that is exactly RESOLVED or exactly FAILED."
    )


def make_session_rung(branch: str) -> Rung:
    def fn(ctx: LadderContext, proof_out: str) -> RungAttempt:
        remote_ref = f"refs/remotes/origin/{branch}"
        remote_before = ctx.run("rev-parse", "--verify", "-q", remote_ref, check=False).strip()
        untracked_before = _untracked(ctx)
        citations = _read_citations(ctx.key)
        Path(_stage_dir(ctx.key)).mkdir(parents=True, exist_ok=True)
        reply = ctx.llm.call_tooled(
            "conflict-ladder-session", SESSION_MODEL,
            _session_prompt(ctx, proof_out, citations), cwd=ctx.worktree,
            allowed_tools=SESSION_ALLOWED, denied_tools=SESSION_DENIED,
            add_dirs=(_stage_dir(ctx.key),),
            timeout=SESSION_TIMEOUT, max_turns=SESSION_MAX_TURNS,
            max_budget_usd=SESSION_BUDGET_USD, max_retries=0,
        )
        remote_after = ctx.run("rev-parse", "--verify", "-q", remote_ref, check=False).strip()
        if remote_after != remote_before:
            raise RuntimeError(f"session moved {remote_ref}")
        last_line = next(
            (l.strip() for l in reversed((reply or "").splitlines()) if l.strip()), "")
        if last_line != "RESOLVED":
            raise RuntimeError(f"session did not end with RESOLVED: {public_cut.cut((reply or ''), 300, tail=True)}")
        touched = sorted({p for p in ctx.run("diff", "-z", "--name-only", "HEAD").split("\0") if p}
                         | (_untracked(ctx) - untracked_before))
        if not touched:
            return RungAttempt(False, (), "session made no change")
        return RungAttempt(True, tuple(touched), "")
    return (RUNG_SESSION, fn)


def default_rungs(branch: str) -> tuple[Rung, ...]:
    from .conflict_fix import make_fix_rung
    return (make_regen_rung(), make_opus_rung(), make_session_rung(branch), make_fix_rung(branch))
