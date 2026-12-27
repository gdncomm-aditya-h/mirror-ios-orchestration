#!/usr/bin/env bash
. "$(dirname "$0")/../fixtures/scaffold.sh"
cat > "$WS/plan.md" <<'EOF'
# IOS-1 Cart badge

| Step | Files | Est. lines |
|---|---|---|
| 1 Badge model | Cart.swift | 500 |
| 2 Badge view | BadgeView.swift | 400 |
EOF
