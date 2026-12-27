# mobileapps-ios: model card, narrow test runs, review-fix sub-agent (PR 758)

## Why
Coworker feedback on the ticket flow: baseline and verify runs are slow or crash, sub-agents run on the session model unless picked, and review fixes fill the main session's context.

## Decisions

| Topic | Decision |
|---|---|
| Models | One card before planning with four rows: planning, implementation, review fixes, verify. Each row is model plus effort. Default "Keep current". Audit stays on the session model. |
| Test scope | Suites named after a changed file, plus suites whose code mentions a changed type. |
| Coverage | The per-folder coverage check is removed. The 90% changed-lines check stays. |
| Review fixes | `audit-changes`, `reply-pr-comments` and `pr-watch` CI fixes hand code edits to a sub-agent above the limit. |
| Limit | The main session fixes up to 2 findings in 1 file per round. Anything larger goes to the sub-agent. |
| Out of scope | TestForge enforcement (Darshan), Jenkins, IOS-48152 (separate session). |

## Approaches considered
- Models: agent files with fixed defaults, or the card only. **Card only** was picked: one place to choose, no new files.
- Test scope: sub-module folder, name match only, or name plus references. **Name plus references** was picked: a big sub-module stays slow, and name match alone misses caller tests.

## My calls (change any of them)
1. More than 30 selected suites: fall back to name matches only and say so.
2. No suite matches a changed file: report `no tests: <file>`. Not a failure; the 90% check still applies.
3. Only top-level types declared in a changed file count as "changed types". Extensions do not.
4. A new failure in a suite that exists on the base but was not in the baseline run is listed as `unknown`, not failed.
5. The session waits for the review-fix sub-agent. This saves context, not time.
6. `reply-pr-comments` or `pr-watch` run on their own ask no model question; the sub-agent keeps the session model.
7. Card options per row: Keep current (Recommended), Opus high, Opus medium, Sonnet high. Planning offers Opus xhigh instead of Opus medium. "Other" takes any model and effort.

## Tasks
All paths are under `plugins/mobileapps/ios/`. Each script task is test first.

### 1. Suite selection
- [x] Add `scripts/select_suites.py --base <ref>` or `--files <paths>` (the baseline runs before any diff exists).
- [x] It prints one `<test target>/<Suite>` per line, using run-tests' `list_suites.py`. Changed test files are included.
- [x] Add `scripts/tests/test_select_suites.py`: name match, reference match, extension ignored, cap of 30, no match.
- [x] Check that `run_tests.sh -o` with many suites still writes `result.xcresult` and the report.

### 2. Regression gate
- [x] `scripts/module_gate.py`: the snapshot stores the suites run and the test results. Drop module coverage and the `modules` command.
- [x] Update `scripts/tests/test_module_gate.py`.
- [x] `ticket-to-pr` step 3.7 (baseline) and `verify-ticket` steps 3.1, 3.5 and 6 use the selection. Verify runs the baseline suites plus the current selection once, and reuses that result for coverage and regression.

### 3. Model card
- [x] `ticket-to-pr` step 1.8: four rows as above.
- [x] Pass the verify pick to the `verify-ticket` sub-agent (section 5.3) and the implementation pick as today.

### 4. Review-fix sub-agent
- [x] `audit-changes`: add a "Who fixes" section with the limit, the brief (findings, files, worktree, codegen skills, never commit or push) and the return format. The main session checks `git diff --stat` afterwards.
- [x] `reply-pr-comments` and `pr-watch` point to that section.

### 5. Wrap up
- [x] Text tests in `scripts/tests/test_skill_text.py` for the card, the selection and the fix rule.
- [x] README and plugin description: remove "module coverage".
- [x] Save this plan under `docs/superpowers/plans/`.
- [x] `python3 -m unittest discover -s scripts/tests`, `sh scripts/sync-codex-plugin-metadata.sh` (repo root), commit, push, update the PR body.

## Not verified by this plan
No live run in an iOS repo: the selection is checked with fixtures, and the card and sub-agent steps are skill text.
