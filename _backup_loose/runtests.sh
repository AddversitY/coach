#!/bin/bash
# usage: runtests.sh <repo dir>
cd "$1" || exit 2
t=$(python3 -m unittest discover -s tools -t tools 2>&1 | grep -E "^(Ran|OK|FAILED)" | tr '\n' ' ')
m=$(python3 -m unittest discover -s model -t model 2>&1 | grep -E "^(Ran|OK|FAILED)" | tr '\n' ' ')
w=$(cd hosting && node --test *.test.mjs 2>&1 | grep -E "^(# |ℹ )(tests|pass|fail)" | tr '\n' ' ')
echo "TOOLS: $t"; echo "MODEL: $m"; echo "WORKER: $w"
