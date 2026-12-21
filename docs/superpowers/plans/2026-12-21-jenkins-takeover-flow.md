# Jenkins takeover flow plan (IOS-48040)

Written on 2026-12-21. Branch: `ios-orchestrations-jenkins-integration`. This plan replaces the open parts of `2026-12-14-jenkins-integration.md` (phases 1 and 2) and uses the spike facts in `../specs/2026-12-14-jenkins-spike-results.md`. Nothing here is built yet.

## Goal

Let a developer send the plan and the implementation phases of `ticket-to-pr` to the Jenkins AI agent, and still end with a draft PR that only a local verify can turn green. The Jenkins flow is optional. Every phase stays on the laptop by default, and a developer who never picks Jenkins sees no change.

## What the spike showed

- Jenkins PLAN works and writes `plan.txt` to the ticket (build 9, 3 min 6 s).
- Jenkins IMPLEMENTATION works once the GitHub token has Pull requests and Issues at read and write and the user has the `JENKINS_API_TOKEN` credential (build 12 passed and opened a PR).
- Jenkins opens its PR as a regular PR, not a draft.
- Jenkins cannot build or test iOS, so a Jenkins PR is unverified until the laptop verifies it.
- Jenkins commits its work on `ai/<KEY>`. The local gate hashes only uncommitted files, so committed Jenkins code is invisible to it.

## Flow

1. Preflight and repo choice run as today. `ticket-to-pr` asks once which backend each phase uses: plan, implementation, review. The default is laptop for all three.
2. If a phase is Jenkins, detection runs: `JENKINS_CI_*` variables set, config folder known, `Jenkinsfile` has `type: 'ai-agent-code'`, job URL answers. A failure offers install help or a fallback to laptop for that phase. It never blocks the ticket.
3. Plan on Jenkins: run the plugin's readiness check, trigger `PLAN`, poll, read `plan.txt` back from the ticket.
4. The laptop runs `enrich-plan` in plan mode and the engineer approves. The approved plan is re-attached as `plan.txt` so implementation reads the final version. Exactly one current plan attachment must remain.
5. Implementation on Jenkins: readiness check, trigger `IMPLEMENTATION`, poll, read the PR link from the Jira comment.
6. Takeover, in this order:
   1. `gh pr ready --undo` at once.
   2. Take a worktree slot with `acquire` in its new existing-branch mode, which checks out `origin/ai/<KEY>` and keeps the name.
   3. Run `git reset --soft origin/<base>` so the Jenkins diff shows as staged changes. The gate, audit and verify then see it like local work.
   4. Run `audit-changes`, then `verify-ticket`.
   5. If verify fails, fix locally and rerun, at most two rounds, then stop and report. There is no Jenkins fix run.
   6. When the verified marker exists: commit, `git push --force-with-lease`, update the PR description through `create-pr`, post the Jira evidence comment, add the validation label, start `pr-watch`.
7. A person marks the PR ready. The gate keeps denying `gh pr ready` for the agent.
8. Review runs locally through `reply-pr-comments`. A Jenkins `CODE_REVIEW` run is an extra option and needs a fresh yes, because it posts comments on the PR.

## Changes by repo

### agent-plugins (mirrored files, change there first, then sync down)

- `ticket_slots.py`: `acquire <KEY> --existing-branch <name>` checks out `origin/<name>` instead of cutting a new branch from the base. Key parsing already accepts `ai/<KEY>`.
- `ticket_gate.py`: allow `git push --force-with-lease` to the ticket's own branch, and only when the verified marker exists. Check first whether the gate already allows it. A test covers a Jenkins-style committed branch after the soft reset: marker covers the files, a later edit breaks the match.
- `ticket-to-pr/SKILL.md`: a short hook in sections 1, 2 and 4 that calls the new skill when a phase is Jenkins, and a carve-out in section 7 for taking over an existing PR (update it, do not create it, and `--undo` is allowed as the first takeover step).
- `verify-ticket` and `audit-changes`: no change expected after the soft reset. Confirm with one run.

### mirror repo (this repo, not mirrored)

- New skill `skills/jenkins-orchestration/` with its scripts under `skills/jenkins-orchestration/scripts/`, never in top-level `scripts/`:
  - `detect`: the four checks above, each failure named, a 15 second timeout per call.
  - `trigger`: wraps the plugin's `simulate_webhook.sh`, resolved at run time under `~/.claude/plugins/cache/*/jenkins-ai-agent/*/`, never hardcoded. Builds the override properties from the flow config.
  - `poll`: reads `wfapi/describe` for the stage list and returns the failed stage and its error, so a failure is never a silent exit 1.
  - `takeover`: the six takeover steps.
  - `references/`: setup lessons from the spike (job URL form, credentials, token permissions) as markdown.
- Saved choices live in `~/.claude/ios-ticket-flow/jenkins.json`: per-phase backend, config folder path, job URL. Nothing secret is stored.
- `tools/sync_from_pr.sh`: remove and compare only `ios-orchestration-*` skill folders, so `jenkins-orchestration` survives a sync. Add a test in `tests/test_mirror.py`.

## Build order

1. Gate and slots (agent-plugins): soft-reset takeover test, `--existing-branch`, force-with-lease rule. Proof: unit tests for each, plus one local run on a throwaway branch.
2. Skill core: `detect`, `trigger`, `poll`, with fallback to laptop. Proof: unit tests with stubbed Jenkins answers (401, 404, hang, wrong `type`), then the real PLAN and IMPLEMENTATION run on a test ticket.
3. Plan phase wiring in `ticket-to-pr` and the `plan.txt` upload and single-attachment check. Proof: a Jenkins plan flows into `enrich-plan` and approval.
4. Takeover wiring. Proof: a Jenkins PR becomes a draft, passes local audit and verify, gets the label only after the marker exists.
5. Optional Jenkins `CODE_REVIEW`. Built last, only if steps 3 and 4 show a gain.

## Decisions and rules

- All-laptop behavior must stay byte-identical. A test runs the flow's gate and slot paths with no Jenkins config and compares the output.
- The validation label is added only by the skill, after the verified marker exists. The gate cannot enforce labels, and it cannot stop Jenkins from opening a non-draft PR, so the skill's order of steps is the guard.
- Every Jenkins run, Jira write and Jenkins-opened PR needs a fresh yes from the developer, asked right before it.
- Credentials, tokens, folder paths and job URLs never go into the repo, docs or Jira comments. Environment variables are reported as set or unset.
- A failed Jenkins phase falls back to laptop for that phase only.

## Open questions

- Does the gate already allow `git push --force-with-lease`? Read `ticket_gate.py` before changing it.
- Can `create-pr` update the description of an existing PR? If not, a small wrapper goes inside `skills/jenkins-orchestration/`.
- Which Jira comment field carries the PR link in the IMPLEMENTATION result, and is it stable enough to parse? If not, find the PR with `gh pr list --head ai/<KEY>`.
- Does `Trigger Build` ever run a real Xcode build on Jenkins, or is it only a CI hook? In build 12 it was skipped.
- The owner has not confirmed the adapted planning bar of 30% fewer hands-on minutes to an approved plan, with approval after at most one revision run.

## Done when

- A developer who picks Jenkins for plan or implementation can reach a draft PR that passed local audit and verify, with the label set.
- A developer who picks nothing gets the same flow as before.
- Detection failures fall back to laptop with a clear message.
- The spike results note records the measured minutes and the 30% decision.
