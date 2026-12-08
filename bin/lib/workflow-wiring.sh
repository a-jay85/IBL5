# shellcheck shell=bash
# Sourced helper. Does a .github/workflows file run a given repo script?
#
# wiring_match <repo-root> <repo-rel-path> [<workflows-dir>] [<file-glob>]
#   The optional glob (for example '*.yml') limits the search to matching file
#   names; the default reads every file under the workflows dir.
#   0 when a workflow line names <repo-rel-path> as a whole token.
#   The token may carry no prefix, ./ or ../ (any depth), or a prefix
#   ending in a variable ($GITHUB_WORKSPACE/, "${VAR}"/, ${{ github.workspace }}/).
#   1 for a longer name (a -holds suffix makes another script), a plain
#   directory prefix (ibl5/ or vendor/ in front), or a missing workflows dir.
#   Regex metacharacters in the path are escaped, so a dot matches only a dot.
#
# wiring_match_matrix_token <repo-root> <script-token> [<workflows-dir>]
#   Gate [G]'s question for a token cut out of a matrix cell. A root
#   bin/ file must be wired under its own path. When no root file has
#   that name, the token named an ibl5/bin/ script, so check that path.

wiring_escape_ere() { printf '%s' "$1" | sed 's/[][\.*^$+?(){}|]/\\&/g'; }

wiring_prefix_ok() {
    local head="$1" last
    case "$head" in ''|*[!/]) return 0 ;; esac
    head="${head%/}"
    last="${head##*/}"
    # The last segment must END in . or .. or a variable. A $ earlier in it
    # does not count: $(ibl5/bin/x) (example) has the plain directory prefix ibl5/.
    [[ $last =~ (^|[^A-Za-z0-9_.-])\.\.?$ ]] && return 0  # ./bin/x, $(../bin/x)
    # $GITHUB_WORKSPACE/bin/x, ${VAR}/bin/x, ${{ github.workspace }}/bin/x
    [[ $last =~ (\$[A-Za-z_][A-Za-z0-9_]*|\})$ ]] && return 0
    case "$last" in \"|\') return 0 ;; esac  # "$GITHUB_WORKSPACE"/bin/x
    return 1  # plain directory prefix (ibl5/, vendor/) or absolute path
}

wiring_match() {
    # Not "path": zsh ties that name to PATH, and the hand-run recipe sources this.
    local root="$1" rel="${2#./}" wf="${3:-$1/.github/workflows}" inc="${4:-}" re tok
    local -a incarg=()
    [ -z "$inc" ] || incarg=(--include="$inc")
    re="$(wiring_escape_ere "$rel")"
    while IFS= read -r tok; do
        wiring_prefix_ok "${tok%"$rel"*}" && return 0
    done < <(grep -rhoE ${incarg[@]+"${incarg[@]}"} -- "(^|[^A-Za-z0-9_.-])([^[:space:]\`'\"]*/)?${re}([^A-Za-z0-9_.-]|\$)" "$wf" 2>/dev/null)
    return 1
}

wiring_match_matrix_token() {
    local root="$1" tok="$2" wf="${3:-$1/.github/workflows}"
    wiring_match "$root" "$tok" "$wf" && return 0
    [ ! -e "$root/$tok" ] && wiring_match "$root" "ibl5/$tok" "$wf"
}
