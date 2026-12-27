#!/usr/bin/env bash
export PR_STATE=MERGED
. "$(dirname "$0")/../fixtures/scaffold.sh"
cat > "$WS/flow/plans/IOS-1-cart-badge.md" <<'EOF'
# IOS-1 Cart badge

## Parts
| Part | Key | Branch | Scope | Files | Est. lines | Acceptance | Status |
|---|---|---|---|---|---|---|---|
| 1 | IOS-1 | jane/story/IOS-1-part-1 | model | Cart.swift | 300 | badge counts | pr open |
| 2 | IOS-1 | jane/story/IOS-1-part-2 | view | BadgeView.swift | 300 | badge shows | in progress |

Next part starts: Manual
EOF
# Package repo: the next part holds <pool>/IOS-1, which `ticket_slots.py state` does not list.
python3 "$SCRIPTS/flowconfig.py" set profile.gdncomm/SellerApp package >/dev/null
python3 "$SCRIPTS/ticket_slots.py" acquire IOS-1 --type story --base develop --prefix jane \
  --branch jane/story/IOS-1-part-2 >/dev/null
cd "$WS/worktrees/SellerApp/IOS-1"
echo '// part 2 work in progress' >> Cart.swift
python3 "$SCRIPTS/ticket_gate.py" mark-active IOS-1 >/dev/null
cd "$WS"
