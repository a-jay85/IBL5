# shellcheck shell=bash
# bin/lib/inert-tripwire.sh: runs a harness in a checkout that records any read of an
# inert directory. Sourced by bin/run-shell-harnesses. Linux only: it relies on relatime
# access times, and tw_canary proves they work on the current filesystem before any use.
# TW_ROOT holds inert.txt (one inert path per line), listed.txt and slot-N/ directories.
TW_OLD=946684800

tw_shims() { # <slot>; find and du lstat a named root and never follow the link, so step through it
    local tool real
    mkdir -p "$1/shim" || return 1
    for tool in find du; do
        real="$(command -v "$tool")" || return 1
        # shellcheck disable=SC2016 # the shim expands $a and $@, not this shell
        printf '#!/bin/sh\nfor a do [ -e "$a/." ]; done 2>/dev/null\nexec "%s" "$@"\n' "$real" >"$1/shim/$tool" || return 1
        chmod +x "$1/shim/$tool" || return 1
    done
}

tw_slot_make() { # <source repo> <slot dir>; builds <slot>/repo and <slot>/watch
    local src="$1" slot="$2" p flat url
    mkdir -p "$slot/inert" || return 1
    git init -q "$slot/repo" || return 1
    git -C "$slot/repo" -c fetch.unpackLimit=1 fetch -q --depth 1 "file://$src" HEAD || return 1 # shallow-ok: throwaway repo in the slot
    git -C "$slot/repo" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD || return 1
    url="$(git -C "$src" config --get remote.origin.url || true)"
    if [ -n "$url" ]; then git -C "$slot/repo" remote add origin "$url" || return 1; fi
    : >"$slot/watch.tmp"
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        flat="${p//\//%}"
        [ -d "$slot/repo/$p" ] || { echo "tripwire: inert path $p is not a directory" >&2; return 1; }
        mv "$slot/repo/$p" "$slot/inert/$flat" || return 1
        ln -s "$slot/inert/$flat" "$slot/repo/$p" || return 1
        printf '%s\n%s\n' "$p" "$(dirname "$p")" >>"$slot/watch.tmp"
    done <"$TW_ROOT/inert.txt"
    (cd "$slot/repo" && echo .git/index && find .git/objects -type f) >>"$slot/watch.tmp" || return 1
    sort -u "$slot/watch.tmp" >"$slot/watch" || return 1
    tw_shims "$slot"
}

tw_arm() { # <slot>; sets every watched access time to TW_OLD
    python3 - "$1" "$TW_OLD" <<'PY'
import os, sys
slot, old = sys.argv[1], int(sys.argv[2])
for p in open(slot + "/watch").read().splitlines():
    f = os.path.join(slot, "repo", p)
    os.utime(f, (old, os.lstat(f).st_mtime), follow_symlinks=False)
PY
}

tw_tripped() { # <slot>; prints each watched path that was read, replaced or removed
    python3 - "$1" "$TW_OLD" <<'PY' || echo "(tripwire check failed)"
import os, sys
slot, old = sys.argv[1], int(sys.argv[2])
for p in open(slot + "/watch").read().splitlines():
    try:
        if int(os.lstat(os.path.join(slot, "repo", p)).st_atime) != old:
            print(p)
    except FileNotFoundError:
        print(p)
PY
}

tw_canary() { # <slot>; proves each wire fires here and an unrelated read stays quiet
    local slot="$1" first name want hit ok
    first="$(sed -n '1p' "$TW_ROOT/inert.txt")"
    for name in $(sed 's/^/stat:/' "$TW_ROOT/inert.txt") list find index object quiet; do
        tw_arm "$slot" || return 1
        case "$name" in
            stat:*) want="${name#stat:}" ;;
            list) want="$(dirname "$first")" ;;
            find) want="$first" ;;
            index) want=.git/index ;;
            object) want=.git/objects ;;
            quiet) want="" ;;
        esac
        (
            cd "$slot/repo" || exit 1
            case "$name" in
                stat:*) [ -e "$want/no-such-file" ] ;;
                list) ls "$want" ;;
                find) PATH="$slot/shim:$PATH" find "$want" -type f ;;
                index) git ls-files ;; # git-names-ok: only the index read matters, output is dropped
                object) git cat-file -p 'HEAD^{tree}' ;;
                quiet) cat bin/lib/harness-covers.txt; git rev-parse --show-toplevel ;;
            esac
        ) >/dev/null 2>&1 || :
        hit="$(tw_tripped "$slot")"
        ok=0
        if [ "$name" = quiet ]; then
            [ -n "$hit" ] || ok=1
        else
            case "$hit" in *"$want"*) ok=1 ;; esac
        fi
        [ "$ok" = 1 ] || echo "tripwire: canary $name failed on this filesystem (saw: ${hit:-nothing})" >&2
        [ "$ok" = 1 ] || return 1
    done
}

tw_slot_take() { # prints a free slot; noclobber is the lock (uutils mkdir can race)
    local s
    while :; do
        for s in "$TW_ROOT"/slot-*; do
            if (set -o noclobber; : >"$s/busy") 2>/dev/null; then printf '%s' "$s"; return 0; fi
        done
        sleep 0.2
    done
}

tw_run() { # <harness> <log> <argv ...>; runs argv in a slot, returns 97 on a read
    local h="$1" log="$2" slot hit rc=0
    shift 2
    slot="$(tw_slot_take)"
    if ! tw_arm "$slot"; then echo "tripwire: cannot arm $slot" >"$log"; rm -f "$slot/busy"; return 98; fi
    (cd "$slot/repo" && exec env -u OLDPWD PATH="$slot/shim:$PATH" ${GITHUB_WORKSPACE:+"GITHUB_WORKSPACE=$slot/repo"} "$@") >"$log" 2>&1 </dev/null || rc=$?
    hit="$(tw_tripped "$slot")"
    rm -f "$slot/busy"
    printf '%s' "$hit" >"$log.trip"
    if [ -n "$hit" ]; then
        echo "tripwire: $h read $(printf '%s' "$hit" | tr '\n' ' ')" >>"$log"
        echo "tripwire: delete the line $h from bin/lib/harness-inert-nonreaders.txt, so it runs on every PR" >>"$log"
    elif [ "$rc" -ne 0 ]; then
        echo "tripwire: $h ran in a separate checkout. If it passes in the plain one, delete its line from bin/lib/harness-inert-nonreaders.txt" >>"$log"
    fi
    [ -z "$hit" ] || [ "$rc" -ne 0 ] || rc=97
    return "$rc"
}
