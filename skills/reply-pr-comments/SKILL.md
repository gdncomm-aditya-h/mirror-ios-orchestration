---
name: reply-pr-comments
description: reply-pr-comments - Reply to and update a GitHub PR from its review comments. Give it a PR URL. It triages every unresolved review thread, replies to nits and resolves them, fixes real issues following codebase patterns, builds, pushes, replies with the change, resolves fixed threads, posts pushback on wrong or unclear comments (left open), and lists what still needs you. Use for "reply my PR comments", "address PR review", /reply-pr-comments.
argument-hint: <PR URL>
---

# reply-pr-comments

Input: one PR URL (`https://github.com/<owner>/<repo>/pull/<n>`). Helper: `<skill_dir>/pr-threads.sh` (`<skill_dir>` is the base directory shown when this skill loads) (`threads <url>`, `reply <thread-id> <text>`, `resolve <thread-id>`). Set `DRY_RUN=1` to rehearse without posting.

Track the steps below with the task list.

## 1. Preconditions

- Preflight: run `python3 <skill_dir>/../../scripts/doctor.py --preflight --need git,gh`. Silent means ready (tool results are cached for 24 hours). A `BLOCKER:` line means this skill cannot run: show it with its fix and stop. `WARN:` lines: mention once and continue.
- Work only in a ticket slot, never in the user's main checkout. Read `headRefName` and `baseRefName` with `gh pr view <url> --json headRefName,baseRefName`, then follow "Slot for a PR branch" below. Run every later step (fix, build, commit, push) inside that slot.

### Slot for a PR branch

`pr-watch` and `testforge-verify` use these same steps. `<scripts>` is `<skill_dir>/../../scripts`.

1. Find the main repo: the cwd's `git rev-parse --git-common-dir` parent. Its `origin` URL must match the PR's `<owner>/<repo>`, else stop and ask. Key = the ticket key in `headRefName` (`[A-Z]+-\d+`), else `PR-<number>`.
2. From the main repo: `python3 <scripts>/ticket_slots.py --repo <owner>/<repo> acquire <KEY> --branch <headRefName> --base <baseRefName> --type pr --prefix pr`. It prints JSON with `worktree`, `slot`, `simulator.udid` and `claimed`. It picks the slot that last held this branch, so the build starts warm.
   - `claimed` false: a `ticket-to-pr` run (or a crashed one) still owns this ticket's slot. Stop, show `ticket_slots.py status`, and ask. Never work in or release that slot.
   - Exit 3 (every slot busy): show the table it printed and ask which slot to release with `ticket_slots.py --repo <owner>/<repo> release <letter>`. Run it only after the engineer names one.
   - Exit 4 (the slot has uncommitted changes, or setup failed): treat it as another run in progress. Stop and ask. Never stash or discard.
   - `claimed` true but `git status --porcelain` in the slot is not empty: the slot was released earlier with leftover edits still on this branch. Never build on or commit leftover edits: release the slot again (plain `release <KEY>`, which keeps them), show the files, and ask.
3. In the slot: `git fetch origin <headRefName>`. If `git rev-list FETCH_HEAD..HEAD` is not empty, the local branch holds commits that are not pushed: stop and ask, never reset it. Otherwise `git merge --ff-only FETCH_HEAD`.
4. Build, test and drive the simulator in the slot with its `simulator.udid` (`-destination 'platform=iOS Simulator,id=<udid>'`).
5. At the end of the run, only when `claimed` was true: `python3 <scripts>/ticket_slots.py --repo <owner>/<repo> release <KEY>` from the main repo. It keeps the warm worktree, DerivedData and packages for next time.

## 2. Fetch

Run `pr-threads.sh threads <url>`. Skip threads with `resolved: true`. Keep outdated-but-unresolved threads. Read each thread's full `comments` array before deciding anything, because earlier replies may already change the answer.

## 3. Triage

Invoke `superpowers:receiving-code-review` if it is installed. Either way, verify every comment against the actual code before acting. No performative agreement.

Classify each thread:

- **nit**: the comment labels itself nit, nitpick, optional or minor, or it is purely cosmetic (naming taste, spacing, typo in a comment). If unsure, it is not a nit.
- **fix**: a valid point about behavior, correctness, safety, tests, or a deviation from codebase pattern.
- **pushback**: the comment is wrong, unclear, or conflicts with the codebase pattern or a better practice. Collect the evidence (file and line of the existing pattern, or the reason).

## 4. Fix (only for `fix` threads)

Who edits follows "Who fixes" in `audit-changes`: at most 2 fix threads in 1 file are edited here, anything larger goes to a review-fix sub-agent working in the slot, with these steps in its brief. Triage, commit, push and replies stay in this session.


1. Find the existing pattern in the codebase first (grep similar code, same module). The codebase pattern is the top priority.
2. Then apply best practice: the smallest change that fully solves it, including callers and tests it touches.
3. Use the repo's own codegen or style skills when they exist (for Swift in the iOS repos: `swift-codegen`).
4. Nits get no code change. Pushbacks get no code change.

## 5. Build

Skip steps 5 and 6 when nothing was changed.

Build with the repo's own method and run the tests the change touches. For iOS simulator builds use normal signing and never pass `CODE_SIGNING_ALLOWED=NO`. If it is red, fix and retry, at most 2 rounds. Still red: stop. Do not push, do not reply. Report the shortest decisive error line.

## 6. Commit and push

- One commit. Follow the repo's message convention; include the Jira key from the branch name or PR title when present. Add any attribution line the engineer's own settings require.
- Plain `git push`. Never force push. A rejected push, or a hook denial that running the missing step does not fix, means stop and report.

## 7. Reply and resolve

Only after the push succeeded (or when nothing needed pushing). Write every reply in plain, short English for teammates: one to three sentences, name the file and what changed. If the humanizer skill is installed, run it on this text before posting; if not, post it as is.

| Thread | Reply | Resolve |
|---|---|---|
| nit | one line: noted, no change, or why | yes |
| fix | what changed and where, one to three sentences | yes |
| pushback | polite reason, with the pattern file or best-practice cite; or a clarifying question | **no, leave open** |

Post with `pr-threads.sh reply <thread-id> <text>`, then `pr-threads.sh resolve <thread-id>` where the table says yes. Never resolve a thread whose reply failed. Replies to bots are one line.

## 8. Report

Report in this order:

1. Counts: nits resolved, fixes pushed and resolved, pushbacks posted.
2. The text of every pushback posted.
3. **Still open or untouched**: every unresolved thread you did not resolve, each with its URL (`url` field) and one line on why (pushback awaiting reviewer, reply failed, skipped).
4. Build, push and commit hash, or why they were skipped.

Never merge, never mark the PR ready, never request re-review.
