#!/bin/bash
# Keep the sandboxes of an API solver run at a lower memory limit, so a solver cannot starve an authoring run beside it.
# usage: cap_solver_memory.sh WATCHED_PID MEMORY_LIMIT LOG_GLOB_DIR    (stops when WATCHED_PID ends)
WATCHED_PID=$1; MEMORY_LIMIT=$2; LOG_DIR=$3; NAMESPACE=ee-rlvr; POLL_S=15
while kill -0 "$WATCHED_PID" 2>/dev/null; do
  for run_id in $(grep -ho '[0-9]\{8\}-[0-9]\{6\}-train' "$LOG_DIR"/kimi_high.out "$LOG_DIR"/mistral_high.out 2>/dev/null | sort -u); do
    for pod in $(kubectl get pods -n $NAMESPACE -l run="$run_id" -o name 2>/dev/null); do
      limit=$(kubectl get -n $NAMESPACE "$pod" -o jsonpath='{.spec.containers[0].resources.limits.memory}')
      [ "$limit" = "$MEMORY_LIMIT" ] || kubectl patch -n $NAMESPACE "$pod" --subresource resize --type strategic \
        -p "{\"spec\":{\"containers\":[{\"name\":\"worker\",\"resources\":{\"limits\":{\"memory\":\"$MEMORY_LIMIT\"}}}]}}"
    done
  done
  sleep $POLL_S
done
