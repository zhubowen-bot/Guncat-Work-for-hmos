#!/usr/bin/env bash
# Host SQLite crash probe orchestrator. Run from the worktree root.
set -u
LAB="docs/context-engineering/evidence/lab"
PROBE="$LAB/rdb_host_crash_probe.mjs"
TMP=".tmp/rdb-probe"
rm -rf "$TMP"; mkdir -p "$TMP"
strip() { grep -v 'ExperimentalWarning' | grep -v 'trace-warnings'; }

run_case() {
  local name="$1"; local mode="$2"; local flag="$3"
  rm -f "$TMP/$flag" "$TMP/probe.db" "$TMP/probe.db-wal" "$TMP/probe.db-shm"
  node "$PROBE" "$mode" "$TMP/probe.db" "$TMP/$flag" 2>/dev/null &
  local pid=$!
  local i=0
  while [ ! -f "$TMP/$flag" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i+1)); done
  if [ ! -f "$TMP/$flag" ]; then echo "{\"case\":\"$name\",\"error\":\"worker did not reach flag\"}"; kill -9 $pid 2>/dev/null; wait $pid 2>/dev/null; return; fi
  kill -9 $pid 2>/dev/null
  wait $pid 2>/dev/null
  local read
  read="$(node "$PROBE" read "$TMP/probe.db" 2>/dev/null | strip)"
  echo "{\"case\":\"$name\",\"$flag\":true,\"reopened\":$read}"
}

echo "["
first=1
for spec in "kill_during_tx:tx-hang:ready" "kill_after_commit:commit-hang:committed"; do
  IFS=: read -r name mode flag <<< "$spec"
  [ $first -eq 0 ] && echo ","
  first=0
  run_case "$name" "$mode" "$flag"
done
echo
echo "]"
echo '--- cas ---'
node "$PROBE" cas "$TMP/probe.db" 2>/dev/null | strip
echo '--- lock ---'
node "$PROBE" lock "$TMP/probe.db" 2>/dev/null | strip
