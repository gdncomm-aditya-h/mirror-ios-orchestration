import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitfixture import SCRIPTS, env, git, make_repo

sys.path.insert(0, str(SCRIPTS))
import slot_health  # noqa: E402
import ticket_slots  # noqa: E402

SLOTS = str(SCRIPTS / "ticket_slots.py")
APP_PBX = "x = com.apple.product-type.application;"


class PureTest(unittest.TestCase):
    def test_letters(self):
        self.assertEqual(ticket_slots.slot_letters(4), "abcd")
        self.assertEqual(ticket_slots.slot_letters(1), "a")

    def test_pick_runtime_and_device(self):
        runtimes = [
            {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-17-5", "version": "17.5", "isAvailable": True},
            {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-26-5", "version": "26.5", "isAvailable": True},
            {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-27-0", "version": "27.0", "isAvailable": False},
            {"identifier": "com.apple.CoreSimulator.SimRuntime.watchOS-11-0", "version": "11.0", "isAvailable": True},
        ]
        types = [{"name": "iPhone 15", "identifier": "d15", "productFamily": "iPhone"},
                 {"name": "iPhone 17 Pro", "identifier": "d17", "productFamily": "iPhone"},
                 {"name": "iPad Pro", "identifier": "dpad", "productFamily": "iPad"}]
        self.assertEqual(ticket_slots.pick_runtime_and_device(runtimes, types),
                         ("com.apple.CoreSimulator.SimRuntime.iOS-26-5", "d17"))
        self.assertEqual(ticket_slots.pick_runtime_and_device(runtimes, types[:1])[1], "d15")
        with self.assertRaises(ticket_slots.Fail):
            ticket_slots.pick_runtime_and_device([], types)

    def test_simulator_name_includes_the_repo_except_for_blibli_ios_app(self):
        self.assertEqual(ticket_slots.sim_name("gdncomm/BlibliIOSApp", "a"), "slot-a")
        self.assertEqual(ticket_slots.sim_name("gdncomm/SellerApp", "a"), "SellerApp-slot-a")
        self.assertNotEqual(ticket_slots.sim_name("o/AppOne", "a"), ticket_slots.sim_name("o/AppTwo", "a"))

    def test_classify_and_ticket_from_branch(self):
        self.assertEqual(slot_health.classify(True, {"since": 0}, 100 * 3600), "STALE")
        self.assertEqual(slot_health.classify(True, {"since": 100 * 3600}, 101 * 3600), "busy")
        self.assertEqual(slot_health.classify(True, None, 0), "claiming")
        self.assertEqual(slot_health.classify(False, None, 0), "free")
        self.assertEqual(slot_health.ticket_from_branch("jane/bugfix/IOS-47206"), "IOS-47206")
        self.assertIsNone(slot_health.ticket_from_branch("develop"))
        self.assertEqual(slot_health.ticket_from_branch("jane/story/IOS-1-part-2"), "IOS-1")


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.work = (Path(self.tmp.name) / "work").resolve()  # macOS: /var is a symlink to /private/var
        self.work.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def run_slots(self, repo_dir, *args, check=True):
        r = subprocess.run([sys.executable, SLOTS, *args], cwd=repo_dir, capture_output=True, text=True,
                           env=env(self.home))
        if check:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def app_repo(self, name="SellerApp", extra=None):
        repo = make_repo(self.work, name, files={"App.xcodeproj/project.pbxproj": APP_PBX, **(extra or {})})
        git(repo, "remote", "set-url", "origin", f"git@github.com:gdncomm/{name}.git", e=env(self.home))
        git(repo, "remote", "add", "local", str(self.work / f"{name}-origin.git"), e=env(self.home))
        git(repo, "config", "url." + str(self.work / f"{name}-origin.git") + ".insteadOf",
            f"git@github.com:gdncomm/{name}.git", e=env(self.home))
        return repo

    def test_app_pool_fills_then_reports_busy_then_releases(self):
        repo = self.app_repo()
        first = json.loads(self.run_slots(repo, "acquire", "IOS-1", "--type", "improvement", "--base", "develop",
                                          "--prefix", "jane").stdout)
        self.assertEqual((first["kind"], first["slot"], first["branch"]), ("app", "a", "jane/improvement/IOS-1"))
        self.assertTrue(first["worktree"].endswith("worktrees/SellerApp/slot-a"))
        again = json.loads(self.run_slots(repo, "acquire", "IOS-1", "--type", "improvement", "--base", "develop",
                                          "--prefix", "jane").stdout)
        self.assertEqual(again["slot"], "a")
        full = self.run_slots(repo, "acquire", "IOS-2", "--type", "bugfix", "--base", "develop",
                              "--prefix", "jane", check=False)
        self.assertEqual(full.returncode, 3)  # other app repos default to a single slot
        self.assertIn("1/1 slots busy", full.stderr)
        self.run_slots(repo, "release", "IOS-1")
        second = json.loads(self.run_slots(repo, "acquire", "IOS-2", "--type", "bugfix", "--base", "develop",
                                           "--prefix", "jane").stdout)
        self.assertEqual(second["branch"], "jane/bugfix/IOS-2")

    def acquire(self, repo, key, *extra, typ="story", prefix="jane"):
        return json.loads(self.run_slots(repo, "acquire", key, "--type", typ, "--base", "develop",
                                         "--prefix", prefix, *extra).stdout)

    def test_acquire_reports_claimed_only_for_a_new_claim(self):
        repo = self.app_repo()
        self.assertTrue(self.acquire(repo, "IOS-1")["claimed"])
        self.assertFalse(self.acquire(repo, "IOS-1")["claimed"])

    def test_acquire_never_moves_a_held_slot_to_another_branch(self):
        repo = self.app_repo()
        wt = Path(self.acquire(repo, "IOS-1", "--branch", "jane/story/IOS-1-part-2")["worktree"])
        r = self.run_slots(repo, "acquire", "IOS-1", "--type", "pr", "--base", "develop", "--prefix", "pr",
                           "--branch", "jane/story/IOS-1-part-1", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("jane/story/IOS-1-part-2", r.stderr)
        self.assertEqual(git(wt, "branch", "--show-current", e=env(self.home)), "jane/story/IOS-1-part-2")

    def test_acquire_without_branch_never_moves_a_held_slot(self):
        repo = self.app_repo()
        wt = Path(self.acquire(repo, "IOS-1", "--branch", "jane/story/IOS-1-part-2")["worktree"])
        r = self.run_slots(repo, "acquire", "IOS-1", "--type", "story", "--base", "develop", "--prefix", "jane",
                           check=False)
        self.assertEqual(r.returncode, 4)
        self.assertEqual(git(wt, "branch", "--show-current", e=env(self.home)), "jane/story/IOS-1-part-2")

    def test_simulator_reports_the_held_slot(self):
        repo = self.app_repo()
        first = self.acquire(repo, "IOS-1")
        out = json.loads(self.run_slots(repo, "simulator", "IOS-1").stdout)
        self.assertEqual((out["slot"], out["worktree"]), ("a", first["worktree"]))
        self.assertEqual(self.run_slots(repo, "simulator", "IOS-2", check=False).returncode, 4)

    def test_release_records_last_branch_and_acquire_prefers_that_warm_slot(self):
        repo = self.app_repo()
        subprocess.run([sys.executable, str(SCRIPTS / "flowconfig.py"), "set", "slots.gdncomm/SellerApp", "2"],
                       check=True, capture_output=True, env=env(self.home))
        self.assertEqual(self.acquire(repo, "IOS-1")["slot"], "a")
        self.assertEqual(self.acquire(repo, "IOS-2", typ="bugfix")["slot"], "b")
        self.run_slots(repo, "release", "IOS-1")
        self.run_slots(repo, "release", "IOS-2")
        self.assertEqual(ticket_slots.last_branch(Path(self.acquire(repo, "IOS-3")["worktree"]).parent / ".slots", "b"),
                         "jane/bugfix/IOS-2")
        self.run_slots(repo, "release", "IOS-3")
        pr = self.acquire(repo, "PR-7", "--branch", "jane/bugfix/IOS-2", typ="pr", prefix="pr")
        self.assertEqual((pr["slot"], pr["claimed"], pr["branch"]), ("b", True, "jane/bugfix/IOS-2"))

    def test_pr_branch_without_ticket_key_gets_a_slot(self):
        repo = self.app_repo()
        git(repo, "checkout", "-q", "-b", "chore/bump-sdk", e=env(self.home))
        (repo / "bump.txt").write_text("1\n")
        git(repo, "add", "-A", e=env(self.home))
        git(repo, "commit", "-q", "-m", "bump", e=env(self.home))
        git(repo, "push", "-q", "origin", "chore/bump-sdk", e=env(self.home))
        git(repo, "checkout", "-q", "develop", e=env(self.home))
        git(repo, "branch", "-q", "-D", "chore/bump-sdk", e=env(self.home))
        out = self.acquire(repo, "PR-12", "--branch", "chore/bump-sdk", typ="pr", prefix="pr")
        self.assertEqual(out["branch"], "chore/bump-sdk")
        self.assertTrue((Path(out["worktree"]) / "bump.txt").exists())

    def test_rekey_moves_branch_claim_evidence_and_baseline_and_keeps_edits(self):
        repo = self.app_repo()
        first = self.acquire(repo, "IOS-100")
        (Path(first["worktree"]) / "New.swift").write_text("let x = 1\n")
        (self.home / "evidence" / "IOS-100" / "x.png").write_text("png")
        (self.home / "baselines").mkdir(parents=True, exist_ok=True)
        (self.home / "baselines" / "IOS-100.json").write_text("{}")
        out = json.loads(self.run_slots(repo, "rekey", "IOS-100", "IOS-101", "--branch", "jane/story/IOS-101").stdout)
        self.assertEqual((out["slot"], out["key"], out["branch"]), ("a", "IOS-101", "jane/story/IOS-101"))
        self.assertTrue((Path(out["worktree"]) / "New.swift").exists())
        self.assertEqual(git(Path(out["worktree"]), "branch", "--show-current", e=env(self.home)), "jane/story/IOS-101")
        self.assertTrue((self.home / "evidence" / "IOS-101" / "x.png").exists())
        self.assertFalse((self.home / "evidence" / "IOS-100").exists())
        self.assertTrue((self.home / "baselines" / "IOS-101.json").exists())
        self.assertFalse(self.acquire(repo, "IOS-101")["claimed"])

    def test_rekey_refuses_a_branch_already_on_origin(self):
        repo = self.app_repo()
        wt = Path(self.acquire(repo, "IOS-100")["worktree"])
        (wt / "a.txt").write_text("a\n")
        git(wt, "add", "-A", e=env(self.home))
        git(wt, "commit", "-q", "-m", "a", e=env(self.home))
        git(wt, "push", "-q", "origin", "jane/story/IOS-100", e=env(self.home))
        r = self.run_slots(repo, "rekey", "IOS-100", "IOS-101", "--branch", "jane/story/IOS-101", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("already on origin", r.stderr)

    def test_rekey_refuses_a_detached_head(self):
        repo = self.app_repo()
        wt = Path(self.acquire(repo, "IOS-100")["worktree"])
        git(wt, "switch", "-q", "--detach", e=env(self.home))
        r = self.run_slots(repo, "rekey", "IOS-100", "IOS-101", "--branch", "jane/story/IOS-101", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("detached HEAD", r.stderr)

    def test_rekey_refuses_a_new_branch_that_exists_on_origin(self):
        repo = self.app_repo()
        self.acquire(repo, "IOS-100")
        git(repo, "push", "-q", "origin", "develop:refs/heads/jane/story/IOS-101", e=env(self.home))
        r = self.run_slots(repo, "rekey", "IOS-100", "IOS-101", "--branch", "jane/story/IOS-101", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("already exists on origin", r.stderr)

    def test_pr_branch_is_fetched_when_the_clone_only_fetches_its_default_branch(self):
        repo = self.app_repo()
        git(repo, "checkout", "-q", "-b", "jane/story/IOS-5", e=env(self.home))
        (repo / "five.txt").write_text("5\n")
        git(repo, "add", "-A", e=env(self.home))
        git(repo, "commit", "-q", "-m", "five", e=env(self.home))
        git(repo, "push", "-q", "origin", "jane/story/IOS-5", e=env(self.home))
        git(repo, "checkout", "-q", "develop", e=env(self.home))
        git(repo, "branch", "-q", "-D", "jane/story/IOS-5", e=env(self.home))
        git(repo, "branch", "-q", "-D", "-r", "origin/jane/story/IOS-5", e=env(self.home))
        git(repo, "config", "remote.origin.fetch", "+refs/heads/develop:refs/remotes/origin/develop", e=env(self.home))
        out = self.acquire(repo, "IOS-5", "--branch", "jane/story/IOS-5", typ="pr", prefix="pr")
        self.assertTrue(out["reused"])
        self.assertTrue((Path(out["worktree"]) / "five.txt").exists())

    def packages_repo(self, script):
        return self.app_repo(extra={"SwiftPackages.sh": script, "SwiftPackageList.txt": "a\n"})

    def test_packages_retry_once_then_recheck_only_downloads_when_changed(self):
        tries = self.work / "tries"
        repo = self.packages_repo(f'n=$(cat {tries} 2>/dev/null || echo 0); echo $((n+1)) > {tries}\n'
                                  f'[ $((n+1)) -ge 2 ] || exit 1\nmkdir -p SwiftPackages\n')
        args = ("acquire", "IOS-1", "--type", "task", "--base", "develop", "--prefix", "jane")
        first = json.loads(self.run_slots(repo, *args).stdout)
        self.assertEqual(first["packages"], "downloaded")  # first try failed, the retry worked
        self.assertEqual(self.run_slots(repo, "packages", "IOS-1").stdout.strip(), "unchanged")
        (Path(first["worktree"]) / "SwiftPackageList.txt").write_text("a\nb\n")  # e.g. after a merge from base
        self.assertEqual(self.run_slots(repo, "packages", "IOS-1").stdout.strip(), "downloaded")

    def test_packages_failure_after_retry_is_reported_and_exits_4(self):
        repo = self.packages_repo("echo boom >&2\nexit 1\n")
        first = json.loads(self.run_slots(repo, "acquire", "IOS-1", "--type", "task", "--base", "develop",
                                          "--prefix", "jane").stdout)
        self.assertTrue(first["packages"].startswith("failed:"))
        r = self.run_slots(repo, "packages", "IOS-1", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("failed: ", r.stdout)
        self.assertEqual(self.run_slots(repo, "packages", "IOS-404", check=False).returncode, 4)

    def test_resume_keeps_the_tickets_own_uncommitted_edits(self):
        repo = self.app_repo()
        args = ("acquire", "IOS-1", "--type", "task", "--base", "develop", "--prefix", "jane")
        first = json.loads(self.run_slots(repo, *args).stdout)
        (Path(first["worktree"]) / "wip.txt").write_text("half done\n")
        again = json.loads(self.run_slots(repo, *args).stdout)
        self.assertEqual((again["slot"], again["reused"]), ("a", True))
        self.assertTrue((Path(first["worktree"]) / "wip.txt").exists())

    def test_inject_branch_is_recut_from_latest_base(self):
        repo = self.app_repo()
        args = ("acquire", "IOS-9", "--type", "inject", "--base", "develop", "--prefix", "inject",
                "--branch", "inject/Sdk-IOS-9")
        first = json.loads(self.run_slots(repo, *args).stdout)
        self.run_slots(repo, "release", "IOS-9")
        (repo / "new.txt").write_text("moved\n")
        git(repo, "add", "-A", e=env(self.home))
        git(repo, "commit", "-q", "-m", "develop moved", e=env(self.home))
        git(repo, "push", "-q", "origin", "develop", e=env(self.home))
        self.run_slots(repo, *args)
        self.assertTrue((Path(first["worktree"]) / "new.txt").exists())

    def test_slot_still_on_an_inject_branch_is_recut_not_resumed(self):
        repo = self.app_repo()
        args = ("acquire", "IOS-9", "--type", "inject", "--base", "develop", "--prefix", "inject",
                "--branch", "inject/Sdk-IOS-9")
        first = json.loads(self.run_slots(repo, *args).stdout)  # no release: the slot stays on the inject branch
        (repo / "new.txt").write_text("moved\n")
        git(repo, "add", "-A", e=env(self.home))
        git(repo, "commit", "-q", "-m", "develop moved", e=env(self.home))
        git(repo, "push", "-q", "origin", "develop", e=env(self.home))
        self.run_slots(repo, *args)
        self.assertTrue((Path(first["worktree"]) / "new.txt").exists())
        (Path(first["worktree"]) / "injected.txt").write_text("old injection\n")
        self.assertEqual(self.run_slots(repo, *args, check=False).returncode, 4)  # old edits are refused, not kept

    def test_dirty_slot_is_skipped_and_reported(self):
        repo = self.app_repo()
        first = json.loads(self.run_slots(repo, "acquire", "IOS-1", "--type", "task", "--base", "develop",
                                          "--prefix", "jane").stdout)
        (Path(first["worktree"]) / "scratch.txt").write_text("keep me\n")
        self.run_slots(repo, "release", "IOS-1")
        r = self.run_slots(repo, "acquire", "IOS-2", "--type", "task", "--base", "develop", "--prefix", "jane",
                           check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("scratch.txt", r.stderr)
        self.assertTrue((Path(first["worktree"]) / "scratch.txt").exists())

    def acquire_slot(self, repo, key="IOS-1"):
        out = json.loads(self.run_slots(repo, "acquire", key, "--type", "improvement", "--base", "develop",
                                        "--prefix", "jane").stdout)
        return Path(out["worktree"])

    def wgit(self, wt, *args):
        return git(wt, *args, e=env(self.home))

    def state(self, repo):
        return json.loads(self.run_slots(repo, "state").stdout)

    def test_state_lists_dirty_slot(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        pbx = wt / "App.xcodeproj/project.pbxproj"
        pbx.write_text(pbx.read_text() + "y\n")
        (wt / "new.txt").write_text("n\n")
        (wt / ".jira-context").mkdir(exist_ok=True)
        (wt / ".jira-context/x.md").write_text("ctx\n")
        [s] = self.state(repo)
        self.assertEqual((s["slot"], s["claimed_by"], s["ticket"]), ("a", "IOS-1", "IOS-1"))
        self.assertEqual(s["branch"], "jane/improvement/IOS-1")
        self.assertEqual((s["modified"], s["untracked"]), (["App.xcodeproj/project.pbxproj"], ["new.txt"]))
        self.assertTrue(s["dirty"])
        self.assertFalse(s["merged"])
        self.assertIn("init", s["last_commit"])

    def test_state_free_dirty_detached_slot(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        (wt / "new.txt").write_text("n\n")
        self.wgit(wt, "switch", "--detach")
        st = wt.parent / ".slots"
        (st / "a.json").unlink()
        (st / "a.lock").rmdir()
        [s] = self.state(repo)
        self.assertEqual((s["claimed_by"], s["branch"], s["ticket"], s["dirty"]), (None, None, None, True))

    def test_state_merged_when_upstream_gone(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        branch = "jane/improvement/IOS-1"
        self.assertFalse(self.state(repo)[0]["merged"])
        self.wgit(wt, "push", "-q", "-u", "origin", branch)
        self.wgit(repo, "push", "-q", "origin", "--delete", branch)
        self.wgit(wt, "fetch", "-q", "--prune")
        self.assertTrue(self.state(repo)[0]["merged"])

    def test_state_merged_when_remote_branch_deleted_and_nothing_pruned(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        branch = "jane/improvement/IOS-1"
        self.wgit(wt, "push", "-q", "-u", "origin", branch)
        self.wgit(repo, "push", "-q", "origin", "--delete", branch)
        self.assertTrue(self.state(repo)[0]["merged"])  # state prunes by itself

    def test_state_not_merged_for_branch_without_own_commits_once_base_moves_on(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        (wt / "new.txt").write_text("n\n")
        (repo / "other.txt").write_text("o\n")
        self.wgit(repo, "add", "other.txt")
        self.wgit(repo, "commit", "-q", "-m", "base moves on")
        self.wgit(repo, "push", "-q", "origin", "develop")
        self.wgit(wt, "fetch", "-q")
        self.assertFalse(self.state(repo)[0]["merged"])

    def dirty_slot(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        pbx = wt / "App.xcodeproj/project.pbxproj"
        pbx.write_text(pbx.read_text() + "y\n")
        (wt / "new.txt").write_text("n\n")
        return repo, wt

    def release(self, repo, target, action, check=True):
        return self.run_slots(repo, "release", target, "--dirty-action", action, check=check)

    def clean_detached(self, wt):
        self.assertEqual(self.wgit(wt, "status", "--porcelain"), "")
        self.assertEqual(self.wgit(wt, "branch", "--show-current"), "")

    def test_release_stash_leaves_slot_clean_and_detached(self):
        repo, wt = self.dirty_slot()
        self.release(repo, "IOS-1", "stash")
        self.clean_detached(wt)
        self.assertIn("IOS-1", self.wgit(wt, "stash", "list"))
        self.assertIn("new.txt", self.wgit(wt, "show", "--name-only", "--format=", "stash@{0}^3"))

    def test_release_commit_keeps_work_on_branch(self):
        repo, wt = self.dirty_slot()
        self.release(repo, "IOS-1", "commit")
        self.clean_detached(wt)
        self.assertTrue(self.wgit(wt, "log", "-1", "--format=%s", "jane/improvement/IOS-1").startswith("wip: IOS-1"))

    def test_release_commit_refuses_detached_head(self):
        repo, wt = self.dirty_slot()
        self.wgit(wt, "switch", "--detach")
        r = self.release(repo, "a", "commit", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("new.txt", self.wgit(wt, "status", "--porcelain"))

    def test_release_push_failure_does_not_detach(self):
        repo, wt = self.dirty_slot()
        self.wgit(wt, "remote", "set-url", "--push", "origin", str(self.work / "nowhere.git"))
        r = self.release(repo, "IOS-1", "push", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertEqual(self.wgit(wt, "branch", "--show-current"), "jane/improvement/IOS-1")

    def test_release_discard_saves_patch_then_cleans(self):
        repo, wt = self.dirty_slot()
        self.release(repo, "IOS-1", "discard")
        self.clean_detached(wt)
        [patch] = list((wt.parent / ".jira-archive").glob("slot-a-*.patch"))
        text = patch.read_text()
        self.assertIn("project.pbxproj", text)
        self.assertIn("new.txt", text)
        self.wgit(wt, "apply", "--check", str(patch))

    def test_release_discard_keeps_ignored_paths(self):
        repo, wt = self.dirty_slot()
        exclude = Path(self.wgit(wt, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        exclude.write_text(exclude.read_text() + "DerivedData/\n")
        (wt / "DerivedData").mkdir()
        (wt / "DerivedData/keep.txt").write_text("warm\n")
        (wt / ".jira-context").mkdir()
        (wt / ".jira-context/x.txt").write_text("ctx\n")
        self.release(repo, "IOS-1", "discard")
        self.assertTrue((wt / "DerivedData/keep.txt").exists())
        self.assertTrue((wt / ".jira-context/x.txt").exists())

    def test_release_discard_aborts_when_patch_unwritable(self):
        repo, wt = self.dirty_slot()
        (wt.parent / ".jira-archive").write_text("not a folder\n")
        r = self.release(repo, "IOS-1", "discard", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("new.txt", self.wgit(wt, "status", "--porcelain"))

    def test_release_free_dirty_slot_by_letter(self):
        repo, wt = self.dirty_slot()
        st = wt.parent / ".slots"
        (st / "a.json").unlink()
        (st / "a.lock").rmdir()
        self.release(repo, "a", "discard")
        self.clean_detached(wt)

    def test_release_default_keep_unchanged(self):
        repo, wt = self.dirty_slot()
        self.run_slots(repo, "release", "IOS-1")
        self.assertIn("new.txt", self.wgit(wt, "status", "--porcelain"))
        self.assertFalse((wt.parent / ".slots/a.lock").exists())

    def test_package_rekey_refuses_an_occupied_target_and_changes_nothing(self):
        repo = make_repo(self.work, "blue-utils", branch="master", files={"Package.swift": 'Package(name: "U")'})
        git(repo, "config", "url." + str(self.work / "blue-utils-origin.git") + ".insteadOf",
            "git@github.com:gdncomm/blue-utils.git", e=env(self.home))
        git(repo, "remote", "set-url", "origin", "git@github.com:gdncomm/blue-utils.git", e=env(self.home))
        out = json.loads(self.run_slots(repo, "acquire", "IOS-9", "--type", "story", "--base", "master",
                                        "--prefix", "jane").stdout)
        (Path(out["worktree"]).parent / "IOS-10").mkdir()
        r = self.run_slots(repo, "rekey", "IOS-9", "IOS-10", "--branch", "jane/story/IOS-10", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertEqual(git(Path(out["worktree"]), "branch", "--show-current", e=env(self.home)), "jane/story/IOS-9")
        again = json.loads(self.run_slots(repo, "acquire", "IOS-9", "--type", "story", "--base", "master",
                                          "--prefix", "jane").stdout)
        self.assertFalse(again["claimed"])

    def test_package_repo_gets_plain_worktree_removed_on_release(self):
        repo = make_repo(self.work, "blue-utils", branch="master", files={"Package.swift": 'Package(name: "U")'})
        git(repo, "config", "url." + str(self.work / "blue-utils-origin.git") + ".insteadOf",
            "git@github.com:gdncomm/blue-utils.git", e=env(self.home))
        git(repo, "remote", "set-url", "origin", "git@github.com:gdncomm/blue-utils.git", e=env(self.home))
        out = json.loads(self.run_slots(repo, "acquire", "IOS-9", "--type", "story", "--base", "master",
                                        "--prefix", "jane").stdout)
        self.assertEqual((out["kind"], out["simulator"]), ("package", None))
        self.assertTrue(Path(out["worktree"]).is_dir())
        self.assertTrue(out["worktree"].endswith("worktrees/blue-utils/IOS-9"))
        self.run_slots(repo, "release", "IOS-9")
        self.assertFalse(Path(out["worktree"]).exists())

    def cache_slot(self):
        repo = self.app_repo()
        wt = self.acquire_slot(repo)
        exclude = Path(self.wgit(wt, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        exclude.write_text(exclude.read_text() + "DerivedData/\nSwiftPackages/\n")  # ignored in a real slot
        for name in ("DerivedData", "SwiftPackages"):
            (wt / name).mkdir()
            (wt / name / "f.bin").write_bytes(b"x" * 10)
        return repo, wt

    def test_clean_cache_clears_only_the_caches_of_a_free_slot(self):
        repo, wt = self.cache_slot()
        self.run_slots(repo, "release", "IOS-1")
        r = self.run_slots(repo, "clean-cache", "a")
        self.assertIn("freed 20 bytes", r.stdout)
        self.assertFalse((wt / "DerivedData").exists() or (wt / "SwiftPackages").exists())
        self.assertTrue((wt / "App.xcodeproj").is_dir())

    def test_clean_cache_refuses_a_claimed_slot(self):
        repo, wt = self.cache_slot()
        r = self.run_slots(repo, "clean-cache", "a", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("claimed by IOS-1", r.stderr)
        self.assertTrue((wt / "DerivedData").exists())

    def test_clean_cache_refuses_a_dirty_slot(self):
        repo, wt = self.cache_slot()
        self.run_slots(repo, "release", "IOS-1")
        (wt / "new.txt").write_text("n\n")
        r = self.run_slots(repo, "clean-cache", "a", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("uncommitted changes", r.stderr)
        self.assertTrue((wt / "DerivedData").exists())

    def test_clean_cache_refuses_a_slot_with_an_armed_gate(self):
        repo, wt = self.cache_slot()
        self.run_slots(repo, "release", "IOS-1")
        self.wgit(wt, "switch", "-q", "jane/improvement/IOS-1")
        marker = self.home / "state" / "gate" / "active" / "IOS-1"
        marker.parent.mkdir(parents=True)
        marker.write_text(str(__import__("time").time()))
        r = self.run_slots(repo, "clean-cache", "a", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("gate of IOS-1 is armed", r.stderr)

    def test_package_release_keeps_the_worktree_when_run_from_inside_it(self):
        repo = make_repo(self.work, "blue-utils", branch="master", files={"Package.swift": 'Package(name: "U")'})
        git(repo, "config", "url." + str(self.work / "blue-utils-origin.git") + ".insteadOf",
            "git@github.com:gdncomm/blue-utils.git", e=env(self.home))
        git(repo, "remote", "set-url", "origin", "git@github.com:gdncomm/blue-utils.git", e=env(self.home))
        out = json.loads(self.run_slots(repo, "acquire", "IOS-9", "--type", "story", "--base", "master",
                                        "--prefix", "jane").stdout)
        wt = Path(out["worktree"])
        r = self.run_slots(wt, "release", "IOS-9")
        self.assertIn("worktree kept", r.stdout)
        self.assertTrue(wt.is_dir())
        self.run_slots(repo, "release", "IOS-9")
        self.assertFalse(wt.exists())

    def test_unknown_repo_stops_and_asks(self):
        repo = make_repo(self.work, "docs")
        git(repo, "config", "url." + str(self.work / "docs-origin.git") + ".insteadOf",
            "git@github.com:gdncomm/docs.git", e=env(self.home))
        git(repo, "remote", "set-url", "origin", "git@github.com:gdncomm/docs.git", e=env(self.home))
        r = self.run_slots(repo, "acquire", "IOS-3", "--type", "task", "--base", "develop", "--prefix", "jane",
                           check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("cannot tell app from package", r.stderr)

    def test_legacy_pool_is_kept_for_blibli_ios_app(self):
        repo = make_repo(self.work, "BlibliIOSApp", files={"BlibliMobile-iOS/x": "x"})
        legacy = self.work / "worktrees" / ".slots"
        legacy.mkdir(parents=True)
        _, pool, _ = ticket_slots.pool_dirs("gdncomm/BlibliIOSApp", repo)
        self.assertEqual(pool, self.work / "worktrees")
        _, pool2, _ = ticket_slots.pool_dirs("gdncomm/Other", repo)
        self.assertEqual(pool2, self.work / "worktrees" / "Other")

    def test_device_pick_ignores_list_order_and_never_takes_an_ipod(self):
        rt = {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-26-5", "version": "26.5", "isAvailable": True,
              "supportedDeviceTypes": [{"identifier": i} for i in ("d16", "d15", "d6s")]}
        types = [{"name": "iPhone 16 Pro", "identifier": "d16", "productFamily": "iPhone", "minRuntimeVersion": 800},
                 {"name": "iPhone 17 Pro", "identifier": "d17", "productFamily": "iPhone", "minRuntimeVersion": 900},
                 {"name": "iPhone 15", "identifier": "d15", "productFamily": "iPhone", "minRuntimeVersion": 700},
                 {"name": "iPhone 6s", "identifier": "d6s", "productFamily": "iPhone", "minRuntimeVersion": 100},
                 {"name": "iPod touch (7th generation)", "identifier": "dpod", "productFamily": "iPhone",
                  "minRuntimeVersion": 50}]  # newest first, the oldest device last
        self.assertEqual(ticket_slots.pick_runtime_and_device([rt], types)[1], "d16")  # 17 Pro is not supported here
        self.assertEqual(ticket_slots.pick_runtime_and_device([rt], types[::-1])[1], "d16")  # same either way round
        no_support = {k: v for k, v in rt.items() if k != "supportedDeviceTypes"}
        self.assertEqual(ticket_slots.pick_runtime_and_device([no_support], types[::-1])[1], "d17")

    def test_dirty_push_of_an_inject_branch_is_refused_before_committing(self):
        repo = self.app_repo()
        out = json.loads(self.run_slots(repo, "acquire", "IOS-9", "--type", "inject", "--base", "develop",
                                        "--prefix", "inject", "--branch", "inject/Foo-IOS-9").stdout)
        wt = Path(out["worktree"])
        (wt / "new.txt").write_text("n\n")
        r = self.run_slots(repo, "release", "IOS-9", "--dirty-action", "push", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("never pushed", r.stderr)
        self.assertEqual(self.wgit(wt, "status", "--porcelain"), "?? new.txt")  # nothing was committed
        self.assertEqual(self.wgit(wt, "ls-remote", "--heads", "origin", "inject/*"), "")

    def test_dirty_commit_or_push_of_armed_unverified_work_is_refused(self):
        repo, wt = self.dirty_slot()
        gate = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / "ticket_gate.py"), *a], cwd=wt,
                                         capture_output=True, text=True, env=env(self.home))
        self.assertEqual(gate("mark-active", "IOS-1").returncode, 0)
        before = self.wgit(wt, "rev-parse", "HEAD")
        for action in ("commit", "push"):
            r = self.release(repo, "IOS-1", action, check=False)
            self.assertEqual(r.returncode, 4)
            self.assertIn("not verified", r.stderr)
            self.assertEqual(self.wgit(wt, "rev-parse", "HEAD"), before)  # nothing was committed
        self.assertEqual(self.wgit(wt, "ls-remote", "--heads", "origin", "*IOS-1*"), "")
        self.assertEqual(gate("record-review", "IOS-1", "0").returncode, 0)
        self.assertEqual(gate("mark-verified", "IOS-1").returncode, 0)
        self.release(repo, "IOS-1", "commit")  # verified: the same work may go in
        self.assertTrue(self.wgit(wt, "log", "-1", "--format=%s", "jane/improvement/IOS-1").startswith("wip: IOS-1"))

    def test_armed_gate_covers_an_unclaimed_part_branch(self):
        repo = self.app_repo()
        wt = Path(self.acquire(repo, "IOS-1", "--branch", "jane/story/IOS-1-part-1")["worktree"])
        (wt / "new.txt").write_text("n\n")
        subprocess.run([sys.executable, str(SCRIPTS / "ticket_gate.py"), "mark-active", "IOS-1"], cwd=wt, check=True,
                       capture_output=True, env=env(self.home))
        self.run_slots(repo, "release", "a")  # frees the claim, keeps the edits and the gate
        r = self.run_slots(repo, "release", "a", "--dirty-action", "push", check=False)
        self.assertEqual(r.returncode, 4)
        self.assertIn("not verified", r.stderr)
        self.assertEqual(self.wgit(wt, "ls-remote", "--heads", "origin", "*IOS-1*"), "")

    def test_acquire_works_without_info_exclude(self):
        repo = self.app_repo()
        (repo / ".git/info/exclude").unlink()
        wt = self.acquire_slot(repo)
        self.assertIn(".jira-context/", (repo / ".git/info/exclude").read_text())
        self.assertTrue(wt.is_dir())

    def test_a_crash_during_setup_frees_the_slot_and_exits_4(self):
        repo = self.app_repo()
        bin_dir = self.work / "fakebin"
        bin_dir.mkdir()
        fake = bin_dir / "xcrun"
        fake.write_text("#!/bin/sh\necho notjson\n")
        fake.chmod(0o755)
        e = env(self.home)
        e.pop("TICKET_SLOTS_NO_SIM")
        e["PATH"] = f"{bin_dir}:{e['PATH']}"
        r = subprocess.run([sys.executable, SLOTS, "acquire", "IOS-10", "--type", "improvement", "--base", "develop",
                            "--prefix", "jane"], cwd=repo, capture_output=True, text=True, env=e)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("JSONDecodeError", r.stderr)
        self.assertEqual(self.acquire_slot(repo, "IOS-11").name, "slot-a")  # the slot is free again

    def test_repo_must_match_the_checkouts_origin(self):
        repo = self.app_repo("SellerApp")
        ok = self.run_slots(repo, "--repo", "gdncomm/SellerApp", "pool-dir", check=False)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        for cmd in (("pool-dir",), ("state",), ("status",), ("acquire", "IOS-9", "--type", "inject", "--base", "develop", "--prefix", "inject")):
            bad = self.run_slots(repo, "--repo", "gdncomm/BlibliIOSApp", *cmd, check=False)
            self.assertEqual(bad.returncode, 4, cmd)
            self.assertIn("does not match this checkout's origin (gdncomm/SellerApp)", bad.stderr)

    def test_acquire_records_the_repo_in_the_evidence_folder(self):
        repo = self.app_repo("SellerApp")
        self.acquire_slot(repo, "IOS-5")
        self.assertEqual((self.home / "evidence" / "IOS-5" / ".repo").read_text(), ticket_slots.repo_slug(repo))

    def test_repo_is_returned_in_the_origins_case(self):
        repo = self.app_repo("SellerApp")
        out = self.run_slots(repo, "--repo", "gdncomm/sellerapp", "pool-dir", check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(Path(out.stdout.strip()).name, "SellerApp")  # not the typed `sellerapp`

    def test_repo_slug(self):
        repo = make_repo(self.work, "r")
        for url, want in (("git@github.com:gdncomm/BlibliIOSApp.git", "gdncomm/BlibliIOSApp"),
                          ("https://github.com/gdncomm/blue-core-ios", "gdncomm/blue-core-ios")):
            git(repo, "remote", "set-url", "origin", url, e=env(self.home))
            self.assertEqual(ticket_slots.repo_slug(repo), want)


if __name__ == "__main__":
    unittest.main()
