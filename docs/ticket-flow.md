# The ticket flow

This page follows one ticket from start to draft PR. The flow is in review as [agent-plugins#595](https://github.com/gdncomm/agent-plugins/pull/595). The rules live in the entry skill `ticket-to-pr`, not in your `CLAUDE.md`, so nothing needs to be written into your global files.

The earlier installer version of this flow called `jira-implement`, `jira-plan` and `jira-develop`, which were removed from `mobileapps-ios`. It was removed from this repo in 0.2.0.

## Who does what

```mermaid
sequenceDiagram
    actor You
    participant Claude
    participant Jira
    participant Slot as Worktree
    participant Gate as Gate hook
    participant GH as GitHub

    You->>Claude: /ticket-to-pr IOS-123
    Claude->>You: which repo? which version?
    You-->>Claude: confirm both
    Claude->>Claude: preflight, Jira key, repo profile, base branch
    Claude->>Jira: read ticket (a Bug moves to Initial Review)
    Claude->>Claude: plan mode, brainstorm
    Claude->>Claude: plan-from-ticket drafts the plan, enrich-plan enriches it
    Claude->>You: plan approval
    You-->>Claude: approve
    Claude->>Jira: move to In Development, or In Progress for a Bug
    Claude->>Slot: acquire slot or worktree, branch prefix/type/KEY
    Claude->>Gate: mark-active
    Claude->>Slot: implementation sub-agent writes the change from the approved plan
    Claude->>Claude: audit-changes (4 loops), up to 2 fix rounds
    Claude->>Slot: packages re-checked after any sync with base
    Claude->>Claude: verify-ticket in a sub-agent
    Claude->>Gate: mark-verified
    Claude->>GH: commit, push, open draft PR
    Claude->>Jira: evidence comment
    Claude->>Slot: release
    Claude->>GH: pr-watch polls in the background
    GH-->>Claude: comments, CI failure, conflicts, merged
    Claude->>Jira: wrap-up after merge
```

## Stages

### 1. Preflight, repo and ticket

Claude runs a quiet preflight first. It prints nothing when the machine is ready, and prints a blocker when a tool the skill needs is missing. Tool results are cached for 24 hours, so you never have to run `flow-doctor` first. A missing required plugin (`mobileapps-foundation`) points to `setup`, which installs it after a yes. The flow itself never installs anything.

The first thing it does, before anything else runs, is ask which repo you are working on. The recommended answer is the one you pass with `--repo`, else the checkout you are in, else your saved default, else `gdncomm/BlibliIOSApp`, and it asks even when you passed `--repo`. It then settles three more things. The Jira key is the first `[A-Z]+-\d+` in the argument, and if it is missing or ambiguous Claude asks for the ticket URL. The repo profile, app or package, is detected from the files and confirmed with you once if it is not recognised. The base branch comes from a second question, which version the ticket is for. Claude reads the ticket's Fix Version, maps `X.Y.Z` to `release/vX.Y.Z`, and recommends that branch when it exists on `origin`, else the `--base` you passed, else the repo's default branch. A branch that does not exist is refused.

It also detects whether it runs in the desktop app or in the terminal. The terminal has no simulator tool, so click tests become a manual run there.

### 2. Plan mode

Claude enters plan mode and does read-only work. It reads the ticket and, in the desktop app, renames the session to `<KEY> – <ticket summary>` (for example `IOS-47206 – Fix cart badge count`), so several runs are easy to tell apart. In the terminal there is no rename tool and this is skipped. It then compares two or three approaches and picks one. `plan-from-ticket` then explores the code with a subagent, asks only about gaps that block the plan, and writes the draft: decisions and assumptions, a helicopter view, before and after, steps, risks and leftovers. It never implements. `enrich-plan` then adds the rest: DoD traceability, test cases, click test cases, design and copy references, and a reviewer pass. App repos always get click test cases, each with the screenshots that prove the change. App repos are also asked whether the ticket has analytics trackers. If it does, the developer gives the TRMS URLs, `enrich-plan` reads each tracker, checks the code for an existing tracker file, and adds a Trackers table that says per tracker whether to add to an existing file or create a new one. Changed logic gets unit tests, or one row saying why none is possible. The only write allowed here is the Jira move to Initial Review for a Bug.

The planned stops are four one-click confirmations: the repo, the version, one card for the model and effort (planning and implementation, "keep current" by default) and the plan approval. In an app repo, plan mode also asks whether the ticket has trackers, before the approval. When the plan's `Est. lines` add up to more than the size cap (`sizeCap`, 500 by default, tests and generated files excluded), one more card asks: one PR, several sequential PRs in this ticket, one Jira subtask per PR, or other. A split adds a `## Parts` table to the plan; subtasks are created after the approval, assigned to you with the parent's fields, and the run continues on the subtask you pick first. The parent ticket is never moved. After you approve, the desktop app switches the session to auto mode. In the terminal you press Shift+Tab.

### 3. Ticket status

The first thing after approval is moving the ticket to its in-work status. The status depends on the issue type. In the IOS workflow a Story, Task or Sub-task has `In Development`, and a Bug has `In Progress` and no `In Development`. Claude reads the available transitions, picks the one that leads to `In Development`, else `In Progress`, and prints one line saying it moved the ticket or why it did not. A move that is not possible does not stop the run.

### 4. Worktree and branch

For an app repo Claude takes a slot with `ticket_slots.py acquire`. `BlibliIOSApp` has four slots and other app repos have one. The helper creates the branch `<prefix>/<type>/<KEY>`, where the type comes from the Jira issue type (`bugfix`, `techdebt`, `chores`, `improvement`, `story` and so on) and the prefix is your saved branch prefix. It also writes the DerivedData setting, downloads Swift packages only when the package list changed, and finds or creates the slot's simulator.

The slots are named `slot-a` to `slot-d` and live on after release, with their DerivedData, packages and simulator, so the next ticket starts warm and builds incrementally. The README section [Slots, warm start and incremental builds](../README.md#slots-warm-start-and-incremental-builds) has the full lifecycle. The Swift packages are downloaded for you when they changed, retried once, and never asked about. See [Swift packages, sub-agents and plugin prerequisites](../README.md#swift-packages-sub-agents-and-plugin-prerequisites).

A package repo gets one plain worktree per ticket, with no simulator. If every slot is busy or dirty, Claude stops and asks you. For a dirty slot it shows the branch, the ticket and the changed files, and you pick stash, commit, commit and push, clear or something else. For a locked slot it offers to release the oldest one. See the [slot cleanup flow](slot-cleanup-flow.html).

`enrich-plan` then saves the approved plan and turns the gate on for this ticket. In an app repo, Claude then runs the unit tests of the modules the plan names, on the unchanged code, and saves their coverage and test results as the baseline for `verify-ticket`. If that run fails, the ticket has no baseline and the run goes on.

### 5. Implement and audit

A sub-agent implements from the one approved plan, so the edits stay out of the main session's context. It never commits, pushes or asks, and the main session checks its report with `git status` and `git diff --stat`. Swift edits go through `swift-codegen`, SwiftUI through `swiftui-code-gen`, new API calls through `add-api`, tests through `tdd`, and the trackers in the plan through `ios-analytics-tracker`, answered from the plan's Trackers table. `audit-changes` then runs an audit loop, a review loop, a `/code-review` loop and a `/security-review:security-review` loop, fixes the must-fix and should-fix findings, and lists the nice-to-haves it left alone. The security loop runs last. When it finds no High or Critical issue it records that for the exact changed files with `ticket_gate.py record-review`. `verify-ticket` cannot mark the ticket verified without that record, so a High or Critical finding, a failed security review, or any edit after it blocks commit, push and PR until the loops run again.

### 6. Verify

`verify-ticket` runs in a sub-agent that returns only the result table and the evidence paths. It re-checks the Swift packages before the first build and runs the checks that fit the repo profile. Where it would ask you something, it returns a `BLOCKER:` line and the main session asks.

- An app repo gets lint that reports only the violations the change added, build, the unit suites named in the plan, the unit tests of every module the diff touches (no test that passed before may fail, and a module's coverage may not fall more than 0.1 points below the baseline taken before the code was written), the UI tests named in the plan, click tests in the slot's simulator, a design comparison and a wording check against the copy sheet. The design comparison is advisory and cannot fail the gate alone.
- A package repo gets a build and test on the package scheme, then lint.
- The test target must compile. A target that does not compile is a failed check, never a skipped one. After two fix rounds the gate waits for your written override reason, and the PR carries the label `tests-unverified` and the reason.
- Before any credential is typed, Claude reads the environment name from the app screen, says it, and keeps the screenshot. If it is not `uatb` it switches it. If it cannot switch or find the indicator, it asks you once.
- If nothing can be built, it runs the checks that need no build and waits for your written override reason. The PR then carries the label `build-unverified`.

When every check passes it marks the ticket verified. Two failed fix rounds on lint, build or tests count as a blocker.

Then, while the slot is still held, `diff_size.py` counts the real diff. Above the cap the same size card is asked again (for a part or a subtask it covers only that part). The files kept in this PR stay; the rest is saved as patches under `~/.claude/ios-ticket-flow/parts/` and applied when its part starts. Picking subtasks here moves the code already written to the first subtask with `ticket_slots.py rekey` (branch, slot claim, evidence and baseline), and the reduced change is audited and verified again.

### 7. SDK test in the app (optional)

For an SDK or library repo, Claude asks whether to test the change inside the latest `develop` of `BlibliIOSApp`. If you say yes, it injects your worktree into a warm app slot on a throwaway `inject/*` branch and builds the app scheme. If you say no, it prints the steps for you to follow. It only reports compile errors and never fixes app code.

### 8. Draft PR and release

`create-pr` opens the PR as a draft. Claude then posts the PR link, the result table and the evidence as a Jira comment. The evidence is every screenshot that shows the change (the screen opened, the changed UI, each state the plan names) plus the screen recording, with no fixed cap. Login screens, duplicates and unrelated screens are left out. Claude then clears the gate and releases the slot. It never marks the PR ready and never merges. With `--doc` it first runs `publish-doc`, which shows a draft Confluence page (context, plan and test cases) and publishes it only after you say yes.

### 9. Watching the PR

After the release, `ticket-to-pr` starts `pr-watch` in the background. A shell script polls GitHub with `gh` and `jq` and spends no model tokens while it waits. It stops and wakes the session on the first of: merged, closed, merge conflicts, a failed check, unresolved review threads, a new PR comment, changes requested, approval, or the PR marked ready. Review threads go to `reply-pr-comments`, which works in a ticket slot: the one that last held the PR branch, so the build is warm. It releases the slot only when it claimed it, and stops on a slot another run holds or one with leftover edits. Top-level comments and review summaries are shown to you instead. A failed check caused by the change is fixed, at most two rounds, and a flaky one is re-run once. Conflicts are synced with `origin/<base>`, and real conflicts stop and ask you. The watcher gives up after eight hours (you choose 2 hours, 8 hours or until merged when you start it yourself) and can be started again with `/pr-watch <PR>`. Started by hand it also takes several PRs or a PR list URL, and only watches PRs you authored.

### 10. After the merge

`wrap-up` runs when the watcher reports a merge. It checks the PR is really merged, then moves the ticket to Code Review for a Bug or Dev Testing for any other type, clears the gate, releases the slot if it is still held and clears leftover changes in it after saving a patch, and archives the saved plan. For a part that is not the last, it keeps the ticket status and the plan, marks the part merged and names the next one (`/ticket-to-pr <KEY>`), or starts it in the same session when you chose automatic. For a subtask, it moves the subtask and marks its row merged in the parent's plan.

## What stops the run

Claude stops and asks you when any of these happen:

- every slot is busy or dirty and you do not choose what to do with one
- the simulator login fails, or the app crashes twice in a row
- lint, build or tests still fail after two fix rounds, or no build is possible and there is no override reason yet
- the Swift packages still fail to download after the automatic retry
- the ticket has no usable DoD, or the design or copy sheet it depends on is missing
- the ticket and the code disagree in a way that changes scope
- a required root-cause note for a bug fix is missing
- a tool or service fails: `gh`, Jira, an MCP server, a rejected push
- a secrets file is staged
- the gate hook denies a call and running the missing step does not fix it

Things that are recorded and do not stop the run: a test state that needs a manual run, "no UI test covers this", a difference between design and copy sheet (the sheet wins), a Jira move that is not possible, a module with no baseline (the baseline run failed, or the diff reached a module the plan did not name), a test that failed before the change too, a test that failed once and passed on a re-run (listed as flaky), and a scope change after the plan was enriched.

## What the gate hook allows

While a ticket is armed the hook watches `Bash` and the GitHub PR tools.

| Action | Before verified | After verified |
|---|---|---|
| `git commit`, `git push`, `gh pr create` | denied | allowed |
| `git commit` with files changed since verification | denied | denied |
| PR create through the GitHub tool | denied | allowed as draft only |
| PR merge | denied | denied |
| `gh pr create` without `--draft`, or with `--draft=false` | denied | denied |
| `gh pr ready`, or the GraphQL `markPullRequestReadyForReview`, except `gh pr ready --undo` | denied | denied |
| `git stash`, `reset`, `cherry-pick` | denied | denied |
| `git merge` or `rebase` of `origin/...`, or `--continue` and `--abort` | allowed | allowed |
| any other `git merge` or `rebase` | denied | denied |
| any push or PR from a branch named `inject/*` | denied | denied |

The hook only acts on a branch whose name contains an armed ticket key, and an armed ticket expires after seven days. On any other branch it does nothing, and if it hits an unexpected error it allows the call.

## Quality checks and public practice

The lint, regression and coverage checks follow common iOS practice. Lint reports only violations the change added, the same idea as a SwiftLint baseline. SwiftLint's own `--baseline` is not used because it keys on absolute paths, so `lint_new.py` compares the violations of the old and new file content instead. Coverage is checked on the lines the change added (at least 90%) and on each touched module against a baseline.

No public skill was installed. Several public collections cover SwiftLint and Swift Testing, but none that we found enforces a coverage gate, and a third-party skill is code we would have to review before every update. They are read for ideas only.

## Known gaps from the first real run

The first real run was ticket IOS-44407, which ended in [BlibliIOSApp#3512](https://github.com/gdncomm/BlibliIOSApp/pull/3512). It produced the right branch, title, labels and a Jira comment, and it showed these gaps.

- The gate allowed `gh pr ready` once verified, and `gh pr create` did not require `--draft`. The PR was marked ready 35 minutes after it was created, and it is not known whether a person or the agent did it. Fixed in the review: the gate now requires `--draft`, denies `--draft=false` and denies marking ready, including through GraphQL.
- The unit tests could not run because the test target does not compile on `develop`. The flow carried on instead of asking for an override reason. Fixed in the review: a test target that does not compile now needs an override reason and the `tests-unverified` label.
- The `uatb` environment was not confirmed before the click tests. Fixed in the review: the environment is read from the screen and confirmed first. No screenshots or recording were attached to the Jira comment although two click tests ran, and that one is still open.
- The PR says the simulator build was unsigned and was ad-hoc signed afterwards. The skill says to use normal signing.
