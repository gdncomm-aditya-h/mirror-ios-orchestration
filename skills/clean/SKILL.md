---
name: clean
description: clean - Free disk used by the iOS ticket flow. Shows what can go and how much space it frees, then deletes only what the engineer confirms. Cuts oversize build logs, removes old ticket evidence (never for a ticket with an open PR, a claimed slot or an armed gate) and, only when picked, clears DerivedData and package clones of free worktree slots. Use for "free disk space", "clean the flow", "evidence is huge", or /clean.
argument-hint: [--repo owner/repo] [--older-than DAYS] [--log-max-mb MB]
---

# clean

Scripts are in `<skill_dir>/../../scripts/` (`<skill_dir>` is the base directory shown when this skill loads). Run from inside a checkout of the repo so the slot pool is found. Never delete anything by hand: every deletion goes through `clean.py` or `ticket_slots.py clean-cache`.

1. Preflight: `python3 <scripts>/doctor.py --preflight --need git,gh`. Silent means ready. A `BLOCKER:` line means this skill cannot run: show it with its fix and stop. `WARN:` lines: mention once and continue.
2. Dry run: `python3 <scripts>/clean.py [--repo owner/repo] --categories logs,evidence,pr-reply [--older-than DAYS] [--log-max-mb MB]`. It deletes nothing without `--apply`. Print its table as it is. If the evidence row says it could not ask GitHub, say so: no evidence folder is removed in that case.
3. App repos only: run `python3 <scripts>/slot_health.py [--repo owner/repo]` and list the slots whose Status is `free` with their DerivedData size. A slot that is not free is never offered.
4. Ask once with `AskUserQuestion` (multi select) which categories to apply. Offer `logs` and `evidence` preselected, with the size each frees. Offer each free slot separately, not preselected, and say that the next build in that slot is a full build. A repo without slots has no slot options. When the dry run lists a `pr-reply` row with an item (the worktree the PR skills used before they moved to slots), offer `pr-reply` too, not preselected; it is removed only when it has no uncommitted changes.
5. Run `python3 <scripts>/clean.py --apply --categories <chosen> [--slots <letters>] [same flags as step 2]`. Nothing chosen: stop without running it.
6. Report the table it prints and the bytes freed. If `clean-cache` refused a slot, show its reason.
