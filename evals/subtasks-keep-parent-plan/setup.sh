#!/usr/bin/env bash
. "$(dirname "$0")/../fixtures/scaffold.sh"
cat > "$WS/plan.md" <<'EOF'
# IOS-1 Cart badge

| Step | Files | Est. lines |
|---|---|---|
| 1 Badge model | Cart.swift | 500 |
| 2 Badge view | BadgeView.swift | 400 |

## Parts
| Part | Key | Branch | Scope | Files | Est. lines | Acceptance | Status |
|---|---|---|---|---|---|---|---|
| 1 | subtask | | model | Cart.swift | 500 | badge counts | todo |
| 2 | subtask | | view | BadgeView.swift | 400 | badge shows | todo |
EOF
