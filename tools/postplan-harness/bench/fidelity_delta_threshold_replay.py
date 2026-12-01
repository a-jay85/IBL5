"""Threshold replay for the Phase 5.5 delta re-review (backlog #1691).

Read-only. Picks every live run whose audit.log logged a size decline (too-many-files,
too-large, delta-ratio) or a delta review, pairs it with its anchor (the run named by the
latest earlier same-slug `delta record: wrote anchor <run>` line), and replays
harness.fidelity_delta.eligibility on both runs' fidelity-packet/diff.patch and the run's
fidelity-packet/plan.md. The record and sticky inputs are synthesized to pass every check
before delta-cap, which the live run had already passed. Under the current constants each
replay must reproduce the logged outcome (parity-break 0, exit 0). One mismatch is expected
and listed apart as rule-drift: a replay that now returns gate-surface, because the gate-path
list grew after that run. A run whose logged diff-id differs from the patch-id of its saved diff.patch (runner.py
saves the post-rebase diff), or whose anchor's does, is listed unreplayable and earns no
unlock credit. Each candidate line varies one constant and lists the
size-declined runs it would admit, leaving out parity breaks.

  python3 -I fidelity_delta_threshold_replay.py --harness-root <dir containing harness/> \
      [--out-dir <harness-root>/out] [--until YYYYMMDD-HHMMSS]

Exit 0 clean, 1 on any parity break, 2 on a usage error or a missing out dir.
"""
import argparse
import glob
import os
import re
import sys
from unittest import mock

SIZE_REASONS = ("too-many-files", "too-large", "delta-ratio")
DRIFT_REASON = "gate-surface"
RUN_RE = re.compile(r"^live-(.+)-(\d{8}-\d{6})-\d+$")
DECLINED_RE = re.compile(r"phase5\.5 fidelity: delta declined \(([a-z-]+)\)")
ADMITTED_RE = re.compile(r"phase5\.5 fidelity: review: delta \(anchor ")
ANCHOR_RE = re.compile(r"phase5\.5 fidelity: delta record: wrote anchor (\S+) \(")
DIFF_ID_RE = re.compile(r" diff-id=([0-9a-f]{40})\b")
UNTIL_RE = re.compile(r"^\d{8}-\d{6}$")
CANDIDATES = (
    ("MAX_DELTA_LINES", (250, 300, 350, 400, 600, 700, 1000)),
    ("MAX_DELTA_RATIO", (0.55, 0.6, 0.75, 1.0)),
    ("MAX_DELTA_FILES", (10, 12, 16)),
)
PLAN_HASH, ANCHOR_DIFF, CURRENT_DIFF = "a" * 64, "c" * 40, "b" * 40
STICKY = f"**Reviewed diff:** {ANCHOR_DIFF}\n**Plan hash:** {PLAN_HASH}\n"


def _until(value):
    if not UNTIL_RE.match(value):
        raise argparse.ArgumentTypeError(f"want YYYYMMDD-HHMMSS, got {value!r}")
    return value


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def _outcome(log):
    """The first delta outcome in an audit.log: a decline reason, "admitted", or None."""
    for line in log.splitlines():
        m = DECLINED_RE.search(line)
        if m:
            return m.group(1)
        if ADMITTED_RE.search(line):
            return "admitted"
    return None


def _saved_diff_matches(fd, run_dir):
    """False when the run logged a diff-id that differs from the patch-id of its saved
    diff.patch. runner.py saves the post-rebase diff but checks the pre-rebase one, so such
    a run replays on input the live run never saw. A run with no logged id passes."""
    log = _read(os.path.join(run_dir, "audit.log")) or ""
    logged = DIFF_ID_RE.search(log)
    if not logged:
        return True
    saved = _read(os.path.join(run_dir, "fidelity-packet", "diff.patch")) or ""
    return fd.fidelity.diff_patch_id(saved) == logged.group(1)


def _runs(out_dir, until):
    """[(slug, stamp, dir)] in stamp order; runs stamped after `until` are dropped."""
    runs = []
    for d in glob.glob(os.path.join(out_dir, "live-*")):
        m = RUN_RE.match(os.path.basename(d))
        if m and (until is None or m.group(2) <= until):
            runs.append((m.group(1), m.group(2), d))
    return sorted(runs, key=lambda r: (r[1], r[2]))


def _replayer(fd, rc, anchor_dir, run_dir):
    """A zero-arg callable returning the replayed outcome, or None when an input is missing."""
    packet = os.path.join(run_dir, "fidelity-packet")
    prior = _read(os.path.join(anchor_dir, "fidelity-packet", "diff.patch"))
    current = _read(os.path.join(packet, "diff.patch"))
    plan = _read(os.path.join(packet, "plan.md"))
    if not prior or not current or plan is None:
        return None
    prior_ids, current_ids = rc.per_file_patch_ids(prior), rc.per_file_patch_ids(current)
    if not prior_ids or not current_ids:
        return None
    record = {"anchor": {"run_id": os.path.basename(anchor_dir), "verdict": "READY",
                         "per_file_ids": prior_ids, "diff_id": ANCHOR_DIFF},
              "pr_number": 1, "version": "replay", "plan_hash": PLAN_HASH, "deltas": []}

    def replay():
        _ctx, reason = fd.eligibility(
            live=True, state_dir="replay", record=record, pr_number=1, version="replay",
            plan_hash=PLAN_HASH, diff_id=CURRENT_DIFF, current_per_file_ids=current_ids,
            sticky_body=STICKY, plan_text=plan, current_diff=current)
        return "admitted" if reason is None else reason
    return replay


def _fmt(label, names):
    return f"{label}: {len(names)}" + (f" {sorted(names)}" if names else "")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness-root", required=True)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--until", type=_until, default=None)
    args = ap.parse_args(argv)
    root = os.path.abspath(args.harness_root)
    out_dir = args.out_dir or os.path.join(root, "out")
    if not os.path.isdir(out_dir):
        print(f"no corpus: {out_dir} is not a directory "
              "(out/ exists only in the main checkout)", file=sys.stderr)
        return 2
    sys.path.insert(0, root)
    from harness import fidelity_delta as fd, reviewcache as rc  # noqa: E402

    anchors, cases, unreplayable = {}, [], []
    for slug, _stamp, run_dir in _runs(out_dir, args.until):
        name = os.path.basename(run_dir)
        log = _read(os.path.join(run_dir, "audit.log")) or ""
        logged = _outcome(log)
        if logged in SIZE_REASONS or logged == "admitted":
            anchor = anchors.get(slug)
            anchor_dir = anchor and os.path.join(out_dir, anchor)
            replay = (anchor and _saved_diff_matches(fd, anchor_dir)
                      and _saved_diff_matches(fd, run_dir)
                      and _replayer(fd, rc, anchor_dir, run_dir))
            if replay:
                cases.append((name, logged, replay))
            else:
                unreplayable.append(name)
        written = ANCHOR_RE.findall(log)
        if written:
            anchors[slug] = written[-1]

    mismatched = [(name, got) for name, logged, replay in cases
                  if (got := replay()) != logged]
    rule_drift = [name for name, got in mismatched if got == DRIFT_REASON]
    parity_break = [name for name, got in mismatched if got != DRIFT_REASON]
    size = [c for c in cases if c[1] in SIZE_REASONS]
    print(f"replayed: {len(cases)} (size-declined {len(size)}, "
          f"admitted {len(cases) - len(size)})")
    print(_fmt("unreplayable", unreplayable))
    print(_fmt("rule-drift", rule_drift))
    print(_fmt("parity-break", parity_break))
    # A parity-break run already disagrees with its log, so no candidate gets credit for it.
    candidates = [c for c in size if c[0] not in parity_break]
    for const, values in CANDIDATES:
        for value in values:
            with mock.patch.object(fd, const, value):
                unlocked = [name for name, _logged, replay in candidates
                            if replay() == "admitted"]
            print(_fmt(f"{const}={value} unlock", unlocked))
    return 1 if parity_break else 0


if __name__ == "__main__":
    sys.exit(main())
