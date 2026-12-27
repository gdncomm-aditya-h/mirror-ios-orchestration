---
name: verify-ticket
description: verify-ticket - Gate between implementation and PR for a ticket on any iOS repo. App repos get lint (new violations only), build, unit and UI tests, a check of any red test against the untouched base, 90% coverage of the changed lines, simulator click tests, design and wording checks. Package repos get build and test on the package scheme. Reports real results, then arms the verified marker when every check passes. Does not open the PR or touch Jira. Use from ticket-to-pr, or when the user runs /verify-ticket, or says "verify the fix", "verify this ticket", "validate my change" or "check the fix on the simulator".
argument-hint: [TICKET-KEY]
---

# verify-ticket

Input: `$ARGUMENTS` (ticket key). No key given: take the one in the current branch name (`[A-Z]+-\d+`, from `git branch --show-current`); none there either: ask for it. Run in the ticket's worktree with the changes uncommitted. Scripts are in `<skill_dir>/../../scripts/` (`<skill_dir>` is the base directory shown when this skill loads). Needs the saved plan `~/.claude/ios-ticket-flow/plans/<KEY>-*.md` (from `enrich-plan`); if it is missing, run that skill first.

Rules: report real results only. Never mark something passed that did not run. Show the shortest decisive error line for failures. Enter no credential except the shared `uatb` test account in "Login". Ask only for a blocker, in one message with the failure, the error line and the recommended fix. When this skill runs in a sub-agent (as `ticket-to-pr` does), it cannot ask: return `BLOCKER: <failure>, <error line>, <recommended fix>` (or the override question with the recommended answer) and stop; the caller asks and sends the answer back. This skill returns a result table and arms the gate. It never creates a PR and never posts to Jira.

## 0. Preflight
Run `python3 <scripts>/doctor.py --preflight --need git,xcode`. Silent means ready (tool results are cached for 24 hours). A `BLOCKER:` line means this skill cannot run: show it with its fix and stop. `WARN:` lines: mention once and continue.

## 1. Setup
1. Confirm the branch contains `<KEY>` and `git status` shows the changes.
2. Profile: `python3 <scripts>/repo_profile.py detect`. It decides the ladder below.
3. Commands: reuse the "How we test it" block of the plan if present. Otherwise choose without asking and save the choice into the plan file:
   - app: workspace and scheme from the profile; scheme = the one in the project's shared schemes whose TestAction lists the profile's `unitTarget` (`grep -l`); if several, prefer the one ending in `-test`; ask only if none matches. Simulator = the slot's `simulator.udid`, passed as `-destination 'platform=iOS Simulator,id=<udid>'`.
   - package: `xcodebuild -scheme <profile.scheme> -destination 'generic/platform=iOS Simulator'` for build, and `test` with a concrete simulator destination for tests.
4. Swift packages (app repos with a slot): run `python3 <scripts>/ticket_slots.py packages <KEY>` before the first build. It downloads only when the package files changed since the last check (for example after a merge from base), retries once, and asks nothing. Exit 4 is a blocker: show its last lines.
5. Builds are slow: run `xcodebuild` in the background (`run_in_background`) and write the log to a file. Do not poll; read the log when notified.

## 2. Static and build checks
1. SwiftLint on the changed and new Swift files, new violations only: `python3 <scripts>/lint_new.py --base origin/<base> --swiftlint <profile swiftlint> --config <the repo's .swiftlint.yml, the app folder first>`, with `<base>` as in section 3 item 4. Violations that were already in a changed file are not reported. A relative `--swiftlint` path is taken from the folder you run it in, else from the config's folder (the app folder). Exit 0 is a pass, exit 1 lists the new violations (a fail), exit 2 is an error: show its line. No config means skip and record `not run: no swiftlint config`.
2. Build: `xcodebuild build-for-testing` (app) or `build` (package).
Fail: fix with the team codegen skills (`swift-codegen`, `swiftui-code-gen`), re-run. After 2 failed fix rounds, ask (blocker).
**The test target must compile.** `build-for-testing` failing, or unit tests that cannot compile or launch, is a `fail`, never `not run` and never a reason to carry on to the click tests. After the 2 fix rounds the only way forward is a written override reason from the engineer (`AskUserQuestion`, same as section 5). Record `tests-unverified: <reason>` in the plan and the result table, list every test that did not run, and the draft PR gets the label `tests-unverified` and the reason in its body. The gate stays closed until they answer.

## 3. Tests
1. Unit tests. App repos: pick the suites with `python3 <scripts>/select_suites.py --base origin/<base>` (suites named after a changed file or mentioning a changed type). Run them once with `run-tests -d <this slot's udid>`, one `-o <suite>` for each of: the printed lines and the suites in plan 5.2. Never run a whole module folder or the whole test target. `no tests: <file>` lines go into the result table. Always pass `-d`: without it `run-tests` takes a booted iPhone, which can be another slot's simulator (it falls back to Rosetta and reports coverage). Package repos, and anything `run-tests` cannot select: `xcodebuild test-without-building ... -only-testing:<target>/<Suite>` yourself.
2. UI tests (app repos): only the XCUITest cases the plan names. No UI test covers the flow: record `no UI test covers this` (not a pass, not a blocker).
3. Every plan 5.2 row ends as pass, fail or not run. A red test is not fixed yet: item 5 first says whether the change broke it.
4. Coverage of the changed lines (app repos), at least 90%. It reads the result bundle of the `run-tests` run in item 1, `<app root>/build/test-coverage/result.xcresult` (the folder that holds the workspace). Run `python3 <scripts>/changed_coverage.py --xcresult <that bundle> --base origin/<base> --min 90`, where `<base>` is the base branch chosen for the ticket (in the plan; none there: `origin/develop`, and say so in the table). It counts only the production lines the change added, and skips test files and the files `run-tests -b` hides (views, routers, constants, DTOs, plain models). Changed files the bundle has no data for (another module, an extension target) are listed as a warning and not counted: report them in the table and run the tests of their module when they matter.
   - Exit 0 is a pass. When it prints `n/a`, record `n/a: no unit-testable changed lines`. `n/a` means the change has no testable line, not that nothing was measured.
   - Exit 1 is a fail: add tests for the uncovered lines it lists, re-run the tests and this check, same 2-round limit.
   - Exit 2 is a failed check, never a pass: show its error line (a bundle older than the changed files means re-run the tests first; `NOT MEASURED` means the bundle has no data for any changed file, so run the tests of their module and re-run this check). A unit run that went through plain `xcodebuild` has no bundle: record `not run: no coverage bundle`, which leaves the ticket not verified until `run-tests` re-runs those suites.
   - Keep the coverage block for the report: the script's `changed-line coverage: X% (covered/executable)` line, each file line that lists `uncovered:`, and any `WARNING no coverage data` line, verbatim. No script run: the `n/a` or `not run` line recorded above.
   - Package repos: record `n/a: package repo`.
5. Regression (app repos). The base is run only for red tests, after items 1 to 4.
   - No red test in the item 1 run: record `regression: pass`. Run nothing more.
   - Red tests: first re-run each alone with `xcodebuild test-without-building` plus `-only-testing:<id>`. One that passes is flaky: keep its id for `--flaky`. None left red: record `regression: pass (flaky: <ids>)`.
   - Still red: snapshot the run you have, `python3 <scripts>/module_gate.py snapshot --xcresult <the item 1 bundle> --suites <the suites item 1 ran, comma separated> --out ~/.claude/ios-ticket-flow/baselines/<KEY>-after.json`, and delete any old `baselines/<KEY>.json`.
   - Run the base: `python3 <scripts>/base_park.py park <KEY> --base origin/<base>`, then `run-tests -d <this slot's udid>` with one `-o <suite>` per red suite, then `module_gate.py snapshot` of those suites to `baselines/<KEY>.json`. Then always `python3 <scripts>/base_park.py restore <KEY>`, also when the base run failed. A `restore` error is a `BLOCKER:`: show its line, edit nothing.
   - Rebuild (`build-for-testing`) after the restore, or the simulator keeps the base build for the click tests.
   - `python3 <scripts>/module_gate.py compare --before ~/.claude/ios-ticket-flow/baselines/<KEY>.json --after ~/.claude/ios-ticket-flow/baselines/<KEY>-after.json --base origin/<base> --flaky <ids>`. No base snapshot (the base does not build, or the red suites are new there): every red test is yours.
   - Exit 0 is a pass: the tests it lists as `failed before the change too` are pre-existing. Do not fix them, name them in the report.
   - Exit 1 is a fail: fix only the new failures, re-run item 1, same 2-round limit. Exit 2 is a failed check, never a pass: show its error line.
   - Package repos: `n/a: package repo`.
   - A `~/.claude/ios-ticket-flow/parked/<KEY>.json` found when this skill starts means a run stopped mid-check: run `base_park.py restore <KEY>` before anything else.

## 4. Click tests, design, wording (app repos, `app` mode only)
An app repo plan with no section 5.3 is incomplete: run `enrich-plan <KEY>` first, so click tests are never skipped for lack of a plan.
### 4a. TestForge first (app repos, optional)
Run `testforge-verify <KEY> --udid <slot simulator udid>` first. It covers every plan 5.3 row of every type (`ui`, `bug`, `regression`, `api`, `tracker`): rows with a recording are replayed with no Claude tokens, rows without one (`Macro id` `new`) are authored by TestForge from the plan and the tech-doc extracts, run, and kept as new macros. It works in CLI mode too. It asks the engineer once (a `BLOCKER:` it returns) for the build and the authoring run. When TestForge is not installed it first offers to install it, the same way (a `BLOCKER:` it returns, with more for `sudo` or Xcode); pass the answer back like any other. Its result decides the rest of this step:
- `PASS` or `FAIL` for a case: that is the result of the plan 5.3 row naming that case (its `Macro id`, a case it authored for a `new` row, or the case `verify` picked for the changed files). `FAIL` of an app defect is a fail like any click failure: fix the code, re-run only the failed cases (the skill runs again for those), same 2-round limit. Copy its proof screenshots into `~/.claude/ios-ticket-flow/evidence/<KEY>/`. Rows it passed are not driven again by hand.
- The new macro files it lists belong to this ticket: they stay in the worktree uncommitted for the commit and PR (`ticket-to-pr` names them in the PR body). A changed existing macro is a finding to report, not something to commit silently.
- `unavailable: <reason>`, `no case covers ...` or `needs manual run: <reason>`: TestForge covered nothing for that row. Run it with the simulator tool below. Never record `pass` for a row TestForge did not run.
- Design and wording rows (5.4) and every plan 5.3 row without a case id still go through the simulator tool, because TestForge replays steps and does not compare against a Figma reference or the copy sheet.
- Put the line `testforge: <verdict or unavailable reason>` in the result table.

Needs `mcp__Claude_Code_iOS_Simulator__control` for every row still open after 4a. Without it (CLI), record those plan 5.3 and 5.4 cases as `needs manual run: no simulator tool in this client` and go to step 5.
Call `attach` first with the slot's `device`, then `launch` the built `.app`, then take a screenshot.
- Login screen shown: log in per "Login". A failure is a blocker.
- Cannot switch environment, flag or locale: blocker. App crashes: relaunch once and retry the case; crashes again: blocker with the crash line.

### Login
Shared team test account for the lower environment `uatb`, used only in a debug build pointed at `uatb`. Never use it for production and never type any other credential. The values live in `~/.claude/ios-ticket-flow/uatb-account.json` with the keys `email`, `password`, `otp`. Missing file or placeholder values: blocker, ask the engineer to fill it in. **Confirm the environment before any credential is typed:** take a screenshot of the app's environment indicator (debug menu, settings or the login screen's footer) and read the environment name from it. State it in one line (`environment: uatb (from <screen>)`) and keep that screenshot as evidence. It is not `uatb`: switch it, and re-read it. It cannot be switched, or the indicator cannot be found: ask the engineer once (`AskUserQuestion`: "Is this build pointed at uatb?"); anything but a yes is a blocker. Never infer `uatb` from the build configuration or from earlier runs. Type the email, then the password, then the OTP when asked, with `control` `tap` and `text`, with a screenshot after each step. Do this once per simulator: the session persists.

Screen recording: after login and before the first case, start `xcrun simctl io <udid> recordVideo --codec=h264 ~/.claude/ios-ticket-flow/evidence/<KEY>/click-tests.mp4` in the background. After the last case, stop it with SIGINT (`pkill -INT -f "simctl io <udid> recordVideo"`), then confirm the file exists and is not empty. If recording fails, record `no screen recording`.

For each plan 5.3 and 5.4 case:
1. Drive the steps. Take a screenshot at every point the plan's Evidence column names, and at least one that shows the screen opened and one that shows the changed element, saved as `~/.claude/ios-ticket-flow/evidence/<KEY>/<case-id>-<n>.png`. Do not skip a screenshot to keep the count low: the Jira comment attaches all that show the change.
2. **Design** is advisory. Read the reference image and the screenshot and compare layout, element order, icons, colors, spacing and copy position. Report match or mismatch per element. This is a visual comparison, not a pixel diff: say so, and do not claim exact spacing or font weight. A design mismatch alone does not fail the gate; a clear functional or wording failure does.
3. **Wording**: compare every on-screen string with the plan's wording table (sheet wins over design), for each locale in the sheet. A design-versus-sheet difference already in the plan is noted, not failed.
4. A state that cannot be reached (server error, rare flag, too little data) is mocked per "Mocks" below. Only when the mock cannot be set up (tool missing, patch does not apply) is it `needs manual run: <reason>`: record it, never a pass, not a blocker.
5. A failed click or wording case is a fail: fix the code, re-run that case, same 2-round limit.

### Mocks
Mock only what the case needs, and only for a case that checks how the UI reacts to a state.
- Server error: the network mock (NetworkLens). Data population (for example five vouchers when the account has one): the network mock when the data comes from a response, else a temporary patch, and only for rendering and layout cases. Flag and local state: a temporary patch.
- Never mock a row of `Type` `api` or `tracker`: the real path is what it tests. It stays real, or stays `needs manual run`. Refuse a `Mock` value on such a row.
- Before the first mock, write `git diff | shasum` and `git status --porcelain` into `~/.claude/ios-ticket-flow/mocks/<KEY>/pre.txt`. A `pre.txt` already there means an earlier run stopped mid-mock: run the revert check first.
- A temporary patch is one file `~/.claude/ios-ticket-flow/mocks/<KEY>/<case-id>.patch`. Apply it with `git apply`, rebuild, drive the case, then undo it with `git apply -R`, also when the case failed. Then rebuild, reinstall and launch the clean app on the slot's simulator before any other case: the simulator keeps the patched build until you do, and the revert check only compares source.
- A network mock is removed after its case, and confirmed off (the real response comes back on the next request) before any other case runs.
- Revert check, after every mocked case and before `mark-verified`: `git diff | shasum` and `git status --porcelain` must equal `pre.txt`. A difference is `BLOCKER:` with the differing paths. Delete `pre.txt` only when they match.
- A mocked case that passes is recorded `pass (mocked: <what>)`, never a plain `pass`. A fail stays `fail`.

## 5. Nothing can be built
If the build in step 2 cannot run for this repo (no buildable scheme, a toolchain or dependency that cannot be resolved), do the checks that need no build: lint, a syntax parse of the changed files, a public-API diff of the change, and a grep for users of the changed API in `gdncomm/BlibliIOSApp`. Then ask the engineer once for a written override reason (`AskUserQuestion`). The gate stays closed until they give one. Record `build-unverified: <reason>` in the plan and in the result table, and list every check that did not run.

## 6. Decide
Build the table: lint, build, unit, regression, coverage, UI, click, design, wording, each pass / pass (mocked) / fail / not run / needs manual run / no UI test. Return the `pass (mocked)` cases as their own list, with what was mocked.
- A revert check mismatch is not verified: report `BLOCKER:` and do not mark.
- Any `fail`, or a check that did not run and is not `needs manual run`, `no UI test`, an `n/a`, an accepted `build-unverified` or an accepted `tests-unverified`: not verified. Fix within the round limit or ask. Do not mark verified.
- Otherwise: verified, no confirmation question. Run `python3 <scripts>/ticket_gate.py mark-verified <KEY>` inside the worktree (it records a hash of the changed files; commit is allowed only while they are unchanged). It refuses unless `audit-changes` recorded a security review of these exact files with no High or Critical finding. New TestForge macro files (directly under a `macros/` or `TestForgeMacros/` folder inside `BlibliMobile-iOS/`) from step 4a are the one exception: the gate ignores them in that check, so they never force a second audit. On that refusal, do not work around it: report `BLOCKER:` with the gate message so the caller runs audit-changes again.
Return the coverage block with the table (section 3, item 4), so the caller can show the numbers, not only pass or fail. Return the table and the evidence paths to the caller.
