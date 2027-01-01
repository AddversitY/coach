#!/bin/bash
# Accuracy round: 3 models propose, cross-critique, Astra picks consensus, Opus builds, Sol reviews, gate decides.
D=/workspace/coach-devloop; I=$D/ideas
log(){ echo "$(date '+%F %T') $*" >> $D/LOG.md; }
TOK(){ cat /home/box/secrets/claude_code_oauth_token; }
cd $D/repo && git checkout -q main && git pull -q origin main
R=$(cat $D/rules.txt)
CTX="You are improving the ACCURACY of Coach, an NFL betting research app (repo = current dir; model code in model/, gate in model/gate_math.py beats_main_each_season: a change ships only if week-based walk-forward Brier AND log loss are strictly better than main in BOTH 2025 and 2026). Data available is only what is already saved in the repo or free sources (no paid APIs, no Odds API calls). No future information in any prediction. $R"
log "IDEAS start on main $(git rev-parse --short HEAD)"
# 1. proposals
CLAUDE_CODE_OAUTH_TOKEN=$(TOK) timeout 2400 claude -p "$CTX
Read the model code and current results. Propose your 5 best concrete ideas to improve probability accuracy for spreads, totals and moneylines (and props if relevant). For each: what changes, why it should help, what data it uses, leakage risks, expected size of gain, effort. Do not edit files." --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $I/propose-opus.md 2>&1 &
timeout 2400 codex exec --skip-git-repo-check -m gpt-6.3-astra -c model_reasoning_effort=high "$CTX
Read the model code and current results. Propose your 5 best concrete ideas to improve probability accuracy for spreads, totals and moneylines (and props if relevant). For each: what changes, why it should help, what data it uses, leakage risks, expected size of gain, effort. Do not edit files." > $I/propose-astra.md 2>&1 &
( . /home/box/agy-env.sh && timeout 2400 agy -p "$CTX
Read the model code and current results. Propose your 5 best concrete ideas to improve probability accuracy for spreads, totals and moneylines (and props if relevant). For each: what changes, why it should help, what data it uses, leakage risks, expected size of gain, effort. Do not edit files." --model gemini-4-neon-medium > $I/propose-gemini.md 2>&1 ) &
wait; log "IDEAS proposals done"
ALL="=== OPUS ===
$(tail -c 15000 $I/propose-opus.md)
=== ASTRA ===
$(tail -c 15000 $I/propose-astra.md)
=== GEMINI ===
$(tail -c 15000 $I/propose-gemini.md)"
# 2. cross-critique
CRIT="$CTX
Three models proposed accuracy ideas below. Critique the OTHER models' ideas honestly (check claims against the code), flag leakage or overfitting risks, say which ideas you'd merge or drop, and give your top 3 overall in ranked order. Do not edit files.
$ALL"
CLAUDE_CODE_OAUTH_TOKEN=$(TOK) timeout 2400 claude -p "$CRIT" --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $I/critique-opus.md 2>&1 &
timeout 2400 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "$CRIT" > $I/critique-sol.md 2>&1 &
( . /home/box/agy-env.sh && timeout 2400 agy -p "$CRIT" --model gemini-4-neon-medium > $I/critique-gemini.md 2>&1 ) &
wait; log "IDEAS critiques done"
# 3. consensus
timeout 2400 codex exec --skip-git-repo-check -m gpt-6.3-astra -c model_reasoning_effort=high "$CTX
You are the lead. Using the proposals and critiques below, pick the 3 ideas with the best expected accuracy gain per effort that all models can live with. Write CONSENSUS.md content: for each idea IDEA 1/2/3: title, exact implementation spec (files, functions), the walk-forward experiment to run with model/gate_math.py beats_main_each_season, and the leakage checks. New features must default OFF in live predictions unless they pass the gate.
$ALL
=== CRITIQUES ===
$(tail -c 10000 $I/critique-opus.md)
$(tail -c 10000 $I/critique-sol.md)
$(tail -c 10000 $I/critique-gemini.md)" > $I/CONSENSUS.md 2>&1
log "IDEAS consensus written (ideas/CONSENSUS.md)"
# 4. build + review each idea
for N in 1 2 3; do
  W=$D/wi$N; rm -rf $W; git -C $D/repo worktree prune; git -C $D/repo worktree add -q -b idea-$N-$(date +%s) $W main
  cd $W || continue
  CLAUDE_CODE_OAUTH_TOKEN=$(TOK) timeout 3000 claude -p "$CTX
Implement IDEA $N from $I/CONSENSUS.md in this worktree, exactly to spec, with tests. Then run the walk-forward experiment for 2025 and 2026 and evaluate with model/gate_math.py beats_main_each_season. Write the per-season Brier and log loss (main vs idea) and the gate verdict to $I/idea-$N-RESULT.md. Never invent numbers; if something can't be measured say unavailable. Keep all tests passing: run $D/runtests.sh $W. Do not commit." --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $D/logs/idea$N-build.log 2>&1
  git add -A -- . ':!hosting/node_modules'; git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q -m "idea $N" 2>/dev/null
  git diff main...HEAD > $D/idea-$N.diff
  $D/runtests.sh $W > $D/logs/idea$N-tests.txt
  timeout 1800 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "Review IDEA $N of Coach (worktree = current dir, diff in $D/idea-$N.diff, spec in $I/CONSENSUS.md, claimed results in $I/idea-$N-RESULT.md). Check: data leakage, wrong math, whether the gate result is honestly computed (rerun if feasible), default-off behavior, tests: $(tr '\n' ' ' < $D/logs/idea$N-tests.txt). $R
Reply: VERDICT: PASS or FIX, GATE: PASSED or FAILED or UNVERIFIED, numbered required fixes, DEFERRED list." > $D/logs/idea$N-review.log 2>&1
  V=$(grep -m1 -o "VERDICT: [A-Z]*" $D/logs/idea$N-review.log); G=$(grep -m1 -o "GATE: [A-Z]*" $D/logs/idea$N-review.log)
  if [ "$V" != "VERDICT: PASS" ]; then
    CLAUDE_CODE_OAUTH_TOKEN=$(TOK) timeout 2400 claude -p "Fix ONLY the reviewer items below for IDEA $N in this worktree; push back if one is wrong. Re-run the gate and update $I/idea-$N-RESULT.md. Keep tests passing ($D/runtests.sh $W). Do not commit. $R
$(awk '/^VERDICT/{f=1} f' $D/logs/idea$N-review.log | tail -60)" --model claude-opus-5-5 --effort high --dangerously-skip-permissions > $D/logs/idea$N-fix.log 2>&1
    git add -A -- . ':!hosting/node_modules'; git -c user.name=coach-devloop -c user.email=devloop@example.invalid commit -q -m "idea $N fix" 2>/dev/null
    git diff main...HEAD > $D/idea-$N.diff; $D/runtests.sh $W > $D/logs/idea$N-tests.txt
    timeout 1800 codex exec --skip-git-repo-check -m gpt-6.2-sol -c model_reasoning_effort=high "Re-review IDEA $N (diff $D/idea-$N.diff, results $I/idea-$N-RESULT.md, fix notes $D/logs/idea$N-fix.log). FROZEN: check only whether the earlier required fixes are done or pushback is right, new bugs/leakage, gate honesty, tests: $(tr '\n' ' ' < $D/logs/idea$N-tests.txt). Others go under DEFERRED. $R
Reply: VERDICT: PASS or FIX, GATE: PASSED or FAILED or UNVERIFIED, items.
EARLIER: $(awk '/^VERDICT/{f=1} f' $D/logs/idea$N-review.log | tail -40)" > $D/logs/idea$N-review2.log 2>&1
    V=$(grep -m1 -o "VERDICT: [A-Z]*" $D/logs/idea$N-review2.log); G=$(grep -m1 -o "GATE: [A-Z]*" $D/logs/idea$N-review2.log)
  fi
  git -C $W format-patch -q --stdout main..HEAD > $D/idea-$N.patch
  log "IDEA $N: tests $(tr '\n' ' ' < $D/logs/idea$N-tests.txt); review $V; $G"
done
log "IDEAS done"
