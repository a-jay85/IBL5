"""ci-fix re-anchor judge (backlog#2441).

The ci-fix seat may edit only the match:/replace: lines of plan mutation rows the
harness found NOT-APPLIED. judge() keeps such an edit only when four tests pass,
cheapest first: the masked plan is unchanged, the plan still parses, each changed
row makes the same mutation as before, and each changed row re-proves alone (it
applies once and its check fails under the mutation).
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PEM = ROOT / "bin/lib/plan-exec-mutations"
PMD = ROOT / "bin/lib/plan-mutation-defect.sh"

MATCH_TIMEOUT = 60
RUN_TIMEOUT = 600
# The limit flags bin/lib/prefire-verify xm_run_judged passes to `run`.
RUN_LIMITS = ("--timeout", "30", "--max-timeout", "120", "--scale", "2", "--budget", "300")

_NOT_APPLIED_RE = re.compile(r"^NOT-APPLIED row (\d+) ")


@dataclass(frozen=True)
class Verdict:
    ok: bool
    rows: tuple = ()
    why: str = ""


def not_applied_rows(plan_path, worktree) -> tuple[frozenset[str], str]:
    """Row ids whose match is not in the worktree exactly once, plus the report text.
    Any failure to decide gives an empty set, which turns the carve-out off."""
    if not plan_path or not worktree:
        return frozenset(), ""
    try:
        cp = subprocess.run([str(PEM), "match", "--root", str(worktree), str(plan_path)],
                            cwd=str(worktree), capture_output=True, text=True,
                            timeout=MATCH_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return frozenset(), ""
    if cp.returncode != 1:
        return frozenset(), ""
    rows = set()
    report = []
    for line in cp.stdout.splitlines():
        m = _NOT_APPLIED_RE.match(line)
        if m:
            rows.add(m.group(1))
            report.append(line)
        elif line.startswith("NEXT-STEP row "):
            report.append(line)
    return frozenset(rows), "\n".join(report)


def _mask(data: bytes, ids: str) -> bytes | None:
    with tempfile.NamedTemporaryFile(suffix=".md", delete=False) as fh:
        fh.write(data)
        tmp = fh.name
    try:
        cp = subprocess.run(["bash", "-c", '. "$1"; pmd_mask_plan "$2" "$3"', "_",
                             str(PMD), ids, tmp], capture_output=True, timeout=MATCH_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        os.unlink(tmp)
    return cp.stdout if cp.returncode == 0 else None


def _parse(data: bytes, worktree) -> dict | None:
    """Records keyed by row id: (row, file, check, match, replace) as str, or None."""
    with tempfile.NamedTemporaryFile(suffix=".md", delete=False) as fh:
        fh.write(data)
        tmp = fh.name
    try:
        cp = subprocess.run([str(PEM), "parse", "--root", str(worktree), tmp],
                            cwd=str(worktree), capture_output=True, timeout=MATCH_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        os.unlink(tmp)
    if cp.returncode != 0:
        return None
    out = {}
    for raw in cp.stdout.split(b"\n"):
        if not raw:
            continue
        parts = raw.split(b"\0")
        if len(parts) != 5:
            return None
        rec = tuple(os.fsdecode(p) for p in parts)
        out[rec[0]] = rec
    return out


def _frame(m: str, r: str) -> tuple[str, str, str, str]:
    """(prefix, match middle, replace middle, suffix): the parts the two share and the
    parts that differ. The suffix is taken from what is left after the prefix."""
    p = os.path.commonprefix([m, r])
    mr, rr = m[len(p):], r[len(p):]
    s = os.path.commonprefix([mr[::-1], rr[::-1]])[::-1]
    return p, mr[:len(mr) - len(s)], rr[:len(rr) - len(s)], s


def _core(m: str, r: str) -> tuple[str, str]:
    _, m_mid, r_mid, _ = _frame(m, r)
    return m_mid, r_mid


def _same_frame(om: str, orp: str, nm: str, nrp: str) -> bool:
    """The new row keeps the old prefix, suffix and inserted text (an edited condition)."""
    p, _, r_mid, s = _frame(om, orp)
    return (bool((p + s).strip()) and len(nm) >= len(p) + len(s)
            and nm.startswith(p) and nm.endswith(s) and nrp == p + r_mid + s)


def _same_mutation(om: str, orp: str, nm: str, nrp: str) -> bool:
    return _core(om, orp) == _core(nm, nrp) or _same_frame(om, orp, nm, nrp)


def _reprove(rec: tuple, worktree) -> tuple[int, str]:
    data = "\0".join(rec).encode("utf-8", "surrogateescape") + b"\n"
    with tempfile.NamedTemporaryFile(suffix=".recs", delete=False) as fh:
        fh.write(data)
        tmp = fh.name
    try:
        cp = subprocess.run([str(PEM), "run", "--root", str(worktree), *RUN_LIMITS,
                             "--records", tmp], cwd=str(worktree), capture_output=True,
                            text=True, timeout=RUN_TIMEOUT)
        return cp.returncode, cp.stdout + cp.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"re-proof could not run: {exc}"
    finally:
        os.unlink(tmp)


def judge(before: bytes, after: bytes, allowed, worktree) -> Verdict:
    allowed = frozenset(allowed or ())
    if not allowed or not isinstance(before, bytes) or not isinstance(after, bytes):
        return Verdict(False, why="no NOT-APPLIED rows to re-anchor")
    ids = ",".join(sorted(allowed, key=lambda x: (len(x), x)))
    mask_before = _mask(before, ids)
    mask_after = _mask(after, ids)
    if mask_before is None or mask_after is None:
        return Verdict(False, why="mask: could not mask the plan")
    if mask_before != mask_after:
        return Verdict(False, why=f"mask: edit outside the match:/replace: lines of rows {ids}")
    old_recs = _parse(before, worktree)
    new_recs = _parse(after, worktree)
    if old_recs is None or new_recs is None:
        return Verdict(False, why="parse: plan does not parse after the edit")
    changed = []
    for row in sorted(allowed, key=lambda x: (len(x), x)):
        old, new = old_recs.get(row), new_recs.get(row)
        if old is None or new is None:
            return Verdict(False, why=f"parse: row {row} is missing from the plan")
        if (old[3], old[4]) != (new[3], new[4]):
            changed.append(row)
    if not changed:
        return Verdict(False, why="no row changed its match or replace")
    for row in changed:
        # (file, check, match, replace)
        old, new = old_recs[row][1:], new_recs[row][1:]
        if new[2] == new[3]:
            return Verdict(False, why=f"same-mutation: row {row} match equals replace")
        if not _same_mutation(old[2], old[3], new[2], new[3]):
            return Verdict(False, why=f"same-mutation: row {row} changes what the mutation does")
    for row in changed:
        rc, out = _reprove(new_recs[row], worktree)
        if rc != 0 or f"TRIPPED row {row}" not in out:
            return Verdict(False, why=(f"re-proof: row {row} re-anchored but its check did not "
                                       f"fail under the mutation ({out.strip()[:200]})"))
    return Verdict(True, rows=tuple(changed))
