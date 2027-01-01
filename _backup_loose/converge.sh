#!/bin/bash
# Convergence pass: fix last review items (Opus), frozen-criteria review (Sol), up to 3 rounds per step.
D=/workspace/coach-devloop
log(){ echo "$(date '+%F %T') $*" >> $D/LOG.md; }
while pgrep -f "codex exec|claude -p" >/dev/null; do sleep 30; done
log "CONVERGE start (Opus fixes, Sol frozen review, max 3 rounds per step)"
for N in 6 1 2 3 5; do
  W=$D/wt$N; cd $W || continue
  for R in 1 2 3; do
    PREV=$(awk '/^VERDICT/{f=1} f' $D/logs/step$N-review.log | tail -60)
    CLAUDE_CODE_OAUTH_TOKEN=$(cat /home/box/secrets/claude_code_oauth_token) timeout 2700 claude -p "You are fixing step $N of the Coach NFL research app in this git worktree (see git diff main...HEAD plus the working tree; plan in $D/PLAN.md section $N). Fix ONLY the reviewer items below; push back in your summary if one is wrong. Do not add new scope. Keep all tests passing: run $D/runtests.sh $W. Do not commit. $(cat $D/rules.txt)

REVIEW ITEMS:
$PREV" --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $D/logs/step$N-conv$R-fix.log 2>&1
    git add -A -- . ':!hosting/node_modules'
    git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q -m "step $N converge $R" 2>/dev/null
    git diff main...HEAD > $D/step-$N.diff
    $D/runtests.sh $W > $D/logs/step$N-tests.txt
    cp $D/logs/step$N-review.log $D/logs/step$N-review-before-conv$R.log
    timeout 1800 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "You are re-reviewing step $N of the Coach NFL research app (worktree = current dir, full diff in $D/step-$N.diff). FROZEN CRITERIA: check ONLY (a) whether each previously required fix below is now fixed, or the implementer's pushback (in $D/logs/step$N-conv$R-fix.log) is correct, (b) whether the fixes introduced any new bug, data leakage (future info in a prediction), wrong math, or rule violation, (c) tests: $(cat $D/logs/step$N-tests.txt | tr '\n' ' '). Anything else you notice goes under DEFERRED and does NOT make the verdict FIX. $(cat $D/rules.txt)
Reply: VERDICT: PASS or FIX, numbered required fixes, then DEFERRED list.

PREVIOUSLY REQUIRED FIXES:
$PREV" > $D/logs/step$N-review.log 2>&1
    V=$(grep -m1 -o "VERDICT: [A-Z]*" $D/logs/step$N-review.log)
    log "Step $N converge round $R: Opus fix, tests $(tr '\n' ' ' < $D/logs/step$N-tests.txt); Sol frozen review $V"
    if [ "$V" = "VERDICT: PASS" ]; then break; fi
  done
  if [ $N != 6 ]; then $D/save.sh $N "$V (after converge round $R, frozen criteria)" "converge: Opus 5.5 fixes, Sol 6.2 review" >/dev/null 2>&1; fi
done
log "CONVERGE done"
