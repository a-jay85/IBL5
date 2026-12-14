#!/usr/bin/env python3
"""Re-record the Manual Testing render fixtures.

Deletes the recorded fixtures, then runs the harness suite and the
shell harnesses and PrArmableLibCliTest with IBL5_MANUAL_HTML_RECORD set, so every body they
classify is rendered once through `gh api markdown` and saved under its
sha256, then packs them into tests/fixtures/manual_html/bundle.json.gz. Prints the
fixture count. Exits non-zero when any suite fails.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
FIXTURES = HERE / "tests" / "fixtures" / "manual_html"

SUITES = [
    ([sys.executable, "-m", "pytest", "-q", "tests"], HERE),
    ([str(REPO / "bin" / "test-check-pr-manual-testing")], REPO),
    ([str(REPO / "bin" / "test-postplan-arm-conditions")], REPO),
    ([str(REPO / "bin" / "test-pr-triage")], REPO),
    ([str(REPO / "bin" / "test-gate-backtest")], REPO),
    (["vendor/bin/phpunit", "tests/Cli/PrArmableLibCliTest.php"], REPO / "ibl5"),
]


def main() -> int:
    gh = shutil.which("gh")
    if not gh:
        print("record: gh not on PATH", file=sys.stderr)
        return 2
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for f in FIXTURES.glob("*.html"):
        f.unlink()
    (FIXTURES / "bundle.json.gz").unlink(missing_ok=True)
    env = dict(os.environ)
    env["IBL5_MANUAL_HTML_RECORD"] = str(FIXTURES)
    # Record through the real gh even when a test stubs GH_CMD. Some shell
    # harnesses point HOME at a temp dir, where gh has no login, so the
    # wrapper puts the real HOME back for the render call only.
    wrap_dir = tempfile.mkdtemp(prefix="mt-record-")
    wrapper = Path(wrap_dir) / "gh"
    wrapper.write_text("#!/bin/sh\nHOME=%s exec %s \"$@\"\n"
                       % (shlex.quote(str(Path.home())), shlex.quote(gh)))
    wrapper.chmod(0o755)
    env["IBL5_MANUAL_HTML_RECORD_GH"] = str(wrapper)
    env.pop("IBL5_MANUAL_HTML_FIXTURES", None)
    failed = []
    for argv, cwd in SUITES:
        print(f"record: running {' '.join(argv)}", flush=True)
        rc = subprocess.run(argv, cwd=cwd, env=env, check=False).returncode
        if rc != 0:
            failed.append((argv[-1], rc))
    sys.path.insert(0, str(HERE))
    from harness.manual_html import pack_fixtures  # noqa: E402
    count = pack_fixtures(FIXTURES)
    print(f"record: fixtures={count}")
    for name, rc in failed:
        print(f"record: FAILED {name} rc={rc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
