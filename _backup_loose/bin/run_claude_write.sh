#!/bin/bash
export CLAUDE_CODE_OAUTH_TOKEN="$(cat /home/box/secrets/claude_code_oauth_token)"
export PATH="$HOME/.local/bin:$PATH"
cd /workspace/model-audit/propwork
timeout "${4:-1800}" claude -p --model "$1" --permission-mode bypassPermissions < "$2" > "$3" 2>&1
echo "EXIT $?" >> "$3"
