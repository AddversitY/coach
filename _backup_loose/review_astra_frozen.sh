#!/bin/bash
# usage: review.sh N  -> commits working tree on step branch (if dirty), runs tests, writes diff, runs Sol review
N=$1; D=/workspace/coach-devloop; W=$D/wt$N
cd $W
git add -A -- . ':!hosting/node_modules'
git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q -m "step $N" 2>/dev/null || git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q --amend --no-edit
git diff main...HEAD > $D/step-$N.diff
$D/runtests.sh $W > $D/logs/step$N-tests.txt
cat $D/logs/step$N-tests.txt
cat > $D/logs/step$N-review-prompt.txt <<EOT
You are a code reviewer. Review the diff in $D/step-$N.diff (a patch to the Coach NFL research app; the worktree is the current directory). Look for bugs (judge against the step scope and its acceptance test; do not raise unrelated pre-existing issues unless they threaten correctness), data leakage (future info used in a prediction), wrong math, missing tests, and violations of these rules. Plan step for context is in $D/PLAN.md section $N. $(cat $D/rules.txt)
Reply with: VERDICT: PASS or FIX, then a numbered list of concrete required fixes (only real problems, no style nits).
EOT
timeout 1800 codex exec --skip-git-repo-check -m gpt-6.3-astra -c model_reasoning_effort=high "$(cat $D/logs/step$N-review-prompt.txt)" > $D/logs/step$N-review.log 2>&1
tail -40 $D/logs/step$N-review.log
