#!/bin/bash
# Line-movement retest: Opus builds+gates, Sol reviews, one fix round. No push.
D=/workspace/coach-devloop; I=$D/ideas; L=$D/logs; W=$D/wlm
log(){ echo "$(date '+%F %T') $*" >> $D/LOG.md; }
TOK(){ cat /home/box/secrets/claude_code_oauth_token; }
R=$(cat $D/rules-lm.txt)
cd $D/repo && git worktree prune
git worktree remove --force $W 2>/dev/null; rm -rf $W
git worktree add -q -b linemove-$(date +%s) $W 599b4f8 || { log "LINEMOVE worktree failed"; exit 1; }
cd $W
log "LINEMOVE start on $(git rev-parse --short HEAD)"
CTX="You are running the Coach LINE-MOVEMENT RETEST. Coach is an NFL betting research app (repo = current dir, a worktree off main 599b4f8). Goal: test whether line-movement features improve Coach's game predictions (spreads, totals, moneylines) and prop predictions. Features: open-to-close moves, plus late moves at the 24h/6h/3h/90m/30m/10m pre-kickoff checkpoints WHERE THE DATA EXISTS (check tools/line_timing.py, tools/line_movement_backtest.py, model/opening_line_backtest.py, assets/line-movement-backtest.json, docs/MATCHUPS.md, docs/PUBLIC_SHARP.md, and any saved odds snapshots/receipts in the repo; no paid APIs, no live Odds API calls). First report, per checkpoint and per season, the actual data coverage (number of games/props with that checkpoint) - say unavailable where missing. Method: honest week-by-week walk-forward, features computed only from information available before the prediction time (no closing-line leakage: a feature that uses the closing line cannot be used to predict against the close). Compare main vs main+line-movement features per season (2025 and 2026) using model/gate_math.py beats_main_each_season: adopt only if strictly better Brier AND log loss in EACH season. Any new feature must default OFF in live predictions unless it passes. $R"
CLAUDE_CODE_OAUTH_TOKEN=$(TOK) timeout 3600 claude -p "$CTX
Do the work in this worktree: build the experiment (script + unit tests), run it, and write $I/line-movement-RESULT.md with: data coverage table per checkpoint/season, exact per-season Brier and log loss for main vs candidate for games and for props (or 'unavailable' with reason), the exact beats_main_each_season verdict, leakage checks, and recommendation framed as a comparison not a pick. Also append a short honest section to docs/MATCHUPS.md in this worktree with the result (this worktree only). Keep all tests passing: run $D/runtests.sh $W. Do not commit." --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $L/lm-build.log 2>&1
log "LINEMOVE build exit; log tail: $(tail -c 300 $L/lm-build.log | tr '\n' ' ')"
if grep -qiE "usage limit|rate limit|limit reached" $L/lm-build.log && [ ! -s $I/line-movement-RESULT.md ]; then
  log "LINEMOVE Opus hit limit; falling back to Sol build"
  timeout 3600 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "$CTX
Do the work in this worktree: build the experiment (script + unit tests), run it, and write $I/line-movement-RESULT.md with: data coverage table per checkpoint/season, exact per-season Brier and log loss main vs candidate for games and props (or unavailable with reason), exact beats_main_each_season verdict, leakage checks, recommendation framed as a comparison not a pick. Also append a short honest section to docs/MATCHUPS.md in this worktree. Keep tests passing: $D/runtests.sh $W. Do not commit." > $L/lm-build-sol.log 2>&1
fi
git add -A -- . ':!hosting/node_modules'; git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q -m "line-movement retest" 2>/dev/null
git diff 599b4f8...HEAD > $D/linemove.diff
$D/runtests.sh $W > $L/lm-tests.txt
timeout 1800 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "Review the Coach line-movement retest (worktree = current dir, diff $D/linemove.diff, claimed results $I/line-movement-RESULT.md). Check: data leakage (closing line used to predict the close?), wrong math, whether coverage numbers and the gate result are honestly computed (rerun if feasible), default-off behavior, no invented numbers, tests: $(tr '\n' ' ' < $L/lm-tests.txt). $R
Reply with: VERDICT: PASS or FIX, GATE: PASSED or FAILED or UNVERIFIED, numbered required fixes, DEFERRED list." > $L/lm-review.log 2>&1
log "LINEMOVE review 1 done"
if ! tail -n 40 $L/lm-review.log | grep -q "^VERDICT: PASS"; then
  CLAUDE_CODE_OAUTH_TOKEN=$(TOK) timeout 2400 claude -p "Fix ONLY the reviewer items below for the line-movement retest in this worktree; push back if one is wrong. Re-run the experiment and update $I/line-movement-RESULT.md (and docs/MATCHUPS.md section). Keep tests passing ($D/runtests.sh $W). Do not commit. $R
$(tail -60 $L/lm-review.log)" --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $L/lm-fix.log 2>&1
  if grep -qiE "usage limit|rate limit|limit reached" $L/lm-fix.log; then
    timeout 2400 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "Fix ONLY the reviewer items below for the line-movement retest in this worktree; update $I/line-movement-RESULT.md and docs/MATCHUPS.md; keep tests passing ($D/runtests.sh $W); do not commit. $R
$(tail -60 $L/lm-review.log)" > $L/lm-fix-sol.log 2>&1
  fi
  git add -A -- . ':!hosting/node_modules'; git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q -m "line-movement fix" 2>/dev/null
  git diff 599b4f8...HEAD > $D/linemove.diff; $D/runtests.sh $W > $L/lm-tests.txt
  timeout 1800 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "Re-review line-movement retest (diff $D/linemove.diff, results $I/line-movement-RESULT.md). FROZEN: only check earlier fixes, new bugs/leakage, gate honesty. Tests: $(tr '\n' ' ' < $L/lm-tests.txt). Reply VERDICT: PASS or FIX, GATE: PASSED/FAILED/UNVERIFIED, items.
EARLIER: $(tail -40 $L/lm-review.log)" > $L/lm-review2.log 2>&1
fi
git format-patch -q --stdout 599b4f8..HEAD > $D/linemove.patch
log "LINEMOVE done"
touch $D/linemove.DONE
