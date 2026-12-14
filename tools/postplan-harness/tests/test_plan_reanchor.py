"""ci-fix re-anchor judge (backlog#2441). Every test runs the real plan-exec-mutations."""
from __future__ import annotations

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import plan_guard, plan_reanchor

F = "```"
MOD = "def f(a, b):\n    return a > b  # v2\n"
EDITED_COND_MOD = "def g(a, b):\n    if a > 0 and b:\n        return 1\n    return 0\n"


def _block(row, match, replace):
    return f"{F}mutation\nrow: {row}\nfile: mod.py\nmatch: {match}\nreplace: {replace}\n{F}\n"


def _plan(rows):
    """rows: [(row, check, match, replace)] -> plan text."""
    matrix = "".join(f"| {r} | row {r} | CLI-executable | post-impl | `{c}` |\n"
                     for r, c, _, _ in rows)
    blocks = "\n".join(_block(r, m, rp) for r, _, m, rp in rows)
    return ("# Fixture plan\n\n## Verification Matrix\n\n"
            "| # | What to verify | Test type | Timing | Test file / location |\n"
            "|---|---------------|-----------|--------|---------------------|\n"
            f"{matrix}\n## Critical Files\n\n- `mod.py`\n\n"
            f"## Executable Mutations\n\n{blocks}")


ROW7 = ("7", "grep -qF 'return a > b' mod.py", "return a > b  # v1", "return a >= b  # v1")
ROW8 = ("8", "grep -qF 'def f(a, b)' mod.py", "def f(a, b):", "def f(a, c):")
ROW9 = ("9", "grep -qF 'def f' mod.py", "return a < b", "return a <= b")


def make_repo(tmp_path, mod=MOD, rows=(ROW7, ROW8, ROW9)):
    """(worktree, plan path, plan bytes) for a committed temp repo holding mod.py."""
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "mod.py").write_text(mod)
    subprocess.run(["git", "init", "-q"], cwd=wt, check=True)
    subprocess.run(["git", "add", "mod.py"], cwd=wt, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "f"],
                   cwd=wt, check=True)
    plan = tmp_path / "plan.md"
    data = _plan(list(rows)).encode()
    plan.write_bytes(data)
    return wt, plan, data


def reanchored_row7(before: bytes) -> bytes:
    return (before.replace(b"match: return a > b  # v1", b"match: return a > b  # v2")
            .replace(b"replace: return a >= b  # v1", b"replace: return a >= b  # v2"))


def _allowed(plan, wt):
    rows, report = plan_reanchor.not_applied_rows(plan, wt)
    assert rows == frozenset({"7", "9"}), report
    return rows


def test_reanchor_accepts_match_replace_edit_that_trips(tmp_path):
    wt, plan, before = make_repo(tmp_path)
    v = plan_reanchor.judge(before, reanchored_row7(before), _allowed(plan, wt), wt)
    assert v.ok, v.why
    assert v.rows == ("7",)


def test_reanchor_refuses_check_command_edit(tmp_path):
    wt, plan, before = make_repo(tmp_path)
    after = reanchored_row7(before).replace(
        b"`grep -qF 'return a > b' mod.py`", b"`grep -qF 'return a > b' mod.py && true`")
    v = plan_reanchor.judge(before, after, _allowed(plan, wt), wt)
    assert not v.ok
    assert v.why.startswith("mask:"), v.why


def test_reanchor_refuses_row_outside_allowed_set(tmp_path):
    wt, plan, before = make_repo(tmp_path)
    after = reanchored_row7(before).replace(b"replace: def f(a, c):", b"replace: def f(a, d):")
    v = plan_reanchor.judge(before, after, _allowed(plan, wt), wt)
    assert not v.ok
    assert v.why.startswith("mask:"), v.why


def test_reanchor_accepts_edited_condition(tmp_path):
    row = ("8", "grep -qF 'if a > 0' mod.py", "if a > 0:", "if False:")
    wt, plan, before = make_repo(tmp_path, mod=EDITED_COND_MOD, rows=(row,))
    allowed, report = plan_reanchor.not_applied_rows(plan, wt)
    assert allowed == frozenset({"8"}), report
    after = before.replace(b"match: if a > 0:", b"match: if a > 0 and b:")
    v = plan_reanchor.judge(before, after, allowed, wt)
    assert v.ok, v.why
    assert v.rows == ("8",)


class _Seat:
    def __init__(self, effect):
        self.effect = effect

    def call_tooled(self, purpose, model, prompt, *, allowed_tools=(),
                    denied_tools=("Bash", "Agent"), **kw):
        self.effect()
        return "ok"


def test_reanchor_refuses_held_mutation_and_restores(tmp_path):
    wt, plan, before = make_repo(tmp_path)
    # Row 9 keeps its core (< to <=, here > to >=) but its check passes under any mutation.
    after = (before.replace(b"match: return a < b", b"match: return a > b  # v2")
             .replace(b"replace: return a <= b", b"replace: return a >= b  # v2"))
    v = plan_reanchor.judge(before, after, _allowed(plan, wt), wt)
    assert not v.ok
    assert v.why.startswith("re-proof:"), v.why

    seat = _Seat(lambda: plan.write_bytes(after))
    plan_guard.install(seat, str(plan), audit_dir=str(tmp_path / "audit"), worktree=str(wt))
    seat.call_tooled("ci-fix", "opus", "p", allowed_tools=("Read", "Edit", "Bash"),
                     denied_tools=())
    assert plan.read_bytes() == before
    events = plan_guard._events(seat)
    assert [e.kind for e in events] == ["reanchor-refused"]
    assert "re-proof:" in " ".join(plan_guard.hold_reasons(seat))
    assert plan_guard.take_reanchored(seat) == []


def test_reanchor_refuses_changed_mutation_core(tmp_path):
    wt, plan, before = make_repo(tmp_path)
    after = (before.replace(b"match: return a > b  # v1", b"match: return a > b  # v2")
             .replace(b"replace: return a >= b  # v1", b"replace: return a  # v2)"))
    v = plan_reanchor.judge(before, after, _allowed(plan, wt), wt)
    assert not v.ok
    assert v.why.startswith("same-mutation:"), v.why


def test_reanchor_refuses_added_line_in_block(tmp_path):
    wt, plan, before = make_repo(tmp_path)
    after = reanchored_row7(before).replace(
        b"match: return a > b  # v2\n", b"match: return a > b  # v2\n    and more\n")
    v = plan_reanchor.judge(before, after, _allowed(plan, wt), wt)
    assert not v.ok
    assert v.why.startswith("mask:"), v.why
