import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import outcome_verdict as ov

HEAD = "a" * 40
OLD = "b" * 40
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
WRAPPER = os.path.join(REPO, "bin", "outcome-verdict")


def test_needs_outcome_paths():
    assert ov.needs_outcome(["README.md", "ibl5/docs/x.md", "bin/foo"]) is False
    assert ov.needs_outcome(["ibl5/classes/X.php"]) is True
    assert ov.needs_outcome(["engine/sim.go"]) is False
    assert ov.needs_outcome(["zzz/unknown"]) is True
    assert ov.needs_outcome([]) is False
    assert ov.needs_outcome(["README.md", "ibl5/modules/Standings/index.php"]) is True


def test_needs_outcome_missing_exempt_file_raises(tmp_path):
    with pytest.raises(OSError):
        ov.needs_outcome(["x"], exempt_file=tmp_path / "nope.txt")


def _run(args, **kw):
    return subprocess.run([WRAPPER, *args], capture_output=True, text=True, **kw)


def test_cli_exit_codes():
    assert _run(["nope"]).returncode == 2
    assert _run(["needs", "README.md"]).returncode == 3
    assert _run(["needs", "ibl5/classes/X.php"]).returncode == 0
    assert _run(["needs"]).returncode == 2


def test_cli_state_subcommand_removed():
    assert _run(["state", "1"]).returncode == 2
    assert _run(["post", "--pr", "1", "--file", "x"]).returncode == 2
    assert _run(["needs", "ibl5/classes/Foo.php"]).returncode == 0
