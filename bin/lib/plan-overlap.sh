# shellcheck shell=bash
#
# bin/lib/plan-overlap.sh — "do these two work items touch the same files?"
# One owner of the overlap threshold, the group cap, the exclusion read and the
# hold key. Burndown grouping and `bin/automouse/queue add` both source it.
#
# This file is SOURCED, not executed: no `set -euo pipefail` at file scope (it
# is sourced into strict-mode callers, same convention as
# bin/lib/ui-change-classifier.sh). Every function is strict-mode safe.
#
# CLI (no exec bit):
#   bash bin/lib/plan-overlap.sh --files <plan.md>
#   bash bin/lib/plan-overlap.sh --groups <plan.md>...

PO_MIN_SHARED=2
PO_GROUP_CAP=3
PO_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PO_EXCLUDE_FILE="${PO_EXCLUDE_FILE:-$PO_LIB_DIR/plan-overlap-exclude.txt}"

# po_real_files: newline paths on stdin -> sorted unique paths minus excludes.
po_real_files() {
    [ -r "$PO_EXCLUDE_FILE" ] || { echo "plan-overlap: missing $PO_EXCLUDE_FILE" >&2; return 2; }
    LC_ALL=C awk 'NR==FNR { if ($0 !~ /^#/ && NF) ex[$1]=1; next } NF && !($1 in ex) { print $1 }' \
        "$PO_EXCLUDE_FILE" - | LC_ALL=C sort -u
}
# po_shared <setA> <setB>: newline-separated sets in, shared real paths out.
po_shared() {
    LC_ALL=C comm -12 <(printf '%s\n' "$1" | po_real_files) <(printf '%s\n' "$2" | po_real_files)
}
# po_overlaps <setA> <setB>: exit 0 when the sets share PO_MIN_SHARED+ real files.
po_overlaps() {
    local n
    n=$(po_shared "$1" "$2" | grep -c .) || true
    [ "${n:-0}" -ge "$PO_MIN_SHARED" ]
}

# po_plan_files <plan.md>: the plan's changed Critical Files, one path per line.
# Entries marked (reference), (conditional) and the other exempt markers are
# skipped: a conditional entry may never change, so counting it would raise
# false overlaps.
po_plan_files() {
    local plan="$1" line entry path
    declare -F cf_parse_section >/dev/null || . "$PO_LIB_DIR/critical-files.sh"
    [ -r "$plan" ] || return 0
    while IFS= read -r line; do
        path=$(printf '%s\n' "$line" | grep -oE '`[^`]+`' | head -1 | tr -d '`')
        [ -n "$path" ] || continue
        entry=$(printf '%s\n' "$line" | sed -E 's/`[^`]*`//g')
        if cf_is_exempt "$entry"; then continue; fi
        path=$(cf_normalise_path "$path")
        printf '%s\n' "$path" | sed -E 's/:[0-9]+([-,][0-9]+)*$//'
    done < <(cf_section "$plan" | grep -E "$CF_LINE_PATTERN")
}

# po_paths_hold <setA>: `held` when the paths touch UI, else `auto`.
po_paths_hold() {
    local rc=0
    declare -F ui_paths_touch_ui >/dev/null || . "$PO_LIB_DIR/ui-change-classifier.sh"
    printf '%s\n' "$1" | ui_paths_touch_ui >/dev/null 2>&1 || rc=$?
    if [ "$rc" -eq 0 ]; then echo held; else echo auto; fi
}

# po_plan_hold <plan.md>: `held` when line-1 frontmatter holds `auto_merge: false`
# or the plan's Critical Files touch UI. The second test matches po_paths_hold,
# so an issue and a plan are keyed the same way.
po_plan_hold() {
    local fm
    fm=$(awk 'NR==1 && $0!="---"{exit} NR>1 && $0=="---"{exit} /^auto_merge:[[:space:]]*false/{f=1} END{print (f?"held":"auto")}' "$1")
    if [ "$fm" = held ]; then echo held; return 0; fi
    po_paths_hold "$(po_plan_files "$1")"
}

po_usage() {
    echo "Usage: bash bin/lib/plan-overlap.sh --files <plan.md> | --groups <plan.md>..." >&2
}

# po_groups <plan.md>...: print `OVERLAP a b: shared,paths` for every
# overlapping pair, then one `GROUP names` line per connected component of 2+.
po_groups() {
    local -a names=() sets=() parent=()
    local f i j n root shared ri rj
    for f in "$@"; do
        n=$(basename "$f" .md)
        names+=("$n")
        sets+=("$(po_plan_files "$f")")
        parent+=("${#parent[@]}")
    done
    _po_find() {
        local x="$1"
        while [ "${parent[$x]}" -ne "$x" ]; do x="${parent[$x]}"; done
        printf '%s' "$x"
    }
    for ((i = 0; i < ${#names[@]}; i++)); do
        for ((j = i + 1; j < ${#names[@]}; j++)); do
            if po_overlaps "${sets[$i]}" "${sets[$j]}"; then
                shared=$(po_shared "${sets[$i]}" "${sets[$j]}" | paste -sd, -)
                echo "OVERLAP ${names[$i]} ${names[$j]}: $shared"
                ri=$(_po_find "$i"); rj=$(_po_find "$j")
                [ "$ri" -eq "$rj" ] || parent[rj]=$ri
            fi
        done
    done
    for ((i = 0; i < ${#names[@]}; i++)); do
        root=$(_po_find "$i")
        printf '%s\t%s\n' "$root" "${names[$i]}"
    done | LC_ALL=C sort -k1,1n -k2,2 | awk -F'\t' '
        { m[$1] = m[$1] (m[$1] == "" ? "" : " ") $2; c[$1]++ }
        END { for (r in m) if (c[r] >= 2) print "GROUP " m[r] }' | LC_ALL=C sort
    unset -f _po_find
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    case "${1:-}" in
        --files)  shift; po_plan_files "$1" ;;
        --groups) shift; po_groups "$@" ;;
        *) po_usage; exit 2 ;;
    esac
fi
