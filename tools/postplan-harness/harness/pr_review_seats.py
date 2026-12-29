"""Score one /pr-review seat (Agent A or Agent E) offline against the reviewer-eval corpus.

Import direction is one way: this module imports reviewer_eval, never the reverse.
reviewer_eval runs as __main__, so an import back would load a second copy whose
EvalUsageError its own `except` would not catch.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import TextIO

from . import classify, slim_review, sql_comments
from . import reviewer_eval as rev
from .adapters.llm import MAX_PROMPT_BYTES, TOOLED_MAX_TURNS, TOOLED_TIMEOUT, ClaudeCli
from .state import Finding, HarnessError, UsageLedger

# ---------------------------------------------------------------------------
# Seat-output parser
# ---------------------------------------------------------------------------

_LOC_RE = re.compile(
    r"(?<![\w:/.])(?P<path>/?(?:[\w.@+~-]+/)*[\w.@+~-]*\w):(?P<line>\d+)(?:[-\u2013]\d+)?(?!\w)")
# An extension, or the whole name of a root file that has none to tell it from a word.
_EXT_RE = re.compile(
    r"\.[A-Za-z]\w*$|^(?:CODEOWNERS|Dockerfile|Gemfile|Jenkinsfile|LICENSE|Makefile|Procfile"
    r"|Rakefile|Vagrantfile)$")
_META_RE = re.compile(
    r"severity:\s*(?P<sev>important|nit)\b[^\u00b7|]*"
    r"\u00b7\s*pre-existing:\s*(?P<pre>yes|no)\b[^\u00b7|]*"
    r"\u00b7\s*bug class:\s*(?P<cls>[^\u00b7]*?)\s*"
    r"\u00b7\s*other instances:\s*(?P<oth>.*)$", re.I)
_META_LEAD_RE = re.compile(r"^\s*(?:[-\u2022]\s+)?severity:", re.I)
_FENCE_RE = re.compile(r"^\s*(?P<run>`{3,}|~{3,})(?P<info>.*)$")
_HEADING_RE = re.compile(r"^#{1,6}\s")
_NUMBERED_RE = re.compile(r"^(?:\*\*)?\d+[a-z]?[.)]\s")       # `1.`, `**2b.`
_MARKER_RE = re.compile(r"^(?:#{1,6}\s+)?(?:\*\*)?(?:\d+[a-z]?[.)]\s+)?(?:\*\*)?`?")
# The self-check lines a reply adds under a finding. A path there is evidence, so it must
# not become the location of the next finding.
_ANNOTATION_RE = re.compile(r"^\s*(?:[-\u2022]\s+)?(?:\u21b3\s*Deeper:|Wrong if:)")
# A dash after the place, or a colon when the line is not a bullet: "`x.php:3`: broken".
_CONTRACT_RE = re.compile(
    r"^(?P<bullet>-\s+)?`?(?P<loc>[^\s`]+:\d+(?:[-\u2013]\d+)?)`?(?:\s+\u2014\s|(?(bullet)(?!)|:\s))")
# A list item led by a place: "- `x.php:3`: broken".
_LED_ITEM_RE = re.compile(r"^-\s+`?[^\s`]+:\d+(?:[-\u2013]\d+)?`?(?::|\s+\u2014)\s+")
# A title that names the file in backticks and the line in words: "`x.sh`, ... (about line 154)".
_TITLE_LOC_RE = re.compile(
    r"`(?P<path>(?:[\w.@+~-]+/)+[\w.@+~-]*\w|[\w.@+~-]*\.[A-Za-z]\w*)`"
    r".*?\b[Ll]ines?\s+(?P<line>\d+)\b")
# "Section 3: ..." or a title that is the name of a section in the seat's agent file. A seat
# can leave the number out, shorten the name or add a note in brackets.
SECTION_NAMES = ("Architectural fitness", "Bug detection", "Database performance",
                 "Git history", "Code comments")
_SHORT_NAMES = ("Architecture", "Architecture fitness", "DB performance",
                "History", "Comments")
_SECTION_NAME = "(?:" + "|".join(map(re.escape, SECTION_NAMES + _SHORT_NAMES)) + ")"
# The words a reply uses for a problem, in the singular.
_PROBLEM = r"(?:issue|problem|finding|bug|defect|flaw|fault)"
_SECTION_TITLE_RE = re.compile(
    r"^(?:#{1,6}\s+|\*\*)section \d+\b"
    r"|^(?:#{1,6}\s+(?:\*\*)?(?:\d+[.)]\s+)?|\*\*(?:\d+[.)]\s+)?|\d+[.)]\s+(?:\*\*)?)"
    + _SECTION_NAME + r"[*.:]*(?:\s*\([^()]*\))?[*.:]*\s*$", re.I)
# A title that names a part of the review, so it is never the title of one finding.
_PART_TITLE_RE = re.compile(
    r"^(?:section \d+\b.*|" + _SECTION_NAME + r"(?:\s*\([^()]*\))?"
    r"|(?:(?:the|my|new|all|code|pr|review|important|confirmed|agent \w)\s+)*"
    rf"(?:{_PROBLEM}s?|nits?|results?|review|report)(?: found)?)\W*$", re.I)
# "sections with no issues", "files that had nothing to report"
_WITH_NONE = (r"(?:with(?:out| no)|that (?:have|had) no)(?: any)? " + _PROBLEM + "s?(?: found)?"
              r"|(?:with|that (?:have|had)) nothing(?: to report)?")
# A short title over lines that say what the seat looked at, not what it found.
_EVIDENCE_TITLE_RE = re.compile(
    r"^(?:(?:(?:section |evidence )?summar(?:y|ies)|(?:section )?evidence)"
    r"(?: (?:by|per|for|of|on)(?: (?:the|each|every|all|other|remaining|enabled|clean)){0,3}"
    rf" (?:sections?|areas?|parts|files)(?: (?:{_WITH_NONE}))?)?"
    r"|unconfirmed|unverified"
    r"|(?:outside|beyond|not (?:in|part of)) (?:this|the) (?:diff|pr|change)"
    r"|(?:(?:other|additional|further|review(?:er)?) )?(?:notes?|observations?|remarks?)"
    r"(?: \(?(?:on|about|outside|beyond|not (?:in|part of)) (?:this|the) (?:diff|pr|change)\)?)?"
    r"|verification|method(?:ology)?"
    r"|how i (?:checked|verified|tested|reviewed)(?: \w+){0,4}"
    r"|(?:i )?(?:could not|did not|not) (?:confirm(?:ed)?|check(?:ed)?|verif(?:y|ied)|test(?:ed)?)"
    r"|gaps|limitations|caveats|(?:other |additional |further |remaining )?checks"
    r"(?: (?:i )?(?:made|done|run|ran|performed))?"
    r"|(?:other |additional )?(?:things|places|areas|paths|code) (?:i |that were )?(?:checked|read|verified)"
    r"|(?:considered|checked)(?:,? (?:and|but))? (?:not reported|rejected|dropped|dismissed|clean|fine)"
    r"|ruled out|dismissed|not reported|(?:other )?clean (?:sections|areas|files)"
    rf"|(?:the )?(?:other |remaining )?(?:sections|areas|files) (?:{_WITH_NONE})"
    r"|what was (?:not )?(?:checked|read|reviewed|verified|tested|traced)(?: \w+){0,4}"
    r"|verdict|conclusion|overall|overview"
    r"|(?:files )?(?:checked|read)"
    r"|what i (?:checked|read|verified|tested|ran|could not|couldn't|did not|didn't)(?: \w+){0,4})"
    r"\W*$", re.I)
# The same review said in a list item, with or without a label: "- Queries: checked `x.php:3`."
_CHECKED_ITEM_RE = re.compile(
    r"^\s*(?:[-\u2022]|\d+[.)])\s+(?:[*`]*\w[\w /-]*[*`]*:[*`]*\s+)?(?:i (?:have )?)?"
    r"(?:checked|read|reviewed|traced|verified|compared|confirmed)\b", re.I)
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-\u2022]|\d+[a-z]?[.)])\s")
# What a line led by a location says when it reports no bug. The whole clause must say it:
# "not checked for null" is a bug, "not checked." is not.
_CLEAN_RE = re.compile(
    rf"^\W*(?:no (?:(?:new|other|further|real) )?{_PROBLEM}s?"
    r"(?: (?:found|here|seen|detected|identified|noted|present|spotted|to report))*"
    r"[*`\s]*(?:[.;]|[\u2014\u2013](?!\s*but\b)|$)"
    r"|not (?:checked|confirmed|verified|tested)\s*(?:[.;]|$)"
    r"|i (?:did not|didn't|could not|couldn't) (?:check|confirm|verify|test|run|read)\b)", re.I)


# The same for a whole section: one of its sentences says that nothing was found. It can name
# what kind of problem the seat looked for, as listed kinds or as one open word per comma or
# "or". Two open words in a row would read "No tests cover these bugs" as clean.
_KIND = (r"(?:new|other|further|real|performance|database|query|index|n\+1|sql|security|xss|logic"
         r"|correctness|comment|documentation|history|regression|shell|workflow|portability|test"
         r"|coverage|type|style|important|critical|significant|blocking|obvious)")
_QUALIFIER = r"(?:new|other|further|real|important|critical|significant|blocking|obvious)"
# No "/" here: it separates two kinds, and one that fits both ways makes a long path slow.
_OPEN_KIND = r"(?!(?:one|longer|matter)\b)[\w+.-]+"
# Where the seat looked: "with the query", "in the changed code". A verb or a condition in it
# can make the sentence a finding, so neither fits.
_SCOPE_WORD = (r"(?: (?!(?:is|are|was|were|be|has|have|had|get|gets|when|while|if|unless"
               r"|until|after|before|because|so|that|which)\b)[\w`./+-]+)")
# "in any section", "in either of the two files". After these words only a part of the review
# or of the diff fits: "in any caller" can go on to say what the caller does.
_ANY_PART = (r"(?:any|either|each|every|all|both)(?: of (?:the|these|my))?"
             rf"{_SCOPE_WORD}{{0,2}} (?:sections?|areas?|parts?|categor(?:y|ies)|files?|hunks?)"
             rf"{_SCOPE_WORD}{{0,3}}")
# "in my scope", "in Agent E's sections".
_OWN_PART = (r"(?:my|our|(?:this|the) (?:agent|seat)['\u2019]s|(?:agent|seat) \w['\u2019]s)"
             r"(?: (?:own|assigned|enabled))? (?:scope|remit|sections?|areas?|parts?|files?)")
_SCOPE = (r"(?: (?:in|with|within|from|for|on|across|under)"
          rf" (?:(?:the|this|these|any of the){_SCOPE_WORD}{{1,4}}|{_ANY_PART}|{_OWN_PART}))")
# "I found", "there were". The negated form takes "any" where the others take "no".
_FOUND = r"(?:(?:i|we)(?: have)? |have )?(?:found|see|saw|spotted|identified|noted)"
_NOT_FOUND = (r"(?:(?:i|we) )?(?:did not|didn['\u2019]t|do not|don['\u2019]t|could not|couldn['\u2019]t)"
              r" (?:find|see|spot|identify|notice)")
_NONE_FOUND_RE = re.compile(
    rf"^\W*(?:(?:{_FOUND} )?nothing(?: (?:new|else|further|more))?"
    r" (?:to (?:report|flag|raise|add|note)|(?:was )?found|stood out|of note)"
    rf"|(?:(?:{_FOUND}|there (?:are|were|is|was))? ?no|{_NOT_FOUND} any)"
    rf" (?P<kinds>(?:{_KIND}(?:,? (?:and|or) |, | |/))*"
    rf"|(?:{_QUALIFIER} )*{_OPEN_KIND}(?:(?:,? (?:and|or) |, |/){_OPEN_KIND})* )"
    rf"(?:{_PROBLEM}s?|concerns?|conflicts?|regressions?|violations?)"
    r"(?: (?:(?:were|was|have been|has been) )?"
    r"(?:found|here|seen|detected|identified|noted|present|spotted|introduced|to report))*)"
    rf"{_SCOPE}?\W*$", re.I)
_SENTENCE_END_RE = re.compile(r"(?<=[.;:!?])[*`]*\s+|\s+[\u2014\u2013-]\s+")
# "None." as the whole answer, the way the prompt asks for it, or after a title such as
# "Findings:", or after the name of a section: "Bug detection: none." "None of the callers" is
# not. "Important findings: none" leaves room for a nit.
_SECTION_LABEL = (rf"(?:\d+[.)][\s*]+)?(?:section \d+\b(?:[\s:(*\u2014\u2013-]+{_SECTION_NAME})?"
                  rf"|{_SECTION_NAME}(?:(?:,? and |, ){_SECTION_NAME})*)(?:\s*\([^()]*\))?")
_NONE_RE = re.compile(
    rf"^[\s*#-]*(?:(?:(?:(?:the|my|new|all|review|code) )*{_PROBLEM}s\**:"
    rf"|{_SECTION_LABEL}[)*]*(?::|\s*[\u2014\u2013]|\s+-))[\s*]*)?"
    r"none(?: found)?\**(?:[.!]\**(?:\s|$)|\s*$)", re.I)
# The places a sentence says are clean: "in `x.sh:3` and `y.sh:9`".
_PLACE = r"(?:`[^`\s]+:\d[^`\s]*`|[^`\s]+:\d+(?:[-\u2013]\d+)?\b)"
_AT_PLACES_RE = re.compile(rf" (?:in|at|with|within|for|on) {_PLACE}(?:(?:,? and |, ){_PLACE})*")
_OTHER_RE = re.compile(r"\b(?:other|further|else|more)\b", re.I)
_BUT_RE = re.compile(r"\b(?:but|however|except|although|though|apart from|aside from|besides"
                     r"|other than|unless)\b", re.I)
# "No issues (`x.php:3` uses the index)." The note in brackets says what was checked.
_CLEAN_NOTE_RE = re.compile(r"\s+\([^()]*(?:\([^()]*\)[^()]*)*\)(?=[*`]*[.;:!?]?[*`]*(?:\s|$))")
# "I traced `x.php:3`": what the seat looked at and nothing more. A verb after it can state a bug.
_LOOKED_AT = (
    r"^\W*(?:(?:i|we)(?: have|'ve|\u2019ve)?(?: also| then| first)? )?"
    r"(?:traced|checked|read|reviewed|followed|compared|searched|tested|inspected)"
    r"(?:,? (?!(?:is|are|was|were|be|has|have|had|get|gets|when|while|if|until|after|before"
    r"|because|so|that|which|can|could|does|do|not|no|never|it|they|this|these)\b)"
    r"[\w`./+:()-]+){1,12}?")
_LOOKED_AT_RE = re.compile(rf"{_LOOKED_AT}\W*$", re.I)
# The same in front of "found no bugs".
_DID_AND_RE = re.compile(
    rf"{_LOOKED_AT},? and (?=(?:(?:i|we) )?(?:found|saw|spotted|identified|did not|didn))", re.I)


def _clean_matches(line):
    """The match of each sentence of the line that says nothing was found."""
    parts = _SENTENCE_END_RE.split(_CLEAN_NOTE_RE.sub("", line))
    found = (_NONE_FOUND_RE.match(_DID_AND_RE.sub("", part, count=1)) for part in parts)
    return [m for m in found if m]


def _says_clean(line):
    """True when a sentence of the line says nothing was found and no "but" takes it back."""
    return not _BUT_RE.search(line) and (
        _NONE_RE.match(line) is not None or bool(_clean_matches(line)))


def _says_all_clean(line):
    """True when the line says nothing was found at all. "No other issues." does not say that:
    it follows something that was found."""
    return _says_clean(line) and (_NONE_RE.match(line) is not None or any(
        not _OTHER_RE.search(m[0]) for m in _clean_matches(line)))


def _says_one_kind_clean(line):
    """True when the line rules out only one kind of problem: "No performance issues found."
    A bug of another kind can stand next to it."""
    return _NONE_RE.match(line) is None and all(
        re.sub(rf"\b{_QUALIFIER}\b|\W", "", m["kinds"] or "", flags=re.I)
        for m in _clean_matches(line) if not _OTHER_RE.search(m[0]))


_NOT_REVIEWED_RE = re.compile(
    r"(?:\b(?:i|we) |^\W*|(?<=[.!?]) )(?:could not|couldn['\u2019]t|cannot|can['\u2019]t"
    r"|did not|didn['\u2019]t|was(?: not|n['\u2019]t) able to|(?:(?:was|am|were) )?unable to"
    r"|not able to)(?: \w+)? (?:review|read|open|access|load|complete|finish)\b", re.I)
# "I found one important bug: the cast was removed." A count is needed: "I found the callers"
# claims no bug.
_CLAIMS_BUG_RE = re.compile(
    r"\b(?:(?:i|we)(?: have|['\u2019]ve)?(?: also)? (?:found|saw|see|spotted|identified)"
    r"|there(?: is|['\u2019]s| are)|^\W*found)"
    r" (?:an?|one|two|three|four|five|some|several|multiple|\d+)(?: [\w-]+){0,3}"
    r" (?:bug|issue|problem|defect|flaw|error|regression|finding|concern)s?\b", re.I)


# The name of one numbered section, as a title or as the label of a line: "- Git history: none."
_NAMES_SECTION_RE = re.compile(rf"^[\W\d]*(?:section \d+|{_SECTION_NAME})\b", re.I)


# A sentence that says the code at a place is right: "The query at `x.php:3` uses the primary
# key." It must end there. More text, as in "uses the index and drops a row", can be a bug.
_HOLDS_RE = re.compile(
    r"^[^;\u2014]*\b(?:(?:still |already )?(?:stays?|lives?) in(?: the)?(?: \w+){0,3}"
    r"|(?:is|are) (?:still |already )?in(?: (?:the|a|its|their))?(?: (?:repository|service|class|helper))?"
    r"|(?:still |already )?uses? (?:the|an?)(?: (?:primary|unique|covering|existing|composite|foreign"
    r"|new|same|shared|prepared))? (?:index|key|statement|repository|helper|transaction)"
    r"|(?:still |already )?keeps? the split"
    r"|(?:still |already )?(?:follows?|match(?:es)?) the(?: (?:same|existing|repository|service"
    r"|naming|project|usual))* (?:patterns?|conventions?|rules?|callers?|schema)"
    r"|(?:is|are)(?: still| already)? (?:right|correct|fine|safe|sound|valid|indexed|quoted|escaped"
    r"|bound|unchanged)"
    r"|runs? (?:one|a single) query)"
    r"(?: (?:in|at|on) (?:the )?)?"
    rf"\s*(?:{_PLACE})?[\s.*`]*$", re.I)
_DOUBT_RE = re.compile(
    r"\b(?:no|not|never|nothing|only|without|wrong|once|twice|after|before|until|bug|broken|unsafe"
    r"|raw|unescaped|unquoted|stale|missing|loop)\b|n['\u2019]t\b", re.I)


def _says_holds(line):
    """True when each sentence of the line says the code is right, or that the seat looked."""
    parts = [p for p in re.split(r"(?<=[.!?])[*`]*\s+", line) if p.strip()]
    return bool(parts) and all(
        _LOOKED_AT_RE.match(p)
        or (_HOLDS_RE.match(p) and not _BUT_RE.search(p) and not _DOUBT_RE.search(p))
        for p in parts)


def _only_looked(line):
    """True when each sentence of the line that names a place only says the seat looked there."""
    return all(_LOOKED_AT_RE.match(p) for p in re.split(r"(?<=[.!?])[*`]*\s+", line)
               if _first_loc(p))


def _not_covered(block):
    """(lines, said): the lines of a reply that no "nothing found" covers, and whether it says
    that anywhere. Under the title of a numbered section, or on a line with the name of one,
    it covers that section only. Anywhere else it covers the whole reply, or only its own line
    when it rules out one kind of problem."""
    parts, level = [[]], 0                   # level: of the open section's title, 0 for none
    clean, one_kind = set(), False
    for ln in block:
        heading = re.match(r"#{1,6}(?=\s)", ln)
        rank = len(heading[0]) if heading else 7
        named = _NAMES_SECTION_RE.match(ln)
        if (heading or named) and (not level or rank <= level):
            titled = heading or _SECTION_TITLE_RE.match(ln) or ln.startswith("**")
            if named or level:
                parts.append([])
            level = rank if named and titled else 0
        parts[-1].append(ln)
        if _says_all_clean(ln):
            if level or named:
                clean.add(len(parts) - 1)
            elif _says_one_kind_clean(ln):
                parts[-1].pop()
                one_kind = True
            else:
                return [], True
        if named and not level:
            parts.append([])                 # a label names its own line only
    # Text about what the seat did is no finding next to a clean section.
    did = _DID_RE.match if clean else _only_looked if one_kind else lambda _: False
    return [ln for i, part in enumerate(parts) if i not in clean for ln in part
            if not did(ln)], bool(clean) or one_kind


def _says_places_clean(line):
    """True when each sentence that names a place says nothing was found there: "I found no
    issues in `x.sh:3`." It says nothing about the rest of the reply."""
    parts = [p for p in re.split(r"(?<=[.!?])[*`]*\s+", line) if _first_loc(p)]
    return bool(parts) and all(
        _AT_PLACES_RE.search(p) and _says_all_clean(_AT_PLACES_RE.sub("", p, count=1))
        for p in parts)


def _after_clean(line):
    """The text of a line without the sentences that say nothing was found."""
    parts = re.split(r"(?<=[.!?])[*`]*\s+", line)
    return " ".join(p for p in parts if not _says_clean(p))


def _before_no_other(line):
    """The text of a finding in front of a last sentence such as "No other issues.", or None.
    That sentence is about the rest of the diff, so the place before it stays the finding's."""
    *text, end = re.split(r"(?<=[.!?])[*`]*\s+", line.rstrip())
    said = " ".join(text)
    if _OTHER_RE.search(end) and _says_clean(end) and _first_loc(said) and not _says_clean(said):
        return said
    return None


def _quotes_clean(line):
    """True when "no issues" only ends a clause that names a place: "`x.php:3` prints: no
    violations." can be the text of a finding, unlike "No issues. `x.php:3` is indexed."."""
    parts = re.split(r"(?<=[.!?])[*`]*\s+|\s+[\u2014\u2013-]\s+", line)
    said = [p for p in parts if _says_clean(p)]
    return bool(said) and all(
        any(_first_loc(p[:m.start()]) and _says_clean(p[m.end():])
            for m in re.finditer(r"[:;][*`]*\s+", p)) for p in said)


def _first_loc(text):
    for m in _LOC_RE.finditer(text):
        if "/" in m["path"] or _EXT_RE.search(m["path"]):   # drops 12:30 and localhost:8080
            return m["path"], int(m["line"]), m.start()
    return None


# A title that opens in bold and ends with its place in words: "**Cast lost** in `x.php` (line 3)".
# A bold label with a colon ("**Fix:** ...") starts a detail, not a title.
_BOLD_TITLE_END_RE = re.compile(r"^\*\*[^*]*[^*:]\*\*(?!:).*?\b[Ll]ines?\s+\d+(?:[-\u2013]\d+)?[)*.:\s]*$"
                                r"|^\*\*[^*:]*\b[Ll]ines?\s+\d+(?:[-\u2013]\d+)?\)?[.:]?\*\*[.:]?\s*$")
# A line that holds a location and nothing else, the way a reply states it under a title.
_BARE_LOC_RE = re.compile(
    r"^\s*[*`]*(?P<loc>[^\s`*]+:\d+(?:[-\u2013]\d+)?)[*`]*\s*$", re.I)
# The same line with its line number in words: "**File:** `x.php` (line 3)".
_LABEL = r"(?:[-\u2022]\s+)?[*`]*(?:files?|locations?|where|path|line)[*`]*:[*`]*\s+"
# A labelled place with text after it: "**File:** `x.php:3` (also `:44`)".
_LABELLED_LOC_RE = re.compile(rf"^\s*{_LABEL}(?:(?:in|at)\s+)?[\[*`]*(?P<loc>[^\s`*\[\]]+:\d+)\b", re.I)
_PLAIN_PATH = r"[*`]*(?P<path>(?:/?[\w.@+~-]+/)+[\w.@+~-]*\w|[\w.@+~-]*\.[A-Za-z]\w*)[*`]*"
_LINE_WORDS = r"lines?[*`]*:?[*`]*\s+[*`]*(?P<line>\d+(?:[-\u2013]\d+)?)[*`]*"
_WORDED_LOC_RE = re.compile(
    rf"^(?P<lead>\s*(?:{_LABEL})?){_PLAIN_PATH}[,:]?\s+\(?(?:(?:at|on|about|around)\s+)?"
    rf"{_LINE_WORDS}\)?[*.]*\s*$", re.I)
_FILE_LINE_RE = re.compile(rf"^(?P<lead>\s*{_LABEL}){_PLAIN_PATH}\s*$", re.I)
# A labelled one can have text after it: "**File:** `x.php` (line 3), in `run()`".
_LABELLED_WORDS_RE = re.compile(
    rf"^(?P<lead>\s*{_LABEL}){_PLAIN_PATH}[,:]?\s+\(?(?:(?:at|on|about|around)\s+)?"
    rf"{_LINE_WORDS}\b(?P<rest>.*)$", re.I)
_LINE_LINE_RE = re.compile(rf"^\s*(?:[-\u2022]\s+)?[*`]*{_LINE_WORDS}\s*$", re.I)
# A bold, bulleted or numbered title that ends with its place: "**Cast lost** (`x.php:3`)".
# In backticks the place needs nothing in front of it.
_PLACED_TITLE_RE = re.compile(
    r"^(?:(?:[-\u2022]|\d+[a-z]?[.)])\s+)?"
    r"(?:\*\*(?P<bold>[^*]+)\*\*\s*(?:\(|[\u2014\u2013-]\s|(?:at|in|on)\s|(?=`))|(?P<plain>[^*(]+)\()\s*"
    r"`?(?P<loc>[^\s`()]+:\d+(?:[-\u2013]\d+)?)`?\)?(?:[.:]?\s*$|[.:]\s|\s+[\u2014\u2013-]\s)")
_BOLD_LINE_RE = re.compile(r"^(?:[-\u2022]\s+)?\*\*(?P<bold>[^*]+)\*\*[.:]?\s*$")
# A bold label on a detail of the entry above. It titles no finding of its own.
_DETAIL_RE = re.compile(
    r"^(?:also|callers?|causes?|compare(?: with)?|conflicts with|example|evidence|failing input|files?|fix|impact|input"
    r"|line|locations?|path|rule matched|same bug|see(?: also)?|suggested fix|user impact"
    r"|what happens|what is wrong|where|why)\W*$", re.I)


def _placed_title(line):
    """True for a title, other than a heading, that states its own place."""
    m = _PLACED_TITLE_RE.match(line)
    if m and _first_loc(m["loc"]):
        text = m["bold"] or m["plain"]
        # Plain text opens an entry only as a numbered title: a sentence can end this way too.
        if m["bold"] is None and not _NUMBERED_RE.match(line):
            return False
    else:
        m = _BOLD_LINE_RE.match(line)
        if not m or not _first_loc(m["bold"]):
            return False
        text = m["bold"]
    return not (_DETAIL_RE.match(text) or _EVIDENCE_TITLE_RE.match(text))


def _detail_line(line):
    """True for a line led by a bold detail label: "**Fix:** cast it."."""
    m = re.match(r"\*\*(?P<bold>[^*]+)\*\*", line)
    return bool(m and _DETAIL_RE.match(m["bold"]))


def _bare_loc(line):
    m = _BARE_LOC_RE.match(line) or _LABELLED_LOC_RE.match(line)
    return _first_loc(m["loc"]) if m else None


def _labelled_loc(line):
    """The place that a `**Location:**` or `**File:**` line starts with. Text can follow it."""
    m = _LABELLED_LOC_RE.match(line)
    return _first_loc(m["loc"]) if m else None


def _led_by_loc(line):
    """True for a line that is not a list item and whose first word is a location."""
    found = _first_loc(line[_MARKER_RE.match(line).end():])
    return found is not None and found[2] == 0 and not _LIST_ITEM_RE.match(line)


def _titled_by_loc(line):
    """True for a title that leads with a location: it opens an entry of its own."""
    return _led_by_loc(line) and bool(
        _HEADING_RE.match(line) or _NUMBERED_RE.match(line) or _bold_title(line))


def _bold_title(line):
    """True for a bold line that names a finding, not a detail of one or what was checked."""
    m = _BOLD_LINE_RE.match(line)
    return bool(m) and not (_DETAIL_RE.match(m["bold"]) or _EVIDENCE_TITLE_RE.match(m["bold"]))


def _title_loc(line):
    """(path, line, pos) from a numbered, heading or bold title that names its line in words."""
    if not (_HEADING_RE.match(line) or _NUMBERED_RE.match(line)
            or _BOLD_TITLE_END_RE.match(line)):
        return None
    return _worded_loc(line)


def _worded_loc(line):
    m = _TITLE_LOC_RE.search(line)
    return (m["path"], int(m["line"]), m.start()) if m else None


def _is_located_start(line):
    """Agent E's `file:line — ...` line, or a numbered, heading or bold line led by a location."""
    c = _CONTRACT_RE.match(line)
    if c and _first_loc(c["loc"]):
        return True
    if not (_HEADING_RE.match(line) or _NUMBERED_RE.match(line) or line.startswith("**")):
        return False
    found = _first_loc(line[_MARKER_RE.match(line).end():])
    return found is not None and found[2] == 0


def _is_clean_line(line):
    """A line led by a location that says there is no bug there, or that nobody looked."""
    if not _is_located_start(line):
        return False
    c = _CONTRACT_RE.match(line)
    m = None if c else _LOC_RE.search(line)
    return bool(_CLEAN_RE.match(line[c.end() if c else m.end():]))


def _list_style(line):
    """(indent, number) of a list item. A bullet has number 0. None for any other line."""
    m = re.match(r"(\s*)(?:[-\u2022]|(\d+)[a-z]?[.)])\s", line)
    return (len(m[1]), int(m[2] or 0)) if m else None


def _is_checked_item(section):
    """True for a numbered item whose sentence starts at a location, with no "but" in it:
    "1. `x.php:3` uses the index." A dash or colon after the place makes it a finding."""
    title = section[0]
    m = _LOC_RE.search(title)
    return bool(
        _NUMBERED_RE.match(title) and _is_located_start(title)
        and re.match(r"[`*]*\s+\w", title[m.end():]) and not any(map(_BUT_RE.search, section)))


def _opens_evidence(line):
    """True for a title such as "Checked:" over a list of what the seat looked at."""
    text = line[_MARKER_RE.match(line).end():].replace("*", "").strip()
    return bool((_HEADING_RE.match(line) or line.startswith("**")
                 or line.rstrip(" *").endswith(":")) and _EVIDENCE_TITLE_RE.match(text))


def _drop_clean_sections(block, last):
    """`block` without the text of each section that says it found nothing. That text cites
    what was checked, so its places belong to no finding.

    A section runs from its title to the next line that can open an entry. When a metadata
    line follows `block`, the last section can hold its finding, so there only the sentence
    that says "no issues" goes. It stays when it can be the finding's own text, as the only
    place there is. `last` is True when no metadata line follows.

    A numbered list of checked places under a clean text goes too, unless a metadata line is
    right under the list: then an item of it is a finding.

    A title such as "Checked:" stays. The items under it can open sections of their own, and
    without the title they would read as findings."""
    def keep(ln):
        return bool(_BUT_RE.search(ln)) or _opens_evidence(ln)

    def opens(i):
        ln = block[i]
        if _detail_line(ln):                 # it belongs to the section above it
            return False
        return bool(_HEADING_RE.match(ln) or _NUMBERED_RE.match(ln) or ln.startswith("**")
                    or _is_located_start(ln) or _opens_entry(block, i))

    starts = [i for i in range(len(block)) if opens(i)]
    out = block[:starts[0]] if starts else list(block)
    clean = bool(out) and _says_clean(out[-1])
    spans = list(zip(starts, [*starts[1:], len(block)]))
    open_from = len(spans)                   # the list that a metadata line closes starts here
    while not last and open_from and _is_checked_item(block[slice(*spans[open_from - 1])]):
        open_from -= 1
    for i, (start, end) in enumerate(spans):
        title, body = block[start], block[start + 1:end]
        closed = last or end < len(block)
        if clean and i < open_from and _is_checked_item(block[start:end]):
            continue
        said = None if closed or not body or _SECTION_TITLE_RE.match(title) else (
            _before_no_other(body[0]))
        if said:
            body[0] = said                   # only the "no other issues" sentence goes
        body_clean = bool(body and _says_clean(body[0]))
        if body_clean and not closed and not _first_loc("\n".join([title, *body[1:]])):
            if _quotes_clean(body[0]):
                body_clean = False
            elif _first_loc(_after_clean(body[0])):
                body[0], body_clean = _after_clean(body[0]), False
        clean = _says_clean(title) or body_clean
        if _is_located_start(title):
            out += [title, *body]            # it names its own place: _is_clean_line judges it
        elif _says_clean(title) and closed:
            out += [ln for ln in body if keep(ln)]
        elif body_clean:
            out += [title, *(ln for ln in body[1:] if not closed or keep(ln))]
        else:
            out += [title, *body]
    return out


def _drop_evidence(block):
    """(kept, owner): `block` without the lines that report what the seat checked.

    Only a line that says so itself, or a list item under a title that says so, is dropped,
    with the indented lines under that item. The list ends where its style changes or its
    numbers start again. Any other located line still needs its metadata line: a lost one
    looks the same.

    `owner` is the last dropped item when nothing follows it, or the last bold numbered title
    of a summary with the lines under it. A metadata line right under it is about that item,
    unless an entry above the evidence title is still open. Then `owner` is empty."""
    kept, owner = [], []
    under, first, last = False, None, None   # first, last: style of the evidence list's items
    titled = False                           # owner opens with a bold numbered title
    above = False                            # an entry was open when the evidence title came
    for ln in block:
        opens = _HEADING_RE.match(ln) or ln.startswith("**")
        item = _list_style(ln)
        if _opens_evidence(ln):
            if not under:
                above = (_holds_entry(kept, prose=not _HEADING_RE.match(ln))
                         or _open_title(kept) is not None)
            under, first, titled = True, None, False
        elif under and ln.startswith("**") and _NUMBERED_RE.match(ln) and not _placed_title(ln):
            titled = not _says_clean(ln)
            owner = [ln] if titled else []
            continue                         # "**1. Architecture.** ..." in a summary
        elif opens or (_is_located_start(ln) and not item):
            under = False
        elif under and item and first and item[0] <= first[0]:
            if bool(item[1]) != bool(first[1]) or (item[1] and item[1] <= last[1]):
                under = False                # another list: its items are findings
            last = item
        if under and item and first is None:
            first = last = item
        titled = titled and under
        if titled:
            owner.append(ln)
            if not item:
                kept.append(ln)
        elif (under and item) or _is_clean_line(ln):
            owner = [*owner, ln] if owner and item and first and item[0] > first[0] else [ln]
        elif owner and not item and ln[:1].isspace():
            owner.append(ln)                 # the rest of a dropped item
        else:
            owner = []
            kept.append(ln)
    return kept, [] if above else owner


def _join_evidence(block, breaks, lost=False):
    """`block` with each "Evidence:" label under a finding's title taken out, so the list under
    it reads as that finding's own text. Its items are indented: a numbered one opens no entry.

    The title must name a finding and neither it nor the text under it can state a place yet.
    Any other list of evidence says what the seat checked, and _drop_evidence takes it out.
    With `lost`, no metadata line follows, and only a numbered title is sure to be a finding.
    `breaks` gets the lines that this puts at the start of a paragraph."""
    out, title, first, last, joined = [], None, None, None, False
    for ln in block:
        text = ln[_MARKER_RE.match(ln).end():].replace("*", "").strip()
        item = _list_style(ln)
        if joined and (item or ln[:1].isspace()):
            if item and first and item[0] <= first[0] and (
                    bool(item[1]) != bool(first[1]) or (item[1] and item[1] <= last[1])):
                joined = False               # another list: its items are findings
            else:
                new = f"    {ln}"
                if ln in breaks or first is None:
                    breaks.add(new)
                if item:
                    first, last = first or item, item if not first or item[0] <= first[0] else last
                out.append(new)
                continue
        heading = _HEADING_RE.match(ln)
        if (title is not None and _opens_evidence(ln) and re.match(r"evidence\W*$", text, re.I)
                and (not heading or _style(ln)[0] < _style(out[title])[0])
                and not _states_place(out[title:]) and not any(map(_says_clean, out[title:]))):
            joined, first, last = True, None, None
            continue
        joined = False
        if heading or _NUMBERED_RE.match(ln) or _bold_title(ln):
            finding = not (_names_a_part(ln) or _EVIDENCE_TITLE_RE.match(text)
                           or (lost and not _NUMBERED_RE.match(ln.lstrip("# "))))
            title = len(out) if finding else None
        out.append(ln)
    return out


def _open_title(block):
    """The index of the last title in `block` when it names a finding: no part of the review,
    no evidence title, and no text under it that says the section is clean."""
    for i in range(len(block) - 1, -1, -1):
        ln = block[i]
        if _HEADING_RE.match(ln) or _NUMBERED_RE.match(ln) or _bold_title(ln):
            text = ln[_MARKER_RE.match(ln).end():].replace("*", "").strip()
            finding = not (_names_a_part(ln) or _EVIDENCE_TITLE_RE.match(text)
                           or any(map(_says_clean, block[i:])))
            return i if finding else None
    return None


def _holds_entry(block, prose):
    """True when a finding is open at the end of `block`: a title that is not about evidence,
    with a place in it or under it. With `prose`, a place in any text counts."""
    if prose:
        return _first_loc("\n".join(block)) is not None
    if _entry_starts(block):
        return True
    return any(
        (_HEADING_RE.match(ln) or _NUMBERED_RE.match(ln) or _bold_title(ln))
        and not _EVIDENCE_TITLE_RE.match(ln[_MARKER_RE.match(ln).end():].replace("*", "").strip())
        and _first_loc("\n".join(block[i:])) for i, ln in enumerate(block))


def _style(line):
    """(rank, number) of a line that can open an entry. A higher rank opens a new entry under
    a lower one. Rank 0 is no opener."""
    bold = line.startswith("**")
    num = re.match(r"(?:\*\*)?(\d+)[a-z]?[.)]\s", line)
    heading = re.match(r"(#{1,6})\s", line)
    if heading:
        return 20 - len(heading[1]), 0
    if num:
        return (5 if bold else 4), int(num[1])
    if bold:
        return 3, 0
    if _placed_title(line):
        return 1, 0
    c = _CONTRACT_RE.match(line)
    return ((1 if line.startswith("-") else 2) if c and _first_loc(c["loc"]) else 0), 0


def _opens_entry(block, i):
    """A title that states its place: in words, in the title, or alone on the next line."""
    line = block[i]
    if _placed_title(line):
        return True
    if not (_HEADING_RE.match(line) or _NUMBERED_RE.match(line) or line.startswith("**")):
        return False
    if _bare_loc(line) or _EVIDENCE_TITLE_RE.match(
            line[_MARKER_RE.match(line).end():].replace("*", "").strip()):
        return False
    if _title_loc(line):
        return True
    if _SECTION_TITLE_RE.match(line) and not _first_loc(line):
        return i + 1 < len(block) and _bare_loc(block[i + 1]) is not None
    if i + 1 < len(block) and (_bare_loc(block[i + 1]) or (
            _led_by_loc(block[i + 1]) and not _titled_by_loc(block[i + 1]))):
        lead = re.match(r"\*\*([^*]+)\*\*", line)
        if lead and _DETAIL_RE.match(lead[1]):
            return False                     # "**Fix:** cast it." is part of the entry above
        return not _BOLD_LINE_RE.match(line) or _bold_title(line)
    return _style(line)[0] >= 5 and _first_loc(line) is not None


def _names_a_part(line):
    """True for `## Findings` or `### Section 2: Bug detection`, with no place in the title."""
    marker = _MARKER_RE.match(line)
    title = line[marker.end() if marker else 0:].replace("*", "").strip()
    return _first_loc(line) is None and _PART_TITLE_RE.match(title) is not None


def _next_in_list(rest):
    """The items led by a place that carry on a list of findings. The list ends at the first
    line that is no item and no text of one, such as the title of a summary."""
    found = []
    for ln in rest:
        if _LED_ITEM_RE.match(ln):
            found.append(ln)
        elif not (_LIST_ITEM_RE.match(ln) or ln[:1].isspace()):
            break
    return found


def _entry_starts(block):
    """Index of every line in `block` that opens an entry."""
    starts = []
    top, step, under_bare = 0, 0, False      # top: rank of the entry the walk is inside
    for i, ln in enumerate(block):
        rank, number = _style(ln)
        # A numbered line under a title of another style is a step of that entry when its
        # list started at 1. `2.` with no `1.` before it is the next entry.
        in_list = rank == 4 and top not in (0, 4) and number in (1, step + 1)
        if in_list:
            step = number
        body = in_list or (rank != 4 and 0 < rank < top) or (rank == 1 and under_bare)
        if (_is_located_start(ln) or _opens_entry(block, i)) and not body:
            starts.append(i)
            top, step = rank, 0
        elif rank >= max(top, 7):            # a section heading ends the entry above it
            top, step = 0, 0
        elif _bare_loc(ln):
            under_bare = True
    return starts


def _raise_lost(line):
    raise rev.EvalUsageError(f"entry without a metadata line: {line[:120]}")


def _raise_lost_titles(block, headings):
    """Raise for a title whose own text names a place, when no metadata line follows it.
    A heading counts only with `headings`: above a finding it can title the whole section.
    A section title with no place in it names a part of the review. The prompt asks for
    a summary there that cites what was checked, so its text is not a lost finding."""
    title = None
    for ln in block:
        if _SECTION_TITLE_RE.match(ln) and not _first_loc(ln):
            title = None
            continue
        if _HEADING_RE.match(ln) or _bold_title(ln) or _EVIDENCE_TITLE_RE.match(
                ln.replace("*", "").strip()):
            title = ln if _bold_title(ln) or (
                headings and _HEADING_RE.match(ln) and not _EVIDENCE_TITLE_RE.match(
                    ln[_MARKER_RE.match(ln).end():].replace("*", "").strip())) else None
        if title and _first_loc(ln):
            # A section of the reply can have any title. Its list says what was checked.
            if (_CHECKED_ITEM_RE.match(ln) and _HEADING_RE.match(title)
                    and not _NUMBERED_RE.match(title.lstrip("# ")) and not _BUT_RE.search(ln)):
                continue
            # "Architectural fitness: the query stays in `x.php:3`." is a section's evidence.
            if _HEADING_RE.match(title) and _NAMES_SECTION_RE.match(ln) and _says_holds(ln):
                continue
            _raise_lost(title)


def _last_part(block):
    """The index under the last heading that names a part of the review and has a place below
    it. A place above that heading was cited for another part."""
    for i in range(len(block) - 1, -1, -1):
        titled = _HEADING_RE.match(block[i]) and _names_a_part(block[i])
        if ((titled or (_SECTION_TITLE_RE.match(block[i]) and not _first_loc(block[i])))
                and _first_loc("\n".join(block[i + 1:]))):
            return i + 1
    return 0


# How a paragraph opens that says what the seat did, or that carries on the one above it.
_DID_RE = re.compile(
    r"^\W*(?:(?:i|we)(?: have|'ve|\u2019ve)?(?: also| then| first)? )?"
    r"(?:traced|checked|read|reviewed|followed"
    r"|compared|looked|ran|searched|tested|grepped|opened|inspected|walked)\b", re.I)
_CARRIES_ON_RE = re.compile(
    r"^\W*(?:(?:i|we) (?:confirmed|verified)|it|this|that|these|those|they|so|because"
    r"|also|callers?|called|the (?:same|fix|callers?)"
    r"|see|fix|impact|example|evidence|compare|suggested|for example)\b", re.I)


def _states_place(lines):
    return _first_loc("\n".join(lines)) is not None or any(map(_worded_loc, lines))


def _paragraphs(block, start, breaks):
    """(first, end) of every paragraph of `block` from `start` that states a place. `breaks`
    holds the lines that had a blank line above them."""
    firsts = [i for i in range(start, len(block)) if i == start or block[i] in breaks]
    return [(a, b) for a, b in zip(firsts, [*firsts[1:], len(block)]) if _states_place(block[a:b])]


def _untitled_start(block, part, breaks):
    """Where a finding with no title starts: its last paragraph with a place, right above the
    metadata line. The text before it can cite what the seat traced. A paragraph that says
    what the seat did, or carries on the one above it, is only taken when no other is left."""
    if any(_bare_loc(ln) for ln in block[part:]):
        return part                          # a line of its own states the place
    found = [a for a, _ in _paragraphs(block, part, breaks) if not _DID_RE.match(block[a])]
    own = [a for a in found if not _CARRIES_ON_RE.match(block[a])]
    return own[-1] if own else found[0] if found else part


def _entry_start(block, breaks=frozenset()):
    """Where the entry that owns the metadata line under `block` starts. A second entry in
    the same block has lost its own metadata line, and that raises."""
    starts = _entry_starts(block)
    if len(starts) > 1:
        _raise_lost(block[starts[0]])
    if starts:
        _raise_lost_titles(block[:starts[0]], headings=False)
        return starts[0]
    if not _states_place(block):
        return _open_title(block) or 0       # it names no file, so its title says what it is
    part = _last_part(block)
    for opens in (_HEADING_RE.match, _NUMBERED_RE.match, _bold_title, _led_by_loc):
        for i in range(len(block) - 1, part - 1, -1):
            if (opens(block[i]) and not _names_a_part(block[i])
                    and _first_loc("\n".join(block[i:]))):
                return i
    return _untitled_start(block, part, breaks)


def _entry_loc(entry, breaks=frozenset()):
    """The place an entry states for itself. A citation in its text is the last resort."""
    head = entry[0] if entry else ""
    if _is_located_start(head) or _placed_title(head) or _led_by_loc(head):
        return _first_loc(head)
    labelled = next(filter(None, map(_labelled_loc, entry)), None)
    under = _bare_loc(entry[1]) if len(entry) > 1 else None
    cited = _first_loc(head) if _HEADING_RE.match(head) or _NUMBERED_RE.match(head) else None
    bare = next(filter(None, map(_bare_loc, entry)), None)
    for a, b in _paragraphs(entry, 0, breaks):
        if not _DID_RE.match(entry[a]):      # "I traced `x.php:1`." is not where the bug is
            entry = entry[a:b]
            break
    return (_title_loc(head) or labelled or under or cited or bare
            or _first_loc("\n".join(entry)) or next(filter(None, map(_worded_loc, entry)), None))


def _whole_path(loc, entry):
    """`loc` with the whole path, when its entry gives a file by a short name in one place and
    in full in another: on a `**File:**` line, or with the same line number."""
    if loc is None:
        return None
    end = "/" + rev.normalize_path(loc[0])
    labelled = [x for x in map(_labelled_loc, entry) if x]
    same_line = [(m["path"], int(m["line"])) for ln in entry for m in _LOC_RE.finditer(ln)
                 if int(m["line"]) == loc[1]]
    for places in (labelled, same_line):
        paths = {p for p in (rev.normalize_path(x[0]) for x in places) if p.endswith(end)}
        if len(paths) == 1:
            return paths.pop(), *loc[1:]
    return loc


def _with_changed_path(f, files, tree):
    """`f` with the path of the changed file its short name fits. A changed file's own path
    stays. One changed file that fits wins over an unchanged file of that name in the case
    tree. When several fit, a path in the tree stays, and any other raises, because no score
    can be read."""
    if not f.path or f.path in files:
        return f
    fits = [p for p in files if p.endswith("/" + f.path)]
    if len(fits) == 1:
        return replace(f, path=fits[0])
    if fits and not (Path(tree) / f.path).exists():
        raise rev.EvalUsageError(f"{f.path} fits {len(fits)} changed files")
    return f


# A path whose file has no extension, and that file's name.
_BARE_FILE_RE = re.compile(
    r"(?<![\w:/.@+~-])(?P<path>/?(?:[\w.@+~-]+/)+(?P<name>[\w@+~-]*[A-Za-z][\w@+~-]*))(?![\w/]|\.\w)")


def _with_full_names(text):
    """`text` with the whole path in place of a short script name that a line number follows.
    `post-merge-run:198` reads as a word, unless the reply gives `bin/post-merge-run` too. A
    name that fits two paths stays."""
    paths: dict[str, set] = {}
    for m in _BARE_FILE_RE.finditer(text):
        paths.setdefault(m["name"], set()).add(m["path"])
    for name, whole in paths.items():
        if len(whole) == 1:
            path = next(iter(whole))
            text = re.sub(rf"(?<![\w:/.@+~-]){re.escape(name)}"
                          r"(?=:\d|`[,:]?\s+\(?(?:(?:at|on|about|around)\s+)?[Ll]ines?\s+\d)",
                          lambda _, path=path: path, text)
    return text


def _number_worded_places(lines):
    """`lines` with each place that has a line of its own, and its line number in words, in the
    `path:line` form that the rest of the parser reads. The number can be on the next line."""
    out, i = [], 0
    while i < len(lines):
        m = _WORDED_LOC_RE.match(lines[i]) or _LABELLED_WORDS_RE.match(lines[i])
        number, used = m, 1
        if not m and (m := _FILE_LINE_RE.match(lines[i])) and i + 1 < len(lines):
            number, used = _LINE_LINE_RE.match(lines[i + 1]), 2
        if m and number:
            rest = m.groupdict().get("rest") or ""
            out.append(f"{m['lead']}`{m['path']}:{number['line']}`{rest}")
            i += used
        else:
            out.append(lines[i])
            i += 1
    return out


def _fence_end(lines, start, nested):
    """The index of the marker that closes the fence at `start`, or None. `nested` counts a
    marker with an info string as opening a block of its own, as a wrapped finding's code does."""
    run, depth = _FENCE_RE.match(lines[start])["run"], 1
    for j in range(start + 1, len(lines)):
        m = _FENCE_RE.match(lines[j])
        if not m or not m["run"].startswith(run):
            continue
        if not m["info"].strip():
            depth -= 1
        elif nested:
            depth += 1
        if depth == 0:
            return j
    return None


def _unfence(lines):
    """`lines` without fence markers. Code in a fence is indented, so a `#` comment or a
    numbered line there opens no entry. A fence that holds a metadata line wraps findings,
    and its lines stay as they are."""
    def has_meta(end):
        return end is not None and any(
            _META_LEAD_RE.match(x.replace("*", "").replace("`", "")) for x in lines[i + 1:end])

    out, i, closers = [], 0, set()           # closers: the end markers of wrapping fences
    while i < len(lines):
        if i in closers or not _FENCE_RE.match(lines[i]):
            if i not in closers:
                out.append(lines[i])
            i += 1
            continue
        end = _fence_end(lines, i, nested=False)
        wrap = _fence_end(lines, i, nested=True)
        if has_meta(wrap):
            closers.add(wrap)
        elif end is not None and not has_meta(end):
            out.extend(f"    {x}" for x in lines[i + 1:end])
            i = end
        i += 1                               # drop this marker
    return out


def parse_seat_output(text, agent):
    """Every finding in a seat reply. A malformed or missing metadata line raises EvalUsageError."""
    out, block, in_item = [], [], False
    breaks, after_blank = set(), False       # breaks: the lines with a blank line above them
    for line in _number_worded_places(_unfence(_with_full_names(text).splitlines())):
        if in_item and line[:1].isalnum() and not (
                _LIST_ITEM_RE.match(line) or _is_located_start(line) or _bare_loc(line)
                or _META_LEAD_RE.match(line)):
            line = f"  {line}"               # Markdown reads this line as part of the item above
        in_item = bool(line.strip()) and (
            bool(_LIST_ITEM_RE.match(line)) or (in_item and line[:1].isspace()))
        clean = line.replace("*", "").replace("`", "")
        m = _META_RE.search(clean)
        if m is None:
            if _META_LEAD_RE.match(clean):
                raise rev.EvalUsageError(f"malformed metadata line: {clean[:120]}")
            if line.strip() and not _ANNOTATION_RE.match(clean):
                block.append(line)
                if after_blank:
                    breaks.add(line)
            after_blank = not line.strip()
            continue
        if clean[:m.start()].strip(" -\u2022"):
            block.append(line[:line.lower().rfind("severity")])
        block = _join_evidence(block, breaks)
        trimmed, owner = _drop_evidence(_drop_clean_sections(block, last=False))
        block = owner or trimmed
        entry = block[_entry_start(block, breaks):]
        loc = _whole_path(_entry_loc(entry, breaks), entry)
        others = m["oth"].strip()
        out.append(Finding(
            source="pr-review-seat", agent=agent,
            path=rev.normalize_path(loc[0]) if loc else "", line=loc[1] if loc else 0,
            body=entry[0][:200] if entry else "", severity_hint=m["sev"].lower(),
            preexisting_hint=m["pre"].lower() == "yes", bug_class=m["cls"],
            other_instances=[] if others.lower().rstrip(".") == "none"
            else [x.strip() for x in others.split(",")]))
        block, breaks, after_blank = [], set(), False
    block = _join_evidence(block, breaks, lost=True)
    rest, _ = _drop_evidence(_drop_clean_sections(block, last=True))
    lost = set(_entry_starts(rest))
    for i, ln in enumerate(rest):
        if i in lost or _is_located_start(ln):
            _raise_lost(ln)
    for ln in _next_in_list(rest) if out and _LED_ITEM_RE.match(out[-1].body) else ():
        if not _says_clean(_LED_ITEM_RE.sub("", ln, count=1)):
            _raise_lost(ln)
    _raise_lost_titles(rest, headings=True)
    if not out:                              # no metadata at all: only a word that it is clean helps
        if any(map(_says_holds, block)) and all(
                _says_holds(ln) or (_SECTION_TITLE_RE.match(ln) and not _first_loc(ln))
                for ln in block):
            return out                       # every line says that what it cites is right
        lines, said = _not_covered(block)
        for ln in [*filter(_first_loc, rest), *filter(_before_no_other, block)]:
            if ln in lines and not _says_places_clean(ln):
                _raise_lost(ln)
        for ln in () if said else rest:
            if _NOT_REVIEWED_RE.search(ln):
                raise rev.EvalUsageError(f"reply says the review was not done: {ln[:120]}")
            if _CLAIMS_BUG_RE.search(ln):
                _raise_lost(ln)
    return out


def counts(f):
    """A finding its seat calls important and new. The live scorer can still raise a nit."""
    return f.severity_hint == "important" and not f.preexisting_hint


# ---------------------------------------------------------------------------
# Committed parser corpus
# ---------------------------------------------------------------------------

MANIFEST = "manifest.json"


def _row(f: Finding) -> list:
    return [f.path, f.line, f.severity_hint, f.preexisting_hint, f.bug_class]


def _slim_count(text: str) -> int:
    """What the slim seat's parser would count on the same reply."""
    try:
        return len(rev.slim_findings(slim_review.parse(text)))
    except rev.EvalUsageError:
        return 0


def check_manifest(root: Path, out: TextIO) -> int:
    """Parse every saved reply under `root` and compare it with the manifest. 1 on any mismatch."""
    manifest_path = root / MANIFEST
    try:
        outputs = json.loads(manifest_path.read_text(encoding="utf-8"))["outputs"]
        listed = {o["file"] for o in outputs}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise rev.EvalUsageError(f"unreadable manifest {manifest_path}: {exc}") from exc
    on_disk = {p.name for p in root.glob("*.txt")}
    mismatched = 0
    for name in sorted(on_disk - listed):
        mismatched += 1
        out.write(f"{name}: not listed in {MANIFEST}\n")
    for name in sorted(listed - on_disk):
        mismatched += 1
        out.write(f"{name}: listed in {MANIFEST} but missing\n")
    for entry in outputs:
        if entry["file"] not in on_disk:
            continue
        text = (root / entry["file"]).read_text(encoding="utf-8")
        rows: list = []
        error = ""
        try:
            rows = [_row(f) for f in parse_seat_output(text, entry["seat"].upper())]
        except rev.EvalUsageError as exc:
            error = str(exc)
        if "error" in entry:
            ok = error.startswith(entry["error"])
            expected = "error"
        else:
            ok = not error and rows == entry["expect"]
            expected = str(len(entry["expect"]))
        got = "error" if error else str(len(rows))
        out.write(f"{entry['file']}: slim-parser={_slim_count(text)} "
                  f"seat-parser={got} expected={expected}\n")
        if ok:
            continue
        mismatched += 1
        want = [entry["error"]] if "error" in entry else [json.dumps(r) for r in entry["expect"]]
        have = [error] if error else [json.dumps(r) for r in rows]
        out.write("\n".join(difflib.unified_diff(
            want, have, "expected", "parsed", lineterm="")) + "\n")
    out.write(f"corpus-diff files={len(on_disk)} mismatched={mismatched}\n")
    return 1 if mismatched or not outputs else 0


# ---------------------------------------------------------------------------
# Prompt assembly from the live skill files
# ---------------------------------------------------------------------------

SKILL_FILE = ".claude/skills/pr-review/SKILL.md"
SHARED_DIR = ".claude/review-shared"
SEAT_AGENT = "sonnet-5-6"
SEAT_DEF = ".claude/agents/sonnet-5-6.md"
TABLE_HEADER = "| Agent | First line of its prompt |"
SEATS = {"a": "A", "e": "E"}
DIFF_CAP = 100_000

_CELL_RE = re.compile(r"^`(?P<template>[^`]+)`(?P<trailing>.*)$")
# What each row says after the backticked span. The seat gets the span only, so other text there
# would be a part of the live prompt that this run leaves out.
_ROW_REST = {"a": "Then name the sections to run and the sections to skip.", "e": ""}
_AGENT_FILE_RE = re.compile(r"<root>/(?P<rel>" + re.escape(SHARED_DIR) + r"/[\w.-]+\.md)")
_SECTION_RE = re.compile(r"^### Section (?P<num>\d+): (?P<title>.+?)\s*$")
_PLACEHOLDER_RE = re.compile(r"<[^<>\n]*>")
_CODE_SUFFIXES = frozenset(
    ".php .go .js .mjs .ts .tsx .css .py .sh .sql .yml .yaml".split())
# Files that are no code file but can carry a code comment. Prose files are not among them.
_CONFIG_SUFFIXES = frozenset(".neon .toml .ini .conf .cnf .json .jsonc .xml .html".split())
# A line that is a comment, by language. `#main {` and `* {` are selectors in CSS, `#name` is a
# private field in JS, and `* FROM` is a column list in SQL. A bin/ script has no suffix and can
# be shell, Python or PHP.
_HASH_LINE = r"#(?![!\[])"
_SLASH_LINE = r"//|/\*|\*\s|<!--"
_COMMENT_LINES = {
    ".css": r"/\*|\*\s(?!\s*[>+~.#:\[{]|.*[{,]\s*(?:/\*.*)?$|.*\{.*\})",
    ".sql": rf"--\s|/\*|\*\s(?!\s*from\b)|{_HASH_LINE}",
    **dict.fromkeys((".py", ".sh", ".yml", ".yaml", ".neon", ".toml"), _HASH_LINE),
    **dict.fromkeys((".ini", ".conf", ".cnf"), rf"{_HASH_LINE}|;"),
    **dict.fromkeys((".php", ""), rf"{_SLASH_LINE}|{_HASH_LINE}"),
}
# A comment after code, by language: `#` is no comment in CSS, `--` is an operator in PHP and an
# argument in a shell call, and `//` is a division in Python.
_HASH_SUFFIXES = frozenset(  # "" is a bin/ script or a file such as Dockerfile
    ("", ".py", ".sh", ".yml", ".yaml", ".neon", ".toml", ".ini", ".conf", ".cnf"))
_HASH_TAIL_RE = re.compile(r"\s#")
_SQL_TAIL_RE = re.compile(r"\s(?:--\s|/\*|#)")
_SLASH_TAIL_RE = re.compile(r"\s(?://|/\*|<!--)")


class SeatPromptError(rev.EvalUsageError):
    """A live prompt file changed shape. Raised before any paid call; the CLI exits 2."""


@dataclass(frozen=True)
class SeatLine:
    template: str      # the backticked first line, `<root>` not yet replaced
    trailing: str      # the cell's text after that span
    agent_file: str    # repo-relative path of the definition the line names


def _read_live(root: Path, rel: str) -> str:
    try:
        return (Path(root) / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SeatPromptError(f"{rel}: unreadable: {exc}") from exc


def load_first_line(root: Path, seat: str) -> SeatLine:
    """The seat's row in the live SKILL.md table. Any change of shape raises."""
    agent = SEATS[seat]
    lines = _read_live(root, SKILL_FILE).splitlines()
    heads = [i for i, ln in enumerate(lines) if ln.strip() == TABLE_HEADER]
    if len(heads) != 1:
        raise SeatPromptError(f"{SKILL_FILE}: expected one table header {TABLE_HEADER!r}, "
                              f"found {len(heads)}")
    row_re = re.compile(r"^\| " + agent + r" \| (.*) \|$")
    rows = []
    for ln in lines[heads[0] + 1:]:
        if not ln.startswith("|"):
            break
        found = row_re.match(ln.rstrip())
        if found:
            rows.append(found.group(1))
    if len(rows) != 1:
        raise SeatPromptError(f"{SKILL_FILE}: expected one row for Agent {agent}, found {len(rows)}")
    cell = _CELL_RE.match(rows[0])
    if not cell:
        raise SeatPromptError(f"{SKILL_FILE}: Agent {agent} cell does not open with a backticked span")
    template, trailing = cell["template"], cell["trailing"].strip()
    if f"You are Agent {agent}." not in template:
        raise SeatPromptError(f"{SKILL_FILE}: Agent {agent} line lacks 'You are Agent {agent}.'")
    named = _AGENT_FILE_RE.findall(template)
    if len(named) != 1:
        raise SeatPromptError(f"{SKILL_FILE}: Agent {agent} line must name one "
                              f"<root>/{SHARED_DIR}/<file>.md, found {len(named)}")
    text = _read_live(root, named[0])
    if not re.search(rf"^#{{1,6}} Agent {agent}\b", text, re.M):
        raise SeatPromptError(f"{named[0]}: no heading for Agent {agent}")
    if trailing != _ROW_REST[seat]:
        raise SeatPromptError(f"{SKILL_FILE}: Agent {agent} row has unexpected text after the "
                              f"backticked span: {trailing[:120]!r}")
    if seat == "a":
        agent_a_sections(text)
    return SeatLine(template, trailing, named[0])


def agent_a_sections(text: str) -> dict[int, str]:
    """Agent A's section titles by number. pick_sections depends on what 3, 4 and 5 mean."""
    found: list[tuple[int, str]] = []
    inside = False
    for ln in text.splitlines():
        if ln.startswith("## "):
            inside = bool(re.match(r"## Agent A\b", ln))
            continue
        m = _SECTION_RE.match(ln) if inside else None
        if m:
            found.append((int(m["num"]), m["title"]))
    if [n for n, _ in found] != [1, 2, 3, 4, 5]:
        raise SeatPromptError(f"{SHARED_DIR}: Agent A sections are not numbered 1 to 5: "
                              f"{[n for n, _ in found]}")
    titles = dict(found)
    for num, word in ((3, "database"), (4, "history"), (5, "comments")):
        if word not in titles[num].lower():
            raise SeatPromptError(f"{SHARED_DIR}: Agent A section {num} is no longer "
                                  f"about {word!r}: {titles[num]}")
    return titles


def _is_code(path: str) -> bool:
    p = PurePosixPath(path)
    return p.suffix in _CODE_SUFFIXES or (not p.suffix and "bin" in p.parts[:-1])


def _can_hold_comment(path: str) -> bool:
    suffix = PurePosixPath(path).suffix
    return not suffix or suffix in _CODE_SUFFIXES or suffix in _CONFIG_SUFFIXES


def _has_comment(path: str, line: str) -> bool:
    """True when an added or context line of a diff carries a code comment."""
    if line[:1] not in (" ", "+"):
        return False
    suffix = PurePosixPath(path).suffix
    tail = (_HASH_TAIL_RE if suffix in _HASH_SUFFIXES
            else _SQL_TAIL_RE if suffix == ".sql" else _SLASH_TAIL_RE)
    whole = _COMMENT_LINES.get(suffix, _SLASH_LINE)
    return bool(re.match(rf"\s*(?:{whole})", line[1:], re.I) or tail.search(line[1:]))


def _diff_has_comment(diff: str) -> bool:
    return any(_can_hold_comment(path) and any(_has_comment(path, ln) for ln in section.splitlines())
               for path, section in sql_comments.diff_sections(diff) or [])


def pick_sections(files: list[str], diff: str) -> set[int]:
    """Agent A's sections for a diff, by the rules in SKILL.md. Section 4 is always off.

    An empty set is no skip: the live skill still launches the seat on engine code without a
    comment, with every section left out."""
    if seat_skips("a", files, diff):
        return set()
    picked: set[int] = set()
    if not all(f.startswith("engine/") for f in files):
        picked |= {1, 2}
        if any(f.endswith(".php") for f in files):
            picked.add(3)
    if _diff_has_comment(diff):
        picked.add(5)
    return picked


def seat_skips(seat: str, files: list[str], diff: str) -> bool:
    """True when the live skill would not launch this seat on the diff."""
    if seat == "a":
        return not any(_is_code(f) for f in files) and not _diff_has_comment(diff)
    # SKILL.md launches Agent E for any file under a bin/ directory. is_agent_e_path does not
    # know every such file, for example bin/lib/x.py.
    if any("bin" in PurePosixPath(p).parts[:-1] for p in files):
        return False
    return not any(classify.is_agent_e_path(p) for p in files)


def bug_is_off_surface(seat: str, case: dict) -> bool:
    """True when Agent E runs on the diff but its prompt tells it not to report this bug.

    `_shell-workflow-agent.md` leaves a PHP, Python or SQL file to the other agents, also under
    bin/, where the file still launches the seat. A bug with no expected place in a shell,
    workflow or skill file can only score as a miss."""
    return seat == "e" and not any(
        classify.is_agent_e_path(r.path) for r in rev.accepted_ranges(case))


def _case_skips(seat: str, kind: str, case: dict, diff: str) -> bool:
    """True when a run leaves the case out. `kind` is "bug" or "clean"."""
    return (seat_skips(seat, classify.files_from_diff(diff), diff)
            or (kind == "bug" and bug_is_off_surface(seat, case)))


def _is_test_section(path: str) -> bool:
    return path.startswith("ibl5/tests/") or "/tests/" in path


def _without_migrations(raw: str) -> str:
    out: list[str] = []
    skip = False
    for line in raw.splitlines(keepends=True):
        if line.startswith("diff --git"):
            skip = "migrations/" in line
        if not skip:
            out.append(line)
    return "".join(out)


def _fits(raw: str) -> bool:
    if len(raw.encode()) <= DIFF_CAP:
        return True
    return False


def seat_diff(raw: str) -> str:
    """The diff the seat reads, filtered as SKILL.md Step 2c filters it. Migrations do not count
    toward the size, so a diff that fits without them is read whole. Over the cap, migrations and
    then test files go. Lockfiles and snapshots stay, as they do in a live review. Never cut
    silently."""
    filtered = _without_migrations(raw)
    if _fits(filtered):
        return raw
    slim = "".join(text for path, text in sql_comments.diff_sections(filtered) or []
                   if not _is_test_section(path))
    if slim and _fits(slim):
        return slim
    raise rev.EvalUsageError(f"diff over {DIFF_CAP} bytes after filtering")


def dir_claude_md(root: Path, commit: str, files: list[str]) -> list[tuple[str, str]]:
    """(path, text) of each CLAUDE.md in a changed file's directories, repo root excluded."""
    paths = {f"{parent}/CLAUDE.md" for f in files
             for parent in PurePosixPath(f).parents if str(parent) != "."}
    out = []
    for rel in sorted(paths):
        data = rev.read_git_ref(Path(root), commit, rel)
        if data is not None:
            out.append((rel, data.decode("utf-8", errors="replace")))
    return out


def build_prompt(root: Path, case: dict, seat: str, case_root: Path) -> str:
    """The seat's prompt for one case. It names no case id, PR number, commit or corpus text."""
    meta, raw = rev.case_input(root, case["commit"])
    files = classify.files_from_diff(raw)
    seat_line = load_first_line(root, seat)
    if _PLACEHOLDER_RE.search(seat_line.template.replace("<root>", "")):
        raise SeatPromptError(f"{SKILL_FILE}: Agent {SEATS[seat]} line holds an unfilled placeholder")
    first = seat_line.template.replace("<root>", str(case_root))
    if seat == "a":
        titles = agent_a_sections(_read_live(root, seat_line.agent_file))
        picked = pick_sections(files, raw)

        def named(nums: list[int]) -> str:
            return "; ".join(f"{n}: {titles[n]}" for n in nums) or "none"

        first += (f" Run these sections: {named(sorted(picked))}."
                  f" Skip these sections: {named(sorted(set(titles) - picked))}.")
    title_line = f"PR title: {meta['title']}"
    listing = "Changed files:\n" + "\n".join(f"- {f}" for f in files)
    notes = dir_claude_md(root, case["commit"], files)
    diff = seat_diff(raw)
    kept = {path for path, _ in sql_comments.diff_sections(diff) or []}
    cut = [path for path, _ in sql_comments.diff_sections(raw) or [] if path not in kept]
    left_out = ["The diff below leaves out these changed files to fit the size limit. "
                "Read them in the checkout:\n" + "\n".join(f"- {p}" for p in cut)] if cut else []

    def assemble(extra: list[str], diff: str) -> str:
        return "\n\n".join([
            first, "This checkout is read-only and has no git history. Use Read, Grep and Glob.",
            title_line, listing, *left_out, *extra, f"``````diff\n{diff.rstrip()}\n``````"])

    prompt = assemble([f"Contents of {rel}:\n{text.rstrip()}" for rel, text in notes], diff)
    paths = ["Read these directory CLAUDE.md files before you review:\n"
             + "\n".join(f"- {case_root}/{rel}" for rel, _ in notes)] if notes else []
    if len(prompt.encode()) > MAX_PROMPT_BYTES and notes:
        prompt = assemble(paths, diff)
    slim = _without_migrations(diff)
    if len(prompt.encode()) > MAX_PROMPT_BYTES and slim not in ("", diff):
        # Migrations do not count toward the diff cap, so only they can push a capped diff here.
        prompt = assemble([*paths, "The diff below leaves out the files under migrations/. "
                           "Read them in the checkout."], slim)
    if len(prompt.encode()) > MAX_PROMPT_BYTES:
        raise rev.EvalUsageError(f"prompt over {MAX_PROMPT_BYTES} bytes")
    return prompt


# ---------------------------------------------------------------------------
# Seat runner
# ---------------------------------------------------------------------------

SEAT_LINE_PREFIX = "pr-review-seat"
ALLOWED_TOOLS = slim_review.ALLOWED_TOOLS
DENIED_TOOLS = slim_review.DENIED_TOOLS


def overlay_live_files(root: Path, case_root: Path) -> None:
    """Copy the checkout's review files and seat definition over the case tree."""
    root, case_root = Path(root), Path(case_root)
    shared = sorted(p.relative_to(root).as_posix() for p in (root / SHARED_DIR).glob("*.md"))
    if not shared:
        raise SeatPromptError(f"{SHARED_DIR}: no review files to copy")
    for rel in [*shared, SEAT_DEF]:
        data = _read_live(root, rel)
        dest = case_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.unlink(missing_ok=True)      # never write through a link the old tree holds
        dest.write_text(data, encoding="utf-8")


def seat_hash(root: Path, seat: str) -> str:
    """12 hex over what shapes this seat's answer. Other SKILL.md edits do not move it."""
    line = load_first_line(root, seat)
    parts = [f"`{line.template}` {line.trailing}",
             _read_live(root, line.agent_file),
             # Agent E takes its severity rules from the per-finding fields in Agent A's file.
             _read_live(root, f"{SHARED_DIR}/_review-agents.md"),
             _read_live(root, f"{SHARED_DIR}/_review-rubric.md"),
             _read_live(root, SEAT_DEF),
             # They pick the diff text a case sends.
             Path(classify.__file__).read_text(encoding="utf-8"),
             Path(sql_comments.__file__).read_text(encoding="utf-8"),
             # The tools and the fence of a call, and the diff and title of a case.
             Path(slim_review.__file__).read_text(encoding="utf-8"),
             Path(rev.__file__).read_text(encoding="utf-8"),
             # The limits of a call. The rest of the adapter serves other callers too.
             f"{MAX_PROMPT_BYTES} {TOOLED_TIMEOUT} {TOOLED_MAX_TURNS}",
             Path(__file__).read_text(encoding="utf-8")]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:12]


def review_case(root: Path, case: dict, seat: str, llm: object) -> tuple[list[Finding], str, str]:
    """One paid call. Returns (all findings, reply text with the temp tree path removed,
    degraded reason)."""
    with tempfile.TemporaryDirectory(prefix=rev.TMP_PREFIX) as tmp:
        rev.extract_tree(root, case["commit"], Path(tmp))
        overlay_live_files(root, Path(tmp))
        prompt = build_prompt(root, case, seat, tmp)
        try:
            # minimal_context keeps MCP servers out, for the reason slim_review.py gives.
            text = llm.call_tooled(f"pr-review-seat-{seat}", "sonnet", prompt, cwd=tmp,
                                   agent=SEAT_AGENT, allowed_tools=ALLOWED_TOOLS,
                                   denied_tools=DENIED_TOOLS, minimal_context=True)
        except HarnessError as e:
            # A refusal is about this case's input, so a re-run would stop here again.
            if e.kind in slim_review.TERMINAL_KINDS and e.kind != "llm-refusal":
                raise
            if seat == "e" and e.kind == "llm-tooled-empty":
                return [], "", ""       # Agent E's contract: an empty list is a clean review
            return [], "", f"seat error: {e.kind}"
        for prefix in sorted({tmp, os.path.realpath(tmp)}, key=len, reverse=True):
            text = text.replace(prefix.rstrip("/") + "/", "")
        try:
            files = classify.files_from_diff(rev.case_input(root, case["commit"])[1])
            return [_with_changed_path(f, files, tmp)
                    for f in parse_seat_output(text, SEATS[seat])], text, ""
        except rev.EvalUsageError as e:
            return [], text, f"unparseable: {e}"


def _cases(corpus: dict) -> tuple[list[dict], list[dict]]:
    """(confirmed bug cases, clean cases)."""
    return [c for c in corpus["cases"] if c["status"] == "confirmed"], list(corpus["clean"])


def _select(corpus: dict, case_ids) -> tuple[list[dict], list[dict]]:
    bug, clean = _cases(corpus)
    if not case_ids:
        return bug, clean
    known = {c["id"] for c in (*bug, *clean)}
    for cid in case_ids:
        if cid not in known:
            raise rev.EvalUsageError(f"unknown case id: {cid}")
    return ([c for c in bug if c["id"] in case_ids],
            [c for c in clean if c["id"] in case_ids])


def _finding_json(f: Finding) -> dict:
    return {"path": f.path, "line": f.line, "severity": f.severity_hint,
            "preexisting": f.preexisting_hint, "class": f.bug_class, "counts": counts(f)}


def _unplaced(findings, hit, hit_any) -> str:
    """Why a bug case that missed cannot be scored: a finding that gives no place could be the
    hit, or be the lower-ranked one that `recall_any` counts."""
    for f in findings:
        if not f.path and not (hit if counts(f) else hit_any):
            return f"finding without a readable place: {f.body[:120]}"
    return ""


def run_seat(root: Path, corpus: dict, seat: str, llm: object, out: TextIO, *,
             case_ids=(), json_out=None, err: TextIO | None = None) -> int:
    """Score one seat over the corpus, one case at a time. 1 when a case degraded.

    A skipped case makes no call and leaves the denominator: the live skill would not launch
    the seat, or the seat's prompt tells it not to report the bug. `json_out` is rewritten after every case, so a stopped run keeps its work."""
    err = err if err is not None else sys.stderr
    root = Path(root)
    load_first_line(root, seat)      # a changed table stops here, before any paid call
    if json_out is not None and not Path(json_out).absolute().parent.is_dir():
        raise rev.EvalUsageError(f"--json-out: no such folder: {Path(json_out).parent}")
    if json_out is not None and Path(json_out).is_dir():
        raise rev.EvalUsageError(f"--json-out: is a folder: {json_out}")
    bug, clean = _select(corpus, case_ids)
    scope = "cases" if case_ids else "all"
    v, c_digest = seat_hash(root, seat), rev.corpus_digest(corpus)
    records: dict[str, dict] = {}
    outcomes: dict[str, list] = {"bug": [], "clean": []}
    skipped: list[str] = []
    errored: list[tuple[str, str]] = []
    any_hits = 0

    def write(score_line: str | None) -> None:
        if json_out is None:
            return
        doc = {"seat": seat, "scope": scope, "complete": score_line is not None,
               "score_line": score_line, "cases": records}
        Path(json_out).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")

    for kind, case in [*(("bug", c) for c in bug), *(("clean", c) for c in clean)]:
        cid = case["id"]
        findings: list[Finding] = []
        raw, degraded, skip = "", "", False
        try:
            _, diff = rev.case_input(root, case["commit"])
            skip = _case_skips(seat, kind, case, diff)
            if not skip:
                findings, raw, degraded = review_case(root, case, seat, llm)
        except SeatPromptError:
            raise                    # a broken live file hits every case
        except rev.EvalUsageError as e:
            degraded = f"error: {e}"
        hit = hit_any = None
        if skip:
            skipped.append(cid)
        else:
            counted = tuple(f for f in findings if counts(f))
            if kind == "bug":
                ranges = rev.accepted_ranges(case)
                hit = not degraded and rev.case_hit(counted, ranges)
                hit_any = not degraded and rev.case_hit(findings, ranges)
                degraded = degraded or _unplaced(findings, hit, hit_any)
                any_hits += bool(hit_any)
            if degraded:
                errored.append((cid, degraded))
            outcomes[kind].append(rev.CaseOutcome(cid, kind, counted,
                                                  (degraded,) if degraded else (), hit))
        records[cid] = {"kind": kind, "hit": hit, "hit_any": hit_any, "skipped": skip,
                        "degraded": degraded,
                        "findings": [_finding_json(f) for f in findings], "raw": raw}
        write(None)

    if outcomes["bug"]:
        s = rev.compute_score(outcomes["bug"], outcomes["clean"], v=v, c=c_digest)
    else:                            # compute_score refuses an empty bug list
        cl = outcomes["clean"]
        s = rev.Score(v=v, c=c_digest, hits=0, scored=0,
                      false_alarms=sum(len(o.findings) for o in cl),
                      clean_flagged=sum(1 for o in cl if o.findings), clean_total=len(cl),
                      degraded=sum(1 for o in cl if o.degraded_agents))
    line = (f"{SEAT_LINE_PREFIX} seat={seat} scope={scope} v={s.v} c={s.c} "
            f"recall={s.hits}/{s.scored} recall_any={any_hits}/{s.scored} "
            f"false_alarms={s.false_alarms} clean_flagged={s.clean_flagged}/{s.clean_total} "
            f"skipped={len(skipped)} degraded={s.degraded}")
    write(line)
    print(line, file=out)
    for cid in skipped:
        print(f"skipped {cid}: seat {seat} is not scored on this case", file=err)
    for cid, why in errored:
        print(f"degraded {cid}: {why}", file=err)
    return 1 if errored else 0


# ---------------------------------------------------------------------------
# CLI: bin/reviewer-eval seat <run|prompt|parse>
# ---------------------------------------------------------------------------

_SEAT_FIXTURES = "tools/postplan-harness/fixtures/reviewer-eval/seats"


def _load(root: Path, arg: str | None) -> dict:
    corpus = rev.load_corpus(Path(arg) if arg else root / rev.DEFAULT_CORPUS)
    errors = rev.validate_schema(corpus)
    if errors:
        raise rev.EvalUsageError(f"corpus schema: {errors[0]}")
    return corpus


def _cmd_run(args: argparse.Namespace) -> int:
    root = rev._repo_root(args.repo)
    corpus = _load(root, args.corpus)
    try:
        return run_seat(root, corpus, args.seat, ClaudeCli(UsageLedger()), sys.stdout,
                        case_ids=tuple(args.case or ()), json_out=args.json_out)
    except HarnessError as e:
        print(f"error: {e.kind}: stopped; re-run once it clears", file=sys.stderr)
        return 3


def _cmd_prompt(args: argparse.Namespace) -> int:
    root = rev._repo_root(args.repo)
    bug, clean = _select(_load(root, args.corpus), (args.case,))
    case = [*bug, *clean][0]
    load_first_line(root, args.seat)
    _, diff = rev.case_input(root, case["commit"])
    if _case_skips(args.seat, "bug" if bug else "clean", case, diff):
        print(f"skipped: {args.seat} does not run on this case")
    else:
        print(build_prompt(root, case, args.seat, "<case-tree>"))
    return 0


def _cmd_parse(args: argparse.Namespace) -> int:
    if args.check:
        return check_manifest(rev._repo_root(None) / _SEAT_FIXTURES, sys.stdout)
    rc = 0
    for name in args.files:
        try:
            text = Path(name).read_text(encoding="utf-8")
            findings = parse_seat_output(text, SEATS[args.seat])
        except (OSError, UnicodeDecodeError, rev.EvalUsageError) as e:
            print(f"error: {name}: {e}", file=sys.stderr)
            rc = 2
            continue
        print(f"{name}: findings={len(findings)} counted={sum(map(counts, findings))}")
        for f in findings:
            print(f"  {f.path}:{f.line} severity={f.severity_hint} "
                  f"pre-existing={'yes' if f.preexisting_hint else 'no'}")
    return rc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reviewer-eval seat")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def with_case_source(p: argparse.ArgumentParser) -> None:
        p.add_argument("--seat", choices=sorted(SEATS), required=True)
        p.add_argument("--corpus", metavar="PATH", default=None)
        p.add_argument("--repo", metavar="DIR", default=None)

    rn = sub.add_parser("run", help="score a seat; makes paid Sonnet calls (--case smokes one)",
                        description="Score a seat over the corpus. Makes paid Sonnet calls, "
                                    "one per case. --case smokes one case.")
    with_case_source(rn)
    rn.add_argument("--case", action="append", metavar="ID", help="score only this case")
    rn.add_argument("--json-out", metavar="PATH", default=None,
                    help="write every case's result and raw reply as JSON")
    rn.set_defaults(func=_cmd_run)

    pr = sub.add_parser("prompt", help="print one case's assembled prompt (free)")
    with_case_source(pr)
    pr.add_argument("--case", metavar="ID", required=True)
    pr.set_defaults(func=_cmd_prompt)

    pa = sub.add_parser("parse", help="print each finding of a saved reply (free)")
    pa.add_argument("--seat", choices=sorted(SEATS))
    pa.add_argument("--check", action="store_true",
                    help="compare the committed replies with their manifest")
    pa.add_argument("files", nargs="*", metavar="FILE")
    pa.set_defaults(func=_cmd_parse)

    args = parser.parse_args(argv)
    if args.cmd == "parse":
        if args.check and (args.files or args.seat):
            pa.error("--check takes no --seat and no files")
        if not args.check and not (args.seat and args.files):
            pa.error("give --seat and at least one FILE, or --check")
    try:
        return args.func(args)
    except (rev.EvalUsageError, rev.SurfaceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
