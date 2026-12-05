#!/bin/zsh
# Disk guard: kills ONLY this study's containers (dc_i_*/dc_r_*) whose writable layer
# exceeds 6 GB, or the first of them when free Docker disk < 5 GB. Never touches other containers.
LOG=${DC_GUARD_LOG:-guard.log}
while true; do
  docker ps -s --filter name=dc_ --format '{{.Names}}\t{{.Size}}' | while IFS=$'\t' read name size; do
    case $name in dc_i_*|dc_r_*) ;; *) continue;; esac
    s=${size%% *}
    if [[ $s == *GB ]] && (( ${s%GB} > 6 )); then docker kill $name >/dev/null 2>&1; echo "$(date +%T) killed $name layer=$s (>6GB)" >> $LOG; fi
  done
  any=$(docker ps --filter name=dc_ --format '{{.Names}}' | grep -E '^dc_[ir]_' | head -1)
  [[ -z $any ]] && { sleep 20; continue; }
  free=$(docker exec $any df -k / 2>/dev/null | tail -1 | awk '{print $4}')
  [[ -z $free ]] && free=99999999
  if (( free < 5000000 )); then
    docker kill $any >/dev/null 2>&1 && echo "$(date +%T) killed $any free_kb=$free (<5GB free)" >> $LOG
  fi
  sleep 20
done
