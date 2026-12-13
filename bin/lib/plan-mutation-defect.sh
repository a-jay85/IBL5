# shellcheck shell=bash
# plan-mutation-defect.sh: helpers for a skip report whose only failure is an executable
# mutation row. bin/automouse/prompt-impl sources it to write the report section and
# bin/automouse/skip-fixer sources it for the plan-mutation fix scope. Sourced only.

# pmd_failed_rows <stage-output>: "PLAN-MUTATION-DEFECT: <line>" for each HELD,
# BASELINE-FAILED or NOT-APPLIED row line the exec-mutations stage printed, once each.
pmd_failed_rows() {
    { grep -E '^(HELD|BASELINE-FAILED|NOT-APPLIED) row [0-9]+' "$1" || true; } | awk '!seen[$0]++ {print "PLAN-MUTATION-DEFECT: " $0}'
}

# pmd_report_rows <report>: the mutation row ids a report names, ascending, comma-joined.
pmd_report_rows() {
    { grep -oE '(HELD|BASELINE-FAILED|NOT-APPLIED) row [0-9]+|stage failed( once)? on row [0-9]+' "$1" || true; } \
        | { grep -oE '[0-9]+$' || true; } | sort -un | paste -sd, -
}

# pmd_mask_plan <ids> <plan>: print the plan with the match: and replace: lines of every
# mutation block whose row: is in <ids> rewritten to "<key>: <masked>". Two plans whose
# output is equal differ only in those lines.
pmd_mask_plan() {
    awk -v ids=",$1," -v fence='```' '
        function flush(   i, hit) {
            hit = (row != "" && index(ids, "," row ",") > 0)
            for (i = 1; i <= n; i++) {
                if (hit && buf[i] ~ /^(match|replace):/) sub(/:.*/, ": <masked>", buf[i])
                print buf[i]
            }
            n = 0; row = ""
        }
        inb && index($0, fence) == 1 { flush(); inb = 0; print; next }
        inb { buf[++n] = $0; if ($0 ~ /^row:/) row = $2; next }
        index($0, fence "mutation") == 1 { inb = 1; n = 0; row = ""; print; next }
        { print }
        END { if (inb) flush() }
    ' "$2"
}
