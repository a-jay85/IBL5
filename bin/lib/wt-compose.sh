# shellcheck shell=bash
# Shared docker-compose helpers for worktree Docker stacks
# (bin/wt-up, bin/wt-down, bin/wt-new, bin/e2e-wt).
#
# Usage: source "$(dirname "$0")/lib/wt-compose.sh"  (from bin/)
#        source "$REPO_ROOT/bin/lib/wt-compose.sh"    (from elsewhere)
# Functions read REPO_ROOT when called, never when sourced.

# wt_slug <name> [<pr-number>]: the compose slug for a worktree. A non-empty
# pr-number yields pr-<N>; otherwise every "/" in name becomes "-" (Docker
# project and container names cannot contain "/"). Owns the format only;
# PR lookup stays with the caller.
wt_slug() {
    local name="${1-}" pr="${2-}"
    if [ -n "$pr" ]; then
        printf 'pr-%s\n' "$pr"
        return 0
    fi
    printf '%s\n' "${name//\//-}"
}

# wt_compose_file: the static worktree compose file under canonical main.
wt_compose_file() {
    printf '%s\n' "$REPO_ROOT/docker/worktree-compose.yml"
}

# wt_compose_env_flag: "--env-file <REPO_ROOT>/.env" when that file exists,
# nothing otherwise. Without it compose resolves .env next to the compose
# file and ${DB_USER}/${DB_PASS} come up empty.
wt_compose_env_flag() {
    if [ -f "$REPO_ROOT/.env" ]; then
        printf '%s\n' "--env-file $REPO_ROOT/.env"
    fi
}

# wt_compose_export <slug> <worktree-path>: export the variables the static
# compose file interpolates.
wt_compose_export() {
    export SLUG="$1" WORKTREE_PATH="$2" REPO_ROOT
}

# wt_project_name <slug>: the compose project of the running php container,
# read from its label (it may differ from the ibl5-<slug> convention). Falls
# back to ibl5-<slug> when the container is missing or the label is empty.
wt_project_name() {
    local slug="$1" project
    # A missing container prints an empty line before it fails: discard that output.
    project=$(docker inspect "ibl5-php-$slug" --format '{{index .Config.Labels "com.docker.compose.project"}}' 2>/dev/null) || project=""
    if [ -z "$project" ]; then
        project="ibl5-$slug"
    fi
    printf '%s\n' "$project"
}

# wt_compose <project> <compose args...>: docker compose against the static
# worktree compose file. Returns compose's exit status; callers keep their
# own 2>/dev/null / || true.
wt_compose() {
    local project="$1" env_flag
    shift
    env_flag=$(wt_compose_env_flag)
    # shellcheck disable=SC2086 # env_flag is empty or "--env-file <path>"; word-split on purpose, exactly as the callers expanded it before extraction
    docker compose -f "$(wt_compose_file)" $env_flag -p "$project" "$@"
}

# Who started a worktree stack
# Compose project names are host-wide, so two checkouts can both name a stack
# ibl5-foo. Containers carry the proof in their working_dir label, which is
# <checkout>/docker for every stack wt_compose starts. Volumes and images carry
# no path, so the last bin/wt-up for a project also writes its checkout path to
# one host-wide file per project.

# wt_stack_record_file <project>: path of the record for an ibl5-* project.
# IBL5_STACK_RECORD_DIR overrides the folder. Unset or empty means the default.
wt_stack_record_file() {
    local project="$1" dir="${IBL5_STACK_RECORD_DIR:-}"
    [[ "$project" =~ ^ibl5-[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || return 1
    if [ -z "$dir" ]; then
        [ -n "${HOME:-}" ] || return 1
        dir="$HOME/.local/state/ibl5-stacks"
    fi
    printf '%s\n' "$dir/$project"
}

# wt_stack_record <project> <checkout root>: the last writer wins.
wt_stack_record() {
    local file
    [ -n "${2:-}" ] || return 1
    file=$(wt_stack_record_file "$1") || return 1
    mkdir -p "$(dirname "$file")" 2>/dev/null || return 1
    { printf '%s\n' "$2" > "$file.tmp.$$" && mv -f "$file.tmp.$$" "$file"; } 2>/dev/null
}

# wt_stack_lookup <project>: set WT_STACK_ROOT (checkout path, or empty) and
# WT_STACK_SOURCE (containers | record | mixed | none | error). Containers
# always beat the record. The trailing | keeps a blank label visible.
wt_stack_lookup() {
    local project="$1" rows row first="" file
    WT_STACK_ROOT=""
    WT_STACK_SOURCE="none"
    if ! rows=$(docker ps -a \
        --filter "label=com.docker.compose.project=$project" \
        --format '{{.Label "com.docker.compose.project.working_dir"}}|' 2>/dev/null); then
        WT_STACK_SOURCE="error"; return 0
    fi
    if [ -n "$rows" ]; then
        while IFS= read -r row; do
            row="${row%|}"
            [ -n "$first" ] || first="$row"
            if [[ "$row" != */docker ]] || [ "$row" != "$first" ]; then
                WT_STACK_SOURCE="mixed"
                return 0
            fi
        done <<< "$rows"
        WT_STACK_SOURCE="containers"
        WT_STACK_ROOT="${first%/docker}"
        return 0
    fi
    if file=$(wt_stack_record_file "$project") && [ -f "$file" ] \
        && IFS= read -r row < "$file" && [ -n "$row" ]; then
        WT_STACK_SOURCE="record"
        WT_STACK_ROOT="$row"
    fi
    return 0
}

# wt_stack_owned <project>: 0 only when REPO_ROOT is shown to have started it.
# Every other answer is 1, with the reason in WT_STACK_WHY. -ef accepts the
# same folder under another spelling (macOS case drift, symlinks).
wt_stack_owned() {
    wt_stack_lookup "$1"
    case "$WT_STACK_SOURCE" in
        error) WT_STACK_WHY="docker could not list its containers" ;;
        mixed) WT_STACK_WHY="its containers do not name one checkout" ;;
        none)  WT_STACK_WHY="no containers, and no record of the checkout that started it" ;;
        *)     WT_STACK_WHY="started from $WT_STACK_ROOT" ;;
    esac
    [ -n "$WT_STACK_ROOT" ] || return 1
    [ "$WT_STACK_ROOT" = "$REPO_ROOT" ] || [ "$WT_STACK_ROOT" -ef "$REPO_ROOT" ]
}
