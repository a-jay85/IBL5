# Gate [LI] helper for bin/check-plan: flags plan lines that schedule a
# local Infection run. CI's required check "Infection PHP (per-PR diff)"
# scores every PR, so a plan never schedules one.
# Reads phase sections (## Phase N / ## Step N) and the Verification Matrix
# location cell. Skips backtick fences and every other section. Lines in a ~~~
# fence are still judged, but a heading there does not change the section.
# Output, one hit per line: FILENAME<TAB>P|M<TAB>line-or-row<TAB>text
FNR == 1 { fence_len = 0; quoted = 0; sec = "other" }
{
    # An opening mark can follow a list marker or a quote mark ("1. ~~~"), as in
    # bin/lib/plan-matrix-rows.sh. Without that, its closing line reads as an opener.
    raw = $0; t = raw
    if (fence_len && quoted) {
        if (t ~ /^[ \t]*>/) { quoted = 2; sub(/^[ \t]*>([ \t]*>)*/, "", t) }
        else if (t ~ /^[ \t]*$/ || (quoted == 2 && t !~ /^[ \t]*(```+|~~~+)[ \t]*$/)) fence_len = 0
    }
    if (!fence_len) {
        quoted = 0
        if (match(t, /^[ \t]*(([-*+]|[0-9]+[.)])[ \t]+|>[ \t]*)+/)) {
            quoted = (substr(t, 1, RLENGTH) ~ />/)
            t = substr(t, RLENGTH + 1)
        }
    }
    sub(/^[ \t]*/, "", t)
    ch = substr(t, 1, 1); n = 0
    if (ch == "`" || ch == "~") while (substr(t, n + 1, 1) == ch) n++
    rest = substr(t, n + 1)
    if (fence_len) {
        if (ch == fence_ch && n >= fence_len && rest ~ /^[ \t]*$/) { fence_len = 0; next }
        if (fence_ch == "`") next
    } else if (n >= 3 && !(ch == "`" && rest ~ /`/)) { fence_len = n; fence_ch = ch; next }
    if (raw ~ /^## / && !fence_len) {
        if (raw ~ /^## (Phase|Step)[ \t]*[0-9]/) sec = "phase"
        else if (raw ~ /^## Verification Matrix/) sec = "matrix"  # fence-aware: no heading inside a backtick or ~~~ fence gets here
        else sec = "other"
        next
    }
    if (sec == "other") next
    l = tolower(raw)
    if (sec == "matrix") {
        if (l !~ /^[ \t]*\|/ || l ~ /^[ \t]*\|[ \t:|-]*$/) next
        gsub(/\\\|/, "\001", l)
        nc = split(l, c, "|")
        loc = c[nc]
        if (loc ~ /^[ \t]*$/ && nc > 1) loc = c[nc - 1]
        if (loc ~ /mutation-diff (--help|-h)/) next
        if (loc ~ /(^|[^a-z0-9_\/-])bin\/mutation-diff/ || loc ~ /vendor\/bin\/infection/ || loc ~ /composer (run )?mutation/) {
            num = c[2]; gsub(/[ \t]/, "", num)
            print FILENAME "\tM\t" num "\t" raw
        }
        next
    }
    hit = 0
    if (l ~ /vendor\/bin\/infection/ || l ~ /composer (run )?mutation/) hit = 1
    if (l ~ /(^|[^a-z0-9_\/-])bin\/mutation-diff/ && l ~ /(^|[^a-z])(run|runs|running|rerun|re-run|execute|invoke)([^a-z]|$)/) hit = 1
    if (l ~ /(^|[^a-z])infection([^a-z]|$)/ && (l ~ /(^|[^a-z])locally([^a-z]|$)/ || l ~ /(^|[^a-z])(run|runs|running|rerun|re-run) (the )?infection([^a-z]|$)/)) hit = 1
    if (!hit || l ~ /mutation-diff (--help|-h)/) next
    if (l ~ /(^|[^a-z])(do not|don't|never|must not|skip|skips|no local)([^a-z]|$)/) next
    if (l ~ /(^|[^a-z])ci([^a-z]|$)/ && l ~ /(fail|reported|reports)/) next
    print FILENAME "\tP\t" FNR "\t" raw
}
