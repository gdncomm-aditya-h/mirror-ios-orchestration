---
name: testforge-verify
description: testforge-verify - Verifies a ticket's change on the running app with TestForge, with no TestForge Mac app open. Builds the test cases from the Jira ticket and the tech docs it links (the saved plan), replays the recorded cases that already cover them, has TestForge author and record the cases that nobody recorded yet (new feature, bug, API check, tracker), runs them on the slot's simulator, and loops fix and re-run until each case passes or a real app defect is found. Reports PASS/FAIL per case with proof paths and the new macro files. Needs no simulator MCP tool, so it also works in the CLI. Returns `unavailable` when TestForge is not installed or cannot run, so the caller falls back to the simulator tool. Use from verify-ticket section 4a, or when the user says "verify the fix", "validate my change", "run it on the simulator", or runs /testforge-verify.
argument-hint: [TICKET-KEY] [--udid <simulator-udid>]
---

# testforge-verify

Input: `$ARGUMENTS`. The ticket key defaults to the one in the current branch name (`[A-Z]+-\d+`); none found and none given: ask for it. `--udid` is the ticket slot's simulator. Without it, when the current branch carries a ticket key, first run `python3 <scripts>/ticket_slots.py --repo <owner>/<repo> simulator <KEY>`: when it prints a `worktree` equal to the current one, use its `simulator.udid` and acquire and release nothing. Otherwise (exit 4, or another worktree) get a slot for the branch with `reply-pr-comments`' "Slot for a PR branch" steps and use its `simulator.udid` (release it at the end only when `claimed` was true). With no ticket key in the branch, TestForge's own QA simulator is used. Run in the ticket's worktree, changes uncommitted or committed on the ticket branch. TestForge is a separate tool (`gdncomm/blibli-testforge`, installed with its `INSTALLATION.md`). Everything below goes through its CLI, which needs only Node: the Mac app is never required and never opened.

The cases come from the saved plan (`enrich-plan`): `~/.claude/ios-ticket-flow/plans/<KEY>-testcases.md` (a Markdown table TestForge loads) and `<KEY>-techdoc.md` (endpoints, config keys, tracker contracts read from the ticket and the pages it links). Both are made by `enrich-plan` from the ticket, its comments, linked issues, attachments and the Confluence pages found recursively. A missing file: run `enrich-plan <KEY>` first.

Rules: report real results only. TestForge may add new macro files to the ticket worktree by running a case (section 8); never hand-write or edit a macro file, and never touch a macro that already exists. Never commit. A build and the authoring run only after the engineer's yes (section 7). Never stop or restart a TestForge server this skill did not start. Never start, end or reopen a Test Batch that is not yours. Say "mock", never "fake". Never use a credential except the shared `uatb` account, and only in a build pointed at `uatb`. A result is exactly one of `pass`, `fail`, `unavailable: <reason>`, `needs manual run: <reason>` or `no case covers <files>`; never turn `unavailable` into a pass, and never call a case `pass` for a run that did not assert its expected result. Progress lines go to stderr, stdout is one JSON answer: read stdout. When run in a sub-agent it cannot ask: return `BLOCKER: <question or failure>, <error line>, <recommended answer>` and stop; the caller asks and sends the answer back.

## 0. Locate TestForge
`APP` = the app folder inside the worktree (`python3 <scripts>/repo_profile.py detect` gives `appDir`; the folder holding the `.xcworkspace`). Run every command from `APP`.
`TF` = `$TEST_FORGE_DIR`, else `<repo root of APP>/../TestForge` (where INSTALLATION.md puts it), else `~/Projects/Live/TestForge`, else `~/Projects/Tools/blibli-testforge`. `test-forge` below means `node "$TF/server/scripts/test-forge.mjs"`. An older TestForge whose usage line lacks `serve`, or `load` and `run`: `unavailable: update TestForge (update-app.command)`.
No `server/scripts/test-forge.mjs` found: offer the install, once. Return `BLOCKER: TestForge is not installed. Install it now? It clones gdncomm/blibli-testforge to <repo root of APP>/../TestForge, runs its setup.sh (npm install, builds the Mac app, several minutes), and needs Xcode 26.3 (17C529), macOS 15.6 or later and 40 GB free. recommended: yes`.
- No: `unavailable: install declined`.
- Yes: read the guide with `gh api repos/gdncomm/blibli-testforge/contents/INSTALLATION.md -H "Accept: application/vnd.github.raw"` and follow its phases 0 to 3 only, under its ground rules. Skip phases 4 to 7: the CLI needs no plugin, no app launch and no permission. Ask once per missing tool before installing it. Never run `sudo`: return `BLOCKER: run ! <command>, then say done. recommended: run it` and wait. Xcode cannot be installed from the command line: return `BLOCKER: install Xcode 26.3 (17C529) from developer.apple.com/download/all, then say done. recommended: install it`. A refused clone (no access to gdncomm): `unavailable: no access to gdncomm/blibli-testforge, ask the TestForge team`. Any other failure after one retry: `unavailable: install failed: <first error line>`.
- Check that `server/scripts/test-forge.mjs` now exists, then continue with section 1. Never turn a failed install into a pass.

## 1. Server
`test-forge serve --project <APP>`. It starts the server (up to 90 s) or reports one is already answering. Remember `started`. Failure: `unavailable: <its error>`.
When `started` is false, a server of the engineer's is running and may point at another app clone. Its diff is not trustworthy for this worktree, and a macro it learns would land in that other clone. Replay only cases that already have a recording (section 3), and for a case that needs authoring return `BLOCKER: a TestForge server for another app clone is running; stop it or point it at this worktree so new macros land here. recommended: stop it and re-run`.

## 2. Load the cases
`test-forge load ~/.claude/ios-ticket-flow/plans/<KEY>-testcases.md`. It prints each case id and scenario. Then `test-forge cases`: `recorded` tells which cases already have a macro.

## 3. Sort the cases (before any simulator work or build)
Cheap and decisive: nothing below this section runs when there is nothing to run.
- **Replay set**: cases whose `recorded` is true, plus the cases `test-forge verify` picks for the changed files (server started by this skill: `--range <first>^..<last>` from `git log --oneline --grep <KEY>`, or plain `verify` before the first commit; always `--base <the ticket's PR base>`, never the default `develop` for another base). Add every plan 5.3 `Macro id` that names an existing case.
- **Author set**: the 5.3 rows with `Macro id` `new`, and every case that is not recorded. All types go here: `ui`, `bug`, `regression`, `api` (the case's API column is judged on the NetworkLens trace) and `tracker` (the event and its parameters are validated on the same trace).
- More than 10 cases in total: return `BLOCKER: run <n> cases? recommended: yes`.
- Both sets empty: return `no case covers <uncoveredFiles>` and go straight to section 11. Do not touch the simulator, proof folder, Test Batch, prepare or build.

## 4. Simulator
- UDID given (slot simulator): boot it first when `xcrun simctl list devices` shows it as `Shutdown`: `xcrun simctl boot <udid>`, then `xcrun simctl bootstatus <udid> -b` (waits until it is ready). A boot that fails: `unavailable: <its error>`. Then `test-forge device` shows the current choice. A different one and a run or batch is in progress (`status` says so): `unavailable: TestForge is busy on another simulator`. Otherwise `test-forge device <udid>`; remember the previous UDID to restore it in section 11.
- No UDID: `test-forge sim`. No QA clone yet: `test-forge sim create`. Not booted: `test-forge sim boot`.
Failure of `sim`: `unavailable: <its error>`.

## 5. Proof folder and Test Batch
`test-forge proof-root`. Null: `mkdir -p ~/.claude/ios-ticket-flow/evidence/<KEY>/testforge` then `test-forge proof-root <that folder>`. Then `test-forge batch`: a batch is active (the engineer's): use it and never end it. None: `test-forge batch start "<KEY>"` and end it in section 11.

## 6. Prepare the code
`test-forge prepare --repo <worktree>`. It snapshots the worktree with its uncommitted changes as the QA copy. Keep `snapshotId`. Failure (for example a running test holds the copy): `unavailable: <its error>`.

## 7. Build and authoring, with one yes
`test-forge status`. A build is needed when `needsAttention` has a build row (the QA build does not match the snapshot). Authoring is needed when the author set is not empty. Neither: skip to section 9. Ask once, for both, in one question: return `BLOCKER: build the QA copy of <KEY> (snapshot <snapshotId>, scheme BlibliMobile-iOS-PerfTest, several minutes) and have TestForge author <n> new cases with Claude (uses Claude usage, runs on the QA simulator): <ids>. recommended: yes`. Yes: run `test-forge build --confirm` when a build is needed. A no to the build: `unavailable: build declined`. A no to authoring only: treat the author set as `needs manual run: authoring declined` and carry on with the replay set. A failed build: return its first error line as `fail: build` (a real result; the fix loop of `verify-ticket` applies).
Authoring runs `claude -p` inside TestForge, which cannot answer permission prompts. Before section 8 check `test-forge pending` after the first case starts. A pending approval: return `BLOCKER: TestForge asks to approve <tool>. recommended: allow it for this run` with the request, and on a yes `test-forge approve <session> <request>`. Never approve anything on your own.

## 8. Author the cases that have no recording
One case at a time, in plan order (a login or navigation case first, the cases that depend on it after). For each case in the author set:
1. `test-forge run <id> --tech-doc ~/.claude/ios-ticket-flow/plans/<KEY>-techdoc.md`. TestForge drives the app live, reads the case row and the tech doc, arms the NetworkLens mocks the case needs, checks the API and tracker expectations on the trace, and judges the expected result. Its verdict is `PASS`, `FAIL` or blocked.
2. `PASS`: the server learns a macro for the case in the background. Poll `test-forge case <id>` every 10 s, up to 5 minutes, until `recorded` is true. Then `test-forge replay <id>`, `test-forge wait`, `test-forge result latest`: the case counts as `pass` only when the replay of the new macro also passes. A replay that fails after a live pass means the recording is not stable: one more `run`, then `needs manual run: recording not stable`.
3. `FAIL`: read `test-forge result latest` and `test-forge report latest`, keep the decisive line. Decide whose fault it is, from the report's own adjudication and the plan:
   - the **case or its source is wrong** (a step names a control that does not exist, the expected text contradicts the DoD or the tech doc, a precondition is not reachable): correct that row in `<KEY>-testcases.md`, `test-forge load` it again, run the case again. Record each correction and its reason in the plan under **Assumptions**.
   - the **app is wrong** (the DoD behavior is not met): this is a real `fail`. Return it to the caller with the reason and proof so the code can be fixed (`verify-ticket`'s fix loop), then re-run `prepare`, the build only after a yes, and this section for the failed cases only.
   - cannot tell: `needs manual run: <why>`, never a pass.
4. Two rounds per case at most. After the second failed round the case is `fail` with the last report line.
A case that cannot be reached (server state, rare flag, too little data): return `unavailable: <reason>` and the state it needs. TestForge does not mock; `verify-ticket` mocks it per its "Mocks" rules, and only when that cannot be done is the case `needs manual run: <reason>`.

## 9. Replay
One thing on the simulator at a time. `test-forge replay <id> <id>…` for the replay set, then `test-forge wait`, then `test-forge result latest`. A case that fails to start is `unavailable: <reason>`, not a fail. For each failed case: `test-forge report latest`, keep the shortest decisive line and the screenshot path. A replay failure on an old macro is a regression until proven otherwise; do not edit the macro.

## 10. New macro files
`git -C <worktree> status --porcelain` and list every new or changed file under a `macros/` folder or `TestForgeMacros/`. New macros belong to this ticket and go into its PR; a changed existing macro is not expected: list it and say so.

## 11. Return
Restore the previous test device (section 4). End the batch only if this skill started it (`test-forge batch end`). Leave a server this skill started running (the next ticket reuses it). Return at most 30 lines:
- verdict first: `PASS 7/7`, or `FAIL 1/7 - <case id>: <reason>`, or `unavailable: <reason>`, or `no case covers <files>`;
- one line per case: `<id> | <type> | pass/fail/needs manual run | replayed or authored | <proof path>`;
- the new macro files (section 10), `uncoveredFiles` and every `needs manual run`;
- the proof folder, so the caller copies screenshots into `~/.claude/ios-ticket-flow/evidence/<KEY>/`.
A `fail` that is an app defect is for the caller to fix, within the 2-round limit of `verify-ticket`; the caller re-runs this skill for the failed cases only.
