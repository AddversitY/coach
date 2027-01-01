#!/bin/bash
# usage: save.sh N "verdict text" "model credits"
N=$1; D=/workspace/coach-devloop
cd $D/wt$N; git fetch -q origin 2>/dev/null
rm -f $D/step-$N.patch; git format-patch -q --stdout origin/main..HEAD > $D/step-$N.patch
echo "# Step $N notes
Branch step-$N in $D/wt$N (base: $(git merge-base HEAD origin/main | cut -c1-7), latest main $(git rev-parse --short origin/main))
Patch: $D/step-$N.patch ($(git diff --shortstat origin/main...HEAD))
Who: $3
Tests: $(cat $D/logs/step$N-tests.txt | tr '\n' ' ')
Reviewer verdict (Sol): $2
Review log: $D/logs/step$N-review.log
Implementer summary: $D/logs/step$N-impl.log (tail)
Plan section: see $D/PLAN.md" > $D/step-$N-NOTES.md
(cd $D/wt$N && git apply --check -R $D/step-$N.patch 2>&1 | head -1)
