import unittest

from gitfixture import SCRIPTS

REVIEW = (SCRIPTS.parent / "skills" / "review-open-prs" / "SKILL.md").read_text()


class ReviewSkillTextTest(unittest.TestCase):
    def test_request_changes_flag_is_documented_and_opt_in(self):
        self.assertGreaterEqual(REVIEW.count("--request-changes"), 4)
        self.assertIn("never implied", REVIEW)

    def test_approving_is_the_default_and_has_no_flag(self):
        self.assertNotIn("--approve", REVIEW)

    def test_the_old_blanket_ban_is_gone(self):
        self.assertNotIn("Never `REQUEST_CHANGES`", REVIEW)

    def test_only_critical_and_security_request_changes(self):
        self.assertIn("`major` and `risky` findings never request changes", REVIEW)

    def test_a_block_can_be_lifted_without_flags_and_by_dismissal(self):
        for text in ("on every run and with no flag", "/dismissals", "block lifted", "changes-requested",
                     "Only a review whose id is recorded as `block`"):
            self.assertIn(text, REVIEW)


SKILLS = SCRIPTS.parent / "skills"


def text(name):
    return (SKILLS / name / "SKILL.md").read_text()


class PrSlotTextTest(unittest.TestCase):
    def test_test_runs_use_the_selected_suites_not_module_folders(self):
        self.assertIn("select_suites.py", text("verify-ticket"))
        self.assertIn("Never run a whole module folder", text("verify-ticket"))
        for name in ("ticket-to-pr", "verify-ticket"):
            self.assertNotIn("-f <module>", text(name), name)

    def test_the_base_runs_only_for_red_tests(self):
        self.assertNotIn("module_gate.py snapshot", text("ticket-to-pr"))
        for needed in ("No red test", "base_park.py park <KEY>", "base_park.py restore <KEY>", "Rebuild"):
            self.assertIn(needed, text("verify-ticket"))

    def test_review_fixes_go_to_a_sub_agent_above_the_limit(self):
        self.assertIn("At most 2 findings, all in 1 file", text("audit-changes"))
        self.assertIn("Who fixes", text("reply-pr-comments"))
        self.assertIn("review-fix sub-agent", text("pr-watch"))

    def test_parts_do_not_clobber_each_other(self):
        self.assertIn("skip steps 1 and 2", text("wrap-up"))
        self.assertIn("never start a part while an earlier part is `pr open`", text("ticket-to-pr"))
        self.assertIn("do not run `enrich-plan` in Finalize mode", text("ticket-to-pr"))
        self.assertIn("ticket_slots.py --repo <owner>/<repo> simulator <KEY>", text("testforge-verify"))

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

    def test_clean_offers_the_retired_worktree(self):
        self.assertIn("pr-reply", text("clean"))


class SizeCheckTextTest(unittest.TestCase):
    CARD = ("Leave as is (one PR)", "Several PRs in this ticket", "Subtasks", "Other")

    def test_ticket_to_pr_checks_size_twice_and_splits(self):
        t = text("ticket-to-pr")
        for s in (*self.CARD, "Manual (Recommended)", "Automatic", "## Parts", "`todo`", "`in progress`", "`pr open`",
                  "`merged`", "<prefix>/<type>/<KEY>-part-<n>", "~/.claude/ios-ticket-flow/parts/<KEY>/part-<n>.patch",
                  "diff_size.py --base origin/<base>", "rekey", "mark-active <NEW>", "createJiraIssue", "Sub-task",
                  "never moved", "(part n/N)", "labels, components, fix versions, priority and epic"):
            self.assertIn(s, t)
        card = [t.index(f"{n}. `{o}") for n, o in enumerate(self.CARD, 1)]
        self.assertEqual(card, sorted(card))

    def test_plan_estimates_lines(self):
        self.assertIn("Est. lines", text("plan-from-ticket"))

    def test_wrap_up_handles_parts(self):
        t = text("wrap-up")
        for s in ("## Parts", "`merged`", "Part <n+1> of <N> is next: run /ticket-to-pr <KEY>",
                  "not the last part", "Automatic"):
            self.assertIn(s, t)

    def test_flow_config_sets_the_cap(self):
        self.assertIn("sizeCap", text("flow-config"))


HUMANIZE = "If the humanizer skill is installed, run it on this text before posting; if not, post it as is."


class SplitSafetyTextTest(unittest.TestCase):
    def test_split_patches_keep_binary_files(self):
        self.assertIn("git diff --binary", (SCRIPTS.parent / "skills" / "ticket-to-pr" / "SKILL.md").read_text())

    def test_wrap_up_guards_a_package_part_worktree(self):
        self.assertIn("`state` does not list package worktrees", (SCRIPTS.parent / "skills" / "wrap-up" / "SKILL.md").read_text())


class HumanizerTextTest(unittest.TestCase):
    def test_prose_skills_humanize_when_installed(self):
        for name in ("ticket-to-pr", "reply-pr-comments", "review-open-prs", "plan-from-ticket", "enrich-plan",
                     "publish-doc"):
            self.assertIn(HUMANIZE, text(name), name)

    def test_setup_and_doctor_recommend_it(self):
        self.assertIn("humanizer", text("setup"))
        self.assertIn("humanizer", text("flow-doctor"))

    def test_not_applied_to_reports(self):
        self.assertNotIn("humanizer", text("wrap-up"))


class ReviewFixTextTest(unittest.TestCase):
    def test_package_rekey_leaves_the_worktree_first(self):
        t = text("ticket-to-pr")
        self.assertIn("leave the worktree before `rekey`", t)
        self.assertIn("re-enter at the `worktree` path `rekey` prints", t)

    def test_subtask_patches_have_a_path_and_are_applied(self):
        t = text("ticket-to-pr")
        self.assertIn("~/.claude/ios-ticket-flow/parts/<SUBTASK>/part-1.patch", t)

    def test_parts_table_records_each_branch_and_wrap_up_matches_it(self):
        self.assertIn("`Part`, `Key`, `Branch`, `Scope`", text("ticket-to-pr"))
        self.assertIn("whose `Branch` equals the merged PR's `headRefName`", text("wrap-up"))

    def test_changed_line_coverage_reaches_the_pr_body(self):
        self.assertIn("Return the coverage block with the table", text("verify-ticket"))
        self.assertIn("the coverage block", text("ticket-to-pr").split("In the PR body put:")[1].split("\n")[0])

    def test_slot_with_leftover_edits_is_never_used(self):
        self.assertIn("leftover edits", text("reply-pr-comments"))


if __name__ == "__main__":
    unittest.main()


SHIP = (SCRIPTS.parent / "skills" / "ticket-to-pr" / "SKILL.md").read_text()


class ShipSkillTextTest(unittest.TestCase):
    def test_model_and_effort_card_defaults_to_keep_current_and_reaches_the_sub_agent(self):
        for text in ("four questions", "planning, implementation, review fixes, verify", "Keep current (Recommended)", "set_session_model", "`model` and `effort` arguments", "headless or delegated run"):
            self.assertIn(text, SHIP)
