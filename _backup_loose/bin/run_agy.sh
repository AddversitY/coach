#!/bin/bash
# usage: run_agy.sh MODEL PROMPTFILE OUTFILE [TIMEOUT]
. /home/box/agy-env.sh
cd /workspace/model-audit/repo
timeout "${4:-900}" agy -p "$(cat "$2")" --model "$1" --mode plan --dangerously-skip-permissions --add-dir /workspace/model-audit/repo > "$3" 2>&1
echo "EXIT $?" >> "$3"
