#!/bin/bash
# Runs each backend test file on its own and records the result, so a restart of the sandbox only loses the file in flight.
# Re-run this script after an interruption: files already recorded are skipped.   Results: /tmp/test_results.txt
cd /home/user/dronecad/backend || exit 1
RES=/tmp/test_results.txt; touch "$RES"
for f in tests/test_*.py; do
  grep -q "^$f " "$RES" && continue
  start=$(date -u +%H:%M:%S)
  out=$(flock /tmp/heavy_tests.lock ../.venv/bin/python -m pytest "$f" -o addopts="" -p no:cacheprovider -q 2>&1 | tail -3)
  code=$?
  summ=$(echo "$out" | grep -aE "passed|failed|error" | tail -1)
  echo "$f $start $(date -u +%H:%M:%S) $summ" >> "$RES"
done
echo "ALL_DONE $(date -u +%H:%M:%S)" >> "$RES"
