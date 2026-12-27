import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitfixture import SCRIPTS, env, git, make_repo

SCRIPT = SCRIPTS / "changed_coverage.py"
spec = importlib.util.spec_from_file_location("changed_coverage", SCRIPT)
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)

REPORT_PY = SCRIPTS.parent / "skills" / "run-tests" / "scripts" / "generate_report.py"

DIFF = """diff --git a/App/Cart.swift b/App/Cart.swift
--- a/App/Cart.swift
+++ b/App/Cart.swift
@@ -3,0 +4,2 @@ struct Cart
+let a = 1
+let b = 2
@@ -10 +12 @@ func f()
-old
+new
@@ -20,2 +21,0 @@ func g()
-gone
-gone
diff --git a/App/Gone.swift b/App/Gone.swift
--- a/App/Gone.swift
+++ /dev/null
@@ -1,2 +0,0 @@
-x
-y
"""


class PureTest(unittest.TestCase):
    def test_parse_diff_counts_added_lines_only(self):
        self.assertEqual(cc.parse_diff(DIFF), {"App/Cart.swift": {4, 5, 12}})

    def test_parse_xccov(self):
        text = "  1: *\n  2: 0\n  3: 12 [\n  4: *\n"
        self.assertEqual(cc.parse_xccov(text), {1: None, 2: 0, 3: 12, 4: None})

    def test_ranges(self):
        self.assertEqual(cc.ranges([3, 4, 5, 9, 11, 12]), "3-5,9,11-12")

    def test_non_code_lines_are_ignored_and_percent_is_covered_over_executable(self):
        changed = {"App/Cart.swift": {1, 2, 3, 4}}
        cov = {1: None, 2: 5, 3: 0, 4: 0}
        res = cc.evaluate(changed, lambda p: cov)
        self.assertEqual((res["covered"], res["executable"], round(res["percent"], 1)), (1, 3, 33.3))
        self.assertEqual(res["files"][0]["uncovered"], [3, 4])

    def test_tests_pods_and_non_swift_are_not_counted(self):
        changed = {"T/CartTests.swift": {1}, "BliBliMobile-SwiftTesting/A.swift": {1}, "Pods/X/Y.swift": {1},
                   "a.m": {1}, "App/Cart.swift": {1}, "BlibliMobile-iOS/Pods/X/Z.swift": {1}}
        res = cc.evaluate(changed, lambda p: {1: 1})
        self.assertEqual([f["path"] for f in res["files"]], ["App/Cart.swift"])

    def test_a_file_name_ending_in_test_is_business_code_outside_a_test_folder(self):
        for prod in ("Payment/ABTest/ABTest.swift", "App/SpeedTest.swift"):
            self.assertFalse(cc.is_test_file(prod), prod)
        for test in ("AppTests/CartTest.swift", "BlibliMobile_XCUITest/Flow.swift", "A/BliBliMobile-SwiftTesting/B.swift"):
            self.assertTrue(cc.is_test_file(test), test)

    def test_nothing_unit_testable_gives_no_percent(self):
        res = cc.evaluate({"App/Cart.swift": {1}}, lambda p: {1: None})
        self.assertIsNone(res["percent"])

    def test_deletion_only_file_without_data_is_ignored_but_added_lines_without_data_still_count(self):
        res = cc.evaluate({"App/Gone.swift": set()}, lambda p: None)
        self.assertEqual((res["no_data"], res["percent"]), ([], None))  # status n/a, exit 0
        res = cc.evaluate({"App/Gone.swift": set(), "App/New.swift": {1}}, lambda p: None)
        self.assertEqual(res["no_data"], ["App/New.swift"])  # status not_measured

    def test_file_without_coverage_data_is_listed_apart_and_not_counted(self):
        cov = {"App/Pay.swift": {1: 1, 2: 1}}
        res = cc.evaluate({"App/Pay.swift": {1, 2}, "Other/New.swift": set(range(1, 201))}, lambda p: cov.get(p))
        self.assertEqual((res["covered"], res["executable"], res["percent"]), (2, 2, 100.0))
        self.assertEqual(res["no_data"], ["Other/New.swift"])
        self.assertEqual([f["path"] for f in res["files"]], ["App/Pay.swift"])

    @unittest.skipUnless(REPORT_PY.exists(), "run-tests is not part of this checkout (the mirror repo)")
    def test_business_filter_from_run_tests_hides_views_and_keeps_view_models(self):
        exclude = cc.load_business_filter(str(REPORT_PY))
        self.assertIsNotNone(exclude)
        res = cc.evaluate({"A/ProductView.swift": {1}, "A/CartViewModel.swift": {1}, "A/CartService.swift": {1}},
                          lambda p: {1: 1}, exclude)
        self.assertEqual([f["path"] for f in res["files"]], ["A/CartService.swift", "A/CartViewModel.swift"])
        self.assertEqual([s["path"] for s in res["skipped"]], ["A/ProductView.swift"])

    @unittest.skipUnless(REPORT_PY.exists(), "run-tests is not part of this checkout (the mirror repo)")
    def test_business_filter_hides_presenters_and_any_file_with_ui_code(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "A"))
            for name, body in {"PriceHelper": "import Foundation\n", "ColorHelper": "import UIKit\nlet v = UILabel()\n", "BadgeHandler": "let l = UILabel()\n", "SyncHandler": "import Foundation\n", "CartViewModel": "let v = UIView()\n", "PayService": "let l = UILabel()\n", "OrderViewModel": "import Foundation\n", "TintHelper": "import UIKit\nlet c = UIColor.red\n",
                               "CartPresenter": "import Foundation\n"}.items():
                with open(os.path.join(root, "A", name + ".swift"), "w") as f:
                    f.write(body)
            exclude = cc.load_business_filter(str(REPORT_PY), root)
            self.assertIsNone(exclude("A/PriceHelper.swift"))
            self.assertEqual(exclude("A/ColorHelper.swift"), "UI helper")
            self.assertIsNone(exclude("A/TintHelper.swift"))
            self.assertEqual(exclude("A/BadgeHandler.swift"), "UI handler")
            self.assertIsNone(exclude("A/SyncHandler.swift"))
            self.assertIsNotNone(exclude("A/CartPresenter.swift"))
            self.assertIsNone(exclude("A/CartViewModel.swift"))
            self.assertEqual(exclude("A/PayService.swift"), "UI code")
            self.assertIsNone(exclude("A/OrderViewModel.swift"))

    def test_paths_with_spaces_and_quotes_are_kept(self):
        d = "+++ b/App/My File.swift\t\n@@ -1 +1 @@\n+x\n+++ \"b/App/Caf\\303\\251.swift\"\n@@ -1 +1 @@\n+y\n"
        self.assertIn("App/My File.swift", cc.parse_diff(d))

    def test_test_support_folders_are_skipped(self):
        res = cc.evaluate({"BlibliMobile-iOS/FooTests/Mocks/MockService.swift": {1}, "A/UITests/H.swift": {1}},
                          lambda p: {1: 0})
        self.assertEqual(res["files"], [])

    def test_missing_report_file_means_no_filter(self):
        self.assertIsNone(cc.load_business_filter("/nonexistent/generate_report.py"))


class CliTest(unittest.TestCase):
    """A real repo and a fake `xcrun` that answers `xccov view --archive --file <path> <bundle>`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.repo = make_repo(self.tmp.name, "app", files={"App/Cart.swift": "a\nb\nc\n"})
        git(self.repo, "checkout", "-q", "-b", "adit/improvement/IOS-1", e=env(self.home))
        bin_dir = Path(self.tmp.name) / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "xcrun"
        fake.write_text('#!/bin/sh\ncat "$FAKE_XCCOV"\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        self.bundle = Path(self.tmp.name) / "result.xcresult"
        self.bundle.mkdir()
        self.xccov = Path(self.tmp.name) / "xccov.txt"
        self.env = env(self.home)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        self.env["FAKE_XCCOV"] = str(self.xccov)

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *extra):
        if self.bundle.exists() and not getattr(self, "stale", False):
            os.utime(self.bundle, None)  # the bundle is newer than the edits, as after a real test run
        return subprocess.run([sys.executable, str(SCRIPT), "--xcresult", str(self.bundle), "--base", "develop",
                               *extra], cwd=self.repo, capture_output=True, text=True, env=self.env)

    def change(self):
        (self.repo / "App/Cart.swift").write_text("a\nb\nc\nd\ne\nf\n")  # lines 4-6 are new

    def test_below_minimum_fails_and_lists_uncovered_lines(self):
        self.change()
        self.xccov.write_text("  4: 1\n  5: 0\n  6: 0\n")
        r = self.cli()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("33.3% (1/3)", r.stdout)
        self.assertIn("uncovered: 5-6", r.stdout)

    def test_diff_prefix_config_does_not_hide_a_modified_tracked_file(self):
        self.change()
        for key in ("diff.noprefix", "diff.mnemonicPrefix"):
            git(self.repo, "config", key, "true", e=self.env)
            _, changed = cc.changed_lines(str(self.repo), "develop")
            self.assertEqual(changed, {"App/Cart.swift": {4, 5, 6}}, key)
            git(self.repo, "config", "--unset", key, e=self.env)

    def test_at_minimum_passes(self):
        self.change()
        self.xccov.write_text("  4: 1\n  5: 2\n  6: 3\n")
        r = self.cli("--min", "100")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS", r.stdout)

    def test_new_untracked_file_counts_every_line(self):
        (self.repo / "App/Fresh.swift").write_text("x\ny\n")
        self.xccov.write_text("  1: 0\n  2: 0\n")
        r = self.cli("--json")
        data = json.loads(r.stdout)
        self.assertEqual(r.returncode, 1)
        self.assertEqual((data["covered"], data["executable"], data["status"]), (0, 2, "fail"))

    def test_no_change_is_not_applicable_and_passes(self):
        r = self.cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("n/a", r.stdout)

    def test_only_skipped_files_stay_not_applicable_and_pass(self):
        (self.repo / "CartTests").mkdir()
        (self.repo / "CartTests/CartTests.swift").write_text("a\nb\n")  # a test file: skipped, not counted
        self.xccov.write_text("something unexpected\n")
        r = self.cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("n/a", r.stdout)

    def test_nothing_measured_is_not_a_pass(self):
        self.change()
        self.xccov.write_text("something unexpected\n")
        r = self.cli()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT MEASURED", r.stdout)
        self.assertIn("WARNING no coverage data, not counted: App/Cart.swift", r.stdout)

    def test_89_96_percent_does_not_round_up_to_a_pass(self):
        (self.repo / "App/Cart.swift").write_text("".join(f"l{i}\n" for i in range(1, 1001)))
        self.xccov.write_text("".join(f"  {i}: {1 if i > 104 else 0}\n" for i in range(1, 1001)))
        r = self.cli()  # lines 4..1000 changed: 997 executable, 104-3=101 uncovered => 89.87%
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_stale_bundle_is_an_error(self):
        self.change()
        self.stale = True
        old = (self.repo / "App/Cart.swift").stat().st_mtime - 100
        os.utime(self.bundle, (old, old))
        r = self.cli()
        self.assertEqual(r.returncode, 2)
        self.assertIn("older than the changed files", r.stderr)

    def test_missing_bundle_is_an_error(self):
        self.bundle.rmdir()
        r = self.cli()
        self.assertEqual(r.returncode, 2)
        self.assertIn("no result bundle", r.stderr)

    def test_unknown_base_is_an_error(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--xcresult", str(self.bundle), "--base", "nope"],
                           cwd=self.repo, capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
