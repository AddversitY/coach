#!/bin/bash
export PATH="$HOME/.local/bin:$PATH"
cd /workspace/model-audit/fixwork
timeout "${4:-1800}" codex exec -m "$1" --skip-git-repo-check -s workspace-write - < "$2" > "$3" 2>&1
echo "EXIT $?" >> "$3"
