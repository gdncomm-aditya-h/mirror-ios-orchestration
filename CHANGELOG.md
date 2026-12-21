# Changelog

## Unreleased

- Diagram: `assets/orchestration-jenkins-overview.html` is redrawn as the helicopter view of ticket-to-pr from start to wrap-up: planning and implementation on the laptop or on Jenkins, audit and verify always local, and both size checks as gates. The spike timings are gone.
- Synced from agent-plugins `ios-orchestration-improvements`: `reply-pr-comments`, `pr-watch` fixes and a standalone `testforge-verify` work in a ticket slot instead of the plain `pr-reply` worktree, which built cold and was invisible to `/ticket-status` and `/clean`. `release` records each slot's last branch so a PR fix gets the warm slot; `acquire` reports `claimed` so these skills never release a slot they did not claim, and they stop on leftover edits. A PR branch the clone's fetch refspec leaves out is fetched by name. `/clean` can remove the old `pr-reply` worktree.
- Synced from agent-plugins `ios-orchestration-improvements`: size check. `ticket-to-pr` compares the plan's estimate and, before the PR, the real diff (new `scripts/diff_size.py`, tests and generated files excluded) with `sizeCap` (default 500, set with `/flow-config`). Above it one card asks: one PR, several sequential PRs in the ticket (next part manual or automatic), one Jira subtask per PR, or other. New `ticket_slots.py rekey` moves code written under the parent to its first subtask. `wrap-up` handles parts and subtasks; the parent ticket is never moved.
- Synced from agent-plugins `ios-orchestration-improvements`: optional `humanizer` polishes the prose the flow posts (Jira comments, PR replies, review comments, plans, Confluence pages). `doctor.py` lists it as optional and counts a copy in `~/.claude/skills/humanizer`; `/setup` offers it.
- Diagrams: the flow diagram has the two size checks, and the dependency graph shows the slot, size and humanizer changes. `assets/ticket-to-pr-workflow.png` is regenerated (it still showed the old `ios-orchestration-` names).

- Optional Jenkins phases: new skill `jenkins-orchestration` and `scripts/jenkins_flow.py`, started with `ticket-to-pr --jenkins plan|implementation|both`. Plan or implementation of one ticket runs on the Jenkins AI agent through the central runner, then the laptop takes the Jenkins PR over: draft, `acquire --branch ai/<KEY>`, soft reset, audit, verify, force-with-lease push and the `validation-complete` label. Without the flag nothing changes. Synced from the agent-plugins branch `adit/orchestrations-jenkins-integration` (mobileapps-ios 1.16.0); `tools/sync_from_pr.sh` now copies `jenkins-orchestration` too.
- Synced from agent-plugins `ios-orchestration-improvements`: `ticket-to-pr` asks once for the model and effort of planning and of implementation, in one card whose every answer defaults to keep current. In the desktop app the planning picks switch the session. In the CLI the skill points to `/model`. The implementation picks go to the sub-agent as its model and effort. Without `AskUserQuestion` (a headless run) the card is skipped and every answer is keep current.
- Synced from agent-plugins `ios-orchestration-improvements`: the skills lose the `ios-orchestration-` prefix, so the slash-command picker shows `mobileapps-ios:ticket-to-pr` instead of a cut-off long name. Each skill description now starts with the skill name. `tools/sync_from_pr.sh` copies the skills by an explicit name list.
- Synced from agent-plugins#595: `pr-watch` babysits several of your PRs, from draft or from ready, and asks once how long to watch (2 hours, 8 hours or until merged). It also wakes on new PR comments, changes requested and approval, and the time cap holds across restarts.
- Synced from agent-plugins#595: a blocked `acquire` shows the dirty slot (branch, ticket, changed files) and asks you to stash, commit, commit and push or clear it, then retries. `ticket_slots.py state` lists the slots as JSON and `release --dirty-action` does the chosen action. Wrap-up clears leftover changes in a merged ticket's slot after saving a patch to `<pool>/.jira-archive`.
- Synced from agent-plugins#595: `verify-ticket` fails an app ticket when fewer than 90% of the production lines it changed are covered by unit tests. The new `scripts/changed_coverage.py` reads the `run-tests` result bundle, counts only added or changed lines, and skips test files and the files `run-tests -b` hides.
- Synced from agent-plugins#595: new skill `testforge-verify` replays recorded QA cases for the change with TestForge, and `verify-ticket` runs it before the simulator click tests.
- Synced from agent-plugins#595: `testforge-verify` boots the slot simulator itself when it is shut down.
- Synced from agent-plugins#595: `testforge-verify` offers to install TestForge when it is missing. It asks once, follows the install guide, and hands `sudo` and Xcode steps to you.
- Synced from agent-plugins#595: `review-open-prs` approves when no blocking finding remains, also after a comment-only review of the same commit, and re-analyses a PR whose head moved during the run.
- Synced from agent-plugins#595: in the desktop app `ticket-to-pr` renames the session to `<KEY> – <ticket summary>` after it reads the ticket.
- Synced from agent-plugins#595: click tests are always planned for app repos, changed logic gets unit tests or a stated reason, and the Jira evidence comment attaches every screenshot that shows the change instead of at most eight.

## 0.2.0

Breaking: this repo is now a mirror of agent-plugins#595. The installer version is removed and stays in the git history.

- `skills/ios-orchestration-*`, `scripts/` and `hooks/hooks.json` are byte-identical copies of the PR. `tools/sync_from_pr.sh` copies them in and `--check` proves they match.
- Removed: the nine `adit-workflow-*` skills (including `graphify`, which was not moved), `install.py`, `deps.json`, `skills.json`, the old hooks, the `CLAUDE.md` rules block, the installer tests and the Codex notes.
- Added `.claude-plugin/plugin.json` so the repo can be loaded with `claude --plugin-dir`, and `tests/test_mirror.py`.
- The diagram builders moved to `tools/`. Docs, diagrams and CI describe the mirror.
- The flow gained, in the PR: Swift packages checked and downloaded automatically with one retry, implementation and verification in sub-agents, and `ios-orchestration-setup`, which installs missing plugins after a yes.

## Unreleased (before 0.2.0, kept for history)

- Swift packages need no manual step. `ticket-slots.py` retries a failed download once and has a new `packages <KEY>` command that re-checks the slot. A download that still fails is a blocker.
- The ticket flow rules and `verify-before-pr` run implementation and verification in sub-agents that return short reports and never ask the user.
- New `adit-workflow-setup` skill and `install.py deps --only <names>`: check the plugins the flow needs, ask per missing plugin, install the approved ones. The install manifest now records the repo path.
- Docs and diagrams follow agent-plugins#595: sixteen skills, the new `ios-orchestration-setup` skill, sub-agents for implement and verify, and automatic Swift packages.
- Docs and diagrams follow agent-plugins#595 as it stands now: fifteen skills, the repo and version questions, release branches as the base, draft-only PRs enforced by the gate, the tests-must-compile override, `uatb` confirmed before login, and the new `pr-watch`, `wrap-up` and `publish-doc` skills.
- The worktree slot pool grew from three to four slots.
- Added the target-design diagram of the team version, `scripts/build_flow_diagram.py`, and rebuilt the dependency graph.
- README and docs now describe the team version first: the twelve `ios-orchestration-*` skills in the `mobileapps-ios` plugin (agent-plugins#595, in review), the flow, repo profiles, settings, and the first real run with its gaps.
- The original version is marked as such. Its ticket flow can no longer run end to end, because `jira-implement`, `jira-plan` and `jira-develop` were removed from `mobileapps-ios`.
- Design notes record the move from the installer to the plugin and the calls made on the way.
- Diagrams show `plan-from-ticket` as the drafting step of the flow, `ticket-to-pr` calling its five steps, and every skill as Claude Code only.

## 0.1.0

First release.

- Nine skills: plan-enrich, verify-before-pr, audit-review-code, generate-plan-from-ticket, pr-reply, review-pr-blibli-mobile-ios, check-slot-bliblimobileios, low-hanging-fruit and graphify.
- Two hooks: `ticket-flow-gate.py` and `ticket-slots.py`.
- The ticket-flow rules as a block the installer writes into `CLAUDE.md`, with a configurable branch prefix.
- `install.py` with install, uninstall, doctor and dry-run, for Claude Code and Codex (experimental).
- Dependency graph, ticket-flow walkthrough and troubleshooting guide.

Changed from the author's private setup:

- The shared simulator test account moved out of `verify-before-pr` into `~/.claude/adit-workflow/uatb-account.json`.
- `low-hanging-fruit` uses `currentUser()` instead of a fixed Jira account ID.
