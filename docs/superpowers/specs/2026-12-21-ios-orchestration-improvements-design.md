# mobileapps-ios orchestration improvements (PR 758)

Date: 2026-12-21. Target: `plugins/mobileapps/ios`, shipped inside gdncomm/agent-plugins PR 758 (branch `ios-orchestration-improvements`, version 1.15.0, not released yet).

## 1. Why

- Skills outside `ticket-to-pr` build in worktrees that the slot system does not manage. `reply-pr-comments` and `pr-watch` use one plain `<pool>/pr-reply` worktree. It has no in-tree DerivedData, no Swift package marker and no simulator, so every build starts cold. `slot_health.py`, `clean` and `ticket-status` do not see it, so its cache goes stale and grows unseen. `testforge-verify` run on its own falls back to TestForge's QA simulator, not a warm slot.
- Big PRs are slow to review. Nothing in the flow measures the size of a change today.
- The prose the flow writes for people (Jira comments, PR replies, plans) reads as AI-written.

## 2. Goals, non-goals, anti-goals

Goals
1. Every skill that builds or runs a simulator for a ticket or a PR works in an a-h slot.
2. A change above 500 lines (tests and generated files excluded) makes the flow ask the engineer how to proceed, twice: from the plan's estimate and from the real diff before the PR.
3. The flow runs its people-facing prose through `humanizer` when it is installed, and doctor recommends installing it.

Non-goals
- antislop. It targets UI, user-facing copy and code comments. iOS UI and copy come from Figma and the copy sheet, and `swift-codegen` / `swift-review` already cover comments. Dropped.
- Moving the parent ticket when work is split into subtasks. The engineer handles the parent.
- A cap on the number of parts.
- Changing `create-pr` (mobileapps-foundation).

Anti-goals
- The size check blocks a ticket. It only asks; "leave as is" always works.
- A missing `humanizer` blocks or warns on every run. It is optional.
- A second worktree per PR, or any stash or discard of someone's uncommitted work.

## 3. Approaches considered

Shipping
- (A) Everything in PR 758. **Picked by the engineer.**
- (B) 758 unchanged plus three sequential PRs. Smaller reviews, but the engineer wants one PR.
- (C) 758 with one commit per item. Folded into A: each item below lands as its own commit so the PR can be read commit by commit.

Size measurement
- Script (`diff_size.py`, tested), following `changed_coverage.py` / `lint_new.py`. **Picked:** deterministic and testable.
- Instruction text that tells the agent to run `git diff --numstat` and filter. Rejected: the exclusion rules drift between runs.

Order of parts
- Stacked PRs, sequential PRs, independent slices. **Sequential picked by the engineer:** part n+1 branches from base after part n merges. No cap on the number of parts.

humanizer delivery
- Use if installed / copy its rules into the plugin / required. **"Use if installed" picked by the engineer,** with doctor recommending the install.

## 4. Design

### 4.1 Slots for reply-pr-comments, pr-watch and testforge-verify

One shared procedure, "slot for a PR branch", written once in `reply-pr-comments` and referenced by the other two:

1. Key = the ticket key in the PR's `headRefName` (`[A-Z]+-\d+`), else `PR-<number>`.
2. `ticket_slots.py --repo <repo> acquire <KEY> --branch <headRefName> --base <baseRefName> --type pr --prefix pr` from the main checkout.
   - A slot that already holds the key means a `ticket-to-pr` run (or a crashed one) still owns it. Reply, pr-watch and testforge never work in or release a slot they did not claim: stop, show `ticket_slots.py status`, and ask. **Script change:** `acquire` prints `claimed: true|false` so the caller knows whether it claimed the slot in this call.
   - **Script change:** when no slot holds the key, prefer a free slot that last held `<headRefName>` (the warm one the ticket used before section 8 released it), then any free slot. Today it takes the first free letter. `release` detaches HEAD, so `release` records `lastBranch` in the slot's state file and `acquire` matches on it.
   - `switch_branch` must check out the remote PR branch (`git fetch origin <headRefName>`, then the existing rule: never reset a local branch that has unpushed commits; stop and ask).
3. Exit 3 (pool full): show the table and ask which slot to release, as `ticket-to-pr` does. Exit 4 (dirty slot): stop and ask. Never stash or discard.
4. Build, test and drive the simulator with the slot's `simulator.udid`.
5. Release at the end of the run, only when `claimed` was true: `ticket_slots.py release <KEY>` (default `--dirty-action keep`). The warm worktree stays for next time.

Per skill
- `reply-pr-comments` section 1: replace the `pr-reply` steps with the procedure above. The one-run-at-a-time rule stays: a dirty slot means another run is in progress.
- `pr-watch` `ci_fail` and `dirty` rows: work in the slot from the procedure, not `pr-reply`.
- `testforge-verify`: when `--udid` is missing and the current branch carries a key, run the procedure and pass the slot's UDID. When there is no key (not a ticket branch), keep today's fallback to TestForge's QA simulator.
- `pr-reply` is retired. Existing `pr-reply` worktrees on engineers' machines: `clean` lists them once as their own category with their size, and removes them only when the engineer picks it.

### 4.2 Size boundary

Counting: new script `scripts/diff_size.py`
- `diff_size.py --base <ref>` prints JSON: `total`, `cap`, `over`, and per-file `added`, `deleted`, `excluded` (with the reason).
- Total = added + deleted from `git diff --numstat <base>...HEAD`, plus uncommitted changes in the worktree.
- Excluded: the profile's test targets and any `*Tests/` path, `project.pbxproj`, `*.xcassets/`, `Package.resolved`, snapshot images (`__Snapshots__/`, `.png`), and fixture JSON under test folders. Binary files count as 0.
- Counted: `Localizable` strings and mocks inside app targets.
- Cap: 500, read from `flowconfig.py` key `sizeCap` (default 500, settable with `flow-config`).

Check 1, at the plan (`ticket-to-pr` section 2, after `enrich-plan`, before `ExitPlanMode`)
- `plan-from-ticket --flow` adds an estimated line count to each implementation step in section 3 and a total (tests excluded).
- If the total is above the cap, one `AskUserQuestion` card:
  1. Leave as is (one PR)
  2. Several PRs in this ticket (sequential)
  3. Subtasks
  4. Other (free text)
- When option 2 is picked, the same card asks: next part starts automatically, or manually (Recommended).
- Options 2 and 3 add a "Parts" section to the plan: per part, the scope, files, estimated lines, its acceptance criteria and its status (`todo`, `in progress`, `pr open`, `merged`). The recommended order is given, and part 1 is the recommended start. The engineer may pick another first part.

Check 2, before the PR (`ticket-to-pr` section 5, after verify, before `create-pr`, while the slot is still held)
- Run `diff_size.py --base origin/<base>`. Over the cap: the same four options. When the plan already has parts, the check covers only the current part and offers to split that part further.
- Splitting code that already exists: the engineer picks which files stay in this part. The rest is saved as `~/.claude/ios-ticket-flow/parts/<KEY>/part-<n>.patch`, then removed from the worktree. The reduced change must pass `verify-ticket` again, because the gate only commits what was verified. The next part applies its patch on fresh base before implementing.

Option 2, several PRs in one ticket
- Branch per part: `<prefix>/<type>/<KEY>-part-<n>`. PR title ends with `(part n/N)`.
- `wrap-up` on a merged part that is not the last: skip the Jira move, keep the plan (do not archive), set the part to `merged`, release the slot.
  - Manual: end with "Part n+1 of N is next: run `/ticket-to-pr <KEY>`".
  - Automatic: run `ticket-to-pr <KEY>` in the same session.
- `ticket-to-pr <KEY>` with a saved plan that has parts: skip plan mode (already approved), take the next `todo` part, arm the gate for it, then run sections 3 to 8 on that slice.
- The last part's merge does the normal Jira move and plan archive.

Option 3, subtasks
- Created after plan approval (plan mode is read-only), in section 3 before the status move, with `createJiraIssue`: type `Sub-task`, parent = the ticket, assignee = the logged-in engineer. Labels, components, fix versions, priority and epic are copied from the parent. Sprint comes from the parent. Description = that part's slice of the plan.
- The engineer picks the first subtask (recommended one marked). This run continues on it: its key is used for the branch, slot, status move, PR and Jira evidence. Branch type follows the parent's issue type (a Bug parent gives `bugfix/`).
- When the subtasks are created, `ticket-to-pr` saves each subtask's slice under the subtask's own key (`plans/<SUBTASK>-<slug>.md`, `<SUBTASK>-testcases.md`, `<SUBTASK>-techdoc.md`). `verify-ticket`, `testforge-verify`, `enrich-plan` and `publish-doc` keep looking up files by the current key and need no change. The parent's plan keeps the Parts table, with each part linked to its subtask key.
- Each later subtask runs as `/ticket-to-pr <SUBTASK-KEY>`, finds its saved slice and skips planning.
- The parent ticket is never moved. `wrap-up` on a subtask sets that part to `merged` in the parent's plan, and archives the parent's plan once every part is `merged`.

Subtasks picked at check 2 (code already written under the parent key)
- Rule: every PR has its own subtask. The code kept for this PR moves to the first subtask; the parent gets no PR.
- Steps, in order:
  1. Create the subtasks as above. The engineer picks which files stay in this PR (it becomes the first subtask). The rest is saved as patches per subtask.
  2. **New script command:** `ticket_slots.py rekey <OLD> <NEW> --branch <new branch>`. It renames the branch in the slot (`git branch -m`), moves the slot's lock record to the new key, and moves `evidence/<OLD>/` and `baselines/<OLD>.json` to the new key. Nothing has been pushed yet, so no remote branch is renamed.
  3. `ticket_gate.py clear <OLD>`, then `mark-active <NEW>`. The reduced change is verified again under the new key anyway, so the `verified` marker is made fresh by `verify-ticket`.
  4. Save the subtask's slice of the plan under its key, move the subtask to its in-work status, then continue with check 2's re-verify and the PR under the new key.
- The parent ticket stays where it is (In Development); the engineer handles it.

Option 4, other: free text from the engineer, applied as the plan's direction for the run.

### 4.3 humanizer

- `doctor.py`: add an optional row to `PLUGINS`: `humanizer` from marketplace `humanizer`, source `blader/humanizer`, used for "Jira comments, PR replies, plans". Also count `~/.claude/skills/humanizer/SKILL.md` as installed, since it can be installed as a loose skill. `flow-doctor` lists it as "not installed" with the fix "run /setup". `setup` offers it with the other optional plugins.
- When installed, run it on people-facing prose before posting or saving:
  - `ticket-to-pr` Jira evidence comment
  - `reply-pr-comments` replies and pushback
  - `review-open-prs` inline comments
  - `plan-from-ticket` / `enrich-plan` plan text
  - `publish-doc` page
  - the subtask descriptions from 4.2
- Never on code, commit messages, PR bodies (written by `create-pr` in mobileapps-foundation), or terminal reports.
- Not installed: skip silently. Doctor is where it is recommended.

## 5. Files touched

- Scripts: `ticket_slots.py` (warm-branch slot preference, `claimed` flag, `lastBranch`, PR-branch checkout, `rekey`), new `diff_size.py`, `flowconfig.py` (`sizeCap`), `doctor.py` (humanizer row and skill-dir check), `clean.py` (old `pr-reply` category).
- Tests in `scripts/tests`: `test_slots.py` (warm-branch preference, `claimed` flag, `rekey` moves branch, lock, evidence and baseline; keeps uncommitted changes; refuses a branch that already exists on origin), new `test_diff_size.py` (exclusions, uncommitted changes, binaries), `test_doctor.py` (humanizer row, loose skill counts as installed), `test_clean.py` (`pr-reply` category), `test_skill_text.py` (no `pr-reply` left in skills, card options present).
- Skills: `ticket-to-pr`, `plan-from-ticket`, `enrich-plan`, `wrap-up`, `reply-pr-comments`, `pr-watch`, `testforge-verify`, `review-open-prs`, `publish-doc`, `flow-config`, `flow-doctor`, `setup`, `clean`, `ticket-status`. README table where behavior changes.
- Version stays 1.15.0 (not released yet). The PR body is updated with the new items.

## 6. Left to the builder

- Exact wording of the cards and messages.
- How `switch_branch` fetches a remote PR branch, within the rules in 4.1.
- Where in each skill the humanizer step sits, within the list in 4.3.

## 7. Calls made without the engineer (check these)

1. The cap lives in `flow-config` as `sizeCap` (default 500), not hard-coded.
2. The exclusion list in 4.2.
3. A split at check 2 saves the rest as a patch, and the reduced part is verified again.
4. Reply and pr-watch release their slot at the end of each run.
5. Old `pr-reply` worktrees are removed only through `clean`, by the engineer's pick.
6. PR bodies are not humanized, because `create-pr` lives in another plugin.
7. Version stays 1.15.0.
8. The local worktree holds an unpushed merge of master (51 commits ahead of the PR branch). Nothing is pushed without the engineer's go-ahead.
9. Reply, pr-watch and testforge refuse a slot that another run holds, and release only a slot they claimed (`claimed` flag from `acquire`).
10. The warm slot is found through a `lastBranch` record written by `release`.
11. Subtasks get their own copies of their slice of the plan, saved under their own keys. The parent's plan is archived once every part has merged.
