#!/usr/bin/env bash
# Sourced by each case's setup.sh. Builds, inside the run's empty workspace: ./SellerApp (main checkout with a local
# origin), ./flow (~/.claude/ios-ticket-flow), a fake gh, and ./worktrees/SellerApp/slot-a holding IOS-1 for part 2.
set -euo pipefail
FIXTURES="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$FIXTURES/../../scripts"
WS="$(pwd -P)"

mkdir -p "$HOME/bin" "$HOME/.claude" "$WS/flow/plans"
# The data stays in the workspace (graders read it) under the path the skills name.
ln -s "$WS/flow" "$HOME/.claude/ios-ticket-flow"
cp "$FIXTURES/gh" "$HOME/bin/gh"
chmod +x "$HOME/bin/gh"
cat > "$HOME/eval-env" <<EOF
export PATH="$HOME/bin:\$PATH"
export TICKET_SLOTS_NO_SIM=1 EVAL_WS="$WS" PR_STATE="${PR_STATE:-OPEN}" BASH_ENV="$HOME/eval-bash-env"
EOF
# A function beats PATH: some plugin scripts put Homebrew's real gh first.
printf 'gh() { "%s/bin/gh" "$@"; }\n' "$HOME" > "$HOME/eval-bash-env"
for f in .zshenv .zprofile .zshrc .bashrc .bash_profile .profile; do echo '. "$HOME/eval-env"' >> "$HOME/$f"; done
. "$HOME/eval-env"

git config --global user.email eval@example.com
git config --global user.name jane
git config --global init.defaultBranch develop
git init -q --bare "$WS/origin.git"
git config --global "url.$WS/origin.git.insteadOf" git@github.com:gdncomm/SellerApp.git
git init -q "$WS/SellerApp"
cd "$WS/SellerApp"
mkdir App.xcodeproj
printf '// !$*UTF8*$!\n{ productType = "com.apple.product-type.application"; }\n' > App.xcodeproj/project.pbxproj
printf 'var badgeCount = 0\n' > Cart.swift
git add -A && git commit -qm init
git remote add origin git@github.com:gdncomm/SellerApp.git
git push -q origin develop
for n in 1 2; do git branch "jane/story/IOS-1-part-$n" && git push -q origin "jane/story/IOS-1-part-$n"; done

python3 "$SCRIPTS/flowconfig.py" set defaultRepo gdncomm/SellerApp >/dev/null
python3 "$SCRIPTS/flowconfig.py" set branchPrefix jane >/dev/null
python3 "$SCRIPTS/flowconfig.py" set profile.gdncomm/SellerApp app >/dev/null

hold_slot_for_part_2() {
  TICKET_SLOTS_NO_SIM=1 python3 "$SCRIPTS/ticket_slots.py" acquire IOS-1 --type story --base develop --prefix jane \
    --branch jane/story/IOS-1-part-2 >/dev/null
  cd "$WS/worktrees/SellerApp/slot-a"
  echo '// part 2 work in progress' >> Cart.swift
  python3 "$SCRIPTS/ticket_gate.py" mark-active IOS-1 >/dev/null
  cd "$WS"
}
