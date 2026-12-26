"""Phase 5 verification tracks. LiveVerify shells out to the real commands in a
worktree; ReplayVerify parses recorded track outputs from the historical trace.

Track results are TrackResult(status in {pass, fail, skipped, unavailable, ci}).
`ci` marks a track CI covers instead (phpunit, shellcheck); aggregation ignores it.
`unavailable` (replay fixture lacked the recorded output for a track that should
have run) degrades the scenario's phase-5 fidelity and is disclosed — it is
treated as `skipped` for aggregation but flagged in the result.
"""
from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .. import public_cut
from ..state import Classification


# Phase 5 no longer runs the full PHPUnit suite or full-repo shellcheck. CI's
# required checks run both on every push, and arming condition (15) holds a PR
# on any red check. Those tracks report "ci", which aggregate() ignores.
CI_COVERED_EVIDENCE = "covered by CI: CI's required checks run the full suite; condition (15) holds on red"


@dataclass
class TrackResult:
    name: str
    status: str            # pass | fail | skipped | unavailable | ci
    evidence: str = ""
    seconds: float | None = None


def aggregate(tracks: list[TrackResult]) -> str:
    """PHASE5_VERIFY_STATUS rules from the retired post-plan skill Phase 5 text (ported 2026-10-19)."""
    launched = [t for t in tracks if t.status in ("pass", "fail")]
    if any(t.status == "fail" for t in launched):
        return "fail"
    if launched:
        return "pass"
    return "skipped"


def tracks_log_line(tracks: list[TrackResult], phase5: str) -> str:
    unavailable = [t.name for t in tracks if t.status == "unavailable"]
    return ("phase5 tracks: " + ", ".join(f"{t.name}={t.status}" for t in tracks)
            + f" -> PHASE5_VERIFY_STATUS={phase5}"
            + (f" (fidelity degraded: {unavailable} unavailable)" if unavailable else ""))


def timing_log_line(tracks: list[TrackResult], wall: float | None) -> str | None:
    ran = [t for t in tracks if t.seconds is not None]
    if not ran or wall is None:
        return None
    return ("phase5 timing: " + " ".join(f"{t.name}={t.seconds:.1f}s" for t in ran)
            + f" wall={wall:.1f}s")


def fail_log_lines(tracks: list[TrackResult]) -> list[str]:
    lines = []
    for t in tracks:
        if t.status != "fail":
            continue
        # Masked before the pick: the last line alone can be the end of a key.
        tail = [ln for ln in public_cut.mask(t.evidence).splitlines() if ln.strip()]
        lines.append(f"phase5 FAIL {t.name}: {tail[-1].strip()[:200] if tail else '(no output)'}")
    return lines


class LiveVerify:
    def __init__(self, worktree: str, timeout: int = 1800,
                 run_cmd: Callable[[str, str], tuple[int, str]] | None = None):
        self.worktree = worktree
        self.timeout = timeout
        self._run = run_cmd or self._sh
        self.last_wall_seconds: float | None = None

    def _sh(self, cmd: str, cwd: str) -> tuple[int, str]:
        p = subprocess.run(["bash", "-c", cmd], cwd=cwd, capture_output=True,
                           text=True, timeout=self.timeout)
        return p.returncode, public_cut.cut(p.stdout + p.stderr, 3000, tail=True)

    def _guarded(self, name: str, fn: Callable[[], TrackResult]) -> TrackResult:
        """Run one track; a timeout or exception becomes that track's own `fail`
        so it cannot hide the other tracks' verdicts. Fail-closed by design."""
        t0 = time.monotonic()
        try:
            result = fn()
        except subprocess.TimeoutExpired:
            result = TrackResult(name, "fail", f"timed out after {self.timeout}s")
        except Exception as e:  # noqa: BLE001 - any failure is this track's fail
            result = TrackResult(name, "fail", f"{type(e).__name__}: {e}")
        result.seconds = time.monotonic() - t0
        return result

    def run(self, cls: Classification) -> list[TrackResult]:
        ibl5 = f"{self.worktree}/ibl5"

        def _simple(name: str, cmd: str, cwd: str) -> Callable[[], TrackResult]:
            def job() -> TrackResult:
                rc, out = self._run(cmd, cwd)
                return TrackResult(name, "pass" if rc == 0 else "fail", out)
            return job

        def _go() -> TrackResult:
            rc1, o1 = self._run("make -C engine fmt-check 2>&1", self.worktree)
            rc2, o2 = self._run("make -C engine cover 2>&1", self.worktree)
            return TrackResult("go", "pass" if rc1 == 0 and rc2 == 0 else "fail", o1 + o2)

        jobs: dict[str, Callable[[], TrackResult]] = {}
        ci_covered: dict[str, TrackResult] = {}
        if cls.has_php:
            ci_covered["phpunit"] = TrackResult("phpunit", "ci", CI_COVERED_EVIDENCE)
            jobs["phpstan"] = _simple("phpstan", "composer run analyse -- --no-progress 2>&1", ibl5)
        if cls.has_go:
            jobs["go"] = _go
        if cls.has_shell:
            ci_covered["shellcheck"] = TrackResult("shellcheck", "ci", CI_COVERED_EVIDENCE)

        results: dict[str, TrackResult] = {}
        self.last_wall_seconds = None
        if jobs:
            t0 = time.monotonic()
            # Submit every track before reading any result; read in submission order.
            with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                futures = {name: pool.submit(self._guarded, name, fn) for name, fn in jobs.items()}
                for name, fut in futures.items():
                    results[name] = fut.result()
            self.last_wall_seconds = time.monotonic() - t0

        tracks = [results.get(name) or ci_covered.get(name) or TrackResult(name, "skipped")
                  for name in ("phpunit", "phpstan", "go", "shellcheck")]
        # E2E track intentionally NOT run in the isolated prototype (needs the
        # project Docker stack); labeled unavailable so aggregation stays honest.
        tracks.append(TrackResult("e2e", "unavailable", "isolated mode: E2E requires wt Docker stack"))
        return tracks


PHPUNIT_OK = re.compile(r"OK \(\d+ tests?|OK, but|Tests: \d+", re.I)
PHPUNIT_FAIL = re.compile(r"FAILURES!|ERRORS!|Fatal error", re.I)
PHPSTAN_OK = re.compile(r"\[OK\] No errors")
PHPSTAN_FAIL = re.compile(r"Found \d+ errors?|\[ERROR\]", re.I)
GO_FAIL = re.compile(r"FAIL|coverage .* below|gofmt", re.I)
GO_OK = re.compile(r"^ok\s|\bPASS\b|coverage", re.M)
E2E_FAIL = re.compile(r"\b\d+ failed\b|Error:|timed out", re.I)
E2E_OK = re.compile(r"\b\d+ passed\b", re.I)
E2E_NONE = re.compile(r"No E2E tests map|^\s*$")
# A clean shellcheck prints nothing, so LiveVerify stores "" (whitespace-only).
SHELLCHECK_OK = re.compile(r"Checking \d+ shell scripts|^\s*$")
SHELLCHECK_FAIL = re.compile(r"In .+ line \d+:|SC\d+")


def _judge(name: str, text: str | None, ok_re: re.Pattern, fail_re: re.Pattern,
           should_run: bool) -> TrackResult:
    if not should_run:
        return TrackResult(name, "skipped")
    if text is None:
        return TrackResult(name, "unavailable", "no recorded output in trace fixture")
    if fail_re.search(text):
        return TrackResult(name, "fail", public_cut.cut(text, 400, tail=True))
    if ok_re.search(text):
        return TrackResult(name, "pass", public_cut.cut(text, 200, tail=True))
    return TrackResult(name, "unavailable", f"recorded output inconclusive: {public_cut.cut(text, 120, tail=True)!r}")


class ReplayVerify:
    def __init__(self, fixture: dict):
        self.v = fixture.get("verify") or {}

    def run(self, cls: Classification) -> list[TrackResult]:
        tracks = [
            _judge("phpunit", self.v.get("phpunit"), PHPUNIT_OK, PHPUNIT_FAIL, cls.has_php),
            _judge("phpstan", self.v.get("phpstan"), PHPSTAN_OK, PHPSTAN_FAIL, cls.has_php),
            _judge("go", self.v.get("go"), GO_OK, GO_FAIL, cls.has_go),
            _judge("shellcheck", self.v.get("shellcheck"), SHELLCHECK_OK, SHELLCHECK_FAIL, cls.has_shell),
        ]
        e2e_txt = self.v.get("e2e") or self.v.get("e2e_map")
        if e2e_txt and E2E_NONE.search(e2e_txt.strip()[:80]) and "passed" not in e2e_txt:
            tracks.append(TrackResult("e2e", "skipped", "no E2E tests map to changed files"))
        else:
            tracks.append(_judge("e2e", e2e_txt, E2E_OK, E2E_FAIL, bool(e2e_txt)))
        return tracks
