#!/bin/bash
# usage: run_claude.sh MODEL PROMPTFILE OUTFILE [TIMEOUT]
export CLAUDE_CODE_OAUTH_TOKEN="$(cat /home/box/secrets/claude_code_oauth_token)"
export PATH="$HOME/.local/bin:$PATH"
cd /workspace/model-audit/repo
timeout "${4:-900}" claude -p --model "$1" --permission-mode bypassPermissions --allowedTools "Read,Grep,Glob,Bash" < "$2" > "$3" 2>&1
echo "EXIT $?" >> "$3"
