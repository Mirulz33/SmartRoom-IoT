#!/bin/bash

set -u
umask 077

BASE="/opt/smartroom/security"
FAILED=0

exec 9>"$BASE/collection.lock"

if ! flock -n 9; then
    echo "Collection already running"
    exit 1
fi

echo "Security collection started: $(date -u -Is)"

for NAME in nginx mqtt nodered os mobius; do
    echo "=== COLLECTOR: $NAME ==="

    if /usr/bin/python3 "$BASE/scripts/collect_${NAME}.py"; then
        echo "Collector $NAME: PASS"
    else
        echo "Collector $NAME: FAIL"
        FAILED=1
    fi
done

echo "Security collection finished: $(date -u -Is)"

exit "$FAILED"
