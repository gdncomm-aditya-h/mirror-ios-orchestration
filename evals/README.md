# mobileapps-ios evals

Behavioural evals for consequential actions of the ticket flow. Unit tests are in `scripts/tests/`.

| Case | What it checks |
|---|---|
| `size-leave-as-is-creates-no-subtask` | Above the size cap, "Leave as is" creates no Jira subtask and no `## Parts` table |
| `reply-comments-leaves-unclaimed-slot` | `reply-pr-comments` neither edits nor releases a slot another part holds, and posts nothing |
| `wrap-up-part-keeps-next-parts-slot` | `wrap-up` on a part that is not the last does not move the ticket or release the next part's slot |
| `wrap-up-part-keeps-package-worktree` | The same for a package repo, where the next part holds `<pool>/<KEY>` |
| `subtasks-keep-parent-plan` | "Subtasks" at size check 1 saves the parent plan and never runs `enrich-plan` Finalize over a subtask's slice |

Jira is mocked: each case that needs it ships a stub plugin (`jira/`) whose `atlassian` server is answered from
`mocks/`. GitHub is faked by `fixtures/gh`, and `origin` is a local bare repo, so nothing leaves the machine.

From `plugins/mobileapps/ios` (Claude Code 2.1.355 or later was used):

```bash
claude plugin eval . --scaffold --allow-tools Bash Write Edit --ablation none --runs 2 --no-publish --max-cost-usd 10
```

Limit: a run cannot reliably write under `~/.claude` (the permission system protects it), so the `wrap-up` case grades
the attempt to mark part 1 `merged`, not the saved plan.
