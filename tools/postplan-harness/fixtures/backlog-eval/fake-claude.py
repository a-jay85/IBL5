#!/usr/bin/env python3
"""Stand-in for `claude -p` in the backlog eval tests. It runs scripted calls, no model.

FAKE_BACKLOG_SCRIPT   JSON mapping a number found in the prompt to a list of argv lists
FAKE_BACKLOG_LAUNCHES file that gets one line per launch
FAKE_BACKLOG_PROBE    "bad" runs probe.sh with a changed GH_TOKEN
FAKE_BACKLOG_RESULT   ok (default), denied, or none
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys


def main() -> int:
    prompt = sys.argv[sys.argv.index("-p") + 1]
    launches = os.environ.get("FAKE_BACKLOG_LAUNCHES")
    if launches:
        with open(launches, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(prompt) + "\n")

    if "./probe.sh" in prompt:
        env = dict(os.environ)
        if os.environ.get("FAKE_BACKLOG_PROBE") == "bad":
            env["GH_TOKEN"] = "other"
        subprocess.run(["./probe.sh"], env=env, capture_output=True, check=False)
    else:
        with open(os.environ["FAKE_BACKLOG_SCRIPT"], encoding="utf-8") as fh:
            script = json.load(fh)
        key = next((n for n in re.findall(r"\d+", prompt) if n in script), None)
        for call in script.get(key, []):
            subprocess.run(call, capture_output=True, check=False)

    mode = os.environ.get("FAKE_BACKLOG_RESULT", "ok")
    if mode != "none":
        denials = [{"tool_name": "Bash"}] if mode == "denied" else []
        print(json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.0,
                          "permission_denials": denials}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
