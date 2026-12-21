import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from gitfixture import SCRIPTS, env, git, make_repo

GATE = str(SCRIPTS / "ticket_gate.py")


class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.repo = make_repo(self.tmp.name, "app")
        git(self.repo, "checkout", "-q", "-b", "adit/improvement/IOS-1", e=env(self.home))
        (self.repo / "a.txt").write_text("one\n")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args):
        return subprocess.run([sys.executable, GATE, *args], cwd=self.repo, capture_output=True, text=True,
                              env=env(self.home))

    def verify(self, high="0"):
        self.cli("record-review", "IOS-1", high)
        return self.cli("mark-verified", "IOS-1")

    def hook(self, tool, tool_input, cwd=None):
        r = subprocess.run([sys.executable, GATE], input=json.dumps(
            {"cwd": str(cwd or self.repo), "tool_name": tool, "tool_input": tool_input}),
            capture_output=True, text=True, env=env(self.home))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"] if r.stdout.strip() else "allow"

    def bash(self, cmd):
        return self.hook("Bash", {"command": cmd})

    def test_mark_verified_needs_a_clean_review_of_these_files(self):
        self.cli("mark-active", "IOS-1")
        r = self.cli("mark-verified", "IOS-1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no security review", r.stderr)
        r = self.verify(high="2")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("2 High or Critical", r.stderr)
        self.assertEqual(self.verify().returncode, 0)
        self.cli("clear", "IOS-1")
        self.cli("mark-active", "IOS-1")
        self.cli("record-review", "IOS-1", "0")
        (self.repo / "a.txt").write_text("two\n")
        r = self.cli("mark-verified", "IOS-1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("changed since the security review", r.stderr)

    def test_macro_files_added_after_the_review_do_not_block_mark_verified(self):
        self.cli("mark-active", "IOS-1")
        self.cli("record-review", "IOS-1", "0")
        (self.repo / "BlibliMobile-iOS" / "Sub" / "macros").mkdir(parents=True)
        (self.repo / "BlibliMobile-iOS" / "Sub" / "macros" / "m1.json").write_text("{}\n")
        self.assertEqual(self.cli("mark-verified", "IOS-1").returncode, 0)
        self.cli("clear", "IOS-1")
        self.cli("mark-active", "IOS-1")
        self.cli("record-review", "IOS-1", "0")
        (self.repo / "b.txt").write_text("new\n")  # a non-macro file still invalidates the review
        self.assertNotEqual(self.cli("mark-verified", "IOS-1").returncode, 0)
        self.cli("clear", "IOS-1")
        self.cli("mark-active", "IOS-1")
        (self.repo / "BlibliMobile-iOS" / "Sub" / "macros" / "m2.json").write_text("{}\n")
        self.cli("record-review", "IOS-1", "0")
        (self.repo / "BlibliMobile-iOS" / "Sub" / "macros" / "m2.json").write_text("changed\n")  # an edit to a reviewed macro is not exempt
        self.assertNotEqual(self.cli("mark-verified", "IOS-1").returncode, 0)

    def test_editing_or_deleting_a_committed_macro_blocks_mark_verified(self):
        macro = self.repo / "BlibliMobile-iOS" / "macros" / "old.json"
        macro.parent.mkdir(parents=True)
        macro.write_text("{}\n")
        git(self.repo, "add", "-A", e=env(self.home))
        git(self.repo, "commit", "-q", "-m", "macro", e=env(self.home))
        for change in (lambda: macro.write_text("changed\n"), macro.unlink):
            self.cli("clear", "IOS-1")
            git(self.repo, "checkout", "-q", "--", str(macro), e=env(self.home))
            self.cli("mark-active", "IOS-1")
            self.cli("record-review", "IOS-1", "0")
            change()  # a committed macro was not in the review record: it is not exempt
            self.assertNotEqual(self.cli("mark-verified", "IOS-1").returncode, 0)

    def test_symlink_and_clean_filter_files_can_be_committed_once_verified(self):
        env_ = env(self.home)
        git(self.repo, "config", "filter.up.clean", "tr a-z A-Z", e=env_)
        git(self.repo, "config", "filter.up.smudge", "cat", e=env_)
        (self.repo / ".gitattributes").write_text("*.up filter=up\n")
        git(self.repo, "add", ".gitattributes", e=env_)
        git(self.repo, "commit", "-q", "-m", "attrs", e=env_)
        self.cli("mark-active", "IOS-1")
        (self.repo / "f.up").write_text("abc\n")  # git stores ABC: the blob differs from the disk bytes
        (self.repo / "link").symlink_to("a.txt")  # git stores the target path
        self.verify()
        git(self.repo, "add", "-A", e=env_)
        self.assertEqual(self.bash("git commit -m x"), "allow")
        (self.repo / "f.up").write_text("changed\n")  # an edit after verification is still denied
        git(self.repo, "add", "-A", e=env_)
        self.assertEqual(self.bash("git commit -m x"), "deny")

    def test_macro_exemption_is_anchored_to_the_app_folder(self):
        self.cli("mark-active", "IOS-1")
        self.cli("record-review", "IOS-1", "0")
        (self.repo / "macros").mkdir()
        (self.repo / "macros" / "m.json").write_text("{}\n")  # a macros/ folder elsewhere is not exempt
        self.assertNotEqual(self.cli("mark-verified", "IOS-1").returncode, 0)

    def test_record_review_needs_counts(self):
        self.assertNotEqual(self.cli("record-review", "IOS-1").returncode, 0)
        self.assertNotEqual(self.cli("record-review", "IOS-1", "x").returncode, 0)
        self.assertEqual(self.cli("record-review", "IOS-1", "0", "3").returncode, 0)

    def test_passive_without_marker(self):
        for cmd in ("git commit -m x", "git push", "git stash", "gh pr create"):
            self.assertEqual(self.bash(cmd), "allow", cmd)

    def test_commit_needs_verified_then_hash(self):
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.bash("git commit -m x"), "deny")
        self.verify()
        self.assertEqual(self.bash("git commit -m x"), "allow")
        (self.repo / "a.txt").write_text("two\n")
        self.assertEqual(self.bash("git commit -m x"), "deny")

    def test_jenkins_branch_after_soft_reset_is_gated_like_local_work(self):
        # Jenkins commits its work on ai/<KEY>. Committed, it is invisible to the gate (no changed file to hash),
        # so the takeover soft-resets to the base and the gate then covers it like local work.
        e = env(self.home)
        (self.repo / "a.txt").write_text("jenkins\n")
        git(self.repo, "add", "-A", e=e)
        git(self.repo, "commit", "-q", "-m", "jenkins work", e=e)
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.verify().returncode, 0)
        marker = self.home / "state" / "gate" / "verified" / "IOS-1"
        self.assertNotIn("a.txt", json.loads(marker.read_text()))  # verified, yet it covers none of Jenkins's files
        self.cli("clear", "IOS-1")
        git(self.repo, "reset", "-q", "--soft", "origin/develop", e=e)
        self.cli("mark-active", "IOS-1")
        push = "git push --force-with-lease origin HEAD:adit/improvement/IOS-1"
        self.assertEqual(self.bash(push), "deny")
        self.assertEqual(self.verify().returncode, 0)
        self.assertIn("a.txt", json.loads(marker.read_text()))
        self.assertEqual(self.bash(push), "allow")
        self.assertEqual(self.bash("git commit -m x"), "allow")
        (self.repo / "a.txt").write_text("edited after verify\n")
        self.assertEqual(self.bash("git commit -m x"), "deny")

    def test_verified_work_can_be_committed_in_several_steps(self):
        (self.repo / "b.txt").write_text("one\n")
        self.cli("mark-active", "IOS-1")
        self.verify()
        git(self.repo, "add", "a.txt", e=env(self.home))
        git(self.repo, "commit", "-q", "-m", "first", "--", "a.txt", e=env(self.home))
        self.assertEqual(self.bash("git commit -am rest"), "allow")  # only b.txt is left, and it is as verified
        (self.repo / "b.txt").write_text("changed\n")
        self.assertEqual(self.bash("git commit -am rest"), "deny")
        (self.repo / "b.txt").write_text("one\n")
        (self.repo / "c.txt").write_text("added after verification\n")
        self.assertEqual(self.bash("git commit -am rest"), "deny")

    def test_commit_push_and_pr_must_stand_alone_while_armed(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        for cmd in ("git add a.txt && git commit -m x", "git commit -m x | cat", "git commit -m x; ls",
                    "echo hi > f && git push", "git push &", 'git commit -m "$(git add a.txt)"',
                    "git commit -m `git add a.txt`", "git commit -F <(git add a.txt)"):
            self.assertEqual(self.bash(cmd), "deny", cmd)
        for cmd in ("git commit -m x", f"cd {self.repo} && git push", "git commit -m 'a && b'"):
            self.assertEqual(self.bash(cmd), "allow", cmd)

    def test_staged_content_must_be_what_was_verified(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        (self.repo / "a.txt").write_text("sneaky\n")
        git(self.repo, "add", "a.txt", e=env(self.home))
        (self.repo / "a.txt").write_text("one\n")  # the disk file is back to the verified bytes, the index is not
        self.assertEqual(self.bash("git commit -m x"), "deny")
        git(self.repo, "add", "a.txt", e=env(self.home))
        self.assertEqual(self.bash("git commit -m x"), "allow")

    def test_draft_flag_must_belong_to_the_create_command(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        for cmd in ("git branch -d old && gh pr create --title t", 'gh pr create --body "use --draft"',
                    "gh pr create --title t\ngit branch -d x", "gh pr create --draft && gh pr create --title t"):
            self.assertEqual(self.bash(cmd), "deny", cmd)
        for cmd in ("gh pr create --draft --draft=false --title t", "gh pr create -d --draft=0 --title t",
                    "gh pr create --draft -d=false --title t", "gh pr create --draft -td --title t"):
            self.assertEqual(self.bash(cmd), "deny", cmd)
        for cmd in ("gh pr create --draft=false --draft --title t", "gh pr create --draft --title t", "gh pr create -d --title t"):
            self.assertEqual(self.bash(cmd), "allow", cmd)

    def test_push_and_pr_need_verified(self):
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.bash("git push origin HEAD"), "deny")
        self.assertEqual(self.bash("gh pr create --draft"), "deny")
        self.verify()
        self.assertEqual(self.bash("git push origin HEAD"), "allow")

    def test_gh_merge_ready_and_non_draft_create_are_denied_once_verified(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        self.assertEqual(self.bash("gh pr create --title x --draft"), "allow")
        self.assertEqual(self.bash("gh pr create --title x"), "deny")
        self.assertEqual(self.bash("gh pr merge 42 --squash"), "deny")
        self.assertEqual(self.bash("gh pr ready 42"), "deny")
        self.assertEqual(self.bash("gh pr ready --undo 42"), "allow")

    def test_draft_false_and_graphql_ready_are_denied(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        self.assertEqual(self.bash("gh pr create --title x --draft=true"), "allow")
        self.assertEqual(self.bash("gh pr create --title x --draft=false"), "deny")
        self.assertEqual(self.bash("gh api graphql -f query='mutation{markPullRequestReadyForReview(input:{pullRequestId:\"x\"}){clientMutationId}}'"), "deny")

    def test_gh_api_merge_and_non_draft_pr_create_are_denied(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        for cmd in ("gh api -X PUT repos/o/r/pulls/7/merge",
                    "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:\"x\"}){clientMutationId}}'",
                    "gh api repos/o/r/pulls -f head=a -f base=b -f title=t",
                    "gh api repos/o/r/pulls -f head=a -f draft=false",
                    "gh api -X POST repos/o/r/pulls --input body.json",
                    "gh api repos/o/r/pulls -f head=a -f 'title=-F draft=true'",
                    "gh api repos/o/r/pulls -f head=a -f draft=true",
                    "gh api repos/o/r/pulls -F draft=true -F draft=false",
                    "gh api repos/o/r/pulls -F draft=true -f 'title=draft=false'",
                    "gh api repos/o/r/pulls -sf draft=false -F draft=true",
                    "gh api repos/o/r/pulls -sFdraft=false -F draft=true",
                    "gh api graphql -f query='mutation{createPullRequest(input:{draft:true}){clientMutationId}}'"):
            self.assertEqual(self.bash(cmd), "deny", cmd)
        for cmd in ("gh api repos/o/r/pulls -f head=a -f base=b -f title=t -F draft=true",
                    "gh api repos/o/r/pulls/7", "gh api repos/o/r/pulls"):
            self.assertEqual(self.bash(cmd), "allow", cmd)
        self.cli("clear", "IOS-1")
        self.cli("mark-active", "IOS-1")  # armed but not verified: even a draft create is denied
        self.assertEqual(self.bash("gh api repos/o/r/pulls -f head=a -F draft=true"), "deny")

    def test_commit_message_with_backticks_in_single_quotes_or_file_is_allowed(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        for cmd in ("git commit -m '[IOS-1] Fix `CartViewModel` badge'", "git commit -F msg.txt",
                    "git commit -m \"it's fine\"", "git commit -m '$(not run)'", "git commit -m \\`x\\`"):
            self.assertEqual(self.bash(cmd), "allow", cmd)
        for cmd in ('git commit -m "Fix `CartViewModel`"', 'git commit -m "$(cat msg.txt)"', "git commit -m `x`",
                    "git commit -m 'x\\' ; `cmd` '", "git commit -m $'x\\'`cmd`'", 'git commit -m $"x"', 'git commit -m "a\\\\" `cmd` "'):
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_gate_stays_armed_on_a_detached_head_mid_rebase(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        git(self.repo, "add", "-A", e=env(self.home))
        git(self.repo, "commit", "-q", "-m", "x", e=env(self.home))
        git(self.repo, "checkout", "-q", "--detach", e=env(self.home))
        (self.repo / "c.txt").write_text("unverified\n")
        self.assertEqual(self.bash("git commit -am x"), "allow")  # detached, no rebase: not a ticket checkout
        rebase = Path(git(self.repo, "rev-parse", "--absolute-git-dir", e=env(self.home)).strip()) / "rebase-merge"
        rebase.mkdir()
        (rebase / "head-name").write_text("refs/heads/adit/improvement/IOS-1\n")
        self.assertEqual(self.bash("git commit -am x"), "deny")

    def test_cli_needs_a_valid_key(self):
        for args in (("clear",), ("mark-active",), ("mark-active", "../x"), ("bogus", "IOS-1")):
            r = self.cli(*args)
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn("Usage", r.stderr)
        self.assertEqual(self.cli("list").returncode, 0)

    def test_stash_reset_cherry_pick_blocked(self):
        self.cli("mark-active", "IOS-1")
        for cmd in ("git stash", "git reset --hard", "git cherry-pick abc"):
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_base_sync_allowed_other_merge_denied(self):
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.bash("git merge origin/develop"), "allow")
        self.assertEqual(self.bash("git rebase origin/develop"), "allow")
        self.assertEqual(self.bash("git rebase --continue"), "allow")
        self.assertEqual(self.bash("git merge some-feature"), "deny")

    def test_expired_marker_is_ignored(self):
        self.cli("mark-active", "IOS-1")
        marker = self.home / "state" / "gate" / "active" / "IOS-1"
        marker.write_text(str(time.time() - 8 * 24 * 3600))
        self.assertEqual(self.bash("git commit -m x"), "allow")
        self.assertIn("EXPIRED", self.cli("list").stdout)

    def test_clear_removes_gate(self):
        self.cli("mark-active", "IOS-1")
        self.cli("clear", "IOS-1")
        self.assertEqual(self.bash("git commit -m x"), "allow")

    def test_other_branch_untouched(self):
        self.cli("mark-active", "IOS-1")
        git(self.repo, "checkout", "-q", "-b", "adit/improvement/IOS-2", e=env(self.home))
        self.assertEqual(self.bash("git commit -m x"), "allow")

    def test_non_git_bash_skips_everything(self):
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.hook("Bash", {"command": "ls -la"}, cwd=self.tmp.name), "allow")

    def test_not_a_repo_fails_open(self):
        self.assertEqual(self.hook("Bash", {"command": "git commit -m x"}, cwd=self.tmp.name), "allow")

    def test_cd_words_that_name_no_folder_do_not_hide_the_branch(self):
        self.cli("mark-active", "IOS-1")
        for cmd in ('git commit -am "fix: cd into slot folder"', "git push && cd -",
                    'cd "$WT" && git commit -m x', f"cd {self.repo} && git push && cd -"):
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_quoted_git_c_path_with_a_space_is_still_gated(self):
        self.cli("mark-active", "IOS-1")
        for cmd in ('git -C "/Users/me/Work Repos/slot-a" commit -m wip', "git -C '/Users/me/Work Repos/slot-a' push",
                    'git -C "/Users/me/Work Repos/slot-a" reset --hard'):
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_unexpanded_target_cannot_hide_an_armed_checkout_from_another_branch(self):
        self.cli("mark-active", "IOS-1")
        git(self.repo, "checkout", "-q", "-b", "adit/improvement/IOS-2", e=env(self.home))
        git(self.repo, "worktree", "add", "-q", str(Path(self.tmp.name) / "slot-a"), "adit/improvement/IOS-1", e=env(self.home))  # the armed ticket's slot
        for cmd in ('cd "$WT" && git push', "git -C `pwd`/x commit -m x", "cd ~bob/w && git push"):
            self.assertEqual(self.bash(cmd), "deny", cmd)
        self.assertEqual(self.bash("git commit -m x"), "allow")  # plain commands on the unarmed branch stay free
        for cmd in ("cd /tmp/w* && git push", "pushd $WT && git push"):
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_unexpanded_target_still_gets_the_inject_check_with_no_ticket_armed(self):
        git(self.repo, "checkout", "-q", "-b", "inject/Sdk-IOS-9", e=env(self.home))
        self.assertEqual(self.bash('cd "$WT" && git push origin HEAD'), "deny")
        self.assertEqual(self.bash('cd "$WT" && git commit -m x'), "allow")

    def test_gated_command_is_denied_on_error_while_armed_but_not_otherwise(self):
        self.assertEqual(self.hook("Bash", {"command": "git commit -m x"}, cwd=self.tmp.name), "allow")
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.hook("Bash", {"command": "git commit -m x"}, cwd=self.tmp.name), "deny")
        self.assertEqual(self.hook("Bash", {"command": "git log"}, cwd=self.tmp.name), "allow")

    def test_github_tools(self):
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.hook("mcp__github__merge_pull_request", {}), "deny")
        self.assertEqual(self.hook("mcp__github__create_pull_request", {"draft": True}), "deny")
        self.verify()
        self.assertEqual(self.hook("mcp__github__create_pull_request", {"draft": False}), "deny")
        self.assertEqual(self.hook("mcp__github__create_pull_request", {"draft": True}), "allow")

    def test_github_tools_are_gated_by_head_and_by_any_server_name(self):
        self.cli("mark-active", "IOS-1")
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(self.repo, "checkout", "-q", "-b", "develop-x", e=env(self.home))  # session branch names no ticket
        armed = {"head": "me/bugfix/IOS-1", "draft": False}
        self.assertEqual(self.hook("mcp__github__create_pull_request", armed), "deny")
        self.assertEqual(self.hook("mcp__plugin_mobileapps-foundation_github__create_pull_request", armed), "deny")
        self.assertEqual(self.hook("mcp__plugin_x_github__merge_pull_request", {}, cwd=self.repo), "deny")  # any armed ticket gates merge
        self.assertEqual(self.hook("mcp__github__create_pull_request", armed, cwd=other), "deny")  # outside any repo
        self.assertEqual(self.hook("mcp__github__create_pull_request", {"head": "me/bugfix/IOS-2", "draft": False}), "allow")
        git(self.repo, "checkout", "-q", "adit/improvement/IOS-1", e=env(self.home))
        self.assertEqual(self.hook("mcp__other__merge_pull_request", {}), "deny")
        self.assertEqual(self.hook("mcp__other__update_pull_request", {"draft": False}), "deny")
        self.assertEqual(self.hook("mcp__other__update_pull_request", {"title": "t"}), "allow")
        # head and session branch name different tickets while one is armed
        self.assertEqual(self.hook("mcp__other__create_pull_request", {"head": "me/bugfix/IOS-2", "draft": True}), "deny")
        self.assertEqual(self.hook("mcp__other__create_pull_request", {"head": "me:inject/Sdk-IOS-9", "draft": True}), "deny")
        self.assertEqual(self.hook("mcp__other__update_pull_request", {"draft": "false"}), "deny")
        git(self.repo, "checkout", "-q", "develop-x", e=env(self.home))  # no ticket in the session branch
        self.assertEqual(self.hook("mcp__other__merge_pull_request", {}), "deny")  # any armed ticket gates merge
        self.assertEqual(self.hook("mcp__other__create_pull_request", {"head": 5, "draft": False}), "deny")

    def test_gated_command_naming_two_folders_is_denied_while_armed(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main", e=env(self.home))
        self.assertEqual(self.bash(f"cd {self.repo} && git commit -m x && cd {other}"), "deny")
        self.assertEqual(self.bash(f"git -C {self.repo} push && git -C {other} status"), "deny")
        self.assertEqual(self.bash(f"cd {self.repo} && git commit -m x"), "allow")
        self.assertEqual(self.bash(f"cd {other} && git status && cd {self.repo}"), "allow")  # not a gated command
        # a gated command before the first cd runs in the session cwd, so a later cd elsewhere cannot hide it
        self.assertEqual(self.bash(f"git commit -m x && cd {other}"), "deny")
        self.assertEqual(self.hook("Bash", {"command": f"cd {self.repo} && git commit -m x"}, cwd=other), "allow")
        self.assertEqual(self.hook("Bash", {"command": f"cd {self.repo} && git status"}, cwd=other), "allow")
        # a fake cd (no such folder) must not hide that the commit runs in the session cwd
        self.assertEqual(self.bash(f'echo "cd foo" && git commit -m x && cd {other}'), "deny")
        self.assertEqual(self.bash(f"(cd {other} && ls); git commit -m x"), "deny")

    def test_parenthesis_in_a_quoted_message_does_not_deny_another_repo_or_the_verified_ticket(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main", e=env(self.home))
        msg = '-m "fix(api): handle null"'
        self.assertEqual(self.bash(f"cd {other} && git commit {msg}"), "allow")  # unarmed repo, another ticket armed
        self.assertEqual(self.bash(f"cd {self.repo} && git commit {msg}"), "allow")  # the verified ticket itself
        self.assertEqual(self.bash(f"(cd {other} && git commit {msg})"), "deny")  # a real subshell hides the folder
        self.assertEqual(self.bash(f"(cd {other} && ls); git commit {msg}"), "deny")
        self.assertEqual(self.bash(f"git -C {other} status && git -C {self.repo} push"), "deny")  # names the armed repo
        self.assertEqual(self.bash(f"cd {other} && git commit {msg} && cd {other}"), "allow")  # one folder only
        for hide in ("echo $'x'; (cd {o} && git commit -m x)", "echo hi #' ; (cd {o} && git commit -m x)".replace("; (", "\n("),
                     'echo "a" # \'\n(cd {o} && git commit -m x)'):
            self.assertEqual(self.bash(hide.format(o=other)), "deny", hide)  # constructs the scan cannot model fail closed

    def test_merge_ready_push_and_pr_are_gated_from_a_checkout_on_another_branch(self):
        self.cli("mark-active", "IOS-1")  # armed and not verified; the session is in an unarmed repo
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "develop", e=env(self.home))
        for cmd in ("gh pr merge 3512 --repo o/r --squash", "gh pr ready 5 -R o/r",
                    "gh api repos/o/r/pulls/5/merge -X PUT",
                    "gh pr create --repo o/r --head me/feature/IOS-1 --title x --body y",
                    "git push origin me/feature/IOS-1", "git push origin HEAD:me/feature/IOS-1"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)
        for cmd in ("gh pr ready 5 -R --undo", "gh pr ready 5 -R o/r --undo", "gh pr ready 5 --undo $(true)",
                    'gh pr ready 5 --body "--undo"', "echo --undo; gh pr ready 5", "gh pr ready 5 --undo; gh pr ready 6"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)  # --undo must be the flag
        for cmd in ("gh pr ready 5 --undo", "gh pr ready --repo=o/r 5 --undo", "git push origin me/feature/IOS-2", "git push"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "allow", cmd)

    def test_inject_branches_are_never_pushed_from_another_branch(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "develop", e=env(self.home))  # nothing is armed here
        for cmd in ("git push origin inject/X", "git push origin HEAD:inject/X", "git push -u origin +refs/heads/inject/X",
                    "gh pr create --head inject/X --draft", "gh pr create -H me:inject/X --draft"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)
        self.assertEqual(self.hook("Bash", {"command": "git push origin feature/X"}, cwd=other), "allow")
        self.assertEqual(self.hook("Bash", {"command": 'git push origin inject/X "'}, cwd=other), "deny")  # unreadable

    def test_a_comment_line_or_hash_does_not_hide_the_command(self):
        self.cli("mark-active", "IOS-1")  # armed and not verified; the session is in an unarmed repo
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "develop", e=env(self.home))
        for cmd in ("# open the PR\ngh pr create --head me/feature/IOS-1 --title x --body y",
                    "# push it\ngit push origin me/feature/IOS-1",
                    "gh pr create --title Fix#1 --head me/feature/IOS-1 --body y",
                    "gh pr ready 5 --undo # back to draft\ngh pr ready 6",
                    "gh api repos/o/r/pulls -f head=me/feature/IOS-1 -f title=x -f base=develop",
                    "gh api repos/o/r/pulls -F draft=true -f head=o:me/feature/IOS-1 -f title=x"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)

    def test_gh_api_pr_create_with_an_unreadable_body_is_always_denied(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "develop", e=env(self.home))
        cmd = "gh api repos/o/r/pulls --input body.json"
        self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny")  # nothing armed: the head may be inject/*
        self.assertEqual(self.hook("Bash", {"command": 'gh api repos/o/r/pulls -f head=a -f title="x'}, cwd=other), "deny")
        for cmd2 in ("gh api repos/o/r/pulls -f head=inject/{X,Y} -f title=x", "gh api repos/o/r/pulls -f head=inject/* -f title=x",
                     "gh api repos/o/r/pulls -f ~/x -f head=a", "gh api repos/o/r/pulls -f head=inject/[X] -f title=x",
                     "gh api repos/o/r/pulls -f h[e]ad=inject/X -f title=x",
                     "gh api repos/o/r/pulls -f head=$BR -f title=x", "gh api repos/o/r/pulls -f head=$(echo a) -f title=x"):
            self.assertEqual(self.hook("Bash", {"command": cmd2}, cwd=other), "deny", cmd2)
        self.assertEqual(self.hook("Bash", {"command": "gh api repos/o/r/pulls -f head=a -f title=x -f base=develop"},
                                   cwd=other), "allow")  # fields it can read
        self.assertEqual(self.hook("Bash", {"command": "gh api repos/o/r/pulls -f head=a -f labels[]=x -f title=x"},
                                   cwd=other), "allow")  # nested-key syntax stays allowed
        self.cli("mark-active", "IOS-1")
        self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny")
        self.assertEqual(self.hook("Bash", {"command": "gh pr ready 5 --repo=$(id)/x --undo"}, cwd=other), "deny")
        for cmd in ("gh api repos/o/r/pulls --input=body.json", "gh api repos/o/r/pulls '--input' body.json",
                    "gh api repos/o/r/pulls -F head=@head.txt -f title=x", "gh api repos/o/r/pulls --field head=@h -f title=x"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)
        self.assertEqual(self.hook("Bash", {"command": "gh api repos/o/r/pulls -f title=@x --jq .number"}, cwd=other), "deny")  # -f is raw text, but a @ value fails closed
        self.assertEqual(self.hook("Bash", {"command": "gh api repos/o/r/issues --input body.json"}, cwd=other), "allow")  # not a PR create

    def test_a_comment_line_does_not_hide_an_inject_push(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "develop", e=env(self.home))  # nothing is armed here
        for cmd in ("# push it\ngit push origin inject/X", "gh api repos/o/r/pulls -f head=inject/X -f title=x"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)

    def test_cd_inside_a_substitution_hides_nothing(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main", e=env(self.home))
        (self.repo / "a.txt").write_text("changed after verification\n")  # the armed checkout would now be denied
        for cmd in (f'echo "$(cd {other} && pwd)"; git commit -m x', f"echo `cd {other} && pwd`; git push",
                    f'ROOT="$(cd {other} && pwd)"; git commit -m x',
                    f"echo 'a; cd {other} && git commit -m x"):  # a quote that is never closed
            self.assertEqual(self.bash(cmd), "deny", cmd)

    def test_a_gated_command_with_a_heredoc_is_denied_only_where_a_ticket_is_armed(self):
        self.cli("mark-active", "IOS-1")
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main", e=env(self.home))  # the session is in an unarmed repo
        heredoc_commit = 'git commit -m "$(cat <<\'EOF\'\nfix(api): handle null\nEOF\n)"'
        self.assertEqual(self.hook("Bash", {"command": heredoc_commit}, cwd=self.repo), "deny")  # the armed checkout
        for cmd in (f"bash <<'EOF'\ncd {self.repo}\ngit commit -am x\nEOF", f"cd {self.repo} && {heredoc_commit}"):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "deny", cmd)  # it names the armed checkout
        for cmd in (heredoc_commit, "bash <<'EOF'\ngit push\nEOF", "cat <<E\ndate\nE\ngit commit -am x",
                    'git commit -m "a<<b"', "cd $SOME_DIR && " + heredoc_commit):
            self.assertEqual(self.hook("Bash", {"command": cmd}, cwd=other), "allow", cmd)  # an unrelated repo is untouched
        self.assertEqual(self.hook("Bash", {"command": "cd $SOME_DIR && git commit -am x"}, cwd=self.repo), "deny")  # unknown folder from the armed checkout
        self.assertEqual(self.hook("Bash", {"command": "cat <<'EOF'\nhello\nEOF"}, cwd=other), "allow")  # not gated
        self.assertEqual(self.hook("Bash", {"command": "git commit -F msg.txt"}, cwd=other), "allow")

    def test_multi_line_commands_with_backslash_continuations_read_as_one_command(self):
        self.cli("mark-active", "IOS-1")
        self.verify()
        self.assertEqual(self.bash('gh pr create \\\n  --draft --title "x"'), "allow")
        self.assertEqual(self.bash('gh pr create --draft \\\n  --title "x"'), "allow")
        self.assertEqual(self.bash('gh pr create \\\n  --title "x"'), "deny")  # no --draft
        self.assertEqual(self.bash('gh pr create \\\\\n--draft --title "x"'), "deny")  # `\\` is a literal backslash: --draft is a second command
        self.assertEqual(self.bash('gh pr create --draft \\\n  --title "x"\nls'), "deny")  # a real second command
        self.assertEqual(self.bash("git commit \\\n  -m x"), "allow")
        self.assertEqual(self.bash("git push \\\n  origin HEAD"), "allow")
        self.assertEqual(self.bash('gh api repos/o/r/pulls \\\n  -F draft=true -f title=x'), "allow")

    def test_inject_branch_never_pushed(self):
        git(self.repo, "checkout", "-q", "-b", "inject/Blibli-Assets-IOS-1", e=env(self.home))
        self.assertEqual(self.bash("git push origin HEAD"), "deny")
        self.assertEqual(self.bash("gh pr create"), "deny")
        self.assertEqual(self.hook("mcp__github__create_pull_request", {"draft": True}), "deny")
        self.assertEqual(self.bash("git commit -m wip"), "allow")

    def test_inject_push_from_another_cwd_is_denied(self):
        inject = Path(self.tmp.name) / "inject"
        git(self.repo, "worktree", "add", "-q", "-b", "inject/Sdk-IOS-9", str(inject), e=env(self.home))
        self.assertEqual(self.bash(f"cd {inject} && git push -u origin inject/Sdk-IOS-9"), "deny")
        self.assertEqual(self.bash(f"git -C {inject} push origin HEAD"), "deny")
        self.assertEqual(self.hook("mcp__github__create_pull_request", {"head": "inject/Sdk-IOS-9", "draft": True}), "deny")
        self.assertEqual(self.bash("git push origin HEAD"), "allow")  # session branch is a plain ticket branch


if __name__ == "__main__":
    unittest.main()
