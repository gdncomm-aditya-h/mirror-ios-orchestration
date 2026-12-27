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
hold_slot_for_part_2
