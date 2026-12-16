import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import outcome_verdict as ov  # noqa: E402
from harness.proof_receipt import ENFORCE  # noqa: E402

HEAD = "a" * 40
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
WRAPPER = os.path.join(REPO, "bin", "outcome-verdict")


def _run(args, **kw):
    return subprocess.run([WRAPPER, *args], capture_output=True, text=True, **kw)


def test_cli_exit_codes():
    assert _run(["nope"]).returncode == 2
    assert _run(["level"]).returncode == 2
    assert _run(["level", "--paths", "README.md"]).stdout == "exempt\n"
    assert _run(["level", "--paths", "ibl5/classes/X.php", "bin/foo"]).stdout == "tool,test\n"


def test_cli_state_needs_pr_and_head():
    assert _run(["state", "1"]).returncode == 2
    assert _run(["post", "--pr", "1", "--file", "x"]).returncode == 2


def _state(tmp_path, *args, comments="[]", env=None):
    (tmp_path / "c.json").write_text(comments)
    (tmp_path / "d.diff").write_text(
        "diff --git a/bin/x b/bin/x\nindex 1..2 100644\n--- a/bin/x\n+++ b/bin/x\n@@ -1 +1 @@\n-a\n+b\n")
    return _run(["state", "--pr", "1", "--head", HEAD, "--comments-file", str(tmp_path / "c.json"),
                 "--diff-file", str(tmp_path / "d.diff"), *args],
                env={**os.environ, "IBL5_PROOF_ENFORCE": "", **(env or {})})


def test_state_gate_follows_enforce(tmp_path):
    assert _state(tmp_path, "--gate").returncode == (4 if ENFORCE else 0)
    held = _state(tmp_path, "--gate", env={"IBL5_PROOF_ENFORCE": "1"})
    assert (held.returncode, held.stdout) == (4, "Not tested yet: no proof comment\n")


def test_state_json_and_card(tmp_path):
    got = json.loads(_state(tmp_path, "--json").stdout)
    assert (got["state"], got["levels"], got["ok"]) == ("missing", ["tool"], False)
    assert len(got["patch_key"]) == 40
    assert _state(tmp_path, "--card").stdout.startswith("tested: missing | level: tool")


def test_state_unreadable_comments_is_an_error(tmp_path):
    out = _state(tmp_path, "--gate", comments="{not json", env={"IBL5_PROOF_ENFORCE": "1"})
    assert out.returncode == 2


@pytest.mark.parametrize("path,body", [
    ("ibl5/a.css", "+* { display: none; }"),
    ("ibl5/a.php", " $x = $a\n-    * 1;\n+    * 0;"),
    ("ibl5/a.php", "+/*\n doThing();\n+*/"),
    ("ibl5/a.php", "+/*\n // note"),
    ("ibl5/a.php", "-$a();\n+$b();\n $s = '*/';"),
    ("ibl5/a.php", "-/* note */\n+/* note */ doThing();"),
])
def test_code_that_looks_like_a_comment_is_not_exempt(path, body):
    assert not ov._comment_only(_one_file(path, body))


@pytest.mark.parametrize("path,body", [
    ("ibl5/a.php", " /**\n- * old\n+ * new\n  */\n doThing();"),
    ("ibl5/a.php", "- * old\n+ * new\n  */\n doThing();"),
    ("ibl5/a.php", " doThing();\n+// note\n+/* more */"),
    ("ibl5/a.css", "-/* old */\n+/* new */\n a { color: red; }"),
])
def test_real_comment_edits_stay_comment_only(path, body):
    assert ov._comment_only(_one_file(path, body))


def _one_file(path, body):
    diff = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n{body}\n"
    return ov.split_diff(diff)[0]
