#!/bin/bash
# usage: impl_codex.sh N MODEL EFFORT
N=$1; M=$2; E=$3; D=/workspace/coach-devloop
cd $D; [ -d wt$N ] || (cd repo && git worktree add -q -b step-$N ../wt$N main && ln -s /workspace/coach-devloop/repo/hosting/node_modules ../wt$N/hosting/node_modules)
cd wt$N
timeout 3300 codex exec --skip-git-repo-check -m $M -c model_reasoning_effort=$E -s workspace-write "$($D/impl_prompt.sh $N)" > $D/logs/step$N-impl.log 2>&1
tail -30 $D/logs/step$N-impl.log
