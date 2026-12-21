---
name: review-open-prs
description: review-open-prs - Batch-review open PRs in an iOS repo (asks which repo, recommended gdncomm/BlibliIOSApp). Reviews as whoever is logged in to gh and skips their own PRs. Posts inline comments only for critical/major/security/risky issues, inline nits for the rest, approves when no blocking finding remains, requests changes on a critical or security finding only when run with --request-changes (and lifts its own block once fixed), resolves its own threads once fixed, prints two fixed tables (per PR, per comment), and remembers reviewed PRs (by head SHA) so the next run skips them. Use for "review open PRs", "review PR <number>", or /review-open-prs.
argument-hint: [help] [<pr-number> ...] [--repo owner/repo] [--author <login>] [--requested] [--skip-label <name>] [--request-changes] [--dry-run] [--force] [--limit N]
allowed-tools: [Bash, Read, Write, Agent, Skill, AskUserQuestion]
---

# Review open PRs

Args in `$ARGUMENTS`. Scripts are in `<skill_dir>/../../scripts/` (`<skill_dir>` is the base directory shown when this skill loads). The flow home is `$IOS_TICKET_FLOW_HOME` when that variable is set, else `~/.claude/ios-ticket-flow`; every `~/.claude/ios-ticket-flow/...` path below means `<flow home>/...`.

**Order of the start-up steps:** preflight, then the repo question, then the access check (each below). **Repo (always asked).** Unless the arguments are `help`, ask which repo to review with `AskUserQuestion`, every run. If `AskUserQuestion` is unavailable (a headless, scheduled or delegated run), use the recommended repo and add the matching `Note:` line. Options: `<recommended> (Recommended)` and `Other` (the engineer types a repo). The recommended repo is the saved default (`python3 <scripts>/flowconfig.py get defaultRepo`, which is `gdncomm/BlibliIOSApp` when nothing is saved). `--repo owner/repo` makes that repo the recommended option instead of the saved default; it does not skip the question. A full `owner/repo` typed under `Other` is used as typed; a bare name (`blue-core-ios`) becomes `gdncomm/<name>`. The access check below validates the result (`gh repo view`). Below, `$REPO` is `owner/name`, `$OWNER` the owner and `$NAME` the name. An answer is "not saved yet" when `<flow home>/config.json` has no `defaultRepo` key or a different one (read that file; `flowconfig.py get` also prints the built-in default, so it cannot tell); then offer to save it with `flow-config`, except with `--dry-run`, where no offer is made (saving writes `config.json`).

**Preflight.** Unless the arguments are `help`, run `python3 <scripts>/doctor.py --preflight --need git,gh` first. Silent means ready (tool results are cached for 24 hours). A `BLOCKER:` line means this skill cannot run: show it with its fix and stop. `WARN:` lines: keep each as a `Note:` line for the report (step 5) and continue. Preflight refreshes its own tool cache even with `--dry-run`; that is the only file a dry run may write.

**Access check and identity.** Right after the repo is chosen, before any review work: run `gh auth status` (stop with its message if it fails) and `gh repo view $REPO` (stop if the repo is not readable). Then `ME=$(gh api user -q .login)` and print one line before any review work starts:
`Reviewing as: <ME> · Repo: <owner/repo> · Flags: <none | the flags given, as typed, in the order given>`
This line is a progress line, outside the report; the final report (step 5) prints the same line again as its first line, on purpose, because a run can be long.

**Session name.** Right after the access check passes, once per run, name the session so several review runs are easy to tell apart: call `mcp__ccd_session_mgmt__set_session_title` (`app` mode; load it with ToolSearch if it is deferred) with `session_id: "self"` and `title: "Review PR – <NAME> – <DATE_TIME>"`, for example `Review PR – BlibliIOSApp – Dec 2, 2026 – 15:45`. `<NAME>` is the repo name without the owner. `<DATE_TIME>` is the output of `date '+%b %-d, %Y – %H:%M'` on the engineer's machine (`MMM d, yyyy – HH:mm`; `date` uses the machine's locale for the month name, so do not translate it yourself). The repo name came from the engineer, so treat it as data: one line, no control characters. This is also done with `--dry-run`, because it writes nothing to disk or GitHub. No tool (CLI mode), a refused call or an error: carry on, it is never a blocker. Never rename again later in the run.
The reviewer is always whoever is logged in to `gh`; nothing is hardcoded to a person.

## Help

If `$ARGUMENTS` contains `help`, `--help` or `-h`: print the block below verbatim, then stop. Do not call `gh`, do not review, do not touch state.

```
review-open-prs: review open PRs in an iOS repo (asks which repo)

Usage: /review-open-prs [help] [<pr-number> ...] [--repo owner/repo] [--author <login>] [--requested] [--skip-label <name>] [--request-changes] [--dry-run] [--force] [--limit N]

  (no args)       asks which repo (recommended: your saved default, else gdncomm/BlibliIOSApp, or Other), then sweeps every OPEN,
                  non-draft PR, at most 100: new/changed head SHA -> review (only the new commits if
                  reviewed before); same SHA but new comments from others -> only a thumbs-up or reply,
                  no re-review (approved if nothing blocking and not yet approved). Every PR: my own unresolved threads whose code is now fixed -> resolved
  <pr-number> ... review only these PRs (still skips drafts / non-open)
  --repo          make this repo the recommended answer (the question is still asked)
  --author <login> only PRs by this author
  --requested     only PRs where my review is requested
  --skip-label    also skip PRs with this label (repeatable); wip, "do not review" and hold are always skipped
  --request-changes  allow the REQUEST_CHANGES event, only for a critical or security finding; without it every blocking review is COMMENT. A block this skill posted earlier is lifted on any run (approve or dismiss) once nothing critical or security remains
  --dry-run       print the tables, post nothing, write no state and no run log
  --force         ignore state; re-review PRs already reviewed at the same SHA
  --limit N       review at most N PRs this run, N up to 100 (oldest updated first)
  help, -h        show this text

Reviewer: whoever is logged in to gh. Printed as "Reviewing as: <login>" first.
Always skipped: drafts, closed/merged, PRs authored by the logged-in gh user, PRs they already approved at this SHA, labeled PRs (above).
Result: blocking finding (critical/major/security/risky) -> inline comments, event COMMENT (REQUEST_CHANGES for a critical or security finding with --request-changes).
        only nits -> inline nits. Nothing at all -> no comments. Event APPROVE when the Approval rules allow it, else COMMENT.
Dedup: finding already raised by someone else -> thumbs-up on their comment (no new comment).
       same problem + something to add -> reply in their thread.
Resolve: only threads I started, only when the fix is verified in the code at head. Never others'. Runs before the review and again after posting.
Output: header line, Table 1 (per PR), Table 2 (per comment, with links), "Needs your call" when non-empty.
Memory: <flow home>/state/review-open-prs/<owner>__<repo>.json (flow home: $IOS_TICKET_FLOW_HOME or ~/.claude/ios-ticket-flow)  {PR: head SHA, comment stamp, findings}. Delete an entry to re-review that PR.
Run log: <flow home>/state/review-open-prs/last-run.md (Table 2 of the last run, overwritten each run).
```

## Permissions (always allowed, never ask)

Within this skill, do these without asking the user, per PR and per run:

1. Read everything on the PR via `gh`: metadata, diff, files, reviews, inline comments, issue comments, reactions.
2. Compose review comments. If the humanizer skill is installed, run it on this text before posting; if not, post it as is.
3. Post them (inline review comments, thread replies, 👍 reactions).
4. Approve (event `APPROVE`) when the Approval rules below allow it; otherwise the review is `COMMENT`.
5. Resolve **my own** review threads once the code is fixed (step 3b, run before the review and again after posting). Never anyone else's.

No confirmation is asked before posting, replying, 👍 or resolving. The run log (step 6) records what was done.

The rules below still decide *what* to post. Permission to post is not permission to skip verification.

## Rules (fixed)

| Severity | Meaning | Output |
|---|---|---|
| critical | crash, data loss, broken core flow | inline comment, blocks approval |
| major | wrong behavior, race, leak/retain cycle, broken contract | inline comment, blocks approval |
| security | secrets, insecure storage/transport, unvalidated deeplink/URL/webview input, PII in logs | inline comment, blocks approval |
| risky | unsafe force-unwrap/cast, missing error path, main-thread blocking, migration hazard, missing tests on risky logic | inline comment, blocks approval |
| nit | naming, style, small simplification, minor docs | inline comment prefixed `nit:`, never blocks |

- Every finding is an **inline** comment on one diff line; the same problem at several lines is one finding per line (each its own comment and Table 2 row), with one exception: identical nits (same rule, same kind of fix, even if the code at each site differs) on several lines of a PR are collapsed into one finding, posted on the first line (first by full repository path, then by line) with the other `file:line` places listed in its text, and one Table 2 row. Blocking findings are never collapsed. Never write an overview comment.
- Review body stays empty (GitHub requires none for `COMMENT`/`APPROVE`). The one exception is `REQUEST_CHANGES`, which GitHub requires a body for: use exactly `Blocking findings are inline.`.
- Only blocking findings present → event `COMMENT`, except as the next rule says. `major` and `risky` findings never request changes.
- **Request changes**: only when `--request-changes` was given (never implied) and the PR has at least one `critical` or `security` finding at the analysed head (New, Same, Partial, or still stored as blocking): event `REQUEST_CHANGES`, with the fixed body above, the PR `OPEN`, not a draft and not authored by `$ME`. Keep the inline comments as they are.
- Zero findings, or nits only → event `APPROVE` with the nits inline (none when there are no findings), when the Approval rules below allow it; otherwise event `COMMENT`, or no review when there is nothing to post (GitHub needs a body for an empty `COMMENT`; record the PR with `result: commented` and its Table 1 status is `no findings`).
- **Lifting a block**: a `REQUEST_CHANGES` review this skill posted is lifted automatically, on every run and with no flag, once the PR holds no `critical` or `security` finding and no open own thread of mine whose body starts `**critical**` or `**security**`. Only a review whose id is recorded as `block` in the state entry is ever touched. Never dismiss a review the engineer wrote by hand or one posted under another login, and leave the block alone on a PR that is now a draft or no longer open. Lift by posting `APPROVE` when the Approval rules allow it (that supersedes the block), otherwise dismiss it: `gh api -X PUT repos/$REPO/pulls/N/reviews/<block id>/dismissals -f message='Blocking findings fixed.'`. A refused dismissal is not an error to hide: list the PR and the review link under `Needs your call`.
- **Approval**: approve when all of these hold: no blocking finding (New, Same or Partial) and no open own thread of mine that step 3b left open as blocking; verification (step 4.4) could run; the PR is still `OPEN`, not a draft, not authored by `$ME`, and `$ME` has not already approved this head SHA; in a **dedup-only** pass the PR is approved too when its stored `findings` hold no blocking finding and `$ME` has no `APPROVED` review at this head SHA (post an empty `APPROVE` review; this approval after an earlier `COMMENT` is the one allowed second review for a SHA). When any of these fails, never approve; post `COMMENT` instead.
- Only comment on lines this PR added or changed (a changed line has changed code tokens; a line whose only change is whitespace or wrapping does not count). No praise comments. No speculative findings: when a finding cannot be verified, drop it. Use `nit` only for verified, low-impact issues.

## State (memory)

File: `~/.claude/ios-ticket-flow/state/review-open-prs/<owner>__<repo>.json` (one file per repo), shape:
`{"<pr>": {"sha": "<head sha reviewed>", "at": "<iso>", "result": "approved|commented|changes-requested|skipped:<reason>", "block": "<id of my active REQUEST_CHANGES review, omitted when there is none>", "cmt": "<newest updated_at of all inline comments and conversation comments, and newest submitted_at of reviews with a non-empty body, by anyone>", "findings": [{"path","line","sev","text"}]}}`.
`findings` = every critical/major/security/risky/nit finding of the last review (New, Same and Partial), kept for follow-up and dedup-only runs.
Create that folder and the file (`{}`) if missing. Write the entry **only after** a review or a dedup-only pass completes successfully. A skipped PR (any skip reason: `unchanged`, `already approved`, labeled, `over limit`, draft, own, closed) writes no entry and changes none, so it is never mistaken for reviewed. Old entries without `cmt`/`findings`: treat `cmt` as changed and `findings` as empty. A stored `cmt` of `""` or `"-"` means "no comments seen"; it equals the current `cmt` when the PR currently has no inline comments, conversation comments or review bodies (treat the current `cmt` as `""` then), otherwise it differs. Mode selection depends only on `sha` and `cmt`, never on `result`: older runs also wrote values such as `approved-not-posted` or `skipped:merged`; read any `approved*` value as `approved`, any `skipped*` value as `skipped`, anything else as `commented`. One exception: an entry whose `result` ends in `-not-posted` (older versions wrote it when nothing was actually posted) counts as no entry, so the PR is reviewed in mode **full**, and its stored `findings` are ignored (not used for dedup or the follow-up check). This exception wins over the prefix rules above.

Each PR gets one mode:
- **full**: no entry, or `--force`. Review the whole diff.
- **incremental**: entry exists, head SHA differs from `sha` (new push). Review only the new commits (`gh api repos/$REPO/compare/<old sha>...<COMMIT>`) with the full PR diff as context, and run the follow-up check (step 4.4a).
- **dedup-only**: same SHA, but `cmt` changed (someone commented or edited). No engine run, no new review. Re-run dedup (step 4.5) of the stored `findings` against the new comments only: 👍 / reply, then update `cmt`. Never re-run for comments already seen. Then apply the Approval rules; if they allow it, approve.
- **skip**: same SHA and same `cmt`, unless the entry records a `block` that step 3b step 6 found ready to lift (then the mode is **dedup-only**, so the lift is applied), or unless an approval is still due (entry `result` is `commented`, no blocking stored finding, no open blocking own thread, and `$ME` has no `APPROVED` review at this SHA): then the mode is **dedup-only**, so the approval is posted.

## Steps

1. **Who am I**: `$ME` is already set by the access check above (`gh api user -q .login`).
2. **List**: only PRs with state `OPEN` and not draft are ever visited. If PR numbers were given in `$ARGUMENTS`, fetch exactly those with `gh pr view N -R $REPO --json number,title,author,headRefOid,isDraft,state,reviewDecision,updatedAt,labels,headRefName` (a number that does not exist is skipped as `error`, with the `gh` message in the error list). Otherwise:
   `gh pr list -R $REPO --state open --limit 100 --json number,title,author,headRefOid,isDraft,state,reviewDecision,updatedAt,labels,headRefName`
   Narrowing flags combine with AND: `--author <login>` adds `--author <login>`; `--requested` adds `--search "review-requested:@me"`. No narrowing flag means all open PRs, at most 100. `gh pr list` returns the newest first, so with more than 100 open the cap keeps the newest 100 and older PRs are not reached until some are closed. If the list returned exactly 100, say so in the report. `--limit N` must be an integer from 1 to 100, and a value above 100 is treated as 100; anything else (0, negative, not a number) prints the help block and stops.
3. **Filter** (record the skip reason for each; when several apply, the first in this order wins: `closed`, `draft`, `own PR`, labeled, `already approved`, `unchanged`, `over limit`): `isDraft == true` (always skipped, even when the number is given explicitly), `state != "OPEN"` (closed/merged, even when the number is given explicitly), `author.login == $ME` (cannot approve own PR), a label equal (case-insensitive) to `wip`, `do not review` or `hold`, or to any `--skip-label` value (reason `labeled (<label>)`), state hit with same SHA and unchanged `cmt` (unless `--force`; an entry whose `result` ends in `-not-posted` is not a state hit, see State; for a PR with a state entry whose `sha` equals `headRefOid`, compute the current `cmt` exactly as State defines it (other PRs need no `cmt` now) (inline comments, conversation comments and non-empty review bodies) and compare; a changed `cmt`, or an approval still due (see Modes), means mode **dedup-only**, not skip), PR where `$ME` already has an `APPROVED` review on the current head SHA (`headRefOid` from this step's list; `gh api repos/$REPO/pulls/N/reviews`). Apply `--limit N` after filtering, counting every PR that is not skipped (full, incremental and dedup-only alike): it keeps the N with the oldest `updatedAt`, and the rest get the skip reason `over limit`. Process oldest `updatedAt` first.
3b. **Resolve sweep** (every OPEN, non-draft PR from step 2's list not authored by `$ME`, **including PRs skipped by state, by label or by `--limit`**; PR numbers and `--author`/`--requested` still narrow the list). `COMMIT` below is the PR's head SHA (`headRefOid` from step 2). This is pass 1. Pass 2 (step 4b) repeats it after posting. Closes my own threads whose problem the author already fixed but did not mark resolved. It runs before step 4 so the approve decision in step 4.6 sees the true set of still-open findings.
   1. List threads (collect every page while `hasNextPage`, and only then filter for candidates). Shortcut: when `gh api --paginate repos/$REPO/pulls/N/comments` shows no comment with `in_reply_to_id == null` authored by `$ME`, the PR has no candidates and the GraphQL listing is skipped:
      ```bash
      gh api graphql -F o=$OWNER -F r=$NAME -F n=N -f query='query($o:String!,$r:String!,$n:Int!,$c:String){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100,after:$c){pageInfo{hasNextPage endCursor} nodes{id isResolved isOutdated viewerCanResolve path line comments(first:50){nodes{databaseId author{login} body createdAt}}}}}}}'
      ```
   2. **Candidate = all of**: `isResolved == false`, `viewerCanResolve == true`, and the **root comment** (`comments.nodes[0]`) `author.login == $ME`. Anything else is never touched: threads started by other people, threads where I only replied, threads already resolved. Skip the PR if there are no candidates.
   3. For each candidate, re-read the cited code at head `COMMIT` (`gh api repos/$REPO/contents/<path>?ref=<COMMIT>`; the file may have moved or the line shifted, find the code by content, not by the old line number; `isOutdated` only means the line changed, not that the problem is fixed). Decide:
      - **Fixed**: the problem in my root comment no longer exists in the code (fix applied, code removed, or an equivalent fix that differs from my suggestion). Resolve.
      - **Open / unsure**: problem still there, or you cannot tell. Leave it; when you cannot tell, also list it in `Needs your call`. Never resolve on the author's reply alone (a "Fixed in <sha>" reply is a hint to check, not proof).
      - **Disputed**: a later comment from someone else disagrees, asks a question, or gives a reason instead of a fix. Leave it open and list it in the report as `needs your call`. Disputed wins over Fixed: a thread that is fixed in the code but has an unanswered dispute stays open.
   4. Resolve, only after asserting the thread's root author is `$ME` right before the call:
      ```bash
      gh api graphql -F id=<threadId> -f query='mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{id isResolved}}}'
      ```
      Confirm `isResolved == true` in the response; otherwise count it as an error in the report. Post no "fixed" reply, no 👍. Record each resolved thread for Table 2 (action `resolved`, path:line, link `https://github.com/$REPO/pull/N#discussion_r<root comment databaseId>`).
   5. Remove resolved threads from the PR's stored `findings`. Threads left open that were blocking findings keep blocking approval.
   6. **Lift check**, for every PR in this list whose state entry records a `block`, even when step 2 found no candidates: if the PR is a draft or no longer open, do nothing. Otherwise check the Lifting a block rule in the Rules. Nothing critical or security left: lift it as that rule says and record the PR for Table 1 as `block lifted`; clear `block` from the entry. Still blocking: leave it. With `--dry-run` lift nothing and record `would lift block`.
   With `--dry-run`: resolve nothing, but treat the would-resolve threads as resolved when deciding the event in step 4.6. Do not print anything now; the would-resolve threads become Table 2 rows (action `would resolve`) and the disputed or unsure ones go into `Needs your call`, both in the final report (step 5).
4. **For each remaining PR.** Analysis (4.1 to 4.4a) runs in parallel: take the PRs in batches of at most 4 and give each PR to one `Agent` subagent that only reads (`gh`, no posting, no reactions, no state writes) and returns its findings as `path | line | severity | comment`, plus the CI state of the head commit (`gh pr view N -R $REPO --json statusCheckRollup`, mapped by precedence `fail` > `pending` > `pass`: `fail` if any check failed (conclusions `FAILURE`, `CANCELLED`, `TIMED_OUT`, `ACTION_REQUIRED`, `STARTUP_FAILURE`), else `pending` if any is still running, else `pass` if at least one check exists and all others are `SUCCESS`, `NEUTRAL` or `SKIPPED`; `STALE` counts as pending; for a status context (not a check run) `FAILURE` and `ERROR` count as fail and `PENDING` and `EXPECTED` as pending; a PR with no checks at all is `—`). Publishing (4.5 to 4.7) runs in the main session, one PR at a time, oldest `updatedAt` first, so state writes, rate limits and posted comments never race. Before 4.5, the main session re-fetches `headRefOid,isDraft,state` for the PR: if it is now a draft or not `OPEN`, skip it (`draft` / `closed`); if the head SHA differs from the analysed `COMMIT`, re-run its analysis once in **incremental** mode against the new head (compare the analysed `COMMIT` to the new one) and publish at the new head, never at a SHA that was not analysed; if the head changes a second time, skip it as `error` and add the line "head changed during review, rerun" to the error list (it counts toward `errors`). Then re-read the PR's existing comments (they may have changed during analysis). A PR whose analysis failed is skipped as `error` with the cause listed. If the `Agent` tool is missing, a call to it is denied, or whoever started this run said not to start agents, run 4.1 to 4.7 serially in the main session, which also computes each PR's CI state itself; the 4.1 re-fetch then counts as the re-fetch before 4.5.
   1. Re-fetch (`gh pr view N -R … --json headRefOid,isDraft,state`). Abort this PR if `isDraft` or `state != "OPEN"`. Pin the head SHA as `COMMIT`.
   2. Read context: `gh pr view N -R $REPO --json title,body,files`, `gh pr diff N -R $REPO`. Also read all existing feedback, for dedup in step 4.5: inline comments `gh api --paginate repos/$REPO/pulls/N/comments` (keep `id`, `user.login`, `path`, `line`, `body`, `in_reply_to_id`), reviews `.../pulls/N/reviews`, and conversation comments `.../issues/N/comments`. Read the Jira key from the title (`IOS-xxxxx`) and use the PR body as context, not as a checklist: a mismatch between body and code is a finding only when the code itself is wrong by the severity table. For files whose diff is not self-explanatory, read the full file at `COMMIT` via `gh api repos/$REPO/contents/<path>?ref=<COMMIT>` (no checkout, no worktree).
   3. **Review engine, in this priority order**:
      1. `swift-review` (mobileapps-ios), only if the current working directory is a git checkout of `$REPO` (its `origin` URL names `$REPO`) with the PR's head branch checked out (`git branch --show-current` equals the PR's `headRefName`) at `COMMIT`. It reviews local files, so in any other case skip to 2. Do not search other folders or create a worktree; in a normal sweep this engine does not run.
      2. Built-in pass, done by the PR's own analysis subagent (started with `subagent_type: ecc:swift-reviewer`, or `general-purpose` when `ecc` is not installed). Subagents cannot start other agents, so it does the whole review itself: Swift concurrency, ARC, retain cycles, force-unwrap, and, when the diff touches networking, webviews, deeplinks/URLs, keychain/storage, auth, payment, or logging, the checks of the `security` row too. Give it the diff, the PR body, and the severity table above; require output as `path | line | severity | comment`. With no `Agent` tool, the main session does this pass itself with the same instructions.
      Whatever engine ran, map its output onto the severity table above and drop anything that does not fit.
      **Team standards.** Once per run, before the first analysis, the main session checks whether `mobileapps-ios:swift-codegen` and `mobileapps-ios:swift-review` are in its available-skills list. If either is, it loads whichever are present with the `Skill` tool for reference only (do not run their steps, prompts, file edits or output formats), reads their rules, and pastes into every analysis prompt only the rules about code constructs the diff touches (not the whole list; leave out rules about creating files, adding lint entries, asking the user or invoking other skills), so the subagent never has to load them (do not copy the rules into this file). With no subagents, the main session applies those rules itself during its own pass. Whatever severity levels those skills use, map each finding by effect onto the severity table above; a rule about style, naming or structure is a `nit`. A rule applies wherever its own scope says; when a general rule (for example no magic literals) also covers an added line in an edited file, it applies there too: an inline accessibility identifier on an added line is a `nit` under the magic-literal rule, even in an edited file. Do not apply these rules to test files (paths containing `SwiftTesting` or ending in `Tests.swift` or `Test.swift`); the severity table still applies there. Apply these rules only to lines this PR added or changed; rules scoped to new files or new views apply only to files the PR adds. Only rules about correctness, safety, naming, structure and localization of production code count; a hardcoded user-facing string that should be localized is a `nit`. The rule against passing inline calls as arguments counts only for calls that create objects or values (initializers, factories, `make…` helpers), not for localized-string accessors or plain property reads. Formatting, whitespace, indentation, documentation-comment and lifecycle or action logging rules are never findings. Using an existing shared UI component (under `Common/LiquidGlass` or `Common/BM_Helper`) satisfies the team rule that component implements; never flag its use. A violation is a `nit`, or `risky` when the rule guards a crash (for example unsafe index subscripting). Neither skill available: add the line `Note: mobileapps-ios not installed; team standards not applied.` to the report and continue.
   4. **Verify**: for each critical/major/security/risky finding, re-read the cited code and confirm it is real and the line is in the diff. Readable means files of `$REPO` at `COMMIT` fetched with `gh api repos/$REPO/contents/<path>?ref=<COMMIT>` (or in the PR diff). To find other files such as callers you may use `gh search code` to locate them (it only indexes the default branch), but a finding is confirmed only after reading each file at `COMMIT` that way; anything else (other repositories, SDK sources, binary pods, vendored `Pods/`) is unreadable. A finding of any severity that needs unreadable code cannot be confirmed: drop it and count it as unverified (the `Unverified` line in step 5). A finding that fails a check against readable code is speculative: drop it and list it nowhere. For any other finding, drop it if it cannot be confirmed; downgrade to `nit` only if it is confirmed but low impact.
   4a. **Follow-up check** (mode **incremental** only): for each stored blocking finding, re-read the cited code at `COMMIT`. Problem gone → mark fixed, drop from `findings`. Still there → keep, and it still blocks approval. Resolving the thread is done in step 3b, not here; do not reply "fixed". Open own threads that step 3b left open also keep blocking, even when the PR has no stored `findings`. Use the result in the step 4.6 event: no remaining blocking finding and no new blocking finding → `APPROVE` (when the Approval rules allow it), even though the earlier review at the old SHA was `COMMENT`.
   5. **Dedup against existing comments** (every finding, blocking and nit, vs. comments by anyone, including bots; skip threads whose root is by `$ME`; steps 3b and 4a handle those). Match on same file (or same code, even if the line moved) and same underlying problem, not same wording. Classify each finding:
      - **Same**: existing comment already states the identical problem (and fix is equivalent or absent). Do not post a new comment. Add a 👍 to the existing comment, only if `$ME` has not already reacted (`gh api repos/$REPO/pulls/comments/<id>/reactions` — check for `+1` by `$ME`):
        `gh api -X POST repos/$REPO/pulls/comments/<id>/reactions -f content='+1'`. For an issue (conversation) comment use `issues/comments/<id>/reactions`.
      - **Partial**: same problem, but you have something real to add (concrete fix, missed impact, root cause, extra call site, correction). Do not post a new top-level comment. Reply in that thread with only the added value, no repeat of what is already said:
        `gh api -X POST repos/$REPO/pulls/N/comments/<id>/replies -f body='<text>'`. Reply to the thread root id. Add no 👍 unless it fully agrees.
      - **New**: no match. Goes into the review in step 4.6.
      When unsure whether it is the same, treat it as **New**, never as **Same** (a wrong 👍 hides a real finding). A **Same**/**Partial** finding still counts toward blocking/nit status for the approval decision in step 4.6.
   6. **Post** one review via the API (atomic, all inline) containing only the **New** findings:
      ```bash
      gh api -X POST repos/$REPO/pulls/N/reviews --input review.json
      ```
      `review.json`: `{"commit_id": COMMIT, "event": "COMMENT"|"APPROVE"|"REQUEST_CHANGES", "comments": [{"path","line","side":"RIGHT","body"}]}`. Use `start_line`/`start_side` for multi-line. Blocking body format: `**<severity>**: <problem>. <fix>.` Nit body: `nit: <text>`. If the API rejects a line (422), retry that comment as a file-level comment (`"subject_type":"file"`, no `line`); if still rejected, drop it and add a line for it to the error list (it counts toward `errors`).
      Event: `--request-changes` with a `critical` or `security` finding (New, Same, Partial or stored) → `REQUEST_CHANGES`, body `Blocking findings are inline.`, then record `result: changes-requested` and `block: <review id>`; any other blocking finding (New, Same or Partial) → `COMMENT`; otherwise `APPROVE` when the Approval rules allow it, else `COMMENT` (or no review when there is nothing to post). If there is a blocking finding but no **New** comments, skip the review call (reactions/replies already posted); do not post an empty `COMMENT` review. Nits only: post the nits with the event the Approval rules give (`APPROVE` when allowed, status `approved`; otherwise `COMMENT`). An `APPROVE` with zero comments is fine. Open own threads that step 3b left open also keep blocking, in every mode (full, incremental and dedup-only).
      Collect a link for every comment and action for Table 2: after posting, list the new review's comments (`gh api repos/$REPO/pulls/N/reviews/<review id>/comments`, keep `html_url`); for a 👍 or a reply use the `html_url` of the existing comment or the returned reply.
      With `--dry-run`: collect the would-be `review.json`, the 👍 reactions and the replies (comment id + text) per PR for the tables; post nothing, write no state.
   7. Write the state entry (`result: approved` if approved, else `commented`, also when nothing was posted or the PR had no findings), with the fresh `cmt` (re-fetch after posting, so your own comments do not count as new next run) and the current `findings`.
4b. **Resolve pass 2.** Skipped with `--dry-run`. After every PR is published, run step 3b again on the PRs touched this run (same candidates, same checks), so a thread whose fix was only confirmed during the review is not left open. Same rules: root comment is mine, `viewerCanResolve`, fix verified in the code at head, never on an author's reply alone.
5. **Report** (chat output). Same shape every run. Inside the report, the only text before Table 1 is the header line and then the `Note:` lines, one line each, with nothing else. Exact wording, printed in this order when they apply: `Note: <the preflight WARN text>`, `Note: repo question not asked; used <owner/repo>.`, `Note: Agent tool unavailable or not allowed; analysis ran serially.`, `Note: mobileapps-ios not installed; team standards not applied.`

   Line 1: `Reviewing as: <login> · Repo: <owner/repo> · Flags: <none | flags given, as typed, in the order given>`

   **Table 1, one row per PR** (every PR listed in step 2 except drafts and own PRs, which go into the two summary lines below the table):

   | PR | Status | CI | Findings | Comments |
   |---|---|---|---|---|
   | #101 · Fix cart crash<br>gdncomm-aditya-h | commented | fail | 1 major, 2 nits | [1](url) [2](url) [3](url) |
   | #98 · Update footer<br>jane-doe | approved | pass | — | — |
   | #90 · Refactor cart<br>gdncomm-aditya-h | skipped (unchanged) | — | — | — |

   Skipped (draft): 3 · #2149, #3303, #3485
   Skipped (own PR): 2 · #3540, #3552

   - The two summary lines come right after Table 1, one line each, only when the count is not 0: `Skipped (draft): <n> · #<number>, #<number>, …` and `Skipped (own PR): <n> · #<number>, …`. PR numbers only, no titles, ordered by number. Drafts and own PRs never get a Table 1 row.
   - Row order: reviewed PRs first (status `approved`, `commented`, `changes requested`, `block lifted`, `no findings`), then skipped PRs, each group by `updatedAt` from step 2's list, oldest first.
   - PR: `#<number> · <title>`. The 40-character limit applies to the title only: a longer title is cut to its first 39 characters, trailing whitespace removed, plus `…`. A line break (`<br>`) then puts the PR author's login on a second line, exactly as `gh` returns it (`author.login` from step 2's list, for example `gdncomm-aditya-h`), with no `@` and no `by`. Every row has it, skipped PRs too. A PR whose author is missing (deleted account) shows `ghost`.
   - Status, exactly one of: `approved`, `commented`, `changes requested`, `block lifted`, `no findings`, `skipped (<reason>)`. Skip reasons, exactly: `closed`, `already approved`, `unchanged`, `labeled (<label>)`, `over limit`, `error` (`draft` and `own PR` use the summary lines, not rows; a PR that turns into a draft during the run is added to the draft line). Any PR where a 👍 or reply was posted but no review (dedup-only, or all findings already raised by others), whatever its mode, shows `commented`. With `--dry-run`, `approved` and `commented` read `would approve` and `would comment`; `no findings` stays `no findings`, also for an incremental PR whose earlier findings are now fixed and that has nothing new.
   - CI, exactly one of: `pass`, `fail`, `pending`, `—` (also `—` for skipped PRs).
   - Findings: counts every verified finding of this run (New, Same and Partial), by severity, most severe first, as `<n> <severity>` (`nit` plural `nits`), comma separated; `—` when none, and for every skipped PR.
   - Comments: the numbers of this PR's Table 2 rows, each a link to that comment; `—` when none. With `--dry-run` there are no links, so show the plain row numbers separated by spaces, for example `1 2 3`.

   **Table 2, one row per comment or action:**

   | # | PR | Severity | File:line | Problem | Action | Link |
   |---|---|---|---|---|---|---|
   | 1 | #101 | major | Foo.swift:42 | Retain cycle in closure | posted | url |
   | 2 | #101 | nit | Bar.swift:10 | Naming | 👍 | url |
   | 3 | #98 | — | Baz.swift:7 | Earlier comment, now fixed | resolved | url |

   - `#` numbers rows from 1 across the whole run. Rows sorted by severity (`critical`, `major`, `security`, `risky`, `nit`), then by PR number, then by file path, then by line; rows with severity `—` (resolved threads) come last, by PR number, then file path, then line. File path means the full repository path, used for sorting only; the `File:line` cell shows the file name only, as in the example (`Foo.swift:—` for a comment that fell back to a file-level comment after a 422).
   - Severity, exactly one of: `critical`, `major`, `security`, `risky`, `nit`; `—` for a resolved thread. A comment dropped after a 422 keeps its real severity. Findings dropped in step 4.4 verification or as speculative are not listed anywhere.
   - Action, exactly one of: `posted`, `👍`, `replied`, `resolved`, `dropped (<why>)`. With `--dry-run` use `would post`, `would 👍`, `would reply`, `would resolve`, and `—` for Link.
   - Every row except `dropped` and dry-run rows has a clickable URL. Empty cells show `—`.
   - Problem is one short sentence in plain English.

   **Needs your call** (only when there are disputed or unsure threads, same format every time; Why is one short sentence):

   | PR | Thread | Why | Link |
   |---|---|---|---|

   After the tables, one totals line. `reviewed` counts PRs with status `approved`, `commented`, `changes requested`, `block lifted` or `no findings` (or `would approve` / `would comment` / `would request changes` / `would lift block` in a dry run); `skipped` counts every other PR from step 2: drafts, own PRs, `unchanged`, `already approved`, labeled, `over limit`, `closed` and `error` PRs (so `reviewed + skipped` is the number of PRs listed in step 2): `Totals: <n> reviewed · <n> skipped · <n> posted · <n> 👍 · <n> replied · <n> resolved · <n> errors` (`errors` is the number of lines in the error list below the totals). With `--dry-run` the line starts `Totals (dry run, nothing posted):` and the action words become `would post`, `would 👍`, `would reply`, `would resolve`, each counting its Table 2 rows. If the 100-PR cap was hit, add `Cap of 100 reached; more PRs may be open.` Then list API errors, one per line, with the PR number. Then, only when step 4.4 dropped findings because they needed code not readable through `gh`, one line `Unverified (not posted): <n> · #<number>, #<number>, …` (also in a dry run), where `<n>` is the number of dropped findings.

   If there was nothing to review (no PRs, or every PR skipped), print the header line, Table 1 with the skipped rows if any, the summary lines, and one line saying why. Do not print an empty Table 2. When PRs were reviewed but Table 2 has no rows (nothing posted, reacted to, replied to or resolved), omit Table 2 and print the line `No comments or actions.` in its place.
6. **Run log.** Unless `--dry-run`, write to `<flow home>/state/review-open-prs/last-run.md`, overwriting the previous run: the header line, the date, Table 2 (or the one line saying why there was nothing to review), and `Needs your call` when it is not empty. Create the folder if missing.

## Guardrails

- Never review a draft, non-`OPEN`, own or labeled-to-skip PR. Re-check `isDraft`/`state` and the head SHA right before posting (the re-fetch in step 4, before 4.5) and skip that PR if it changed.
- Never merge, never push, never edit PR branches, never dismiss existing reviews. Resolve only threads whose root comment is mine (`$ME`), only via step 3b and only when the fix is verified in code; never resolve another person's thread, a thread I only replied in, or one with an unanswered dispute. Never un-resolve anything. Replying to a thread is allowed only for a **Partial** dedup match (step 4.5); never reply just to agree or to argue.
- Never post a second review for the same SHA, except the approval after an earlier `COMMENT`-only review (Approval rules). 👍 reactions and **Partial** replies on existing threads are not reviews and do not count.
- Never 👍 your own comments, and never 👍 a comment you are unsure matches.
- Approve when the Approval rules allow it. Never approve if any blocking finding exists or if verification (step 4.4) could not run.
- No follow-up questions: never end a run by asking whether to approve, re-review or re-run anything; apply the rules and report. The only question is the repo question at the start.
- Post as the logged-in `gh` user only. If `gh auth status` fails, stop and say so.
- Subagents never post, react, resolve or write state; only the main session does.
- Always print the `Reviewing as:` line and the tables in the fixed format of step 5. Do not invent status, severity or action words.
- Comments are written for teammates: normal English, specific, with a concrete fix.
