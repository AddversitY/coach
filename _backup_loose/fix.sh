#!/bin/bash
# usage: fix.sh N ROUND  (Opus applies review findings from logs/stepN-review.log)
N=$1; R=$2; D=/workspace/coach-devloop
cd $D/wt$N
REV=$(awk '/^VERDICT/{f=1} f' $D/logs/step$N-review.log | tail -n +1)
CLAUDE_CODE_OAUTH_TOKEN=$(cat /home/box/secrets/claude_code_oauth_token) timeout 3000 claude -p "A reviewer found problems in your uncommitted/committed work on step $N in this worktree (see git diff main). Fix the real problems below (push back in your summary only if one is wrong). Keep tests passing (tools 357, model >=133, worker 241) and do not commit. $(cat $D/rules.txt)

NOTE FROM COORDINATOR: $EXTRA

REVIEW:
$REV" --model claude-opus-5-5 --effort high --permission-mode acceptEdits --allowedTools "Bash Edit Write Read Glob Grep" > $D/logs/step$N-fix$R.log 2>&1
tail -25 $D/logs/step$N-fix$R.log
