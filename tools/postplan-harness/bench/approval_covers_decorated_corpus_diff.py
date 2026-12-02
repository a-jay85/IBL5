"""Old-vs-new approval_covers and _finding_cited verdicts for backlog#2107.

Replays the issue's probe table, then every owner-approved PR's kept span against its own
findings and every [unplanned-scope] sticky-verdict line. Exit 0 clean; 1 on a
False->True flip, a monotonic violation or a probe mismatch; 2 on a usage error; 3 when
own-PR True->False flips exceed half the own-PR old-True verdicts; 4 when the corpus is missing.
"""
from __future__ import annotations

import argparse
import importlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import unplanned_scope as new  # noqa: E402

G1 = ["README.md", "ibl5/docs/README.md", "bin/ok.sh"]
G2 = [".github/workflows/human-signoff.yml", "bin/ok.sh"]
H = "human-signoff.yml"
A1, A2 = "`bin/ok.sh` `README.md`", "`bin/ok.sh`"
PROBE = ([(n, G1, A1, False) for n in (
    "../docs/README.md", "./docs/README.md", ".../docs/README.md", "ibl5/.../docs/README.md",
    "./README.md", "../README.md", "b/README.md", "/abs/x/README.md", "docs/../README.md",
    "…/docs/README.md")] + [("`README.md`", G1, A1, True), ("__init__.py", G2, A2, True),
    ("human-signoff.yaml", G2, A2, True), (f"{H}.bak", G2, A2, True)]
    + [(n, G2, A2, False) for n in (
        f"_{H}_", f"~~{H}~~", f"{H}@HEAD", f"{H}-based", f"...{H}", f"{H}~", f"+{H}", f"@{H}",
        f"a/b_{H}", f"{H}/x", "human​-signoff.yml", H.upper(), "human‑signoff.yml",
        H, f"**{H}**", f"*{H}*", f"`{H}`-based", f"{H}.", f"{H}:12",
        f"{H}#L12", f"{H}'s", f"({H})", "human-signoff.yml–based")])


def load_old(base):
    # Run from the repo top: from a subdirectory, git archive filters the tree by that prefix.
    top = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=True).stdout.strip()
    tar = subprocess.run(["git", "-C", top, "archive", f"{base}:tools/postplan-harness/harness"],
                         capture_output=True, check=True).stdout
    pkg_dir = Path(tempfile.mkdtemp(prefix="ac2107-")) / "oldharness"
    pkg_dir.mkdir()
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        tf.extractall(pkg_dir)
    pkg = types.ModuleType("oldharness")
    pkg.__path__ = [str(pkg_dir)]
    sys.modules["oldharness"] = pkg
    return importlib.import_module("oldharness.unplanned_scope")


def default_out_dir():
    common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute",
                             "--git-common-dir"], capture_output=True, text=True, check=True).stdout
    return Path(common.strip()).parent / "tools" / "postplan-harness" / "out"


def covers(mod, text, span, changed):
    approval = mod.OwnerApproval(words="corpus", kept_span=span, created_at="")
    return mod.approval_covers(text, approval, changed)


def mono_ok(old_named, new_named):
    return new_named is None or (old_named is not None and old_named <= new_named)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="origin/master")
    ap.add_argument("--gh-dir", required=True)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args(argv)
    gh = Path(a.gh_dir)
    out = Path(a.out_dir) if a.out_dir else default_out_dir()
    prs = sorted(gh.glob("pr-*.json"))
    if not prs or not out.is_dir():
        print(f"no corpus: {gh}/pr-*.json or {out}/ missing", file=sys.stderr)
        return 4
    old = load_old(a.base)
    bad = 0
    for name, changed, approved, want in PROBE:
        text = f"- [BLOCKING] [unplanned-scope] edits to `bin/ok.sh` and {name} are unplanned"
        o = covers(old, text, f"- Edit ({approved})", changed)
        n = covers(new, text, f"- Edit ({approved})", changed)
        bad += n is not want
        print(f"PROBE old={o} new={n} want={want} {name!r}")
    sticky = {}
    for f in out.glob("*/sticky-verdict-*.md"):
        m = re.search(r"sticky-verdict-(\d+)\.md$", f.name)
        if m:
            lines = {ln.strip() for ln in f.read_text(errors="replace").splitlines() if new.UNPLANNED_TAG in ln}
            sticky.setdefault(int(m.group(1)), set()).update(lines)
    findings = set().union(*sticky.values()) if sticky else set()
    cases = []
    for p in prs:
        d = json.loads(p.read_text())
        changed = [f["path"] for f in d.get("files") or []]
        for c in d.get("comments") or []:
            body = c.get("body") or ""
            b, e = body.find(new.APPROVAL_KEPT_BEGIN), body.find(new.APPROVAL_KEPT_END)
            if 0 <= b < e:
                cases.append((d["number"], changed, body[b + len(new.APPROVAL_KEPT_BEGIN):e].strip()))
    f2t = t2f = own_true = own_t2f = mono = pairs = 0
    for pr, changed, span in cases:
        own = set(sticky.get(pr, ())) | {ln.strip() for ln in span.splitlines() if ln.strip().startswith("-")}
        for text in own | findings:
            mono += not mono_ok(old._finding_cited(text, changed), new._finding_cited(text, changed))
            o, n = covers(old, text, span, changed), covers(new, text, span, changed)
            pairs += 1
            f2t += (not o) and n
            own_true += o and text in own
            if o and not n:
                t2f += 1
                if text in own:
                    own_t2f += 1
                    print(f"TRUE_TO_FALSE pr={pr} {text[:160]}")
    print(f"PRS={len(prs)} SPANS={len(cases)} FINDINGS={len(findings)} PAIRS={pairs} "
          f"OWN_TRUE={own_true} OWN_T2F={own_t2f} CROSS_T2F={t2f - own_t2f}")
    print(f"FALSE_TO_TRUE={f2t} MONO_VIOLATIONS={mono} PROBE_MISMATCH={bad}")
    if f2t or mono or bad:
        return 1
    return 3 if own_true and own_t2f * 2 > own_true else 0


if __name__ == "__main__":
    sys.exit(main())
