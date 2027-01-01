"""bin/reviewer-eval seat: score the /pr-review A and E seats offline."""
import io
import json
import os
import re
import shutil
from pathlib import Path

import pytest

from harness import pr_review_seats as seats
from harness import reviewer_eval as rev
from harness.state import Finding, HarnessError
from tests.test_reviewer_eval import (DAY, NOW, _bug, _clean, _commit, _mk_repo,
                                      _vcorpus)

SEATS_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "reviewer-eval" / "seats"
CHECKOUT = Path(__file__).resolve().parents[3]
META = "severity: important · pre-existing: no · bug class: off-by-one · other instances: none"


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def _assert_unclear(text, place, agent="A"):
    """The line that names `place` is no finding. It is reported as unclear, so it is not lost."""
    findings, unclear = seats.parse_reply(text, agent)
    path, line = place.rsplit(":", 1)
    assert (path, int(line)) not in [(f.path, f.line) for f in findings]
    assert any(place in ln for ln in unclear), unclear

def test_parser_manifest_matches():
    out = io.StringIO()
    rc = seats.check_manifest(SEATS_DIR, out)
    assert rc == 0, out.getvalue()
    assert "mismatched=0" in out.getvalue().splitlines()[-1]


def test_parser_manifest_rejects_unlisted_output(tmp_path):
    copy = tmp_path / "seats"
    shutil.copytree(SEATS_DIR, copy)
    (copy / "unlisted.txt").write_text("nothing here\n")
    out = io.StringIO()
    assert seats.check_manifest(copy, out) == 1
    assert "unlisted.txt: not listed in manifest.json" in out.getvalue()
    (copy / "unlisted.txt").unlink()
    (copy / "e-fenced.txt").unlink()
    out = io.StringIO()
    assert seats.check_manifest(copy, out) == 1
    assert "e-fenced.txt: listed in manifest.json but missing" in out.getvalue()


def test_parser_near_miss_prose_has_no_findings():
    text = (SEATS_DIR / "near-miss-prose.txt").read_text()
    assert seats.parse_seat_output(text, "A") == []
    # A metadata line after near-miss text takes no location from it.
    [found] = seats.parse_seat_output(f"{text}\n{META}\n", "A")
    assert (found.path, found.line) == ("", 0)


def test_parser_numbered_evidence_is_not_a_finding():
    text = (SEATS_DIR / "a-evidence-only.txt").read_text()
    assert seats.parse_seat_output(text, "A") == []


@pytest.mark.parametrize("line", [
    "severity: important|nit · pre-existing: yes|no · bug class: <kebab-case> · other instances: none",
    "severity: high · pre-existing: no · bug class: x · other instances: none",
    "severity: important · pre-existing: no · bug class: x",
], ids=["template-echo", "severity-high", "no-other-instances"])
def test_parser_malformed_metadata_raises(line):
    with pytest.raises(rev.EvalUsageError) as exc:
        seats.parse_seat_output(f"ibl5/classes/Foo.php:3 — broken — input\n{line}\n", "E")
    assert str(exc.value) == f"malformed metadata line: {line[:120]}"


@pytest.mark.parametrize("text, first", [
    ("1. `ibl5/classes/Foo.php:10`: inverted guard.\n",
     "1. `ibl5/classes/Foo.php:10`: inverted guard."),
    ("1. `ibl5/classes/Foo.php:10`: inverted guard.\n"
     "2. `ibl5/classes/Bar.php:20`: skips a row.\n" + META + "\n",
     "1. `ibl5/classes/Foo.php:10`: inverted guard."),
    ("1. `ibl5/classes/Foo.php:10`: inverted guard.\n" + META + "\n"
     "2. `ibl5/classes/Bar.php:20`: skips a row.\n",
     "2. `ibl5/classes/Bar.php:20`: skips a row."),
], ids=["only-entry", "first-of-two", "after-last-metadata"])
def test_parser_missing_metadata_raises(text, first):
    with pytest.raises(rev.EvalUsageError) as exc:
        seats.parse_seat_output(text, "A")
    assert str(exc.value) == f"entry without a metadata line: {first}"


@pytest.mark.parametrize("title", [
    "**2b. The empty message is short.**",
    "A second, smaller thing.",
], ids=["numbered-title", "plain-title"])
def test_parser_self_check_lines_do_not_locate_the_next_finding(title):
    nit = META.replace("important", "nit")
    text = ("`ibl5/classes/View.php:90`\n" + META + "\n"
            "\u21b3 Deeper: `ibl5/classes/Repository.php:29-54`. Changed: no.\n"
            "Wrong if: it differs. Tested: `ibl5/classes/Service.php:7` \u2192 it does not.\n"
            f"{title}\n`ibl5/classes/View.php:62`\n{nit}\n")
    found = seats.parse_seat_output(text, "A")
    assert [(f.path, f.line) for f in found] == [("ibl5/classes/View.php", 90),
                                                 ("ibl5/classes/View.php", 62)]


@pytest.mark.parametrize("entry, where", [
    ("### 1. `bin/x.sh`, wrong guard (about line 154)\n- see `bin/check-plan:12`",
     ("bin/x.sh", 154)),
    ("### 1. `bin/wt-new`, wrong guard (about line 154)\n- see `bin/check-plan:12`",
     ("bin/wt-new", 154)),
    ("I read `ibl5/classes/Other.php:5` first.\n`ibl5/classes/Repo.php:312`\nIt drops a row.",
     ("ibl5/classes/Repo.php", 312)),
    ("### 1. Dropped row\n`ibl5/classes/Repo.php:312`\n- `ibl5/classes/Api.php:40` \u2014 calls it",
     ("ibl5/classes/Repo.php", 312)),
    ("### 1. `ibl5/classes/Repo.php:312` \u2014 dropped row\n"
     "- `ibl5/classes/Api.php:40` \u2014 calls it",
     ("ibl5/classes/Repo.php", 312)),
], ids=["title-in-words", "title-in-words-no-extension", "preamble-citation", "bullet-under-bare-line", "bullet-under-title"])
def test_parser_body_citations_do_not_move_the_finding(entry, where):
    [found] = seats.parse_seat_output(f"{entry}\n{META}\n", "A")
    assert (found.path, found.line) == where


REAL = f"### 1. Dropped row\n`a.js:10`\n{META}\n"


@pytest.mark.parametrize("first, want", [
    ("No SQL issues. The view at `a/x.php:10` echoes raw input.", ("a/x.php", 10)),
    ("The view at `a/x.php:10` echoes raw input. No SQL issues.", ("a/x.php", 10)),
    ("No SQL issues. The query at `a/x.php:10` is bound.\nThe cast at `b/y.php:4` is lost.",
     ("b/y.php", 4)),
])
def test_clean_sentence_keeps_the_finding_after_it(first, want):
    found = seats.parse_seat_output(f"## 2. Bug detection\n\n{first}\n{META}\n", "a")
    assert [(f.path, f.line) for f in found] == [want]


@pytest.mark.parametrize("text", [
    "1. The cast at `a/x.php:10` is lost and wins read 0.\n\nNo other issues.\n",
    "## 2. Bug detection\n\nThe cast at `a/x.php:10` is lost. No other issues.\n",
    "The cast at `a/x.php:10` is lost and wins read 0.\n\nNo further problems found.\n",
])
def test_no_other_issues_does_not_hide_a_line_without_metadata(text):
    _assert_unclear(text, "a/x.php:10")


@pytest.mark.parametrize("text", [
    "1. The query at `a/x.php:10` uses the index.\n\nNo issues found.\n",
    "None.\n\nThe query at `a/x.php:10` uses the index. No other issues.\n",
    "No other issues.\n",
])
def test_a_clean_reply_with_checked_places_stays_clean(text):
    assert seats.parse_seat_output(text, "a") == []


@pytest.mark.parametrize("evidence", [
    "1. `ibl5/classes/Repo.php:40`: no issue.",
    "- `bin/wt-up:12` \u2014 I did not check this caller.",
    "**`ibl5/classes/Repo.php:40`** not checked.",
    "What I checked:\n1. `ibl5/classes/Repo.php:40`: the join is on the key.\n"
    "2. `ibl5/classes/Repo.php:50`: the index is used.",
    "### Not confirmed\n- `bin/wt-up:12` \u2014 the caller may pass an empty name.",
    "**Not verified:**\n- `bin/lib/h.sh:4` \u2014 the caller may pass an empty name.",
    "I could not verify:\n- `bin/lib/h.sh:4` \u2014 the caller may pass an empty name.",
    "## Gaps\n- `bin/lib/h.sh:4` \u2014 the caller may pass an empty name.",
    "## Limitations\n- `bin/lib/h.sh:4` \u2014 the caller may pass an empty name.",
], ids=["no-issue", "unchecked-contract", "bold", "checked-list", "unconfirmed-list",
        "not-verified", "could-not-verify", "gaps", "limitations"])
def test_parser_evidence_line_keeps_the_real_findings(evidence):
    for text in (f"{REAL}\n{evidence}\n", f"{evidence}\n\n{REAL}"):
        assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a.js", 10)]


@pytest.mark.parametrize("title", [
    "### Section 1: Architectural fitness", "**Section 1: Architectural fitness**",
    "## 3. Database performance", "**3. Database performance**",
])
def test_parser_section_summary_that_cites_a_place_is_not_a_finding(title):
    for cited in ("The query at `a/Repo.php:40` stays in the repository.",
                  "`a/Repo.php:40` uses the `season_year` index."):
        text = f"{REAL}\n{title}\n{cited}\n"
        assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a.js", 10)]


def test_section_names_match_the_agent_file():
    text = (CHECKOUT / FILE_A).read_text(encoding="utf-8")
    assert tuple(m["title"] for m in map(seats._SECTION_RE.match, text.splitlines()) if m
                 ) == seats.SECTION_NAMES


@pytest.mark.parametrize("title", [
    "**Guard inverted** in `a/Foo.php` (line 10)", "**Guard inverted in `a/Foo.php` (line 10)**",
    "**Guard inverted** \u2014 `a/Foo.php`, lines 10-12.",
])
def test_parser_bold_title_that_gives_its_line_in_words(title):
    [found] = seats.parse_seat_output(f"{title}\nSee also `b/z.php:4`.\n{META}\n", "A")
    assert (found.path, found.line) == ("a/Foo.php", 10)
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(f"{REAL}\n{title}\nA negative id passes.\n", "A")


def test_parser_bold_detail_with_a_line_in_words_opens_no_entry():
    text = f"**Cast lost** (`a.php:3`)\n**Fix:** cast it in `b.php` (line 9)\n{META}\n"
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line) == ("a.php", 3)


@pytest.mark.parametrize("entry", [
    "### Section 1: `a.php:40` drops a row",
    "### Section 1: Fitness\n1. `a.php:40`: drops a row.",
], ids=["place-in-title", "numbered-below"])
def test_parser_finding_in_a_section_still_needs_metadata(entry):
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(f"{REAL}\n{entry}\n", "A")
    _assert_unclear(f"{REAL}\n### Section 1: Fitness\n**Dropped row**\n"
                    "The loop at `a.php:40` skips it.\n", "a.php:40")


@pytest.mark.parametrize("line", [
    "1. `a.php:40`: not checked for null, so a new player crashes the page.",
    "1. `a.php:40`: no issue is raised when the save fails.",
    "**Not checked for null**\n1. `a.php:40`: a new player crashes the page.",
], ids=["not-checked-for", "no-issue-is", "bug-title"])
def test_parser_bug_worded_like_evidence_still_needs_metadata(line):
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(f"{REAL}\n{line}\n", "A")


def test_parser_finding_under_an_evidence_title_keeps_its_place():
    [found] = seats.parse_seat_output(f"Evidence:\n1. `a.php:40`: drops a row.\n{META}\n", "A")
    assert (found.path, found.line) == ("a.php", 40)


@pytest.mark.parametrize("title", [
    "**1. Listener added twice.**\n`a.js:10`",
    "**Listener added twice.**\n`a.js:10`",
    "### 1. Listener added twice\n`a.js:10`",
    "### 1. `a.js:10` \u2014 listener added twice",
    "**1. Listener added twice at `a.js:10`.**",
    "a.js:10 \u2014 listener added twice",
], ids=["bold-number", "bold", "heading", "heading-place", "bold-mid-place", "contract"])
@pytest.mark.parametrize("body", [
    "1. `b.js:99` fires the swap.",
    "1. Open the page.\n2. `b.js:99` fires the swap.\n3. `c.js:5` adds it again.",
    "```bash\n# b.js:99 fires the swap\n1. b.js:98 too\n```",
], ids=["one-step", "steps", "fenced-comment"])
def test_parser_body_lines_do_not_start_a_finding(title, body):
    [found] = seats.parse_seat_output(f"{title}\nTo reproduce:\n{body}\n{META}\n", "A")
    assert (found.path, found.line) == ("a.js", 10)


_NO_META = "**2. Row skipped.**\n`b.js:99`"
_PHP_BLOCK = "```php\n$x = 1;\n```"


@pytest.mark.parametrize("wrapped", [
    f"```\n{REAL}\n```", f"```markdown\n{REAL}\n```", f"````\n{REAL}\n````",
    f"```\n**1. Added twice.**\n`a.js:10`\n{_PHP_BLOCK}\n{META}\n```",
], ids=["bare", "info", "long", "own-code"])
@pytest.mark.parametrize("code", [_PHP_BLOCK, "```\n$x = 1;\n```"], ids=["info", "bare"])
def test_parser_wrapping_fence_does_not_hide_a_later_finding(wrapped, code):
    assert len(seats.parse_seat_output(f"{wrapped}\n\n{code}\n", "A")) == 1
    with pytest.raises(rev.EvalUsageError):
        seats.parse_seat_output(f"{wrapped}\n\n{_NO_META}\n\n{code}\n", "A")


@pytest.mark.parametrize("body", ["#### `b.js:99`\nThe caller.", "**`b.js:99`** is the caller."],
                         ids=["deeper-heading", "bold-line"])
def test_parser_minor_heading_stays_in_the_body(body):
    [found] = seats.parse_seat_output(f"### 1. Added twice\n`a.js:10`\n{body}\n{META}\n", "A")
    assert (found.path, found.line) == ("a.js", 10)


@pytest.mark.parametrize("text, first", [
    # `2.` with no `1.` step before it is the next entry, so the first one lost its metadata line.
    ("**1. Added twice.**\n`a.js:10`\n\n2. `b.js:99`: skips a row.\n" + META,
     "**1. Added twice.**"),
    ("### 1. Added twice\n`a.js:10`\n\n## Bugs\n1. `b.js:99`: skips a row.\n" + META,
     "### 1. Added twice"),
    ("**Cast lost** (`a.js:10`)\n**Added twice** (`b.js:99`)\n" + META,
     "**Cast lost** (`a.js:10`)"),
    ("1. Cast lost (`a.js:10`)\n2. Added twice (`b.js:99`)\n" + META,
     "1. Cast lost (`a.js:10`)"),
    ("### 1. Cast lost\n**File:** `a.js:10`", "### 1. Cast lost"),
], ids=["next-number", "next-section", "bold-titles", "numbered-titles", "file-label"])
def test_parser_titled_entry_without_metadata_raises(text, first):
    with pytest.raises(rev.EvalUsageError) as exc:
        seats.parse_seat_output(text + "\n", "A")
    assert str(exc.value).startswith(f"entry without a metadata line: {first}")


@pytest.mark.parametrize("name", ["a-heading-title.txt", "a-smoke.txt"])
def test_parser_saved_reply_without_its_metadata_raises(name):
    lines = (SEATS_DIR / name).read_text().splitlines()
    metas = [i for i, ln in enumerate(lines) if ln.replace("*", "").strip().startswith("severity:")]
    assert len(metas) >= 2
    for lost in (metas[:1], metas[-1:], metas):
        text = "\n".join(ln for i, ln in enumerate(lines) if i not in lost)
        with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
            seats.parse_seat_output(text, "A")


@pytest.mark.parametrize("title", [
    "**Cast lost** (`ibl5/b.php:20`)",
    "**Cast lost** (`ibl5/b.php:20`): the sum is a string.",
    "**Cast lost at `ibl5/b.php:20`**",
    "**Input not cast** (`ibl5/b.php:20`)",
    "- **Cast lost** (`ibl5/b.php:20`)",
    "- **Cast lost** \u2014 `ibl5/b.php:20`",
    "**Cast lost** in `ibl5/b.php:20-24`.",
], ids=["bold", "bold-then-text", "in-bold", "detail-word", "bulleted", "bulleted-dash", "bold-in"])
def test_parser_titled_place_beats_the_text_around_it(title):
    text = (f"I compared this with `ibl5/Repo.php:12`.\n{title}\n"
            f"**Caller** (`ibl5/c.php:7`)\n- **Fix** (`ibl5/d.php:8`)\n{META}\n")
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line, found.body) == ("ibl5/b.php", 20, title)


@pytest.mark.parametrize("label", [
    "**File:** `a.php:312`", "File: `a.php:312`", "- **Location**: `a.php:312`", "`File: a.php:312`",
    "**Location: a.php:312-315**",
    "**File:** `a.php:312` (also `:44`)", "**File:** `a.php:312`, in `run()`",
    "- **Location:** `a.php:312` and `c.php:9`", "**Files:** `a.php:312`, `c.php:9`",
    "**Where:** `a.php:312`", "**Path:** `a.php:312`", "Line: `a.php:312`",
    "**File:** `a.php` (line 312), in `run()`", "**File:** [`a.php:312`](https://x.test/a)",
])
def test_parser_labelled_place_beats_an_earlier_citation(label):
    [found] = seats.parse_seat_output(
        f"### 1. Dropped row\nCaller `b.php:4` passes null.\n{label}\n{META}\n", "A")
    assert (found.path, found.line) == ("a.php", 312)


def test_parser_detail_line_over_a_labelled_place_opens_no_entry():
    [found] = seats.parse_seat_output(
        f"`t.php:1`: null\n**Fix:** cast at `d.php:8`\n**Where:** `a.php:3`\n{META}\n", "A")
    assert (found.path, found.line) == ("t.php", 1)


@pytest.mark.parametrize("line", [
    "The file: `a.php:312` is the caller.", "Fix: `a.php:312` needs a cast.",
    "**File:** the caller is `a.php:312`.",
])
def test_parser_other_line_does_not_beat_an_earlier_citation(line):
    [found] = seats.parse_seat_output(
        f"### 1. Dropped row\nThe sum in `b.php:4` is null.\n{line}\n{META}\n", "A")
    assert (found.path, found.line) == ("b.php", 4)


@pytest.mark.parametrize("text, where", [
    ("I compared it with `ibl5/A.php:10`.\n\n**Listener bound twice**\n"
     "`ibl5/a.js:132` binds it again.", ("ibl5/a.js", 132)),
    ("I compared it with `ibl5/A.php:10`.\n\n**Listener bound twice**\n"
     "Each swap binds it again at `ibl5/a.js:132`.", ("ibl5/a.js", 132)),
    ("I compared it with `ibl5/A.php:10`.\n\n`ibl5/a.js:132` binds it again.",
     ("ibl5/a.js", 132)),
    ("`ibl5/a.js:132`: bound twice.\n- `ibl5/b.js:9` \u2014 fires the swap", ("ibl5/a.js", 132)),
    ("### 1. Guard differs from `ibl5/A.php:10`\n**Location:** `ibl5/a.js:132`",
     ("ibl5/a.js", 132)),
    ("### 1. Guard differs from `ibl5/A.php:10`\nIt passes null.\nFile: `ibl5/a.js:132`",
     ("ibl5/a.js", 132)),
    ("### 1. Bound twice at `ibl5/a.js:132`\nThe caller:\n`ibl5/b.js:9`", ("ibl5/a.js", 132)),
], ids=["led-line-under-bold", "place-in-bold-text", "led-line", "colon-led", "heading-then-label",
        "heading-then-later-label", "heading-then-later-bare"])
def test_parser_cited_file_does_not_take_the_finding(text, where):
    [found] = seats.parse_seat_output(f"{text}\n{META}\n", "A")
    assert (found.path, found.line) == where


@pytest.mark.parametrize("heading", [
    "### Section 2: Bug detection", "## Findings", "### 2. Bug detection", "## Bug detection",
    "# Review findings", "## **Issues found:**", "**Section 2: Bug detection**",
])
@pytest.mark.parametrize("title", [
    "1. Null deref in `a.php:3`", "**Null deref**\nThe read in `a.php:3` has no guard.",
    "`a.php:3` reads null.",
], ids=["numbered", "bold", "led-line"])
def test_parser_section_heading_does_not_take_the_finding(heading, title):
    [found] = seats.parse_seat_output(
        f"{heading}\nI compared it with `b.php:7`.\n\n{title}\n{META}\n", "A")
    assert (found.path, found.line, found.body) == ("a.php", 3, title.split("\n")[0])


def test_parser_finding_heading_keeps_its_numbered_steps():
    [found] = seats.parse_seat_output(
        "## Findings\n\n### Null deref on an empty row\nThe read in `a.php:3` has no guard.\n"
        f"1. The caller in `b.php:7` passes null.\n2. The page in `c.php:9` prints it.\n{META}\n", "A")
    assert (found.path, found.line, found.body) == ("a.php", 3, "### Null deref on an empty row")


def test_parser_section_heading_alone_still_gives_a_place():
    [found] = seats.parse_seat_output(f"## Findings\nThe read in `a.php:3` fails.\n{META}\n", "A")
    assert (found.path, found.line) == ("a.php", 3)


@pytest.mark.parametrize("clause", [
    "No issues found.", "No bugs found", "no issue here;", "**No problems found.**",
    "No other issues found.", "No issues found \u2014 the join is on the key.",
])
def test_parser_clean_line_is_not_a_lost_finding(clause):
    line = f"1. `ibl5/classes/A/B.php:10` \u2014 {clause}"
    for text in (f"{REAL}\n{line}\n", f"{line}\n\n{REAL}"):
        assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a.js", 10)]


@pytest.mark.parametrize("line", [
    "On an empty file `bin/check-plan:40` prints: no violations.",
    "`bin/check-plan:40` returns 0; no other issues.",
])
def test_parser_finding_that_quotes_a_clean_result_keeps_its_place(line):
    [found] = seats.parse_seat_output(f"1. Empty file passes\n{line}\n{META}\n", "A")
    assert (found.path, found.line) == ("bin/check-plan", 40)


def test_parser_clean_clause_gives_way_to_the_findings_own_place():
    text = "## 3. Shell\n`bin/a.sh:4` is quoted; no other issues.\nThe loop at `bin/b.sh:9` hangs.\n"
    [found] = seats.parse_seat_output(f"{text}{META}\n", "A")
    assert (found.path, found.line) == ("bin/b.sh", 9)


@pytest.mark.parametrize("last", [
    "No other issues.", "No further issues found.", "Nothing else to report.",
    "I found no other bugs.", "**No other issues.**",
])
@pytest.mark.parametrize("later", ["", "\nThe caller at `z/y.php:4` reads it."],
                         ids=["alone", "later-citation"])
def test_parser_no_other_issues_after_a_finding_keeps_its_place(last, later):
    line = f"`a/b.php:10` uses `<`, so the last row is skipped. {last}"
    [found] = seats.parse_seat_output(f"### 1. Bad total\n{line}{later}\n{META}\n", "A")
    assert (found.path, found.line) == ("a/b.php", 10)


@pytest.mark.parametrize("title", [
    "### Database performance", "## Code comments", "## DB performance", "### 2. Architecture",
    "## 1. Architectural fitness (does the code sit in the right place)", "**Bug detection**",
    "## Git history:", "### Comments",
])
def test_parser_section_summary_is_not_a_lost_finding(title):
    section = f"{title}\nThe query in `a/c.php:3` uses the index."
    for text in (f"{REAL}\n{section}\n", f"{section}\n\n{REAL}"):
        assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a.js", 10)]
    [found] = seats.parse_seat_output(f"{section}\n{META}\n", "A")
    assert (found.path, found.line) == ("a/c.php", 3)


@pytest.mark.parametrize("text", [
    "## Findings\nNone. I checked `a/c.php:3`.\n",
    "## Findings\n\n**None.**\n\nI checked `a/c.php:3`.\n",
    "## Findings\n- None found\n\nI checked `a/c.php:3`.\n",
])
def test_parser_none_is_a_clean_reply(text):
    assert seats.parse_seat_output(text, "A") == []


@pytest.mark.parametrize("label", [
    "- Bug detection:", "- **Git history:**", "Section 2 (Bug detection):",
    "**Bug detection** \u2014", "- Git history, Code comments:"])
def test_parser_none_after_a_section_name_is_clean(label):
    assert seats.parse_seat_output(f"{label} none. `bin/foo:42` handles it.\n", "A") == []
    for bug in ("none of the callers check `bin/foo:42`.", "none, but `bin/foo:42` leaks."):
        _assert_unclear(f"{label} {bug}\n", "bin/foo:42")


def test_parser_none_on_a_section_line_covers_that_line_only():
    _assert_unclear("- Bug detection: none.\n\nThe loop at `bin/b:3` breaks on empty input.\n",
                    "bin/b:3")


@pytest.mark.parametrize("text", [
    "### Cast lost\nNone of the callers of `a/c.php:3` cast it.\n",
    "### Cast lost\nTests: none. The sum at `a/c.php:3` is a string.\n",
    "## Findings\nNone, but `a/c.php:3` drops the row.\n",
    "### Database performance: missing index\nThe query in `a/c.php:3` scans the table.\n",
], ids=["none-of", "none-later", "none-but", "longer-title"])
def test_parser_sentence_near_a_summary_is_unclear(text):
    _assert_unclear(text, "a/c.php:3")


def test_parser_located_line_under_a_section_title_raises():
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(
            "### Database performance\n`a/c.php:3` \u2014 scans the table.\n", "A")


def test_parser_no_issue_with_a_but_still_needs_metadata():
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output("1. `a.php:4` \u2014 No issue \u2014 but the save fails.\n", "A")


@pytest.mark.parametrize("checked", [
    "- `bin/a.sh:1` \u2014 quoted.", "1. `bin/a.sh:1` \u2014 quoted.\n2. `bin/b.sh:2` \u2014 quoted.",
    "- `bin/a.sh:1` \u2014 quoted.\n  1. `bin/b.sh:2` \u2014 quoted.",
], ids=["bullets", "numbers", "nested"])
@pytest.mark.parametrize("more", ["See `bin/z.sh:90`.", "   See `bin/z.sh:90`."],
                         ids=["plain", "indented"])
def test_parser_finding_after_an_evidence_list_keeps_its_place(checked, more):
    text = f"Checked:\n{checked}\n\n1. `bin/y.sh:3` \u2014 unquoted var\n{more}\n"
    [found] = seats.parse_seat_output(f"{text}{META}\n", "A")
    assert (found.path, found.line) == ("bin/y.sh", 3)
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line: 1. `bin/y.sh:3`"):
        seats.parse_seat_output(text, "A")


@pytest.mark.parametrize("first, second", [
    ("**1. Architectural fitness.**", "**2. Bug detection.**"),
    ("**1. Architectural fitness:**", "**2. Bug detection:**"),
    ("**1. Architectural fitness.**", "**2. Bad join.**"),
], ids=["dot", "colon", "then-finding"])
def test_parser_numbered_bold_summary_of_an_earlier_part_is_unclear(first, second):
    text = (f"{first} The query stays in `a/r.php:3`.\n\n"
            f"{second} The value stays a string at `a/x.php:12`.\n\n{META}\n")
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line) == ("a/x.php", 12)
    _assert_unclear(text, "a/r.php:3")


@pytest.mark.parametrize("second", ["**2. Bug detection.**", "**2. Bad join.**"])
def test_parser_numbered_bold_finding_above_another_entry_is_lost(second):
    text = (f"**1. Null crash.** The query fails in `a/r.php:3`.\n\n"
            f"{second} The value stays a string at `a/x.php:12`.\n\n{META}\n")
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(text, "A")


def test_parser_last_evidence_item_owns_the_metadata_under_it():
    text = "Checked:\n1. `bin/a.sh:1`: quoted.\n2. `bin/y.sh:3`: unquoted var\nSee `bin/z.sh:90`.\n"
    [found] = seats.parse_seat_output(f"{text}{META}\n", "A")
    assert (found.path, found.line) == ("bin/y.sh", 3)
    assert seats.parse_seat_output(text, "A") == []


@pytest.mark.parametrize("place", [
    "**File:** `a/b.php` (line 312)", "**File:** a/b.php, line 312", "- **Location**: `a/b.php` lines 312-315",
    "`a/b.php` (line 312)", "File: `a/b.php` at line 312.", "**File:** `a/b.php`\n**Line:** 312",
    "- **File:** `a/b.php`\n- **Lines:** 312\u2013315",
    "The cast in `a/b.php` is lost on line 312.",
])
@pytest.mark.parametrize("title", ["### 1. Cast lost", "**Cast lost**", "1. **Cast lost**"])
def test_parser_line_number_in_words_under_the_title(title, place):
    [found] = seats.parse_seat_output(f"{title}\n{place}\nIt drops the row.\n{META}\n", "A")
    assert (found.path, found.line) == ("a/b.php", 312)
    assert found.body == title


def test_parser_worded_place_with_no_metadata_line_is_lost():
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(f"### 1. Cast lost\n**File:** `a/b.php` (line 3)\n\n{REAL}", "A")


def test_parser_finding_without_a_place_takes_none_from_the_evidence():
    [found] = seats.parse_seat_output(
        f"Checked:\n- `bin/a.sh:1` \u2014 quoted.\n\nThe PR has no test.\n{META}\n", "A")
    assert (found.path, found.line) == ("", 0)


@pytest.mark.parametrize("head", [
    "**1. Cast is wrong**\n\n**Evidence:**", "### 1. Cast is wrong\n\nEvidence:",
    "### 1. Cast is wrong\n\n#### Evidence"], ids=["bold", "plain", "heading"])
@pytest.mark.parametrize("items", [
    "- `B.php:40` drops the cast.\n- `A.php:12` calls it.",
    "- `B.php:40` \u2014 drops the cast.\n- `A.php:12` \u2014 calls it.",
    "1. `B.php:40` drops the cast.\n2. `A.php:12` calls it.",
], ids=["bullets", "contract", "numbered"])
@pytest.mark.parametrize("tail", ["", "**Fix:** cast it.\n"], ids=["last", "fix-below"])
def test_parser_evidence_label_inside_a_finding_keeps_its_place(head, items, tail):
    [found] = seats.parse_seat_output(f"{head}\n{items}\n\n{tail}{META}\n", "A")
    assert (found.path, found.line) == ("B.php", 40)


def test_parser_evidence_list_without_metadata_is_unclear():
    lost = "**1. Cast is wrong**\n\n**Evidence:**\n- `B.php:40` drops the cast.\n"
    for text in (lost, f"{lost}\n2. `C.php:9` leaks\n{META}\n"):
        _assert_unclear(text, "B.php:40")


def test_parser_evidence_under_a_section_title_is_no_finding():
    assert seats.parse_seat_output(
        "### Architecture\n**Evidence:**\n- `B.php:40` is fine.\n", "A") == []


@pytest.mark.parametrize("title", ["**Cast lost**", "### Cast lost", "- **Cast lost**"])
def test_parser_title_over_a_placed_sentence_is_unclear(title):
    lost = f"{title}\nThe bug is at `bin/y.sh:3` and fails on spaces.\n"
    for text in (lost, f"{REAL}\n{lost}"):
        _assert_unclear(text, "bin/y.sh:3")


def test_parser_placed_sentence_above_a_real_finding_is_unclear():
    text = f"**Cast lost**\nThe bug is at `bin/y.sh:3`.\n\n{REAL}"
    _assert_unclear(text, "bin/y.sh:3")
    assert seats.parse_seat_output(text, "A") == seats.parse_seat_output(REAL, "A")


@pytest.mark.parametrize("title", ["**Verdict**", "### Summary", "**What I checked**"])
def test_parser_closing_summary_is_not_a_lost_finding(title):
    [found] = seats.parse_seat_output(f"{REAL}\n{title}\nThe guard at `b.php:3` holds.\n", "A")
    assert (found.path, found.line) == ("a.js", 10)


@pytest.mark.parametrize("title", [
    "Section evidence", "Notes", "How I checked", "Verification", "How I verified this diff"])
def test_parser_closing_evidence_keeps_the_finding_above_it(title):
    text = (f"- `ibl5/a.php:10`: drops the last row\n{META}\n\n## {title}\n\n"
            "- **Architecture:** checked `ibl5/b.php:3`, it follows the pattern.\n")
    assert [(f.path, f.line) for f in seats.parse_seat_output(text, "a")] == [("ibl5/a.php", 10)]


@pytest.mark.parametrize("first", [
    "**1. `ibl5/a.php:10`: drops the last row**", "### `ibl5/a.php:10`: drops the last row",
    "**`ibl5/a.php:10`: drops the last row**"])
def test_parser_bold_intro_above_a_placed_title_is_not_a_finding(first):
    text = f"**Agent A review.** I found one nit.\n\n{first}\nThe loop ends early.\n{META}\n"
    [f] = seats.parse_seat_output(text, "a")
    assert (f.path, f.line) == ("ibl5/a.php", 10)
    assert "drops the last row" in f.body


def test_parser_bullet_finding_after_a_good_one_needs_metadata():
    text = (f"- `ibl5/a.php:10`: drops the last row\n{META}\n\n"
            "- `ibl5/b.php:20`: also drops the last row.\n")
    with pytest.raises(rev.EvalUsageError, match="without a metadata line"):
        seats.parse_seat_output(text, "a")


@pytest.mark.parametrize("title", ["### 2. Bug detection", "Context lines I used:"])
def test_parser_checked_places_under_a_later_title_are_not_lost_findings(title):
    text = (f"- `ibl5/a.php:10`: drops the last row\n{META}\n\n{title}\n\n"
            "- `ibl5/b.php:20`: follows the pattern.\n")
    assert len(seats.parse_seat_output(text, "a")) == 1


def test_parser_clean_bullet_after_a_finding_is_not_lost():
    text = (f"- `ibl5/a.php:10`: drops the last row\n{META}\n\n"
            "- `ibl5/b.php:20`: no issues found.\n")
    assert len(seats.parse_seat_output(text, "a")) == 1


@pytest.mark.parametrize("text", [
    "I could not read the agent file, so I did not review the diff.",
    "I was unable to open the diff.", "We didn\u2019t finish the review."])
def test_parser_reply_that_did_no_review_is_not_clean(text):
    with pytest.raises(rev.EvalUsageError, match="review was not done"):
        seats.parse_seat_output(text, "a")


@pytest.mark.parametrize("title", [
    "## Evidence by section", "## Evidence summary by section", "## Summary for each enabled section",
    "## Outside this diff"])
def test_parser_evidence_per_section_is_not_a_lost_finding(title):
    text = (f"{REAL}\n{title}\n\n1. **Architectural fitness.** `b/Caller.php:2` keeps the split.\n"
            "2. **Bug detection.** Finding 1. `b/Caller.php:5` passes null.\n")
    assert seats.parse_seat_output(text, "a") == seats.parse_seat_output(REAL, "a")


@pytest.mark.parametrize("path, line, want", [
    ("a.css", "+#main-nav {", False), ("a.css", "+* { margin:0 }", False),
    ("a.css", "+* .row,", False), ("a.css", "+* > li {", False),
    ("a.css", "+/* the nav */", True), ("a.css", "+ * wraps on phones", True),
    ("a.js", "+  #count = 0;", False), ("a.js", "+ * the total", True), ("a.js", "+// x", True),
    ("a.sql", "+ * FROM ibl_plr", False), ("a.sql", "+-- old rows", True),
    ("a.php", "+# x", True), ("a.php", "+#[Override]", False), ("a.php", "+-- $n;", False),
    ("a.py", "+# x", True), ("a.py", "+  * rate", False), ("bin/x", "+# x", True),
    ("bin/x", "+// x", True)])
def test_comment_line_follows_the_language(path, line, want):
    assert seats._has_comment(path, line) is want


def test_parser_clean_reply_can_say_what_it_skipped():
    assert seats.parse_seat_output("No findings.\n\nI did not read the vendor files.", "a") == []


def test_parser_numbered_summary_is_not_a_lost_finding():
    summary = "### Section summaries\n**1. Architecture.** `a.php:12` moves the query. No issue.\n"
    for text in (f"{REAL}\n{summary}", f"{summary}\n{REAL}"):
        assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a.js", 10)]


@pytest.mark.parametrize("entry", [
    "The change is in `a/x.php:1`.\n1. `a/b.php:3` - bug",
    "The change is in `a/x.php:1`.\n\n1. `a/b.php:3` - bug\n",
    "**1. Cast lost** `a/b.php:3`\n",
    "**1. Cast lost.** `a/b.php:3` drops it.\n",
    "**1. Cast lost in the reader**\n\nThe cast at `a/b.php:3` is gone.\n",
    "**1. Cast lost in the reader**\n`a/b.php:3`\nTo reproduce:\n1. `a/x.php:1` fires it.",
], ids=["numbered", "blank-lines", "bold-placed", "bold-then-place", "place-below", "steps"])
@pytest.mark.parametrize("title", ["## Summary", "### Overall", "**Summary**"])
def test_parser_finding_under_a_summary_title_keeps_its_place(title, entry):
    [found] = seats.parse_seat_output(f"{title}\n{entry}\n{META}\n", "A")
    assert (found.path, found.line) == ("a/b.php", 3)
    assert "Cast lost" in found.body or found.body == "1. `a/b.php:3` - bug"


@pytest.mark.parametrize("text, where", [
    ("### 1. Dropped row\n`a.php:3`\n#### Evidence\n1. `b.php:4` calls it.", ("a.php", 3)),
    ("The sum at `a.php:3` is a string.\nChecked:\n1. `b.php:4` calls it.", ("a.php", 3)),
    ("## Summary\n**1. Architecture.** `b.php:4` moves the query. No issue.\nThe PR has no test.",
     ("", 0)),
], ids=["evidence-under-entry", "checked-under-prose", "clean-summary-item"])
def test_parser_evidence_does_not_take_an_open_finding(text, where):
    [found] = seats.parse_seat_output(f"{text}\n{META}\n", "A")
    assert (found.path, found.line) == where


@pytest.mark.parametrize("section", [
    "## 3. Database performance\n\nNo issues. `ibl5/classes/Repo.php:30` uses the index.",
    "## 3. Database performance\nNo issues found.\nThe query at `c/R.php:30` uses the index.",
    "## 3. Database performance\nThe join at `c/R.php:30` is on the key. No issues found.",
    "### Section 3: Database performance: no issues\n\n- `c/R.php:30` uses the index.",
    "**3. Database performance.** No issues. `c/R.php:30` uses the index.",
    "**Database performance**\nNo issues. `c/R.php:30` uses the index.",
    "## 3. Database performance\nI found no issues. The query at `c/R.php:30` is unchanged.",
    "## 3. Database performance\nThere were no issues. `c/R.php:30` is unchanged.",
    "## 3. Database performance\nFound no query issues. `c/R.php:30` is unchanged.",
    "## 3. Database performance\nNothing to report. The query at `c/R.php:30` is unchanged.",
    "## 3. Database performance\nNothing new found. `c/R.php:30` is unchanged.",
    "## 5. Code comments\nNo conflicts found. The comment at `c/R.php:30` holds.",
    "### Database performance\n\nNo performance issues. The query at `c/R.php:30` uses an index.",
    "## Section 1: Architectural fitness\nNo architectural issues. Checked `c/R.php:30`.",
    "## Section 1: Fitness\nNo architectural, naming, or dependency problems. Checked `c/R.php:30`.",
    "## Section 1: Fitness\nNo other layering concerns. Checked `c/R.php:30`.",
    "## 3. Database\nNo issues with the query. Checked `c/R.php:30`.",
    "## 3. Database\nNo issues found in the changed code. Checked `c/R.php:30`.",
    "## 3. Database\nNo bugs introduced. Checked `c/R.php:30`.",
    "### Security\nNo SQL, XSS or logic issues in this diff. `c/R.php:30` binds the id.",
    "## 3. Database\nNo issues found.\n1. `c/R.php:30` uses the index.\n2. `c/R.php:44` has a limit.",
    "## 3. Database\nNo issues.\nChecked:\n- `c/R.php:3` \u2014 uses the index.\n- `c/R.php:9` \u2014 capped.",
    "## 3. Database: no issues.\n**Files checked:**\n- `c/R.php:3` \u2014 uses the index.",
    "**3. Database.** No issues.\nWhat I checked:\n1. `c/R.php:3`: uses the index.",
    "**3. Database.** No issues found.\n\n1. `c/R.php:30` uses the index.",
    "## 3. Database\nNo issues were found. The query at `c/R.php:30` stays put.",
    "## 3. Database\nNo new bugs have been introduced. The query at `c/R.php:30` stays put.",
    "## 3. Database\nNothing was found. The query at `c/R.php:30` stays put.",
    "## 3. Database\nI did not find any bugs. The query at `c/R.php:30` stays put.",
    "## 3. Database\nWe didn't see any query issues here. `c/R.php:30` stays put.",
    "## 3. Database\nI found nothing to report. The query at `c/R.php:30` stays put.",
], ids=["heading", "next-line", "clean-last", "in-title", "bold-inline", "bold", "i-found",
        "there-were", "found-no", "nothing-to-report", "nothing-new", "conflicts",
        "named-kind", "open-kind", "open-kinds", "qualified-open-kind", "scope", "found-in-scope",
        "introduced", "two-kinds", "numbered-evidence", "checked-list",
        "checked-list-title", "checked-list-bold", "numbered-evidence-bold", "were-found",
        "have-been-introduced", "nothing-was-found", "did-not-find", "did-not-see",
        "found-nothing"])
def test_parser_clean_section_is_not_a_lost_finding(section):
    for text in (f"{REAL}\n{section}\n", f"{section}\n\n{REAL}"):
        assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a.js", 10)]


@pytest.mark.parametrize("section", [
    "## 3. Database\nNo issues found in the query. But `c/R.php:30` drops the row.",
    "## 3. Database\nNo issues found.\nHowever, `c/R.php:30` drops the row.",
    "## 3. Database\n`c/R.php:30` misses the index.",
    "## 3. Database\nI did not test it. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nNo tests cover these bugs. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nNo test catches security bugs. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nNo bugs were fixed. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nI did not find any tests for bugs. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nThe tests did not find any bugs. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nNo conflicts with the old row are reported. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nThe job no longer issues. The sum at `c/R.php:30` is a string.",
    "## 3. Database\nNo issues found.\n1. `c/R.php:30` is fast but drops the row.",
    "## 3. Database\nThe query is slow.\n1. `c/R.php:30` scans the table.",
    "No issues found.\n1. `c/R.php:30` uses the index.\n## 4. Shell\n1. `c/x.sh:3` drops the exit code.",
], ids=["but", "however", "no-clean-word", "not-tested", "no-tests-cover",
        "no-test-catches", "bugs-were-fixed", "no-tests-for-bugs", "tests-did-not-find",
        "conflicts-are-reported", "no-longer-issues",
        "numbered-but", "numbered-not-clean", "clean-ends-at-next-title"])
def test_parser_sentence_in_a_section_is_unclear(section):
    _assert_unclear(f"{REAL}\n{section}\n", "c/x.sh:3" if "c/x.sh" in section else "c/R.php:30")


def test_parser_entry_in_a_section_still_needs_metadata():
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(
            f"{REAL}\n## 3. Database\nNo issues found.\n1. `c/R.php:30`: drops the row.\n", "A")


def test_parser_open_kind_stops_at_the_slash_that_separates_kinds():
    # One that also took the slash would double the work for each slash in a long path.
    assert re.fullmatch(seats._OPEN_KIND, "index") and not re.fullmatch(seats._OPEN_KIND, "a/b")
    assert seats._says_clean("No index/lock problems found.")
    assert not seats._says_clean("no " + "a/" * 60 + "!")


def test_parser_numbered_list_under_a_clean_line_can_still_hold_the_finding():
    head = "## 3. Database\nNo issues found.\n"
    [found] = seats.parse_seat_output(f"{head}1. `c/R.php:30` drops the row.\n{META}\n", "A")
    assert (found.path, found.line) == ("c/R.php", 30)
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(
            f"{head}1. `c/R.php:30` drops the row.\n2. `c/R.php:44` leaks.\n{META}\n", "A")


def test_parser_clean_section_gives_no_place_to_the_next_finding():
    text = ("## 3. Database\nNo issues. `c/R.php:30` uses the index.\n"
            f"## 5. Comments\nThe new note is wrong.\n{META}\n")
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line) == ("", 0)


@pytest.mark.parametrize("above, entry", [
    ("### Section 1: Guidelines\nChecked `c/A.php:5`, it follows the rule.",
     "### Section 2: Bugs\nThe loop at `c/R.php:30` reads one row too many."),
    ("### Section 1\nI read c/A.php:5 and the escaping is right.",
     "### Section 2\nThe bug is in c/R.php:30."),
    ("## 1. Architectural fitness\n**Layering** holds at `c/A.php:5`.",
     "## 2. Bug detection\nThe loop at `c/R.php:30` reads one row too many."),
    ("## Summary\nThe class at `c/A.php:5` is fine.",
     "## Findings\nThe loop at `c/R.php:30` reads one row too many."),
], ids=["sections", "bare-sections", "named-sections", "findings"])
def test_parser_place_in_an_earlier_section_is_not_the_findings(above, entry):
    [found] = seats.parse_seat_output(f"{above}\n\n{entry}\n{META}\n", "A")
    assert (found.path, found.line) == ("c/R.php", 30)


BUG_HERE = "The cast in `a/b.php:3` drops the id."


@pytest.mark.parametrize("reply", [
    f"## Bug detection\n\nI traced `a/q.php:1` and `a/r.php:2`.\n\n{BUG_HERE}",
    f"Both callers at `a/q.php:1` pass strings.\n\n{BUG_HERE}",
    f"{BUG_HERE}\n\nIt is called from `a/q.php:1`.",
    f"{BUG_HERE}\n\nCallers: `a/q.php:1`.",
    f"{BUG_HERE}\n\nI traced `a/q.php:1`.",
    "I confirmed that the cast in `a/b.php:3` drops the id.\n\nCallers: `a/q.php:1`.",
    "I traced `a/q.php:1`.\n\nIt drops the id at `a/b.php:3`.",
    "I traced `a/b.php:3` and it drops the id.",
    f"## The id is lost\n\nI traced `a/q.php:1`.\n\n{BUG_HERE}",
    f"## The id is lost\n\n{BUG_HERE}\n\nThe loader at `a/q.php:1` needs it.",
    "I traced `a/q.php:1`.\n\nThe cast drops the id.\n\n**File:** `a/b.php:3`",
], ids=["traced", "callers-first", "called-from", "callers-last", "traced-last", "confirmed",
        "carries-on", "only-paragraph", "titled", "titled-detail-last", "labelled"])
@pytest.mark.parametrize("gap", ["\n", "\n\n"], ids=["tight", "blank"])
def test_parser_place_comes_from_the_paragraph_that_states_the_bug(reply, gap):
    [found] = seats.parse_seat_output(f"{reply}{gap}{META}\n", "A")
    assert (found.path, found.line) == ("a/b.php", 3)


@pytest.mark.parametrize("reply", [
    "a/x.sh:10 - breaks - input",
    "a/x.sh:10 \u2013 breaks \u2013 input",
    "- `a/x.sh:10`: breaks on empty input",
    "There is a bug: a/x.sh:10 never quotes its argument.",
], ids=["hyphen", "en-dash", "bullet", "bug-colon"])
def test_parser_reply_with_no_metadata_at_all_is_not_clean(reply):
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(reply + "\n", "A")


@pytest.mark.parametrize("reply", [
    "No issues found.",
    "I checked a/x.sh:10 and it is fine. No issues found.",
    "No bugs found.\n\nChecked:\n- a/x.sh:10 quotes its argument",
    "No defects found. I checked `bin/foo:12` quoting.",
    "I did not find any defects. I checked `bin/foo:12` quoting.",
    "Defects: none. I checked `bin/foo:12` quoting.",
    "No flaws found. I checked `bin/foo:12` quoting.",
    "I read the diff and the callers.",
    "**Findings:** none.\n\nNot confirmed: `bin/x.sh:12` on Linux.",
    "New issues: None\n\nNot confirmed: `bin/x.sh:12` on Linux.",
    "I found no issues in `bin/a:10`.",
    "I found no issues in `bin/a.sh:10`, `bin/b.sh:3-9` and bin/c.sh:4. The callers match.",
    "No findings in any section.\n\n- Architecture: `a/A.php:10` keeps the split.",
    "No findings in either section.\n\n- Architecture: `a/A.php:10` keeps the split.",
    "I found no issues in any of these three sections. `a/A.php:10` keeps the split.",
    "No findings across all five sections. `a/A.php:10` keeps the split.",
    "No bugs in any changed file of this diff. `a/A.php:10` keeps the split.",
    "No findings in Agent E's scope.\n\nI did not review the Python files, per the scope clause.",
    "No findings in my scope.\n\nI did not review the Python files, per the scope clause.",
    "No issues (`c/R.php:30` uses the index).",
    "No issues (`run()` at `c/R.php:30` uses the index).",
    "I traced `c/R.php:30` and found no bugs.",
    "I traced `c/R.php:30`, `c/S.php:4` and the callers, and I did not find any bugs.",
    "No performance issues found. `c/R.php:30` uses the index.",
    "I checked `c/R.php:30`.\n\nNo performance issues found.",
])
def test_parser_clean_reply_that_cites_a_place_stays_clean(reply):
    assert seats.parse_seat_output(reply + "\n", "A") == []


@pytest.mark.parametrize("reply", [
    "I found no issues in `bin/a:10`.\nThe loop at `bin/b:3` breaks on empty input.",
    "I found no issues in `bin/a:10`. The loop at `bin/b:3` breaks on empty input.",
    "I found no issues in `bin/a:10`, but `bin/b:3` breaks on empty input.",
    "I found no issues in `bin/a:10` that `bin/b:3` does not share.",
    "I found no other issues in `bin/a:10`.",
    "Important findings: none.\n\nThe loop at `bin/b:3` breaks on empty input.",
    "**Findings:** none of the callers of `bin/b:3` quote the argument.",
    "No findings in any section but one. The loop at `bin/b:3` breaks on empty input.",
    "No other findings in any section. The loop at `bin/b:3` breaks on empty input.",
    "No conflict in any caller stops the write. The loop at `bin/b:3` runs twice.",
    "No regression in any file is caught. The loop at `bin/b:3` runs twice.",
    "In `bin/x:3` the variable is unquoted, so a path with a space breaks the script.\n\n"
    "No performance issues found.",
    "No performance issues found.\n\nThe loop at `bin/b:3` breaks on empty input.",
    "I traced `bin/b:3` and it drops the id.\n\nNo performance issues found.",
    "No issues (apart from `bin/b:3`, which drops the id).",
    "I traced `bin/b:3`, which drops the id, and found no tests.",
    "I traced `bin/b:3` and found no other bugs.",
])
def test_parser_clean_place_does_not_clear_the_rest_of_the_reply(reply):
    place = next(p for p in ("bin/b:3", "bin/x:3", "bin/a:10") if p in reply)
    _assert_unclear(reply + "\n", place)


_LOST = "1. **Guard inverted**\nThe guard in `a/x.php:10` is inverted.\n\n"


@pytest.mark.parametrize("reply", [
    _LOST + "## 3. Database performance\nNo issues found.",
    "## 3. Database performance\nNo issues found.\n\n## 2. Bug detection\n\n" + _LOST,
    _LOST + "**Git history**\nNo issues found.",
    _LOST + "- Git history: no issues found.",
], ids=["section-after", "section-before", "bold-section", "labelled-line"])
def test_parser_clean_section_does_not_clear_another_section(reply):
    _assert_unclear(reply + "\n", "a/x.php:10")


@pytest.mark.parametrize("reply", [
    "## 2. Bug detection\nNo issues found. I read `a/x.php:10`.\n\n"
    "## 3. Database performance\nNo issues found.",
    "No issues found.\n\n## 2. Bug detection\nThe guard in `a/x.php:10` is right.",
], ids=["every-section", "whole-reply"])
def test_parser_reply_with_each_section_clean_stays_clean(reply):
    assert seats.parse_seat_output(reply + "\n", "A") == []


@pytest.mark.parametrize("title", [
    "Sections with no findings", "Caveats", "Other checks", "What was checked", "Trace log",
])
def test_parser_checked_list_under_any_heading_keeps_the_finding(title):
    text = (f"- `ibl5/a.php:10`: drops the last row\n{META}\n\n## {title}\n\n"
            "- Database performance: checked `a/c.php:5`, one query.\n")
    [finding] = seats.parse_seat_output(text, "A")
    assert (finding.path, finding.line) == ("ibl5/a.php", 10)


@pytest.mark.parametrize("item", [
    "- Database performance: checked `a/c.php:5`, but it runs one query per row.",
    "- The loop at `a/c.php:5` runs one query per row.",
])
def test_parser_sentence_under_an_unknown_heading_is_unclear(item):
    text = f"- `ibl5/a.php:10`: drops the last row\n{META}\n\n## Slow loop\n\n{item}\n"
    _assert_unclear(text, "a/c.php:5")


@pytest.mark.parametrize("detail", [
    "**Fix:** cast it.", "**Failing input:** an empty row.", "**Fix**: cast it.",
], ids=["fix", "failing-input", "colon-outside"])
def test_parser_detail_line_does_not_drop_the_finding_above_it(detail):
    text = ("1. **Architecture:** no issues.\n\n2. `a/b.php:3` drops the cast.\n\n"
            f"{detail}\n\n{META}\n")
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line) == ("a/b.php", 3)


@pytest.mark.parametrize("label", [
    "Recommendation:", "Recommended fix:", "Fix first:", "Fix here:", "Suggestion:",
    "Suggested change:",
])
def test_parser_closing_label_with_a_place_is_no_new_finding(label):
    text = f"`a/b.php:3` drops the cast.\n{META}\n\n**{label}** `a/Bar.php:22`.\n"
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line) == ("a/b.php", 3)


@pytest.mark.parametrize("name", [
    "Dockerfile", "Makefile", "Gemfile", "Rakefile", "Procfile", "CODEOWNERS",
])
def test_parser_root_file_without_an_extension_has_a_place(name):
    [found] = seats.parse_seat_output(f"`{name}:3` \u2014 runs as root\n{META}\n", "E")
    assert (found.path, found.line) == (name, 3)


@pytest.mark.parametrize("token", ["12:30", "localhost:8080", "MyDockerfile:3"])
def test_parser_word_with_a_number_is_not_a_place(token):
    [found] = seats.parse_seat_output(f"It fails at {token} every day.\n{META}\n", "E")
    assert (found.path, found.line) == ("", 0)


def test_parser_counts_only_new_important():
    def f(sev, pre):
        return Finding(source="pr-review-seat", agent="A", path="a.php", line=1, body="b",
                       severity_hint=sev, preexisting_hint=pre)
    assert seats.counts(f("important", False))
    assert not seats.counts(f("important", True))
    assert not seats.counts(f("nit", False))
    assert not seats.counts(f("nit", True))


# ---------------------------------------------------------------------------
# Prompt assembly
# ---------------------------------------------------------------------------

FILE_A = f"{seats.SHARED_DIR}/_review-agents.md"
FILE_E = f"{seats.SHARED_DIR}/_shell-workflow-agent.md"
PHP = "ibl5/classes/Foo.php"
SCRIPT = "bin/do-thing"


def _live_files():
    """The real skill, agent files and seat def of this checkout, so CI fails on table drift."""
    rels = [seats.SKILL_FILE, seats.SEAT_DEF]
    rels += [f"{seats.SHARED_DIR}/{p.name}"
             for p in sorted((CHECKOUT / seats.SHARED_DIR).glob("*.md"))]
    return {rel: (CHECKOUT / rel).read_text() for rel in rels}


def _repo(tmp_path, change=None, message="fix: add guard (#4242)"):
    r = _mk_repo(tmp_path)
    r["live"] = _commit(r["root"], "chore: review files (#20)", NOW - 40 * DAY, _live_files())
    r["change"] = _commit(r["root"], message, NOW - 30 * DAY,
                          change or {PHP: "<?php\n// guard\n$a = 1;\n", SCRIPT: "#!/bin/sh\necho hi\n"})
    return r


def _case(r, **kw):
    case = {"id": "leak-canary-case", "pr": 4242, "commit": r["change"],
            "description": "leak canary description"}
    case.update(kw)
    return case


def test_table_live_rows_load():
    a = seats.load_first_line(CHECKOUT, "a")
    e = seats.load_first_line(CHECKOUT, "e")
    assert a.agent_file == FILE_A and "You are Agent A." in a.template
    assert e.agent_file == FILE_E and "You are Agent E." in e.template
    assert "sections to run" in a.trailing
    assert sorted(seats.agent_a_sections((CHECKOUT / FILE_A).read_text())) == [1, 2, 3, 4, 5]


def _edit(root, rel, fn):
    path = root / rel
    before = path.read_text()
    after = fn(before)
    assert after != before, "the drift edit changed nothing"
    path.write_text(after)


def _row(text, agent):
    return next(ln for ln in text.splitlines() if ln.startswith(f"| {agent} | "))


def _on_row(agent, fn):
    return lambda t: t.replace(_row(t, agent), fn(_row(t, agent)))


DRIFTS = {
    "header-renamed": (seats.SKILL_FILE, "a",
                       lambda t: t.replace(seats.TABLE_HEADER, "| Agent | Prompt |")),
    "header-doubled": (seats.SKILL_FILE, "a",
                       lambda t: t + f"\n{seats.TABLE_HEADER}\n"),
    "row-missing": (seats.SKILL_FILE, "e", _on_row("E", lambda r: "| F | gone |")),
    "row-doubled": (seats.SKILL_FILE, "e", _on_row("E", lambda r: f"{r}\n{r}")),
    "no-backticks": (seats.SKILL_FILE, "e", _on_row("E", lambda r: r.replace("`", ""))),
    "root-gone": (seats.SKILL_FILE, "e", _on_row("E", lambda r: r.replace("<root>/", ""))),
    "agent-file-renamed": (seats.SKILL_FILE, "e",
                           _on_row("E", lambda r: r.replace("_shell-workflow-agent", "_gone"))),
    "agent-heading-renamed": (FILE_E, "e",
                              lambda t: t.replace("# Agent E:", "# Shell reviewer:")),
    "sections-to-run-gone": (seats.SKILL_FILE, "a",
                             lambda t: t.replace("sections to run", "parts to run")),
    "row-a-text-added": (seats.SKILL_FILE, "a", _on_row(
        "A", lambda r: r.replace("to skip. |", "to skip. Then name the PR number. |"))),
    "row-e-text-added": (seats.SKILL_FILE, "e", _on_row(
        "E", lambda r: r.replace("` |", "` Then name the PR number. |"))),
    "row-e-span-added": (seats.SKILL_FILE, "e", _on_row(
        "E", lambda r: r.replace("` |", "` `Report nits last.` |"))),
    "section-4-retitled": (FILE_A, "a",
                           lambda t: t.replace("### Section 4: Git history",
                                               "### Section 4: Style")),
    "section-6-added": (FILE_A, "a",
                        lambda t: t.replace("### Output format",
                                            "### Section 6: Security\n\n### Output format")),
}


@pytest.mark.parametrize("name", list(DRIFTS))
def test_table_drift_raises(tmp_path, name):
    rel, seat, fn = DRIFTS[name]
    r = _repo(tmp_path)
    seats.load_first_line(r["root"], seat)
    _edit(r["root"], rel, fn)
    with pytest.raises(seats.SeatPromptError) as exc:
        seats.load_first_line(r["root"], seat)
    assert ".claude/" in str(exc.value)


def test_prompt_holds_no_copy_of_agent_text():
    source = Path(seats.__file__).read_text()
    long_lines = [ln.strip() for rel in (FILE_A, FILE_E)
                  for ln in (CHECKOUT / rel).read_text().splitlines() if len(ln.strip()) >= 60]
    assert long_lines
    assert [ln for ln in long_lines if ln in source] == []


def test_prompt_live_edit_reaches_prompt(tmp_path):
    r = _repo(tmp_path)
    _edit(r["root"], seats.SKILL_FILE,
          _on_row("E", lambda row: row.replace("Follow the whole file.", "Follow every word.")))
    prompt = seats.build_prompt(r["root"], _case(r), "e", tmp_path / "tree")
    assert "Follow every word." in prompt
    assert prompt.startswith(f"Read {tmp_path / 'tree'}/{FILE_E} first. You are Agent E.")


def test_prompt_leaks_no_answer(tmp_path):
    r = _repo(tmp_path)
    for seat in seats.SEATS:
        # A fixed tree path: pytest's run number in tmp_path could hold the digits below.
        prompt = seats.build_prompt(r["root"], _case(r), seat, Path("/nonexistent/tree"))
        assert "PR title: fix: add guard\n" in prompt
        for secret in ("leak-canary-case", "leak canary description", r["change"],
                       r["change"][:10], "4242"):
            assert secret not in prompt, secret


def test_prompt_lists_nested_claude_md_and_omits_root(tmp_path):
    r = _repo(tmp_path, change={"CLAUDE.md": "ROOT RULES\n", "ibl5/CLAUDE.md": "APP RULES\n",
                                "ibl5/classes/CLAUDE.md": "CLASS RULES\n",
                                PHP: "<?php\n$a = 1;\n"})
    prompt = seats.build_prompt(r["root"], _case(r), "a", tmp_path / "tree")
    assert "Contents of ibl5/CLAUDE.md:\nAPP RULES" in prompt
    assert "Contents of ibl5/classes/CLAUDE.md:\nCLASS RULES" in prompt
    assert "Contents of CLAUDE.md:" not in prompt
    assert prompt.index("Contents of ibl5/CLAUDE.md:") < prompt.index("Contents of ibl5/classes/CLAUDE.md:")
    notes = seats.dir_claude_md(r["root"], r["change"], [PHP, "ibl5/classes/Bar.php"])
    assert [rel for rel, _ in notes] == ["ibl5/CLAUDE.md", "ibl5/classes/CLAUDE.md"]


def test_prompt_large_claude_md_becomes_a_path(tmp_path):
    r = _repo(tmp_path, change={"ibl5/CLAUDE.md": "BIG RULE\n" * 14_000, PHP: "<?php\n$a = 1;\n"})
    # A later PHP-only commit keeps the big file out of the diff and in the tree.
    r["change"] = _commit(r["root"], "fix: after (#4243)", NOW - 20 * DAY,
                          {PHP: "<?php\n$a = 2;\n"})
    prompt = seats.build_prompt(r["root"], _case(r), "a", tmp_path / "tree")
    assert "BIG RULE" not in prompt
    assert f"- {tmp_path / 'tree'}/ibl5/CLAUDE.md" in prompt
    assert len(prompt.encode()) <= seats.MAX_PROMPT_BYTES


def test_prompt_large_migration_leaves_the_diff(tmp_path):
    sql = "ibl5/migrations/900_big.sql"
    r = _repo(tmp_path, change={PHP: "<?php\n" + "$a = 1;\n" * 11_000, sql: "SELECT 1;\n" * 4_000})
    prompt = seats.build_prompt(r["root"], _case(r), "a", tmp_path / "tree")
    assert len(prompt.encode()) <= seats.MAX_PROMPT_BYTES
    assert "+$a = 1;" in prompt and "SELECT 1;" not in prompt
    assert f"- {sql}\n" in prompt and "leaves out the files under migrations/" in prompt

    (tmp_path / "small").mkdir()
    small = _repo(tmp_path / "small", change={PHP: "<?php\n$a = 1;\n", sql: "SELECT 1;\n"})
    prompt = seats.build_prompt(small["root"], _case(small), "a", tmp_path / "tree")
    assert "+SELECT 1;" in prompt and "leaves out" not in prompt

    (tmp_path / "only").mkdir()
    only = _repo(tmp_path / "only", change={sql: "SELECT 1;\n" * 12_000})
    with pytest.raises(rev.EvalUsageError, match="prompt over"):
        seats.build_prompt(only["root"], _case(only), "a", tmp_path / "tree")


def test_prompt_names_the_files_the_size_cap_left_out(tmp_path):
    test, sql = "ibl5/tests/BigTest.php", "ibl5/migrations/901_s.sql"
    big = "<?php\n" + "$a = 1;\n" * 8_000
    r = _repo(tmp_path, change={PHP: big, test: big, sql: "SELECT 1;\n"})
    prompt = seats.build_prompt(r["root"], _case(r), "a", tmp_path / "tree")
    assert f"b/{test}" not in prompt and "+SELECT 1;" not in prompt
    note = prompt.split("leaves out these changed files", 1)[1].split("\n\n", 1)[0]
    assert f"- {test}" in note and f"- {sql}" in note and PHP not in note


def _diff_of(files):
    return "".join(
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1,2 @@\n" +
        "".join(f"{ln}\n" for ln in lines)
        for path, lines in files.items())


@pytest.mark.parametrize("files, expected", [
    ({PHP: ["+// why", "+$a = 1;"]}, {1, 2, 3, 5}),
    ({PHP: ["+$a = 1; // why"]}, {1, 2, 3, 5}),
    ({PHP: ["+$a = 1;"]}, {1, 2, 3}),
    ({PHP: ["-// gone", "+$a = 1;"]}, {1, 2, 3}),
    ({"bin/x.sh": ["+#!/bin/sh", "+echo"]}, {1, 2}),
    ({SCRIPT: ["+# why", "+echo"]}, {1, 2, 5}),
    ({SCRIPT: ["+x=1  # keep in step with y"]}, {1, 2, 5}),
    ({"bin/x.sh": [" x=1 #why", "+echo"]}, {1, 2, 5}),
    ({"bin/x.sh": ["-x=1  # gone", "+x=1"]}, {1, 2}),
    ({"bin/x.sh": ['+[ "$#" -gt 0 ] && n=${#a}', "+git diff -- a"]}, {1, 2}),
    ({"a/x.py": ["+half = n // 2"]}, {1, 2}),
    ({"a/x.py": ["+half = n // 2  # rounds down"]}, {1, 2, 5}),
    ({"a/x.yml": ["+  uses: a/b@0123  # v4"]}, {1, 2, 5}),
    ({"a/x.sql": ["+  id INT, -- the key"]}, {1, 2, 5}),
    ({"a/x.js": ["+go(); // why"]}, {1, 2, 5}),
    ({"a/x.js": ["+go(); /* why */"]}, {1, 2, 5}),
    ({"a/x.css": ["+  color: #fff;"]}, {1, 2}),
    ({"engine/a.go": ["+// why"]}, {5}),
    ({"engine/a.go": ["+x := 1"]}, set()),
    ({"ibl5/docs/a.md": ["+# Heading"]}, set()),
    ({PHP: ["+$a = 1;"], "ibl5/docs/a.md": ["+<!-- note -->"]}, {1, 2, 3}),
    ({"ibl5/phpstan.neon": ["+    # why this path is left out"]}, {1, 2, 5}),
    ({"ibl5/phpstan.neon": ["+    level: 9"]}, set()),
    ({"ibl5/a.json": ["+  // why"]}, {1, 2, 5}),
    ({"ibl5/a.json": ['+  "url": "https://example.com"']}, set()),
    ({"docker/a.cnf": ["+; why"]}, {1, 2, 5}),
    ({"ibl5/phpunit.xml": ["+<!-- why -->"]}, {1, 2, 5}),
    ({"Dockerfile": ["+# why"]}, {1, 2, 5}),
    ({"ibl5/docs/a.md": ["+<!-- note -->"]}, set()),
    ({PHP: ["+$a = 1;"], "ibl5/phpstan.neon": ["+# why"]}, {1, 2, 3, 5}),
], ids=["php-comment", "php-trailing-comment", "php-bare", "removed-comment", "shell-shebang",
        "bin-script-comment", "bin-script-trailing", "shell-trailing-context", "shell-trailing-removed",
        "shell-hash-and-dashes-in-code", "python-division", "python-trailing", "yaml-trailing",
        "sql-trailing", "js-trailing", "js-trailing-block", "css-colour", "engine-comment", "engine-bare", "docs-only", "docs-comment-ignored",
        "neon-comment", "neon-bare", "json-comment", "json-url", "ini-comment", "xml-comment",
        "suffixless-comment", "docs-comment-only", "config-comment-beside-code"])
def test_sections_rules(files, expected):
    diff = _diff_of(files)
    assert seats.pick_sections(list(files), diff) == expected
    # Engine code without a comment launches the seat with no section to run.
    skips = not expected and not any(f.startswith("engine/") for f in files)
    assert seats.seat_skips("a", list(files), diff) is skips


def test_engine_code_without_a_comment_still_runs_seat_a(tmp_path):
    path = "engine/x.go"
    assert not seats.seat_skips("a", [path], _diff_of({path: ["-a := 1", "+a := 2"]}))
    r = _repo(tmp_path, change={path: "package x\n\nvar a = 2\n"})
    prompt = seats.build_prompt(r["root"], _case(r), "a", tmp_path / "tree")
    assert "Run these sections: none." in prompt


@pytest.mark.parametrize("path, skips", [
    ("bin/do-thing", False),
    ("ibl5/bin/run.sh", False),
    ("bin/lib/errors_intake.py", False),
    ("ibl5/bin/tool.php", False),
    (".github/workflows/tests.yml", False),
    (".claude/rules/a.md", False),
    ("ibl5/classes/Foo.php", True),
    ("ibl5/docs/a.md", True),
])
def test_skip_seat_e_paths(path, skips):
    assert seats.seat_skips("e", [path], "") is skips
    assert seats.seat_skips("e", [path, PHP], "") is skips


def _sized(path, size):
    """One diff section of exactly `size` bytes."""
    head = f"diff --git a/{path} b/{path}\n+"
    return head + "x" * (size - len(head) - 1) + "\n"


def test_diff_cap_boundaries():
    migration = _sized("ibl5/migrations/001_x.sql", 500)
    # SKILL.md leaves migrations out of the size only: the seat still reads them.
    at_cap = migration + _sized(PHP, seats.DIFF_CAP)
    assert len(at_cap.encode()) == 100_500
    assert seats.seat_diff(at_cap) == at_cap

    code = _sized(PHP, 60_000)
    tests = _sized("ibl5/tests/FooTest.php", 30_000) + _sized("tools/x/tests/test_a.py", 30_000)
    assert seats.seat_diff(code + tests) == code
    assert seats.seat_diff(migration + code + tests) == code

    # A live review never drops a lockfile or a snapshot, so test files go before them.
    for kept in ("ibl5/bun.lock", "ibl5/x/__snapshots__/a.snap"):
        kept = _sized(kept, 30_000)
        assert seats.seat_diff(kept + code + tests) == kept + code
        with pytest.raises(rev.EvalUsageError, match="after filtering"):
            seats.seat_diff(kept + _sized(PHP, 80_000))

    with pytest.raises(rev.EvalUsageError, match="diff over 100000 bytes after filtering"):
        seats.seat_diff(_sized(PHP, seats.DIFF_CAP + 1))
    with pytest.raises(rev.EvalUsageError, match="after filtering"):
        seats.seat_diff(_sized("ibl5/tests/FooTest.php", seats.DIFF_CAP + 1))


# ---------------------------------------------------------------------------
# Runner and CLI
# ---------------------------------------------------------------------------

HIT = f"`{PHP}:2` — guard inverted — a negative id passes\n{META}\n"
NIT = HIT.replace("severity: important", "severity: nit")
OLD = HIT.replace("pre-existing: no", "pre-existing: yes")


class _SeatLlm:
    """Answers every call with one reply (or raises it) and records what the call saw."""

    def __init__(self, reply=""):
        self.reply = reply
        self.calls = []

    def call_tooled(self, purpose, model, prompt, *, cwd, **kw):
        tree = Path(cwd)
        self.calls.append({"purpose": purpose, "model": model, "cwd": cwd, "kw": kw,
                           "def": (tree / seats.SEAT_DEF).read_bytes(),
                           "git": (tree / ".git").exists(),
                           "case_file": (tree / PHP).is_file()})
        reply = self.reply
        if callable(reply):
            reply = reply(cwd)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _bug_case(r, cid="bug-one", commit=None, **kw):
    """A bug with a place in each file, so that both seats are scored on it."""
    sha = commit or r["change"]
    kw.setdefault("expected", [{"path": PHP, "start": 1, "end": 3},
                               {"path": SCRIPT, "start": 1, "end": 2}])
    return _bug({"intro": sha, "fix": sha}, id=cid, **kw)


def _clean_case(r, cid="clean-one"):
    return _clean(cid, 4242, r["change"])


def _run(r, corpus, llm, seat="e", **kw):
    out, err = io.StringIO(), io.StringIO()
    rc = seats.run_seat(r["root"], corpus, seat, llm, out, err=err, **kw)
    return rc, out.getvalue().strip(), err.getvalue()


def _fields(line):
    assert line.startswith(seats.SEAT_LINE_PREFIX + " ")
    return dict(part.split("=", 1) for part in line.split()[1:])


def _cli_args(r, tmp_path, corpus, *argv):
    path = tmp_path / "corpus.json"
    path.write_text(json.dumps(corpus))
    return [*argv, "--repo", str(r["root"]), "--corpus", str(path)]


def _exit_code(argv):
    try:
        return seats.main(argv)
    except SystemExit as exc:
        return exc.code


@pytest.mark.parametrize("seat", ["a", "e"])
def test_run_hit_scores_recall(tmp_path, seat):
    r = _repo(tmp_path)
    llm = _SeatLlm(HIT)
    rc, out, err = _run(r, _vcorpus([_bug_case(r)]), llm, seat)
    assert rc == 0, err
    f = _fields(out)
    assert (f["seat"], f["scope"], f["recall"], f["recall_any"]) == (seat, "all", "1/1", "1/1")
    assert (f["skipped"], f["degraded"]) == ("0", "0")
    assert [c["purpose"] for c in llm.calls] == [f"pr-review-seat-{seat}"]


@pytest.mark.parametrize("reply", [NIT, OLD], ids=["nit", "pre-existing"])
def test_run_nit_and_preexisting_only_move_recall_any(tmp_path, reply):
    r = _repo(tmp_path)
    rc, out, err = _run(r, _vcorpus([_bug_case(r)], [_clean_case(r)]), _SeatLlm(reply))
    assert rc == 0, err
    f = _fields(out)
    assert (f["recall"], f["recall_any"]) == ("0/1", "1/1")
    assert (f["false_alarms"], f["clean_flagged"]) == ("0", "0/1")


def test_run_clean_finding_is_false_alarm(tmp_path):
    r = _repo(tmp_path)
    rc, out, err = _run(r, _vcorpus([_bug_case(r)], [_clean_case(r)]), _SeatLlm(HIT))
    assert rc == 0, err
    f = _fields(out)
    assert (f["false_alarms"], f["clean_flagged"]) == ("1", "1/1")


def test_run_skipped_case_leaves_denominator_and_makes_no_call(tmp_path):
    r = _repo(tmp_path)
    php_only = _commit(r["root"], "fix: php only (#30)", NOW - 20 * DAY,
                       {PHP: "<?php\n$a = 2;\n"})
    corpus = _vcorpus([_bug_case(r), _bug_case(r, "bug-php", commit=php_only)])
    llm = _SeatLlm(HIT)
    result = tmp_path / "out.json"
    rc, out, err = _run(r, corpus, llm, json_out=result)
    assert rc == 0, err
    f = _fields(out)
    assert (f["recall"], f["skipped"]) == ("1/1", "1")
    assert len(llm.calls) == 1
    assert "skipped bug-php" in err
    doc = json.loads(result.read_text())
    assert doc["cases"]["bug-php"]["skipped"] is True and doc["complete"] is True
    assert doc["score_line"] == out


def test_run_uses_read_only_fence_and_pinned_agent(tmp_path):
    r = _repo(tmp_path)
    _edit(r["root"], seats.SEAT_DEF, lambda t: t + "\nworking-tree line\n")
    llm = _SeatLlm(HIT)
    _run(r, _vcorpus([_bug_case(r)]), llm)
    [call] = llm.calls
    assert call["model"] == "sonnet"
    assert call["kw"]["agent"] == "sonnet-5-6"
    assert tuple(call["kw"]["allowed_tools"]) == ("Read", "Grep", "Glob")
    assert "Bash" in call["kw"]["denied_tools"]
    assert call["kw"]["minimal_context"] is True
    assert call["case_file"] and not call["git"]
    assert call["def"] == (r["root"] / seats.SEAT_DEF).read_bytes()
    assert not Path(call["cwd"]).exists()


def test_run_temp_tree_path_is_stripped(tmp_path):
    r = _repo(tmp_path)
    llm = _SeatLlm(lambda cwd: (HIT.replace(PHP, f"{cwd}/{PHP}")
                                + f"I read {os.path.realpath(cwd)}/{PHP} too.\n"))
    result = tmp_path / "out.json"
    rc, out, err = _run(r, _vcorpus([_bug_case(r)]), llm, json_out=result)
    assert rc == 0, err
    case = json.loads(result.read_text())["cases"]["bug-one"]
    assert [f["path"] for f in case["findings"]] == [PHP]
    assert llm.calls[0]["cwd"] not in case["raw"]
    assert os.path.realpath(llm.calls[0]["cwd"]) not in case["raw"]
    assert _fields(out)["recall"] == "1/1"


@pytest.mark.parametrize("title, line", [
    ("## Note outside the diff", "The helper at `bin/y.sh:9` has the same shape."),
    ("## Observations (not in the diff)", "- `bin/y.sh:9` does it too."),
    ("### Additional remarks", "`bin/y.sh:9` is worth a look."),
])
def test_notes_after_a_finding_keep_it(title, line):
    text = f"**`a/F.php:22`** \u2014 wrong type\n{META}\n\n{title}\n{line}\n"
    assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a/F.php", 22)]


def test_notes_title_does_not_hide_a_second_finding():
    text = f"`a/F.php:22` \u2014 wrong type\n{META}\n\n## Notes\n`b/G.php:3` \u2014 also broken\n"
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(text, "A")


@pytest.mark.parametrize("tail", ["", ":", " \u2014 binds as a string"])
def test_title_place_without_a_separator_beats_a_later_citation(tail):
    text = (f"**Wrong type char** `a/F.php:22`{tail}\n\nThe bind uses 's'.\n\n"
            f"The schema at `a/G.sql:400` declares it INT.\n**Also** `a/H.php:7`.\n{META}")
    assert [(f.path, f.line) for f in seats.parse_seat_output(text, "A")] == [("a/F.php", 22)]


@pytest.mark.parametrize("intro, title, want", [
    ("I read `bin/post-merge-run`.", "`post-merge-run:198-199` \u2014 trap lost",
     ("bin/post-merge-run", 198)),
    ("I read bin/post-merge-run.", "### 1. Trap lost in `post-merge-run` (line 198)",
     ("bin/post-merge-run", 198)),
    ("I read `bin/run` and `lib/run`.", "`run:198` \u2014 trap lost", ("", 0)),
    ("Ran 10/12 at 12:30.", "`a/F.php:22` \u2014 wrong type", ("a/F.php", 22)),
], ids=["place", "line-in-words", "two-paths", "clock-time"])
def test_short_script_name_takes_the_path_given_elsewhere(intro, title, want):
    found = seats.parse_seat_output(f"{intro}\n\n{title}\n{META}", "E")
    assert [(f.path, f.line) for f in found] == [want]


@pytest.mark.parametrize("severity, with_hit, degraded", [
    ("important", False, "1"), ("nit", False, "1"), ("important", True, "0")])
def test_run_bug_case_with_an_unplaced_finding(tmp_path, severity, with_hit, degraded):
    r = _repo(tmp_path)
    lost = f"### 3. A case is never read (line 799)\nText.\n{META.replace('important', severity)}\n"
    reply = f"{HIT}\n{lost}" if with_hit else f"I read `{SCRIPT}`.\n\n{lost}"
    rc, out, err = _run(r, _vcorpus([_bug_case(r)]), _SeatLlm(reply))
    f = _fields(out)
    assert (rc, f["degraded"]) == (int(degraded), degraded)
    assert ("degraded bug-one: finding without a readable place: " in err) == (degraded == "1")


def test_run_clean_case_counts_an_unplaced_finding(tmp_path):
    r = _repo(tmp_path)
    reply = f"### 1. A case is never read (line 799)\n{META}\n"
    _, out, _ = _run(r, _vcorpus([_bug_case(r)], [_clean_case(r)]), _SeatLlm(reply))
    f = _fields(out)
    assert (f["degraded"], f["false_alarms"]) == ("1", "1")


def test_run_unparseable_reply_degrades_and_keeps_raw(tmp_path):
    r = _repo(tmp_path)
    reply = f"1. `{PHP}:2`: guard inverted.\n"
    result = tmp_path / "out.json"
    rc, out, err = _run(r, _vcorpus([_bug_case(r)]), _SeatLlm(reply), json_out=result)
    assert rc == 1
    f = _fields(out)
    assert (f["recall"], f["recall_any"], f["degraded"]) == ("0/1", "0/1", "1")
    assert "degraded bug-one: unparseable:" in err
    assert json.loads(result.read_text())["cases"]["bug-one"]["raw"] == reply


@pytest.mark.parametrize("seat, rc_want, degraded", [("e", 0, "0"), ("a", 1, "1")])
def test_run_empty_reply(tmp_path, seat, rc_want, degraded):
    r = _repo(tmp_path)
    llm = _SeatLlm(HarnessError("llm-tooled-empty", "x"))
    rc, out, _ = _run(r, _vcorpus([_bug_case(r)]), llm, seat)
    assert rc == rc_want
    assert _fields(out)["degraded"] == degraded


def test_run_terminal_error_stops_with_exit_3_and_keeps_finished_cases(
        tmp_path, monkeypatch, capsys):
    r = _repo(tmp_path)
    replies = [HIT, HarnessError("llm-usage-limit", "x")]
    llm = _SeatLlm(lambda cwd: replies.pop(0))
    monkeypatch.setattr(seats, "ClaudeCli", lambda ledger: llm)
    result = tmp_path / "out.json"
    corpus = _vcorpus([_bug_case(r)], [_clean_case(r)])
    argv = _cli_args(r, tmp_path, corpus, "run", "--seat", "e", "--json-out", str(result))
    assert seats.main(argv) == 3
    captured = capsys.readouterr()
    assert "llm-usage-limit" in captured.err
    assert seats.SEAT_LINE_PREFIX not in captured.out
    doc = json.loads(result.read_text())
    assert list(doc["cases"]) == ["bug-one"]
    assert doc["complete"] is False and doc["score_line"] is None


def test_run_refusal_degrades_one_case_and_goes_on(tmp_path):
    r = _repo(tmp_path)
    replies = [HarnessError("llm-refusal", "x"), HIT]
    llm = _SeatLlm(lambda cwd: replies.pop(0))
    rc, out, err = _run(r, _vcorpus([_bug_case(r)], [_clean_case(r)]), llm)
    assert rc == 1 and len(llm.calls) == 2
    f = _fields(out)
    assert (f["recall"], f["degraded"]) == ("0/1", "1")
    assert "llm-refusal" in err


def test_run_missing_json_out_folder_makes_no_call(tmp_path):
    r = _repo(tmp_path)
    llm = _SeatLlm(HIT)
    with pytest.raises(rev.EvalUsageError, match="no such folder"):
        _run(r, _vcorpus([_bug_case(r)]), llm, json_out=tmp_path / "missing" / "out.json")
    assert llm.calls == []


def test_run_json_out_that_is_a_folder_makes_no_call(tmp_path):
    r = _repo(tmp_path)
    llm = _SeatLlm(HIT)
    with pytest.raises(rev.EvalUsageError, match="is a folder"):
        _run(r, _vcorpus([_bug_case(r)]), llm, json_out=tmp_path)
    assert llm.calls == []


def test_run_table_drift_makes_no_call(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    _edit(r["root"], seats.SKILL_FILE,
          lambda t: t.replace(seats.TABLE_HEADER, "| Agent | Prompt |"))
    llm = _SeatLlm(HIT)
    monkeypatch.setattr(seats, "ClaudeCli", lambda ledger: llm)
    argv = _cli_args(r, tmp_path, _vcorpus([_bug_case(r)]), "run", "--seat", "e")
    assert seats.main(argv) == 2
    assert llm.calls == []


def test_run_clean_only_selection_prints_zero_recall(tmp_path):
    r = _repo(tmp_path)
    corpus = _vcorpus([_bug_case(r)], [_clean_case(r)])
    llm = _SeatLlm(HIT)
    rc, out, err = _run(r, corpus, llm, case_ids=("clean-one",))
    assert rc == 0, err
    f = _fields(out)
    assert (f["scope"], f["recall"], f["recall_any"]) == ("cases", "0/0", "0/0")
    assert (f["false_alarms"], f["clean_flagged"]) == ("1", "1/1")
    assert len(llm.calls) == 1


def test_line_is_not_a_slim_score_line(tmp_path):
    r = _repo(tmp_path)
    _, out, _ = _run(r, _vcorpus([_bug_case(r)]), _SeatLlm(HIT))
    assert not rev.SCORE_LINE_RE.match(out)
    assert not out.startswith(rev.SCORE_LINE_PREFIX)


def test_prompt_hash_ignores_unrelated_skill_edit(tmp_path):
    r = _repo(tmp_path)
    before = seats.seat_hash(r["root"], "e")
    _edit(r["root"], seats.SKILL_FILE, lambda t: t + "\nAn unrelated line.\n")
    assert seats.seat_hash(r["root"], "e") == before
    _edit(r["root"], FILE_E, lambda t: t + "\nOne more rule.\n")
    assert seats.seat_hash(r["root"], "e") != before


@pytest.mark.parametrize("limit", ["MAX_PROMPT_BYTES", "TOOLED_TIMEOUT", "TOOLED_MAX_TURNS"])
def test_prompt_hash_moves_with_the_limits_of_a_call(tmp_path, monkeypatch, limit):
    r = _repo(tmp_path)
    before = seats.seat_hash(r["root"], "e")
    monkeypatch.setattr(seats, limit, 7)
    assert seats.seat_hash(r["root"], "e") != before


@pytest.mark.parametrize("module", [
    seats.classify, seats.sql_comments, seats.slim_review, seats.rev])
def test_prompt_hash_moves_with_the_code_that_shapes_the_call(tmp_path, monkeypatch, module):
    r = _repo(tmp_path)
    before = seats.seat_hash(r["root"], "e")
    edited = tmp_path / "edited.py"
    edited.write_text(Path(module.__file__).read_text(encoding="utf-8") + "\n# one more rule\n",
                      encoding="utf-8")
    monkeypatch.setattr(module, "__file__", str(edited))
    assert seats.seat_hash(r["root"], "e") != before


@pytest.mark.parametrize("entry, want", [
    # A short name in the title, and the whole path below it.
    ("### 1. `A.php:10` breaks\n**File:** `ibl5/classes/A.php:10`\n", ("ibl5/classes/A.php", 10)),
    ("### 1. `A.php:10` breaks\n**File:** `ibl5/classes/A.php:8`\n", ("ibl5/classes/A.php", 10)),
    ("**1. `classes/A.php:10` breaks**\nSee `ibl5/classes/A.php:10`.\n", ("ibl5/classes/A.php", 10)),
    # Another file, another line in running text, or two files of that name: the title stands.
    ("### 1. `A.php:10` breaks\n**File:** `ibl5/classes/BA.php:10`\n", ("A.php", 10)),
    ("### 1. `A.php:10` breaks\nLike `ibl5/classes/A.php:99`.\n", ("A.php", 10)),
    ("### 1. `A.php:10` breaks\nSee `x/A.php:10` and `y/A.php:10`.\n", ("A.php", 10)),
])
def test_short_name_takes_the_whole_path_its_entry_states(entry, want):
    f, = seats.parse_seat_output(f"{entry}\n{META}\n", "a")
    assert (f.path, f.line) == want


def _short_hit(name):
    return _SeatLlm(HIT.replace(PHP, name))


@pytest.mark.parametrize("seat, scored", [("e", False), ("a", True)])
def test_run_skipped_case_when_seat_e_may_not_report_the_bug(tmp_path, seat, scored):
    # The diff has a script, so Agent E runs. The bug is in PHP, which its prompt leaves alone.
    r = _repo(tmp_path)
    php = _bug_case(r, "bug-php", expected=[{"path": PHP, "start": 1, "end": 3}])
    llm = _SeatLlm(HIT)
    rc, out, err = _run(r, _vcorpus([_bug_case(r), php], [_clean_case(r)]), llm, seat=seat)
    assert rc == 0, err
    f = _fields(out)
    assert (f["recall"], f["skipped"]) == (("2/2", "0") if scored else ("1/1", "1"))
    assert f["clean_flagged"] == "1/1"       # a clean case has no bug to be off the surface
    assert ("skipped bug-php" in err) is not scored
    assert len(llm.calls) == (3 if scored else 2)


@pytest.mark.parametrize("path, off", [
    ("bin/lib/x.py", True), ("bin/x.php", True), ("ibl5/bin/x.json", True), (PHP, True),
    ("bin/x", False), ("bin/lib/x.sh", False), (".github/workflows/a.yml", False),
    (".claude/skills/a/SKILL.md", False),
])
def test_bug_is_off_surface_goes_by_its_own_file(path, off):
    def case(*paths):
        return {"expected": [{"path": p, "start": 1, "end": 3} for p in paths]}
    assert seats.bug_is_off_surface("e", case(path)) is off
    assert seats.bug_is_off_surface("e", case(path, "bin/x")) is False
    assert seats.bug_is_off_surface("a", case(path)) is False


def test_run_short_name_matches_the_one_changed_file_it_fits(tmp_path):
    r = _repo(tmp_path)
    rc, out, err = _run(r, _vcorpus([_bug_case(r)]), _short_hit(Path(PHP).name))
    assert rc == 0, err
    assert _fields(out)["recall"] == "1/1"


def test_run_short_name_that_fits_two_changed_files_degrades(tmp_path):
    name = Path(PHP).name
    r = _repo(tmp_path, {SCRIPT: "#!/bin/sh\necho hi\n", PHP: "<?php\n$a = 1;\n",
                         f"other/{name}": "<?php\n$b = 1;\n"})
    rc, out, err = _run(r, _vcorpus([_bug_case(r)]), _short_hit(name))
    assert rc == 1
    assert _fields(out)["degraded"] == "1"
    assert f"{name} fits 2 changed files" in err


def test_run_short_name_of_a_file_in_the_tree_stays(tmp_path):
    name = Path(PHP).name
    r = _repo(tmp_path, {SCRIPT: "#!/bin/sh\necho hi\n", PHP: "<?php\n$a = 1;\n",
                         name: "<?php\n$b = 1;\n"})
    rc, out, _ = _run(r, _vcorpus([_bug_case(r)]), _short_hit(name))
    assert rc == 0
    assert _fields(out)["recall"] == "0/1"


README = "ibl5/migrations/README.md"


def _readme_run(tmp_path, changed):
    """Run seat e on a change over `changed`, with an unchanged root README.md in the tree."""
    r = _repo(tmp_path)
    _commit(r["root"], "docs: root readme (#40)", NOW - 25 * DAY, {"README.md": "root\n" * 20})
    r["change"] = _commit(r["root"], "fix: readmes (#41)", NOW - 20 * DAY,
                          {SCRIPT: "#!/bin/sh\necho bye\n",
                           **{path: "note\n" * 20 for path in changed}})
    result = tmp_path / "out.json"
    llm = _SeatLlm(HIT.replace(f"{PHP}:2", "README.md:12"))
    rc, _, err = _run(r, _vcorpus([_bug_case(r)]), llm, json_out=result)
    assert rc == 0, err
    return [f["path"] for f in json.loads(result.read_text())["cases"]["bug-one"]["findings"]]


def test_run_short_name_prefers_the_changed_file_over_an_unchanged_root_file(tmp_path):
    assert _readme_run(tmp_path, [README]) == [README]


def test_run_short_name_of_a_tree_file_stays_when_two_changed_files_fit(tmp_path):
    assert _readme_run(tmp_path, [README, "ibl5/docs/README.md"]) == ["README.md"]


def test_prompt_hash_moves_with_the_shared_finding_fields(tmp_path):
    # Agent E takes its severity rules from Agent A's file.
    r = _repo(tmp_path)
    before = {s: seats.seat_hash(r["root"], s) for s in "ae"}
    _edit(r["root"], FILE_A, lambda t: t + "\nOne more severity rule.\n")
    for s in "ae":
        assert seats.seat_hash(r["root"], s) != before[s]


@pytest.mark.parametrize("argv", [
    ["run", "--seat", "b"],
    ["run"],
    ["run", "--seat", "e", "--case", "no-such-case"],
    ["run", "--seat", "e", "--case", "bug-unconfirmed"],
    ["prompt", "--seat", "e", "--case", "no-such-case"],
    ["run", "--seat", "e", "--bogus"],
    ["parse", "--check", "some-file"],
    ["parse"],
], ids=["seat-b", "no-seat", "unknown-case", "unconfirmed-case", "prompt-unknown-case",
        "unknown-flag", "check-with-file", "parse-nothing"])
def test_cli_rejects_bad_input(tmp_path, monkeypatch, argv):
    r = _repo(tmp_path)
    llm = _SeatLlm(HIT)
    monkeypatch.setattr(seats, "ClaudeCli", lambda ledger: llm)
    corpus = _vcorpus([_bug_case(r), _bug_case(r, "bug-unconfirmed", status="unconfirmed")])
    if argv[0] != "parse":
        argv = _cli_args(r, tmp_path, corpus, *argv)
    assert _exit_code(argv) == 2
    assert llm.calls == []


def test_cli_prompt_and_parse_are_free(tmp_path, monkeypatch, capsys):
    r = _repo(tmp_path)
    monkeypatch.setattr(seats, "ClaudeCli", lambda ledger: pytest.fail("paid call"))
    corpus = _vcorpus([_bug_case(r)])
    assert seats.main(_cli_args(r, tmp_path, corpus, "prompt", "--seat", "e",
                                "--case", "bug-one")) == 0
    assert "<case-tree>/.claude/review-shared/" in capsys.readouterr().out
    saved = tmp_path / "reply.txt"
    saved.write_text(NIT)
    assert seats.main(["parse", "--seat", "e", str(saved)]) == 0
    assert f"{PHP}:2 severity=nit pre-existing=no" in capsys.readouterr().out
    assert seats.main(["parse", "--check"]) == 0


def test_cli_prompt_skips_the_case_that_a_run_skips(tmp_path, capsys):
    r = _repo(tmp_path)
    corpus = _vcorpus([_bug_case(r, expected=[{"path": PHP, "start": 1, "end": 3}])])
    llm = _SeatLlm(HIT)
    _run(r, corpus, llm)
    assert llm.calls == []
    seats.main(_cli_args(r, tmp_path, corpus, "prompt", "--seat", "e", "--case", "bug-one"))
    out = capsys.readouterr()
    assert "skipped" in out.out + out.err
    assert "<case-tree>" not in out.out


def test_cli_seat_run_never_wired_into_ci():
    workflows = list((CHECKOUT / ".github" / "workflows").glob("*.yml"))
    assert workflows
    assert [w.name for w in workflows if "reviewer-eval seat run" in w.read_text()] == []


@pytest.mark.parametrize("label", [
    "**Checked:**", "Checked:", "**Verification:**", "**Notes:**", "**Method:**", "#### Checked"])
@pytest.mark.parametrize("title", [
    "### 1. Null deref in the repository", "**Null deref in the repository**",
    "1. **Null deref in the repository**"])
def test_parser_title_with_no_file_does_not_take_an_evidence_place(title, label):
    text = (f"{title}\nThe row can be missing.\n\n{label}\n- `a/C.php:9` passes the id.\n"
            f"- `a/R.php:5` reads the row.\n\n{META}\n")
    [found] = seats.parse_seat_output(text, "A")
    assert (found.path, found.line) == ("", 0)
    assert "Null deref in the repository" in found.body


@pytest.mark.parametrize("reply", [
    "Unable to review the diff: the agent file was missing.",
    "Could not open the agent file.", "The tool failed. Unable to load the diff."])
def test_parser_failed_review_without_a_subject_is_not_clean(reply):
    with pytest.raises(rev.EvalUsageError, match="review was not done"):
        seats.parse_seat_output(reply + "\n", "A")


@pytest.mark.parametrize("reply", [
    "I found one important bug: the cast in `getRecord()` was removed.",
    "There are two issues with the new query.", "Found 3 problems.",
    "I\u2019ve found a high-severity regression in the loader."])
def test_parser_reply_that_claims_a_bug_needs_metadata(reply):
    with pytest.raises(rev.EvalUsageError, match="entry without a metadata line"):
        seats.parse_seat_output(reply + "\n", "A")


@pytest.mark.parametrize("reply", [
    "I found no bugs.", "I found the callers and read them.", "There are two callers.",
    "I could not reproduce a failure."])
def test_parser_reply_that_claims_no_bug_stays_clean(reply):
    assert seats.parse_seat_output(reply + "\n", "A") == []


@pytest.mark.parametrize("summary", [
    "## Other sections\nArchitectural fitness: the query stays in `a/c.php:3`.",
    "**Evidence summary for sections with no issues:**\n"
    "- Architecture: `a/c.php:3` keeps the query in the repository.",
    "**Evidence summary for the remaining sections:**\n"
    "Architecture: `a/c.php:3` keeps the query in the repository."])
def test_parser_section_evidence_after_a_finding_is_not_a_lost_finding(summary):
    [found] = seats.parse_seat_output(f"{REAL}\n{summary}\n", "A")
    assert (found.path, found.line) == ("a.js", 10)


@pytest.mark.parametrize("sentence", [
    "The query at `a/c.php:3` uses the primary key.",
    "The filter is indexed at `a/c.php:3`.",
    "The query stays in the repository at `a/c.php:3`."])
def test_parser_clean_section_that_cites_its_evidence_is_clean(sentence):
    assert seats.parse_seat_output(f"## Section 3: Database performance\n{sentence}\n", "A") == []


@pytest.mark.parametrize("sentence", [
    "The loop at `a/c.php:3` runs a query per row.",
    "The query at `a/c.php:3` uses the index and drops a row.",
    "The query at `a/c.php:3` no longer uses the index.",
    "The query is in the loop at `a/c.php:3`.",
    "The token is in the log at `a/c.php:3`.",
    "The index at `a/c.php:3` is right.\n\nThe loop at `a/c.php:9` then skips the last row."])
def test_parser_section_sentence_that_can_be_a_bug_is_unclear(sentence):
    place = "a/c.php:9" if "a/c.php:9" in sentence else "a/c.php:3"
    _assert_unclear(f"## Section 3: Database performance\n{sentence}\n", place)
    _assert_unclear(f"{REAL}\n## Other sections\nArchitectural fitness: {sentence}\n", place)


# ---------------------------------------------------------------------------
# Lines that name a place and have no metadata line
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "## Section 2: Bug detection\nThe query at `x.php:12` binds both parameters.\n",
    "## Query safety\nThe query at `x.php:12` binds both parameters.\n",
    "**2. Bug detection.** The query at `x.php:12` binds both parameters.\n",
    "1. `x.php:12` binds both parameters.\n",
], ids=["section", "any-title", "bold-label", "numbered"])
def test_parser_evidence_sentence_is_not_degraded(text):
    assert seats.parse_reply(text, "A")[0] == []
    _assert_unclear(text, "x.php:12")


@pytest.mark.parametrize("text, place", [
    ("1. Database performance: none.\n\n`x.php:10` is inverted, so empty input crashes.\n",
     "x.php:10"),
    ("## Bug detection\nNo performance issues found.\n\n"
     "The loop at `bin/b:3` breaks on empty input.\n", "bin/b:3"),
    ("No performance issues found. `x.php:20` drops the cast.\n", "x.php:20"),
    ("I checked `x.php:10` and found the guard inverted.\n", "x.php:10"),
    ("The cast in `a/b.php` is lost on line 312.\n", "a/b.php"),
], ids=["after-none", "clean-section-title", "same-line", "checked-and-found", "line-in-words"])
def test_parser_sentence_under_a_clean_title_is_not_dropped(text, place):
    findings, unclear = seats.parse_reply(text, "A")
    assert findings == []
    assert len(unclear) == 1 and place in unclear[0]


@pytest.mark.parametrize("fence", ["```", "```text", "~~~"])
def test_parser_sentence_between_a_wrapping_fence_and_a_code_block_is_unclear(fence):
    text = (f"{fence}\n1. `a.js:10`: breaks.\n{META}\n{fence[:3]}\n\n"
            f"The loop at `b.js:99` skips.\n\n{fence}\nx = 1\n{fence[:3]}\n")
    findings, unclear = seats.parse_reply(text, "A")
    assert [(f.path, f.line) for f in findings] == [("a.js", 10)]
    assert unclear == ["The loop at `b.js:99` skips."]


def test_parser_evidence_above_a_finding_does_not_take_its_place():
    text = ("**1. Architecture.** The query stays in `a.php:3` here.\n\n"
            f"**2. Bug detection.**\n1. `b.php:9`: broken\n{META}\n")
    findings, unclear = seats.parse_reply(text, "A")
    assert [(f.path, f.line) for f in findings] == [("b.php", 9)]
    assert unclear == ["**1. Architecture.** The query stays in `a.php:3` here."]


def test_parser_a_findings_own_lines_are_not_unclear():
    text = f"1. `a.php:3`: broken.\n   It also reads `b.php:9`.\n{META}\n"
    assert len(seats.parse_reply(text, "A")[0]) == 1
    assert seats.parse_reply(text, "A")[1] == []


def test_seat_run_unclear_line_does_not_fail_a_clean_case(tmp_path):
    r = _repo(tmp_path)
    llm = _SeatLlm(f"The change at `{PHP}:2` is safe to run.\n")
    report = tmp_path / "out.json"
    rc, line, err = _run(r, _vcorpus([], [_clean_case(r)]), llm, json_out=report)
    assert rc == 0
    assert (_fields(line)["degraded"], _fields(line)["unclear"]) == ("0", "1")
    assert f"unclear clean-one: The change at `{PHP}:2`" in err
    assert json.loads(report.read_text())["cases"]["clean-one"]["unclear"] == [
        f"The change at `{PHP}:2` is safe to run."]


@pytest.mark.parametrize("line_no, degraded", [(2, "1"), (900, "0")])
def test_seat_run_unclear_line_at_the_bug_degrades_a_miss(tmp_path, line_no, degraded):
    r = _repo(tmp_path)
    llm = _SeatLlm(f"The cast at `{PHP}:{line_no}` is lost.\n")
    rc, line, err = _run(r, _vcorpus([_bug_case(r)]), llm)
    assert (_fields(line)["degraded"], _fields(line)["unclear"]) == (degraded, "1")
    assert rc == int(degraded)
    assert ("unclear line names the bug's place" in err) == (degraded == "1")
