#!/usr/bin/env bash
# bin/lib/launchd-expected-jobs.sh — sourced library; single source of truth
# for what bin/launchd-health-check (example) expects launchd and Docker to be running.
#
# Bash 3.2 / macOS compatible.  No set options, no traps, no subprocess on
# source: sourcing only defines the LEJ_* variables and lej_* functions.
# Variables are deliberately NOT readonly so a harness can re-source safely.
#
# Callers: . "$SCRIPT_DIR/lib/launchd-expected-jobs.sh"
#   bin/launchd-health-check (example), bin/test-launchd-health-check (example),
#   bin/test-launchd-sched (example)

# shellcheck disable=SC2034  # consumed by the sourcing scripts

# One record per line: "<label> <mode>".
#   standard    — label must appear in `launchctl list`; last exit status 0.
#   keepalive   — standard, plus the PID column must be numeric (running).
#   phase-gated — standard while the league phase is $LEJ_ACTIVE_PHASE.
#                 "Not listed" is healthy only when the phase is CONFIRMED
#                 as something else. Unknown phase => not exempt.
#                 No job uses this mode now (sim-recap-poll was retired).
#   opt-in      — standard once its plist is installed. "Not listed" with no
#                 plist is healthy: the owner has not turned it on, or paused
#                 it with the setup script's --uninstall.
# Any non-phase-gated label that is not listed is healthy while a loaded
# <label>-rearm-<epoch> job with a future epoch exists (bin/automouse/run --disarm).
LEJ_EXPECTED_JOBS='com.ibl5.automouse standard
com.ibl5.automouse-morning-digest standard
com.ibl5.backups-sync standard
com.ibl5.bug-bot keepalive
com.ibl5.bug-pipeline-cron standard
com.ibl5.db-backups-pull standard
com.ibl5.db-sync-nightly standard
com.ibl5.disk-guard standard
com.ibl5.docfix-poll standard
com.ibl5.errors-watch opt-in
com.ibl5.flake-backlog-filer standard
com.ibl5.review-late-push-starter standard
com.ibl5.sim-recap-poll standard
com.ibl5.usage-gate-coordinator standard
com.ibl5.watch-pr-cycle standard
com.ibl5.wt-gc standard
com.ibl5.wt-sync standard'

# One-shot runner label prefixes (bin/plan-now, bin/pr-review-now,
# bin/docfix-run, bin/post-plan-now, bin/pr-cycle, bin/post-plan-fail-dm,
# bin/post-plan-fleet, bin/finding-class-scan --verify-schedule,
# bin/flake-backlog-filer --verify-schedule,
# bin/pr-refire-after-job and its --launch, bin/cloud-build).
# Never alerted on; a leftover plist is reported as stale only. All of them but
# finding-class-scan and flake-backlog-filer launch through ljob_submit and
# write no plist, so a hit under their prefixes is a leak.
LEJ_TRANSIENT_PREFIXES='com.ibl5.plan-now-
com.ibl5.pr-review-now-
com.ibl5.docfix-run-
com.ibl5.pr-cycle-
com.ibl5.postplan-faildm-
com.ibl5.postplan-now-
com.ibl5.finding-class-scan-verify-
com.ibl5.flake-backlog-filer-verify-
com.ibl5.post-plan-fleet-
com.ibl5.prburndown-job-
com.ibl5.pr-refire-
com.ibl5.errors-handle-
com.ibl5.errors-reap-
com.ibl5.errors-master-red-
com.ibl5.cloud-build-'

# Prefixes launched through ljob_submit (no plist). A loaded label under one of
# these whose PID column is "-" is reported as idle-oneshot. Units that convert
# another launcher append its prefix here.
LEJ_SUBMITTED_PREFIXES='com.ibl5.plan-now-
com.ibl5.postplan-now-
com.ibl5.docfix-run-
com.ibl5.pr-cycle-
com.ibl5.postplan-faildm-
com.ibl5.pr-review-now-
com.ibl5.post-plan-fleet-
com.ibl5.prburndown-job-
com.ibl5.pr-refire-
com.ibl5.errors-handle-
com.ibl5.errors-reap-
com.ibl5.errors-master-red-
com.ibl5.cloud-build-'

# Labels a setup script installs that the health check deliberately does NOT
# expect. One record per line: "<label> <reason>". bin/test-launchd-sched
# fails when a setup script installs a label found in neither list, when an
# entry here has no reason, or when an entry here names no installed label.
LEJ_EXEMPT_JOBS='com.ibl5.launchd-health-daily the health checker itself; it cannot report its own absence
com.ibl5.launchd-health-login the health checker itself; it cannot report its own absence
com.ibl5.usage-gate-keychain-probe one-shot probe loaded and removed inside the install run
com.ibl5.automouse-comprehension-digest moved to a T3 scheduled task; the setup script is no longer the live trigger
com.ibl5.finding-class-scan moved to a T3 scheduled task; --install-schedule is no longer the live trigger'

# Main-stack containers that must be running (`docker ps --format '{{.Names}}'`).
LEJ_REQUIRED_CONTAINERS='ibl5-mariadb
ibl5-php
ibl5-traefik'

# The only league phase in which a phase-gated job must be loaded.
# Matches ibl_settings 'Current Season Phase' values
# (ibl5/classes/LeagueControlPanel/LeagueControlPanelRepository.php).
LEJ_ACTIVE_PHASE='Regular Season'

# lej_expected_labels — print every expected label, one per line.
lej_expected_labels() {
    local l m
    while read -r l m; do
        [ -n "$l" ] && printf '%s\n' "$l"
    done <<< "$LEJ_EXPECTED_JOBS"
    return 0
}

# lej_job_mode <label> — print the label's mode; return 1 if not expected.
lej_job_mode() {
    local l m
    while read -r l m; do
        if [ "$l" = "$1" ]; then printf '%s\n' "$m"; return 0; fi
    done <<< "$LEJ_EXPECTED_JOBS"
    return 1
}
