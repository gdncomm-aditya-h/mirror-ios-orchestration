---
name: audit-changes
description: audit-changes - Run an audit loop, a review loop, a code-review loop and a security-review loop over the current changes (git diff, staged and unstaged, plus untracked files) and fix the findings that matter. Never commits or pushes. Use from ticket-to-pr, or for "audit and review my changes" and /audit-changes.
---

# audit-changes

Scope = the changes only (`git status`, `git diff HEAD`, untracked files). Not the whole repo. Pass this scope to every audit and review call.

## Engines
- Audit: `ponytail:ponytail-audit`. Review: `ponytail:ponytail-review`.
- If the `ponytail` plugin is not installed: use the `ecc:code-reviewer` agent for loops 1 and 2, or `swift-review` for Swift files. Say once which engine you used.
- Code review (loop 3): the built-in `/code-review`, local mode only. Never `ultra`: it is cloud-only and not available everywhere.
- Security review (loop 4): `/security-review:security-review` from the `security-review` plugin. Always use the plugin-qualified name, because Claude Code has its own built-in `/security-review`. It is required: there is no fallback.

## Severity tiers
Map every finding to one tier:
- **must fix**: bug, security hole, data loss, breaks callers or tests. Any High or Critical security-review finding.
- **should fix**: real risk or quality problem. Missing test for risky code, slow path, needless code.
- **nice to have**: style, polish, optional cleanup.

## Who fixes
Every loop below triages in this session. Who edits depends on the size of that round's must fix and should fix findings:
- At most 2 findings, all in 1 file: fix them here.
- Anything larger: a review-fix sub-agent edits, so the edits and their output stay out of this session's context. Launch it with the `Agent` tool (`general-purpose`, foreground). Pass the review-fix pick as the tool's `model` and `effort` arguments when the engineer made one (`ticket-to-pr` section 1, step 8); else pass nothing.
- The brief names the worktree path (every command runs in it, with absolute paths), each finding with its file, line and tier, and the rules: fix only these findings, follow the codebase pattern, use the repo's codegen skills (`swift-codegen` for Swift), build and test only on the slot's simulator, never commit, push or post, never ask the engineer anything (return `BLOCKER: <failure>, <error line>, <recommended fix>`). It returns at most 15 lines: files changed, findings not fixed and why.
- Check its work with `git status --short` and `git diff --stat`, never on the report alone. Send a follow-up round to the same sub-agent with `SendMessage`.
- No `Agent` tool, or this skill already runs inside a sub-agent: fix here and say so.

## Loop 1: audit
1. Run the audit engine on the changes. Tell it to limit scope to the changes and to label each finding must fix / should fix / nice to have.
2. Stop the loop when the result is "good to ship", or only nice to haves remain.
3. Otherwise fix every must fix and should fix finding, then go to step 1. Do not fix nice to haves: they widen the diff. List them.
4. Cap: 2 rounds when called from `ticket-to-pr`, 5 when run on its own. If still not clean, stop and report what remains.

## Loop 2: review
Same as loop 1 with the review engine. Same tiers, same stop rule, same cap.

## Loop 3: code review
Run `/code-review` with no range, so it reviews the working tree (the ticket's work is uncommitted until the PR step; a commit range would be empty). Same tiers, same stop rule, same cap. Map its findings by what they say: a correctness or safety finding is must fix, a risk or quality finding is should fix, the rest nice to have. It reports no fixed severity names.

## Loop 4: security review
1. Run `/security-review:security-review` on the same diff, naming the changes as its scope. Tell it to label each finding with its severity (High, Medium, Low). Medium is should fix, Low is nice to have.
2. A tool or fetch failure (the plugin prompt is downloaded when the command runs, so it fails offline) is a failed review, never a pass. Say so, and do not go on to step 4.
3. Fix every High and Critical finding, then run the loop again on the new diff. Same cap. A High or Critical left after the cap is a blocker: stop and report it.
4. When the last run shows no High or Critical finding, run `python3 <scripts>/ticket_gate.py record-review <KEY> <high> [<code_review>]` inside the worktree, with the number of High and Critical findings (0) and optionally the number of must fix findings still open from loop 3. Skip this when there is no ticket key. The gate ties the record to the exact files: any later edit makes `mark-verified` refuse until this skill runs again.
Run loop 4 last, after every fix from loops 1 to 3, so the record matches the final files.

## After all loops
Report in a few lines: rounds run per loop, what was fixed, the nice to haves left unfixed, and anything still must fix or should fix. This skill never commits or pushes. Run on its own, you may then offer to commit and push; do not do it before the user says yes. Called from `ticket-to-pr`, just return the report.
