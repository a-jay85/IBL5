# shellcheck shell=bash
# bin/lib/ci-ensure-zsh.sh — install zsh on a GitHub Actions runner that lacks it.
#
# Sourced by bin/test-plans-dir (case 27) and bin/test-postplan-arm-conditions (the
# zsh-p55 cases). Both run the plan resolver under zsh (backlog#2154). The shell-harness
# job installs zsh in its own workflow step. The Plan checks job runs these files as
# plan matrix rows and mutation checks, and has no such step, so without zsh the
# zsh-only mutations would survive there. This helper closes that gap.
#
# It acts only when all of these hold, so a local run never installs anything:
#   GITHUB_ACTIONS=true, no zsh at /usr/bin/zsh or /bin/zsh or on PATH, and
#   passwordless sudo works.
# A failed install prints a note on stderr and returns 0. The caller's zsh lookup then
# finds nothing and fails loudly, which is the signal a human needs.
#
# This file is SOURCED, not executed: no `set -euo pipefail` at file scope.

ci_ensure_zsh() {
    [ "${GITHUB_ACTIONS:-}" = true ] || return 0
    if [ -x /usr/bin/zsh ] || [ -x /bin/zsh ] || type zsh >/dev/null 2>&1; then
        return 0
    fi
    sudo -n true >/dev/null 2>&1 || return 0
    echo "ci-ensure-zsh: zsh missing on this runner; installing it with apt-get" >&2
    if ! { sudo -n apt-get update -qq && sudo -n apt-get install -y -qq zsh; } >/dev/null 2>&1; then
        echo "ci-ensure-zsh: apt-get could not install zsh" >&2
    fi
    return 0
}
