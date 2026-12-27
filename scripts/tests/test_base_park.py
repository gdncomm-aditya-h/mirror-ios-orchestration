import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "base_park.py"


class BaseParkTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name, "repo")
        self.repo.mkdir()
        self.env = dict(os.environ, HOME=tmp.name, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        self.git("init", "-q", "-b", "develop")
        self.write("a.txt", "base\n")
        self.write("b.txt", "base\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature/X-1")
        self.write("a.txt", "committed\n")
        self.git("commit", "-qam", "ticket work")
        self.write("b.txt", "edited\n")
        self.write("staged.txt", "staged\n")
        self.git("add", "staged.txt")
        self.write("new.txt", "untracked\n")

    def write(self, name, body):
        (self.repo / name).write_text(body)

    def read(self, name):
        return (self.repo / name).read_text()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True, text=True,
                              check=True).stdout

    def park(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env=self.env,
                              capture_output=True, text=True)

    def test_park_shows_the_base_and_restore_brings_every_change_back(self):
        before = self.git("status", "--porcelain")
        r = self.park("park", "X-1", "--base", "develop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.read("a.txt"), self.read("b.txt")), ("base\n", "base\n"))
        self.assertFalse((self.repo / "new.txt").exists())
        r = self.park("restore", "X-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(self.git("branch", "--show-current").strip(), "feature/X-1")
        self.assertEqual((self.read("a.txt"), self.read("b.txt"), self.read("new.txt")),
                         ("committed\n", "edited\n", "untracked\n"))
        self.assertEqual(self.git("stash", "list"), "")

    def test_restore_takes_its_own_stash_when_another_slot_stashed_later(self):
        self.park("park", "X-1", "--base", "develop")
        self.write("b.txt", "other slot\n")
        self.git("stash", "push", "-qm", "other")
        r = self.park("restore", "X-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read("b.txt"), "edited\n")
        self.assertIn("other", self.git("stash", "list"))

    def test_a_second_park_is_refused(self):
        self.park("park", "X-1", "--base", "develop")
        self.assertEqual(self.park("park", "X-1", "--base", "develop").returncode, 2)

    def test_restore_keeps_the_stash_when_the_switch_back_fails(self):
        self.park("park", "X-1", "--base", "develop")
        self.write("a.txt", "dirty base run\n")
        self.assertEqual(self.park("restore", "X-1").returncode, 2)
        self.assertIn("ios-flow-base-X-1", self.git("stash", "list"))


if __name__ == "__main__":
    unittest.main()
