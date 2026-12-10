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


def c(body, assoc="OWNER", cid=1):
    return {"id": cid, "author_association": assoc, "body": body}


def comment(verdict="Works", reason="", head=HEAD):
    return ov.render_comment(verdict, reason, head, "Open Standings and see the table", "saw it")


def raw(vline, head=HEAD):
    return (f"{ov.MARKER}\n**Outcome verdict:** {vline}\n**Head:** {head}\n"
            "**Outcome line:** x\n**What I saw:** y\n")


def test_state_works_on_current_head():
    assert ov.state_from_comments([c(comment())], HEAD) == "works"


def test_state_broken():
    assert ov.state_from_comments([c(comment("Broken", "table empty"))], HEAD) == "broken"


def test_state_could_not_check_never_passes():
    body = comment("Could not check", "stack down")
    assert ov.state_from_comments([c(body)], HEAD) == "could-not-check"
    assert ov.VERDICT_STATE["Could not check"] != "works"


def test_state_stale_when_head_differs():
    assert ov.state_from_comments([c(comment(head=OLD))], HEAD) == "stale"


def test_state_missing_without_comment():
    assert ov.state_from_comments([], HEAD) == "missing"
    assert ov.state_from_comments([c("unrelated comment")], HEAD) == "missing"


def test_state_garbled_marker_without_verdict():
    assert ov.state_from_comments([c(ov.MARKER + "\nhello")], HEAD) == "garbled"
    # A verdict without a head is garbled too.
    assert ov.state_from_comments([c(ov.MARKER + "\n**Outcome verdict:** Works\n")], HEAD) == "garbled"


@pytest.mark.parametrize("vline", ["Worked", "works", "could not check", "Works: but slow",
                                   "broken: table empty", "could not check: stack down",
                                   "WORKS"])
def test_near_miss_verdict_words(vline):
    assert ov.state_from_comments([c(raw(vline))], HEAD) == "garbled"


def test_near_miss_verdict_label_case():
    body = raw("Works").replace("**Outcome verdict:**", "**outcome verdict:**")
    assert ov.state_from_comments([c(body)], HEAD) == "garbled"


def test_untrusted_author_ignored():
    assert ov.state_from_comments([c(comment(), assoc="CONTRIBUTOR")], HEAD) == "missing"
    assert ov.state_from_comments([c(comment(), assoc="NONE")], HEAD) == "missing"


def test_newest_trusted_comment_wins():
    comments = [c(comment("Broken", "x"), cid=1), c(comment(), cid=2),
                c(comment("Broken", "fake"), assoc="CONTRIBUTOR", cid=3)]
    assert ov.state_from_comments(comments, HEAD) == "works"
    comments.append(c(comment("Could not check", "later run"), cid=4))
    assert ov.state_from_comments(comments, HEAD) == "could-not-check"


def test_quoted_marker_is_not_a_verdict_comment():
    quoting = f"The bot posts `{ov.MARKER}` on each PR."
    pasted = "Example:\n" + comment()
    assert ov.state_from_comments([c(quoting)], HEAD) == "missing"
    assert ov.state_from_comments([c(pasted)], HEAD) == "missing"
    # A later quoting comment does not displace the real verdict.
    assert ov.state_from_comments([c(comment(), cid=1), c(quoting, cid=2)], HEAD) == "works"


def test_needs_outcome_paths():
    assert ov.needs_outcome(["README.md", "ibl5/docs/x.md", "bin/foo"]) is False
    assert ov.needs_outcome(["ibl5/classes/X.php"]) is True
    assert ov.needs_outcome(["engine/sim.go"]) is False
    assert ov.needs_outcome(["zzz/unknown"]) is True
    assert ov.needs_outcome([]) is False
    assert ov.needs_outcome(["README.md", "ibl5/modules/Standings/index.php"]) is True


def test_changed_files_includes_rename_source(tmp_path):
    fake = tmp_path / "gh"
    page = json.dumps([
        {"filename": "ibl5/docs/Old.php.txt", "status": "renamed",
         "previous_filename": "ibl5/modules/News/index.php"},
        {"filename": "README.md", "status": "modified"},
    ])
    fake.write_text(f"#!/bin/sh\ncat <<'EOF'\n{page}\nEOF\n")
    fake.chmod(0o755)
    files = ov.changed_files(5, gh=str(fake))
    assert files == ["ibl5/docs/Old.php.txt", "ibl5/modules/News/index.php", "README.md"]
    assert ov.needs_outcome(files) is True


def test_needs_outcome_missing_exempt_file_raises(tmp_path):
    with pytest.raises(OSError):
        ov.needs_outcome(["x"], exempt_file=tmp_path / "nope.txt")


def test_render_parse_round_trip():
    p = ov.parse_comment(comment("Broken", "the table is empty"))
    assert p.verdict == "Broken" and p.reason == "the table is empty" and p.head == HEAD
    assert p.outcome_line == "Open Standings and see the table"


def _run(args, **kw):
    return subprocess.run([WRAPPER, *args], capture_output=True, text=True, **kw)


def test_cli_exit_codes(tmp_path):
    works = tmp_path / "w.md"
    works.write_text(comment())
    broken = tmp_path / "b.md"
    broken.write_text(comment("Broken", "nope"))
    r = _run(["state", "--comment-file", str(works), "--head", HEAD])
    assert r.returncode == 0 and r.stdout.strip() == "works"
    r = _run(["state", "--comment-file", str(broken), "--head", HEAD])
    assert r.returncode == 1 and r.stdout.strip() == "broken"
    r = _run(["state", "--comment-file", str(works), "--head", OLD, "--json"])
    assert r.returncode == 1
    assert json.loads(r.stdout) == {"state": "stale", "verdict": "Works", "head": HEAD,
                                    "saw": "saw it"}
    assert _run(["state", "--bogus"]).returncode == 2
    assert _run(["nope"]).returncode == 2
    assert _run(["needs", "README.md"]).returncode == 3
    assert _run(["needs", "ibl5/classes/X.php"]).returncode == 0
    assert _run(["needs"]).returncode == 2
    garbage = tmp_path / "g.md"
    garbage.write_text("hello")
    assert _run(["post", "--pr", "1", "--file", str(garbage)]).returncode == 1


def test_fetch_failure_is_missing(tmp_path, capsys):
    fake = tmp_path / "gh"
    fake.write_text("#!/bin/sh\necho boom >&2\nexit 1\n")
    fake.chmod(0o755)
    assert ov.state_for_pr(5, HEAD, gh=str(fake)) == "missing"
    assert "boom" in capsys.readouterr().err
    bad = tmp_path / "gh2"
    bad.write_text("#!/bin/sh\necho 'not json'\n")
    bad.chmod(0o755)
    assert ov.state_for_pr(5, HEAD, gh=str(bad)) == "missing"


def test_fetch_paginated_pages_concatenate(tmp_path):
    fake = tmp_path / "gh"
    p1 = json.dumps([c(comment("Broken", "x"), cid=1)])
    p2 = json.dumps([c(comment(), cid=2)])
    fake.write_text(f"#!/bin/sh\ncat <<'EOF'\n{p1}{p2}\nEOF\n")
    fake.chmod(0o755)
    assert ov.state_for_pr(5, HEAD, gh=str(fake)) == "works"
