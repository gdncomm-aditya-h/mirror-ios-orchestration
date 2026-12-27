import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gitfixture import SCRIPTS, env, git, make_repo

sys.path.insert(0, str(SCRIPTS))
import clean  # noqa: E402
import ticket_slots  # noqa: E402

DAY = 86400


class CleanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.ev = self.home / "evidence"
        self.ev.mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"IOS_TICKET_FLOW_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.old_cwd = os.getcwd()
        os.chdir(self.tmp.name)  # not a git checkout: no slot pool
        self.addCleanup(os.chdir, self.old_cwd)

    def folder(self, name, age_days, files=None):
        d = self.ev / name
        d.mkdir()
        for fname, data in (files or {"a.png": b"x"}).items():
            (d / fname).write_bytes(data)
            os.utime(d / fname, (time.time() - age_days * DAY,) * 2)
        os.utime(d, (time.time() - age_days * DAY,) * 2)
        return d

    def run_main(self, *argv, open_keys=frozenset()):
        out = io.StringIO()
        with mock.patch.object(clean, "open_pr_keys", return_value=open_keys), contextlib.redirect_stdout(out):
            self.assertEqual(clean.main(list(argv)), 0)
        return out.getvalue()

    def test_suffix_folder_maps_to_ticket_key(self):
        self.assertEqual(clean.ticket_key("IOS-45723-ct"), "IOS-45723")
        self.assertIsNone(clean.ticket_key("scratch"))

    def test_open_pr_protects_evidence_even_with_a_suffix(self):
        keep = self.folder("IOS-1-ct", 30)
        gone = self.folder("IOS-2", 30)
        self.run_main("--apply", open_keys={"IOS-1"})
        self.assertTrue(keep.exists())
        self.assertFalse(gone.exists())

    def test_the_repo_a_ticket_was_done_in_is_asked_for_open_prs(self):
        d = self.folder("IOS-9", 30)
        (d / ".repo").write_text("gdncomm/blue-core-ios")
        os.utime(d / ".repo", (time.time() - 30 * DAY,) * 2)
        with mock.patch.object(clean, "open_pr_keys", return_value={"IOS-9"}) as asked, \
                mock.patch.object(clean, "flow_repos", return_value=["gdncomm/BlibliIOSApp"]), \
                contextlib.redirect_stdout(io.StringIO()):
            clean.main(["--apply"])
        self.assertEqual(asked.call_args.args[0], ["gdncomm/BlibliIOSApp", "gdncomm/blue-core-ios"])
        self.assertTrue(d.exists())  # its draft PR is in the non-default repo

    def test_failed_gh_keeps_everything_and_says_why(self):
        d = self.folder("IOS-2", 30)
        out = self.run_main("--apply", open_keys=None)
        self.assertTrue(d.exists())
        self.assertIn("could not ask GitHub", out)

    def test_recent_evidence_and_non_ticket_folders_are_kept(self):
        new, other = self.folder("IOS-3", 1), self.folder("scratch", 90)
        self.run_main("--apply")
        self.assertTrue(new.exists() and other.exists())

    def test_dry_run_deletes_nothing(self):
        d = self.folder("IOS-2", 30)
        out = self.run_main()
        self.assertTrue(d.exists())
        self.assertIn("dry run", out)

    def test_open_pr_keys_reads_titles_and_branches_and_fails_closed(self):
        ok = SimpleNamespace(returncode=0, stdout=json.dumps(
            [{"title": "IOS-7 fix", "headRefName": "jane/bug/IOS-8"}]))
        self.assertEqual(clean.open_pr_keys(["o/r"], run=lambda *a, **k: ok), {"IOS-7", "IOS-8"})
        bad = SimpleNamespace(returncode=1, stdout="")
        self.assertIsNone(clean.open_pr_keys(["o/r"], run=lambda *a, **k: bad))

    def test_log_at_the_limit_is_untouched_and_above_it_is_planned(self):
        d = self.folder("IOS-4", 30, {"at.log": b"x" * 1024 * 1024, "over.log": b"x" * (1024 * 1024 + 1)})
        now = time.time()
        planned = clean.plan_logs(self.ev, 1, now, set(), set())
        self.assertEqual([p.name for p in planned], ["over.log"])
        self.assertEqual(d.name, "IOS-4")

    def test_recent_log_is_skipped(self):
        self.folder("IOS-5", 0, {"live.log": b"x" * 2 * 1024 * 1024})
        self.assertEqual(clean.plan_logs(self.ev, 1, time.time(), set(), set()), [])

    def test_truncate_keeps_the_tail_and_leaves_short_logs_alone(self):
        long = self.folder("IOS-6", 30, {"b.log": "".join(f"line {i}\n" for i in range(100)).encode()})
        freed = clean.truncate_log(long / "b.log", keep_lines=10)
        lines = (long / "b.log").read_text().splitlines()
        self.assertGreater(freed, 0)
        self.assertTrue(lines[0].startswith("[cut by clean"))
        self.assertEqual(lines[1:], [f"line {i}" for i in range(90, 100)])
        exact = self.folder("IOS-9", 30, {"c.log": b"a\nb\nc\n"})
        self.assertEqual(clean.truncate_log(exact / "c.log", keep_lines=3), 0)
        self.assertEqual((exact / "c.log").read_bytes(), b"a\nb\nc\n")

    def test_logs_inside_a_deleted_folder_are_not_counted_twice(self):
        self.folder("IOS-8", 30, {"big.log": b"x" * 2 * 1024 * 1024})
        out = self.run_main("--log-max-mb", "1")
        logs_row = next(l for l in out.splitlines() if l.startswith("logs"))
        self.assertEqual(logs_row.split()[1], "0")


class PrReplyTest(unittest.TestCase):
    run_main = CleanTest.run_main

    def setUp(self):
        CleanTest.setUp(self)
        self.repo = make_repo(Path(self.tmp.name).resolve(), "App")
        os.chdir(self.repo)
        self.wt = ticket_slots.pool_dirs("gdncomm/App", self.repo)[1] / "pr-reply"
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.wt), "develop", e=env(self.home))

    def test_pr_reply_listed_in_dry_run_and_removed_when_clean(self):
        out = self.run_main("--repo", "gdncomm/App", "--categories", "pr-reply")
        self.assertIn("pr-reply", out)
        self.assertTrue(self.wt.exists())
        self.run_main("--repo", "gdncomm/App", "--categories", "pr-reply", "--apply")
        self.assertFalse(self.wt.exists())

    def test_pr_reply_that_cannot_be_removed_is_kept(self):
        git(self.repo, "worktree", "lock", str(self.wt), e=env(self.home))
        out = self.run_main("--repo", "gdncomm/App", "--categories", "pr-reply", "--apply")
        self.assertIn("pr-reply: kept", out)
        self.assertTrue(self.wt.exists())

    def test_pr_reply_with_a_failing_git_status_is_kept(self):
        (self.wt / ".git").write_text("gitdir: /nonexistent\n")
        out = self.run_main("--repo", "gdncomm/App", "--categories", "pr-reply", "--apply")
        self.assertIn("pr-reply: kept", out)
        self.assertTrue(self.wt.exists())

    def test_dirty_pr_reply_is_kept(self):
        (self.wt / "wip.txt").write_text("x")
        out = self.run_main("--repo", "gdncomm/App", "--categories", "pr-reply", "--apply")
        self.assertIn("pr-reply: kept (uncommitted changes)", out)
        self.assertTrue((self.wt / "wip.txt").exists())


if __name__ == "__main__":
    unittest.main()
