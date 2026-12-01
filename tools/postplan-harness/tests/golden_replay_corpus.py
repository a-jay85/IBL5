#!/usr/bin/env python3
"""One-shot corpus diff for trace_pinned's golden replay (backlog#1950).

Replays TestGolden for the last 25 master commits that touched a golden file, each against
its parent's golden driver, then runs the hold cases on the working tree. Exits 0 only when
every line matches its expectation. Needs go and git.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness import trace_pinned as tp  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
# git log origin/master --format=%h -25 -- <both golden files>, taken at d5c0a43831
CORPUS = """0a64ec16cb 3824a5a42c d587fc0503 20f7e176e5 2fdb969417 6256c8cf49 f4e74da192
a1721cd79b 566c48edae 8473bd300e 619fee3f23 ff356e5fd5 21990e3efb ff2e75f89c fdf1c108f7
84ff51085b 6813bc225b 7366b5bf82 e87db34b84 0ed4dc7b81 fc94e6d457 3a85c24047 42b3eb00bc
d14d546bd9 d16ec90827""".split()
PRE_SPLIT = "d5c0a43831"  # master before this PR: its driver still holds TestDeterminism
# Historical drivers still hold tests that need other files; strip every non-TestGolden test.
NON_GOLDEN_TEST = re.compile(r"(?ms)^func Test(?!Golden\()\w+\(.*?^\}\n")


def git(*args):
    return subprocess.run(["git", *args], cwd=REPO, check=True,
                          capture_output=True, text=True).stdout


def replay_commit(sha):
    with tempfile.TemporaryDirectory(prefix="golden-corpus-") as tmp:
        tar = subprocess.run(["git", "archive", "--format=tar", sha, "engine"],
                             cwd=REPO, check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", tmp], input=tar, check=True)
        driver = NON_GOLDEN_TEST.sub("", git("show", f"{sha}^:{tp.GOLDEN_DRIVER}"))
        return sha, tp.replay_golden(tmp, driver)


def main():
    bad = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(replay_commit, CORPUS))
    for sha, verdict in results:
        print(sha, verdict)
    ok = sum(v == "ok" for _, v in results)
    print(f"corpus {ok}/{len(CORPUS)} ok")
    bad += ok != len(CORPUS)

    driver = (REPO / tp.GOLDEN_DRIVER).read_text()
    edited = driver.replace("const goldenSeedSweep = 30", "const goldenSeedSweep = 31")
    if edited == driver:
        print("sweep anchor missing")
        return 1
    with tempfile.TemporaryDirectory(prefix="golden-sweep-") as tmp:
        shutil.copytree(REPO / "engine", Path(tmp) / "engine", symlinks=True)
        (Path(tmp) / tp.GOLDEN_DRIVER).write_text(edited)
        subprocess.run(["go", "test", "-count=1", "-run", "^TestGolden$", "./internal/sim",
                        "-update"], cwd=Path(tmp) / "engine", check=True, capture_output=True)
        held = tp.replay_golden(tmp, driver)
        own = tp.replay_golden(tmp, edited)
    print(f"sweep-31 base driver: {held}")
    print(f"sweep-31 own driver: {own}")
    bad += held != "golden-replay-fail" or own != "ok"

    old = tp.replay_golden(REPO, git("show", f"{PRE_SPLIT}:{tp.GOLDEN_DRIVER}"))
    print(f"pre-split driver: {old}")
    bad += old == "ok"
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
