#!/usr/bin/env bash
# Non-fatal by construction: uses set -uo pipefail WITHOUT -e; always exits 0.
set -uo pipefail
[ -z "${1:-}" ] && { echo "STOP: arg1 (PR number) required — was the site rewritten with the literal?"; exit 1; }
[ -z "${2:-}" ] && { echo "STOP: arg2 (worktree slug) required — was the site rewritten with the literal?"; exit 1; }
WT="/Users/ajaynicolas/GitHub/IBL5-worktrees/$2"
[ -d "$WT" ] || { echo "STOP: worktree $WT does not exist — wrong slug?"; exit 1; }
cd "$WT" || exit 1

SLUG="$2"
WT_STACK=/Users/ajaynicolas/GitHub/IBL5/bin/wt-stack

# Step 1: abort if working tree is dirty to avoid destroying peer work
dirty=$(git -C "$WT" status --porcelain 2>&1) || true
if [ -n "$dirty" ]; then
  echo "BRINGUP: SKIP peer-dirty"
  printf '%s\n' "$dirty"
  echo "BRINGUP-COMPLETE"
  exit 0
fi

# Helper: true if both ibl5-php and ibl5-db containers report Running=true
stack_running() {
  local out count
  out=$(docker inspect -f '{{.State.Running}}' "ibl5-php-${SLUG}" "ibl5-db-${SLUG}" 2>/dev/null) || return 1
  count=$(printf '%s\n' "$out" | grep -c '^true$') || true
  [ "$count" -eq 2 ]
}

# Step 2: skip if already live — wt-up unconditionally tears down and purges the DB volume
if stack_running; then
  # Exit 3 means bin/wt-stack recorded a failed start for this container. Any other code
  # (0, 2 from a bin/wt-stack without check-start, 127 when it is absent) means no known failure.
  why=$("$WT_STACK" check-start "$SLUG" 2>/dev/null)
  check_rc=$?
  if [ "$check_rc" -eq 3 ]; then
    echo "BRINGUP: FAILED running stack came from a failed start (${why})"
  else
    echo "BRINGUP: ALREADY-UP"
  fi
  echo "BRINGUP-COMPLETE"
  exit 0
fi

# Step 3: bring the stack up (--seed loads fixtures). bin/wt-stack records the ownership
# marker so harness Phase 6.7 can stop this stack when its rows finish. A main checkout
# that predates bin/wt-stack falls back to plain wt-up, which leaves no marker.
start_rc=0
if [ -x "$WT_STACK" ]; then
  "$WT_STACK" start "$SLUG" --seed || start_rc=$?
else
  /Users/ajaynicolas/GitHub/IBL5/bin/wt-up "$SLUG" --seed || start_rc=$?
fi

# Step 4: a non-zero start leaves a database that may be half loaded, even when /ibl5/ answers 200.
# Exit 0 is not proof of a stack: wt-up exits 0 without building when a diff has no website
# change. So probe the containers in both cases.
if ! stack_running; then
  echo "BRINGUP: FAILED containers did not start"
elif [ "$start_rc" -ne 0 ]; then
  echo "BRINGUP: FAILED stack start exited rc=${start_rc}; the database may be partly seeded"
else
  # Step 5: poll for HTTP 200 on the /ibl5/ root — up to 12 × 5 s = 60 s
  i=0
  while [ "$i" -lt 12 ]; do
    code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "http://${SLUG}.localhost/ibl5/" 2>/dev/null) || code="000"
    if [ "$code" = "200" ]; then
      echo "BRINGUP: UP http://${SLUG}.localhost/ibl5/"
      echo "BRINGUP-COMPLETE"
      exit 0
    fi
    sleep 5
    i=$((i + 1))
  done
  echo "BRINGUP: NOT-READY"
fi

echo "BRINGUP-COMPLETE"
exit 0
