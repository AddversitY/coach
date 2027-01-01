#!/bin/bash
# usage: impl_prompt.sh N  -> prints the implementer prompt
N=$1
cat <<EOT
You are implementing ONE development step for Coach (NFL-only AI sports betting research assistant) in the git worktree in the current directory (a branch off latest main). Read AGENTS.md and DEVELOPMENT.md first. Implement exactly the step below, add the automated tests it describes, and keep the diff small and focused. Do NOT commit; leave changes in the working tree (the coordinator commits). Run the Python tests yourself if you can: python3 -m unittest discover -s tools -t tools ; python3 -m unittest discover -s model -t model ; (cd hosting && node --test *.test.mjs). Baseline: tools 357, model 133, worker 241 all pass; all must still pass. If this is a model change, report exact per-season Brier and log loss for candidate vs main (2025 and 2026) using model/gate_math.py beats_main_each_season; if it fails the gate, do NOT change shipped model outputs - keep the experiment behind a script/flag and write the numbers into /workspace/coach-devloop/step-$N-EXPERIMENT.md. End with a short summary of what you changed and test counts.

$(cat /workspace/coach-devloop/rules.txt)

STEP:
$(python3 /workspace/coach-devloop/stepsec.py $N)
EOT
