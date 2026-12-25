"""The plan-guard hold key (backlog#2426): a rebase keeps it, a real change moves it."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import plan_guard

SLUG = "my-slug"


def _d(*body, path="x.py", head=(), hunk="@@ -10,3 +10,4 @@ def f():", index="1111111..2222222"):
    return "\n".join([f"diff --git a/{path} b/{path}", *head, f"index {index} 100644",
                      f"--- a/{path}", f"+++ b/{path}", hunk, *body, ""])


BASE = _d(" one", "-old", "+new", " two")


@pytest.mark.parametrize("same", [
    _d(" ONE", "-old", "+new", " TWO", hunk="@@ -90,3 +91,4 @@ def g():", index="3333333..4444444"),
    _d("-old", "+new", hunk="@@ -11 +11 @@"),
    _d(" one", "", "-old", "+new", " two"),
])
def test_change_id_ignores_position_and_context(same):
    assert plan_guard.change_id(same) == plan_guard.change_id(BASE) != ""


@pytest.mark.parametrize("other", [
    _d(" one", "-old", "+new ", " two"),
    _d(" one", "-old", "+new", "+more", " two"),
    _d(" one", "-old", " two"),
    _d(" one", "+old", "-new", " two"),
    _d(" one", "-old", "+new", "\\ No newline at end of file"),
    _d(" one", "-old", "+new", " two", path="y.py"),
    _d(" one", "-old", "+new", " two", head=("old mode 100644", "new mode 100755")),
    _d(" one", "-old", "+new", "--- a", "+++ b", " two"),
    BASE + _d("+z", path="z.py"),
])
def test_change_id_moves_on_a_real_change(other):
    assert plan_guard.change_id(other) != plan_guard.change_id(BASE)


def test_change_id_sees_binary_and_rename():
    def binary(blob):
        return ("diff --git a/i.png b/i.png\n" f"index 1111111..{blob} 100644\n"
                "Binary files a/i.png and b/i.png differ\n")

    def rename(to, pct):
        return (f"diff --git a/a b/{to}\nsimilarity index {pct}%\nrename from a\nrename to {to}\n")

    cid = plan_guard.change_id
    assert cid(binary("2222222")) != cid(binary("3333333"))
    assert cid(rename("b", 100)) == cid(rename("b", 97)) != cid(rename("c", 100))


@pytest.mark.parametrize("diff", ["", "\n", None, "not a diff\n+x\n"])
def test_change_id_is_unknown_without_a_file(diff):
    assert plan_guard.change_id(diff) == ""


@pytest.mark.parametrize("key", ["", "abc:def", None])
def test_record_without_a_current_key_holds_and_names_the_file(tmp_path, key):
    path = tmp_path / "plan-guard" / f"{SLUG}.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"key": key, "reasons": ["r"]}))
    got = plan_guard.persisted_reasons(str(tmp_path), SLUG, "v2:p:d")
    assert got[0] == "r" and str(path) in got[1]


def test_record_with_a_stale_current_key_is_released(tmp_path):
    assert plan_guard.persist(str(tmp_path), SLUG, "v2:p:d", ("r",))
    assert plan_guard.persisted_reasons(str(tmp_path), SLUG, "v2:p:d") == ("r",)
    assert plan_guard.persisted_reasons(str(tmp_path), SLUG, "v2:p:OTHER") == ()
