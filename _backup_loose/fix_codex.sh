#!/bin/bash
# usage: fix_codex.sh N ROUND MODEL EFFORT  (EXTRA env optional)
N=$1; R=$2; M=$3; E=$4; D=/workspace/coach-devloop
cd $D/wt$N
REV=$(awk '/^VERDICT/{f=1} f' $D/logs/step$N-review.log)
timeout 3000 codex exec --skip-git-repo-check -m $M -c model_reasoning_effort=$E -s workspace-write "A reviewer found problems in your work on step $N in this worktree (see git diff main...HEAD plus working tree). Fix the real problems below (push back in your summary only if one is wrong). Keep all tests passing (tools >=357, model >=133, worker 241). Do not commit. $(cat $D/rules.txt)
NOTE: $EXTRA

REVIEW:
$REV" > $D/logs/step$N-fix$R.log 2>&1
tail -15 $D/logs/step$N-fix$R.log
