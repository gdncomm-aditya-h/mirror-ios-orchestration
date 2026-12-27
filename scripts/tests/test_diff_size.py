import os
import sys
import tempfile
import unittest
from pathlib import Path

from gitfixture import SCRIPTS, env, git, make_repo

sys.path.insert(0, str(SCRIPTS))
import diff_size  # noqa: E402
import flowconfig  # noqa: E402


def lines(n):
    return "".join(f"let v{i} = {i}\n" for i in range(n))


class ExclusionTest(unittest.TestCase):
    def test_rules(self):
        cases = {"App/HomeTests/HomeVMTests.swift": "test", "BlibliUITests/Flow.swift": "test",
                 "App.xcodeproj/project.pbxproj": "generated", "App/Assets.xcassets/x.imageset/a.png": "asset",
                 "App.xcworkspace/xcshareddata/swiftpm/Package.resolved": "lockfile",
                 "App/__Snapshots__/Home.png": "snapshot", "AppTests/Fixtures/home.json": "test",
                 "App/Home/HomeView.swift": None, "App/en.lproj/Localizable.strings": None,
                 "App/Mocks/HomeMock.swift": None,
                 "BlibliMobile-iOS/BliBliMobile-SwiftTesting/Mocks/M.swift": "test",
                 "BlibliMobile-iOS/TestForgeMacros/IOS-1-C1.json": "generated", "macros/m.json": None}
        for path, want in cases.items():
            self.assertEqual(diff_size.exclusion(path), want, path)


class CountTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        os.environ["IOS_TICKET_FLOW_HOME"] = str(self.root / "home")
        self.repo = make_repo(self.root, "App", files={"App/Old.swift": lines(50), "logo.bin": "a"})
        self.e = env(self.root / "home")
        git(self.repo, "checkout", "-q", "-b", "jane/story/IOS-1", e=self.e)

    def tearDown(self):
        os.environ.pop("IOS_TICKET_FLOW_HOME", None)
        self.tmp.cleanup()

    def write(self, rel, text):
        f = self.repo / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def commit(self):
        git(self.repo, "add", "-A", e=self.e)
        git(self.repo, "commit", "-q", "-m", "c", e=self.e)

    def count(self):
        return diff_size.count("origin/develop", str(self.repo))

    def test_counts_committed_uncommitted_and_untracked_and_skips_tests(self):
        self.write("App/A.swift", lines(300))
        self.write("AppTests/ATests.swift", lines(400))
        self.commit()
        self.write("App/B.swift", lines(150))
        git(self.repo, "add", "App/B.swift", e=self.e)
        self.write("App/C.swift", lines(100))
        out = self.count()
        self.assertEqual((out["total"], out["cap"], out["over"]), (550, 500, True))
        files = {f["path"]: f for f in out["files"]}
        self.assertEqual(files["AppTests/ATests.swift"]["excluded"], "test")
        self.assertEqual(files["App/C.swift"]["added"], 100)
        self.assertIn("?? App/C.swift", git(self.repo, "status", "--porcelain", e=self.e))  # real index untouched

    def test_rename_counts_once_under_new_path(self):
        git(self.repo, "mv", "App/Old.swift", "App/New.swift", e=self.e)
        self.commit()
        out = self.count()
        self.assertEqual([f["path"] for f in out["files"]], ["App/New.swift"])
        self.assertEqual(out["total"], 0)

    def test_unstaged_rename_counts_once_under_new_path(self):
        (self.repo / "App/Old.swift").rename(self.repo / "App/New.swift")
        out = self.count()
        self.assertEqual([f["path"] for f in out["files"]], ["App/New.swift"])
        self.assertEqual(out["total"], 0)

    def test_non_ascii_path_is_reported_plainly(self):
        self.write("App/Grün.swift", lines(3))
        self.commit()
        self.assertEqual([f["path"] for f in self.count()["files"]], ["App/Grün.swift"])

    def test_binary_counts_zero(self):
        (self.repo / "logo.bin").write_bytes(b"\x00\x01\x02" * 50)
        self.commit()
        self.assertEqual(self.count()["total"], 0)

    def test_cap_comes_from_config(self):
        cfg = flowconfig.load()
        flowconfig.set_value(cfg, "sizeCap", "1000")
        flowconfig.save(cfg)
        self.write("App/A.swift", lines(550))
        out = self.count()
        self.assertEqual((out["cap"], out["over"]), (1000, False))


if __name__ == "__main__":
    unittest.main()
