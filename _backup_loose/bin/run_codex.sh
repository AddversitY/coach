#!/bin/bash
# usage: run_codex.sh MODEL PROMPTFILE OUTFILE [TIMEOUT] [sandbox]
export PATH="$HOME/.local/bin:$PATH"
cd /workspace/model-audit/repo
timeout "${4:-900}" codex exec -m "$1" --skip-git-repo-check -s "${5:-read-only}" - < "$2" > "$3" 2>&1
echo "EXIT $?" >> "$3"
