# mobileapps-ios orchestration improvements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put reply-pr-comments, pr-watch and testforge-verify on a-h slots, add a 500-line size check with parts and subtasks, and use humanizer on people-facing prose when it is installed.

**Architecture:** Deterministic parts live in the Python scripts under `plugins/mobileapps/ios/scripts` (slot state, diff counting, config, doctor, clean), each with unittest coverage. Behavior that the agent drives (cards, Jira calls, ordering of steps) lives in the SKILL.md files, pinned by string assertions in `test_skill_text.py`.

**Tech Stack:** Python 3.8+ standard library, git, `unittest` with the existing `gitfixture` helpers, Markdown skills.

**Spec:** `plugins/mobileapps/ios/docs/superpowers/specs/2026-12-21-ios-orchestration-improvements-design.md`

All paths below are relative to `plugins/mobileapps/ios/` unless they start with `docs/` or `.claude-plugin/`. Run every test from that folder:

```bash
python3 -m unittest discover -s scripts/tests
```

## Global Constraints

- Ships inside PR 758 on branch `ios-orchestration-improvements`. Version stays `1.15.0`.
- One commit per task. Commit messages end with `Co-Authored-By: Claude <noreply@anthropic.com>`.
- Size cap default: `500`. Lines = added + deleted. Tests and generated files are excluded (list in Task 3).
- Never stash, reset or discard someone's work outside `release --dirty-action`. Never release a slot the caller did not claim.
- The parent ticket of subtasks is never moved by the flow.
- humanizer is optional: missing means skip silently. Doctor recommends it.
- antislop is out of scope. `create-pr` (mobileapps-foundation) is not changed. PR bodies are not humanized.
- Nothing is pushed without the engineer's go-ahead (the worktree holds an unpushed merge of master).
- After any plugin metadata change, run `sh scripts/sync-codex-plugin-metadata.sh` from the repo root and commit its output.

## Review Focus

1. A PR branch with no ticket key (for example `chore/bump-sdk`): reply and pr-watch should use key `PR-<number>` and still get a slot. Test in Task 1 (`acquire PR-12 --branch chore/bump-sdk`).
2. `rekey` while the slot has uncommitted code: the code must survive untouched. Test in Task 2.
3. Untracked new files before the first commit: they must count toward the size. Test in Task 3.
4. A renamed file (`{a => b}` in numstat): it must count once, under its new path. Test in Task 3.
5. humanizer installed only as a loose skill in `~/.claude/skills/humanizer`: doctor must report it `ok` and `missing_plugins()` must not list it. Test in Task 4.

---

### Task 1: Slots remember their last branch, and `acquire` reports `claimed`

**Files:**
- Modify: `scripts/ticket_slots.py` (`release`, `acquire`, `acquire_package`, `setup_app`, module docstring)
- Test: `scripts/tests/test_slots.py` (class `PoolTest`)

**Interfaces:**
- Produces:
  - `release` writes `<st>/<slot>.last` (plain text, the branch name) before it detaches HEAD. It is written only when the slot is on a branch. `free()` does not delete it.
  - `last_branch(st, slot) -> str | None` reads that file.
  - `acquire` JSON gains `"claimed": bool`: `true` when this call created the claim, `false` when a slot already held the key. This holds for both app and package repos.
  - Slot order in `acquire`: when no slot holds the key, free slots with `last_branch(st, s) == branch` come first, then the rest in letter order.

- [ ] **Step 1: Write the failing tests**

```python
def test_acquire_reports_claimed_only_for_a_new_claim(self):
    repo = self.app_repo()
    first = json.loads(self.run_slots(repo, "acquire", "IOS-1", "--type", "story", "--base", "develop", "--prefix", "jane").stdout)
    again = json.loads(self.run_slots(repo, "acquire", "IOS-1", "--type", "story", "--base", "develop", "--prefix", "jane").stdout)
    self.assertTrue(first["claimed"])
    self.assertFalse(again["claimed"])

def test_release_records_last_branch_and_acquire_prefers_that_warm_slot(self):
    repo = self.app_repo()
    # pool of 2 (see note below), then acquire IOS-1 (slot a) and IOS-2 (slot b), release both, then acquire for IOS-2's branch under key PR-7
    ...
    pr = json.loads(self.run_slots(repo, "acquire", "PR-7", "--type", "pr", "--base", "develop", "--prefix", "pr",
                                   "--branch", "jane/bugfix/IOS-2").stdout)
    self.assertEqual(pr["slot"], "b")
    self.assertTrue(pr["claimed"])

def test_pr_branch_without_ticket_key_gets_a_slot(self):
    # remote branch chore/bump-sdk exists on origin; acquire PR-12 --branch chore/bump-sdk checks it out tracking origin
    ...
    self.assertEqual(out["branch"], "chore/bump-sdk")
```

The pool size of 2 is set with `flowconfig.py set slots.gdncomm/SellerApp 2`, run with `env(self.home)`. The elided parts are ordinary `run_slots` calls in the style of `test_app_pool_fills_then_reports_busy_then_releases`.

- [ ] **Step 2: Run them and see them fail**

Run: `python3 -m unittest scripts/tests/test_slots.py -k claimed -k last_branch -k without_ticket_key`
Expected: FAIL with `KeyError: 'claimed'`, and slot `a` where `b` is expected.

- [ ] **Step 3: Implement.** Add `last_branch(st, slot)`. In `release`, read `git branch --show-current` before either detach and write `<slot>.last`. In `acquire`, compute `claimed = not mine`, reorder `letters` as described, and pass `claimed` into the printed JSON (`setup_app` returns the dict, and `acquire` adds the key). Do the same in `acquire_package`: `claimed` is false when `<st>/<KEY>.json` already existed. Add one line about `.last` and `claimed` to the module docstring.

- [ ] **Step 4: Run the full suite**

Run: `python3 -m unittest discover -s scripts/tests`
Expected: OK. Existing tests still pass, because the slot JSON only gained a key.

- [ ] **Step 5: Commit** `mobileapps-ios: slots remember their last branch and acquire reports claimed`

---

### Task 2: `ticket_slots.py rekey`

**Files:**
- Modify: `scripts/ticket_slots.py` (new `rekey(args)`, new sub-parser, docstring usage line)
- Test: `scripts/tests/test_slots.py`

**Interfaces:**
- Consumes: `holder`, `info`, `pool_dirs`, `flowconfig.home()`.
- Produces: `ticket_slots.py [--repo o/r] rekey <OLD> <NEW> --branch <new branch>`. It prints JSON `{"slot", "worktree", "branch", "key"}` and exits 0. Any refusal raises `Fail`, which gives exit 4 with the reason on stderr, the same as the existing `main`.
  - Refuses when OLD holds no slot, when NEW already holds one, when the current branch exists on origin (`git ls-remote --heads origin <branch>` is not empty), or when `<new branch>` exists locally.
  - App repo: runs `git branch -m <new branch>` in the slot worktree and rewrites `<slot>.json` with `key = NEW`, keeping `since`.
  - Package repo: runs `git worktree move <pool>/<OLD> <pool>/<NEW>`, renames the branch the same way, and renames `<st>/<OLD>.json` to `<st>/<NEW>.json` with the key updated.
  - Both: move `<flow home>/evidence/<OLD>` to `evidence/<NEW>` and `baselines/<OLD>.json` to `baselines/<NEW>.json` when they exist and the target does not.
  - Never touches the working tree's files.

- [ ] **Step 1: Write the failing tests**

```python
def test_rekey_moves_branch_claim_evidence_and_baseline_and_keeps_edits(self):
    # acquire IOS-100, write an uncommitted file in the slot, create evidence/IOS-100/x.png and baselines/IOS-100.json
    out = json.loads(self.run_slots(repo, "rekey", "IOS-100", "IOS-101", "--branch", "jane/story/IOS-101").stdout)
    self.assertEqual((out["slot"], out["key"], out["branch"]), ("a", "IOS-101", "jane/story/IOS-101"))
    self.assertTrue((Path(out["worktree"]) / "New.swift").exists())
    self.assertTrue((self.home / "evidence" / "IOS-101" / "x.png").exists())
    self.assertTrue((self.home / "baselines" / "IOS-101.json").exists())
    again = json.loads(self.run_slots(repo, "acquire", "IOS-101", "--type", "story", "--base", "develop", "--prefix", "jane").stdout)
    self.assertFalse(again["claimed"])

def test_rekey_refuses_a_branch_already_on_origin(self):
    # acquire IOS-100, commit, push the branch to origin
    r = self.run_slots(repo, "rekey", "IOS-100", "IOS-101", "--branch", "jane/story/IOS-101", check=False)
    self.assertEqual(r.returncode, 4)
    self.assertIn("already on origin", r.stderr)
```

`gitfixture.env(self.home)` sets `IOS_TICKET_FLOW_HOME` to `self.home`, so evidence and baselines live under it.

- [ ] **Step 2: Run and see it fail**

Run: `python3 -m unittest scripts/tests/test_slots.py -k rekey`
Expected: FAIL with `invalid choice: 'rekey'`.

- [ ] **Step 3: Implement `rekey(args) -> None`** and the sub-parser (`key_old`, `key_new`, `--branch` required). Use a `shutil.move` for each path.

- [ ] **Step 4: Run the full suite.** Expected: OK.

- [ ] **Step 5: Commit** `mobileapps-ios: rekey moves a ticket's slot, branch and evidence to a subtask key`

---

### Task 3: `diff_size.py` and the `sizeCap` setting

**Files:**
- Create: `scripts/diff_size.py`
- Modify: `scripts/flowconfig.py` (`DEFAULTS`, `set_value`, usage docstring)
- Test: create `scripts/tests/test_diff_size.py`; modify `scripts/tests/test_config_profile.py`

**Interfaces:**
- Produces:
  - `flowconfig`: key `sizeCap`. Default `500`. `set sizeCap <n>` accepts an integer from 50 to 10000, else `ValueError("sizeCap must be a number from 50 to 10000")`.
  - `diff_size.exclusion(path: str) -> str | None` returns the reason a path is excluded, or `None`:
    - a path segment named `Tests` or `UITests`, or a segment ending in `Tests` or `UITests` gives `"test"`
    - a name equal to `project.pbxproj` gives `"generated"`
    - a segment ending in `.xcassets` gives `"asset"`
    - a name equal to `Package.resolved` gives `"lockfile"`
    - a segment `__Snapshots__` gives `"snapshot"`
    - a `.json` file under a test segment gives `"test"` (covered by the first rule)
  - `diff_size.count(base: str, cwd: str) -> dict` returns `{"total": int, "cap": int, "over": bool, "files": [{"path", "added", "deleted", "excluded"}]}`.
    - Tracked changes come from `git diff --numstat -M <merge-base of base and HEAD>`. This covers committed and uncommitted changes against the working tree.
    - Untracked files come from `git ls-files --others --exclude-standard`; each counts its line count as `added`.
    - A binary entry (`-`) counts 0. A rename `a => b` (including the `{x => y}` form) is reported under the new path.
    - `cap` comes from `flowconfig.load()["sizeCap"]`.
  - CLI: `diff_size.py --base <ref>` prints that JSON. Exit 0 always; a git error prints `{"error": "<first line>"}` and exits 2.

- [ ] **Step 1: Write the failing tests**

```python
class ExclusionTest(unittest.TestCase):
    def test_rules(self):
        cases = {"App/HomeTests/HomeVMTests.swift": "test", "BlibliUITests/Flow.swift": "test",
                 "App.xcodeproj/project.pbxproj": "generated", "App/Assets.xcassets/x.imageset/a.png": "asset",
                 "App.xcworkspace/xcshareddata/swiftpm/Package.resolved": "lockfile",
                 "App/__Snapshots__/Home.png": "snapshot", "AppTests/Fixtures/home.json": "test",
                 "App/Home/HomeView.swift": None, "App/en.lproj/Localizable.strings": None,
                 "App/Mocks/HomeMock.swift": None}
        for path, want in cases.items():
            self.assertEqual(diff_size.exclusion(path), want, path)

class CountTest(unittest.TestCase):  # uses gitfixture.make_repo, base = develop
    def test_counts_committed_uncommitted_and_untracked_and_skips_tests(self): ...
        # commit 300 lines in App/A.swift, leave 150 uncommitted lines in App/B.swift, add an untracked App/C.swift
        # of 100 lines, and 400 lines in AppTests/ATests.swift -> total 550, over True, ATests excluded "test"
    def test_rename_counts_once_under_new_path(self): ...
    def test_binary_counts_zero(self): ...
    def test_cap_comes_from_config(self): ...  # flowconfig set sizeCap 1000 -> over False for 550
```

Add `test_size_cap_default_and_range` to `test_config_profile.py`: the default is 500; `"49"`, `"10001"` and `"abc"` raise `ValueError`.

- [ ] **Step 2: Run and see them fail.** Run: `python3 -m unittest scripts/tests/test_diff_size.py scripts/tests/test_config_profile.py`. Expected: `ModuleNotFoundError: diff_size` and `KeyError: 'sizeCap'`.

- [ ] **Step 3: Implement** `flowconfig` `sizeCap`, then `diff_size.py`, with a module docstring in the style of `changed_coverage.py` (usage, what counts, exit codes).

- [ ] **Step 4: Run the full suite.** Expected: OK.

- [ ] **Step 5: Commit** `mobileapps-ios: diff_size counts a change against the size cap`

---

### Task 4: Doctor recommends humanizer

**Files:**
- Modify: `scripts/doctor.py` (`PLUGINS`, `check_plugins`, `missing_plugins`, new `loose_skill`)
- Test: `scripts/tests/test_doctor.py` (class with `write()` and `status()`)

**Interfaces:**
- Produces:
  - New `PLUGINS` row: `("humanizer", "humanizer", "blader/humanizer", False, "rewrites Jira comments, PR replies and plans so they read less like AI")`.
  - `loose_skill(name: str) -> bool` is true when `<CLAUDE_CONFIG_DIR or ~/.claude>/skills/<name>/SKILL.md` exists.
  - `check_plugins` reports `ok` for a plugin that is installed or is a loose skill. `missing_plugins` skips both.

- [ ] **Step 1: Write the failing tests.** Add `"humanizer@humanizer"` to the list in `test_all_installed_is_clean`, and add `"humanizer"` to the `write()` default markets. Then:

```python
def test_humanizer_is_optional_and_recommended(self):
    self.write(["mobileapps-foundation@agent-plugins", "security-review@agent-plugins"])
    self.assertEqual(self.status()["humanizer"], "not installed")
    self.assertEqual(doctor.preflight(["plugins"], doctor.check_plugins()), [])
    self.assertIn("humanizer", [p["name"] for p in doctor.missing_plugins()])

def test_loose_humanizer_skill_counts_as_installed(self):
    self.write(["mobileapps-foundation@agent-plugins", "security-review@agent-plugins"])
    (Path(self.tmp.name) / "skills" / "humanizer").mkdir(parents=True)
    (Path(self.tmp.name) / "skills" / "humanizer" / "SKILL.md").write_text("x")
    self.assertEqual(self.status()["humanizer"], "ok")
    self.assertNotIn("humanizer", [p["name"] for p in doctor.missing_plugins()])
```

- [ ] **Step 2: Run and see them fail.** Run: `python3 -m unittest scripts/tests/test_doctor.py`. Expected: `KeyError: 'humanizer'`.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the full suite.** Expected: OK.

- [ ] **Step 5: Commit** `mobileapps-ios: doctor recommends humanizer and accepts it as a loose skill`

---

### Task 5: `clean` can remove the old `pr-reply` worktree

**Files:**
- Modify: `scripts/clean.py` (docstring, `--categories` choices, new planning and apply code for `pr-reply`)
- Test: `scripts/tests/test_clean.py`

**Interfaces:**
- Consumes: `ticket_slots.pool_dirs(repo, root)` (returns `main, pool, st`).
- Produces: category `pr-reply`, never selected by default.
  - Dry run lists `<pool>/pr-reply` with its size, when it exists.
  - `--apply` removes it with `git worktree remove <path>` only when `git status --porcelain` in it is empty. Otherwise it prints `pr-reply: kept (uncommitted changes)` and removes nothing.
  - It never removes the branch.

- [ ] **Step 1: Write the failing tests:** `test_pr_reply_listed_in_dry_run_and_removed_when_clean` and `test_dirty_pr_reply_is_kept`. Follow how `test_clean.py` already builds a pool.
- [ ] **Step 2: Run and see them fail.** Expected: `invalid choice` / category unknown.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite.** Expected: OK.
- [ ] **Step 5: Commit** `mobileapps-ios: clean offers to remove the retired pr-reply worktree`

---

### Task 6: Skills: slot for a PR branch (reply-pr-comments, pr-watch, testforge-verify)

**Files:**
- Modify: `skills/reply-pr-comments/SKILL.md` (section 1, worktree steps), `skills/pr-watch/SKILL.md` (`ci_fail` and `dirty` rows), `skills/testforge-verify/SKILL.md` (Input paragraph and section 4), `skills/clean/SKILL.md` (offer the `pr-reply` category), `skills/ticket-status/SKILL.md` (nothing to change unless it names `pr-reply`)
- Test: `scripts/tests/test_skill_text.py`

**Interfaces:**
- Consumes: Task 1's `acquire ... --branch <headRefName> --type pr --prefix pr` with `claimed`; `release <KEY>`.
- Produces: a subsection in reply-pr-comments titled exactly `### Slot for a PR branch`, which pr-watch and testforge-verify refer to by that name. Its five steps are spec 4.1 steps 1 to 5, in order:
  1. Key from `headRefName`, else `PR-<number>`.
  2. `acquire` from the main checkout. `claimed: false` means another run owns the slot: stop, show `ticket_slots.py status`, and ask.
  3. Exit 3: ask which slot to release. Exit 4: stop and ask.
  4. Build and test with the slot's `simulator.udid`.
  5. `release <KEY>` at the end, only when `claimed` was true.

- [ ] **Step 1: Write the failing tests**

```python
SKILLS = SCRIPTS.parent / "skills"
def text(name): return (SKILLS / name / "SKILL.md").read_text()

class PrSlotTextTest(unittest.TestCase):
    def test_no_skill_uses_the_pr_reply_worktree_any_more(self):
        for name in ("reply-pr-comments", "pr-watch", "testforge-verify"):
            self.assertNotIn("pr-reply", text(name), name)
    def test_reply_defines_the_slot_procedure(self):
        t = text("reply-pr-comments")
        for s in ("### Slot for a PR branch", "--type pr --prefix pr", "PR-<number>", "`claimed`", "release <KEY>"):
            self.assertIn(s, t)
    def test_watch_and_testforge_use_it(self):
        self.assertGreaterEqual(text("pr-watch").count("Slot for a PR branch"), 2)
        self.assertIn("Slot for a PR branch", text("testforge-verify"))
```

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Edit the skills.** In testforge-verify, the QA-simulator fallback stays only for a branch with no ticket key.
- [ ] **Step 4: Run the full suite.** Expected: OK.
- [ ] **Step 5: Commit** `mobileapps-ios: reply, pr-watch and testforge work in a slot instead of pr-reply`

---

### Task 7: Skills: size check, parts and subtasks

**Files:**
- Modify:
  - `skills/plan-from-ticket/SKILL.md`: section 3 of the plan template gets an estimated line count per step and a total, tests excluded.
  - `skills/ticket-to-pr/SKILL.md`:
    - section 2: a new step between `enrich-plan` and `ExitPlanMode` for check 1
    - section 3: subtask creation before the status move, plus the "plan has parts" entry path
    - section 5: check 2 after verify and before `create-pr`
    - section 7: PR title `(part n/N)`
    - Blockers list
  - `skills/wrap-up/SKILL.md`: section 2 skips the Jira move, and section 3 skips the archive for a part that is not the last; adds the next-part message or the automatic start; marks the part `merged` in the parent's plan for subtasks.
  - `skills/flow-config/SKILL.md`: `sizeCap <n>` in `argument-hint` and the body.
- Test: `scripts/tests/test_skill_text.py`

**Interfaces:**
- Consumes:
  - Task 3: `diff_size.py --base origin/<base>` (JSON `total`, `cap`, `over`, `files`) and `flowconfig.py get sizeCap`.
  - Task 2: `ticket_slots.py rekey <OLD> <NEW> --branch <branch>`.
- Produces, as fixed text that the tests pin:
  - Card options, in this order:
    1. `Leave as is (one PR)`
    2. `Several PRs in this ticket`
    3. `Subtasks`
    4. `Other`
  - When `Several PRs` is picked, a second question with `Manual (Recommended)` first and `Automatic` second.
  - The plan section is titled `## Parts`. Its columns are `Part`, `Key`, `Scope`, `Files`, `Est. lines`, `Acceptance`, `Status`. Status values: `todo`, `in progress`, `pr open`, `merged`.
  - Part branch: `<prefix>/<type>/<KEY>-part-<n>`.
  - Saved patch: `~/.claude/ios-ticket-flow/parts/<KEY>/part-<n>.patch`.
  - Subtask fields copied from the parent: labels, components, fix versions, priority and epic. Assignee is the current user. Issue type is `Sub-task`.
  - Check 2 with subtasks follows spec 4.2 "Subtasks picked at check 2", steps 1 to 4: `rekey`, then `ticket_gate.py clear <OLD>` and `mark-active <NEW>`, then verify again.
  - The wrap-up next-part line: `Part <n+1> of <N> is next: run /ticket-to-pr <KEY>`.

- [ ] **Step 1: Write the failing tests:** one test per file. Each asserts the fixed strings above, plus these:
  - for ticket-to-pr: `diff_size.py --base origin/<base>`, `rekey`, `mark-active <NEW>`, `createJiraIssue`, `Sub-task`, `never moved`
  - for wrap-up: `## Parts`, `merged`, and that the Jira move is skipped for a part that is not the last
- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Edit the skills, following spec 4.2.** Keep each skill's existing voice: short numbered steps, with the decisive command inline.
- [ ] **Step 4: Run the full suite.** Expected: OK.
- [ ] **Step 5: Commit** `mobileapps-ios: ticket-to-pr checks the change size and splits into parts or subtasks`

---

### Task 8: Skills: humanizer on people-facing prose, setup and doctor

**Files:**
- Modify:
  - `skills/ticket-to-pr/SKILL.md` (section 7.2, Jira evidence comment)
  - `skills/reply-pr-comments/SKILL.md` (replies and pushback)
  - `skills/review-open-prs/SKILL.md` (inline comments)
  - `skills/plan-from-ticket/SKILL.md` and `skills/enrich-plan/SKILL.md` (plan text)
  - `skills/publish-doc/SKILL.md` (page)
  - the subtask description step from Task 7
  - `skills/setup/SKILL.md` (offer humanizer among the optional plugins)
  - `skills/flow-doctor/SKILL.md` (fix line "run /setup" for humanizer)
- Test: `scripts/tests/test_skill_text.py`

**Interfaces:**
- One sentence, the same in every prose skill: `If the humanizer skill is installed, run it on this text before posting; if not, post it as is.`
- It is never added to commit messages, PR bodies or terminal reports.

- [ ] **Step 1: Write the failing test:** the sentence appears in each of the 6 prose skills. Assert `"humanizer"` appears in setup and flow-doctor. Assert `"humanizer"` does not appear in `skills/wrap-up/SKILL.md`, as a guard against over-application.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Edit the skills.**
- [ ] **Step 4: Run the full suite.** Expected: OK.
- [ ] **Step 5: Commit** `mobileapps-ios: humanizer polishes Jira comments, replies, reviews and plans when installed`

---

### Task 9: README, PR body and final check

**Files:**
- Modify: `README.md` (plugin README: the skill table rows for reply-pr-comments, pr-watch, testforge-verify, ticket-to-pr, wrap-up, flow-config and clean; a line on `diff_size.py`), `.claude-plugin/plugin.json` description only if it names `pr-reply` or the changed behavior.
- Test: the full suite.

- [ ] **Step 1:** Run `grep -rn "pr-reply" skills scripts README.md`. Expected: hits only in `clean` (the retired-worktree category) and its test.
- [ ] **Step 2:** Update the README rows.
- [ ] **Step 3:** From the repo root, run `sh scripts/sync-codex-plugin-metadata.sh`. Expected: any output gets committed.
- [ ] **Step 4:** Run `python3 -m unittest discover -s scripts/tests`. Expected: OK, with more tests than the current 209.
- [ ] **Step 5: Commit** `mobileapps-ios: document slots for PR skills, the size check and humanizer`
- [ ] **Step 6:** Draft the new PR 758 body sections (Changes, Impact, Testing) in a local file. Show it to the engineer. Push the branch and edit the PR only after their go-ahead.
