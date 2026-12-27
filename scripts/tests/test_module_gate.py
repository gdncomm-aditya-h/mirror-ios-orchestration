import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from gitfixture import SCRIPTS

spec = importlib.util.spec_from_file_location("module_gate", SCRIPTS / "module_gate.py")
mg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mg)

# Shapes copied from real `xcresulttool get test-results tests` output (Xcode 26).
TESTS_DOC = {"testNodes": [{"nodeType": "Test Plan", "name": "Lib", "result": "Failed", "children": [
    {"nodeType": "Unit test bundle", "name": "LibTests", "result": "Failed", "children": [
        {"nodeType": "Test Suite", "name": "PayTests", "result": "Failed", "children": [
            {"nodeType": "Test Case", "name": "testA()", "result": "Passed", "nodeIdentifier": "PayTests/testA()"},
            {"nodeType": "Test Case", "name": "testFail()", "result": "Failed", "nodeIdentifier": "PayTests/testFail()",
             "children": [{"nodeType": "Failure Message", "name": "x"}]},
            {"nodeType": "Test Case", "name": "testSkip()", "result": "Skipped", "nodeIdentifier": "PayTests/testSkip()"},
        ]}]}]}]}


def snap(scope=(), passed=(), failed=()):
    return {"scope": list(scope), "tests": {"passed": list(passed), "failed": list(failed)}}


class ParseTestsTest(unittest.TestCase):
    def test_ids_carry_the_bundle_and_skipped_is_ignored(self):
        res = mg.parse_tests(TESTS_DOC)
        self.assertEqual(res["passed"], ["LibTests/PayTests/testA()"])
        self.assertEqual(res["failed"], ["LibTests/PayTests/testFail()"])


class CompareTest(unittest.TestCase):
    def test_new_failures_pre_existing_and_a_new_test_that_fails(self):
        before = snap(["T/S"], passed=["B/S/a()"], failed=["B/S/old()"])
        after = snap(["T/S"], failed=["B/S/a()", "B/S/old()", "B/S/brandNew()"])
        r = mg.compare(before, after, on_base=lambda suite: True)
        self.assertEqual(r["newFailures"], ["B/S/a()", "B/S/brandNew()"])
        self.assertEqual(r["preExisting"], ["B/S/old()"])

    def test_a_passed_test_with_no_result_now_is_listed_as_missing(self):
        r = mg.compare(snap(passed=["a", "gone"]), snap(passed=["a"]))
        self.assertEqual((r["missing"], r["newFailures"]), (["gone"], []))

    def test_flaky_tests_are_not_failures(self):
        r = mg.compare(snap(passed=["a"]), snap(failed=["a"]), flaky=["a"])
        self.assertEqual((r["newFailures"], r["flaky"]), ([], ["a"]))

    def test_a_suite_on_base_that_missed_the_baseline_run_is_unknown(self):
        r = mg.compare(snap(["T/S"]), snap(["T/S", "T/Old", "T/New"], failed=["B/Old/a()", "B/New/a()"]),
                       on_base=lambda suite: suite == "Old")
        self.assertEqual((r["unknownFailures"], r["newFailures"]), (["B/Old/a()"], ["B/New/a()"]))

    def test_the_after_run_must_cover_the_baseline_scope(self):
        with self.assertRaises(ValueError):
            mg.compare(snap(["T/A", "T/B"]), snap(["T/A"]))

    def test_a_module_baseline_from_the_previous_version_still_compares(self):
        before = {**snap(["Payment"], passed=["a"]), "modules": {}}
        self.assertEqual(mg.compare(before, snap(["T/S"], passed=["a"]))["newFailures"], [])


class CliTest(unittest.TestCase):
    def run_compare(self, before, after):
        with tempfile.TemporaryDirectory() as d:
            b, a = Path(d) / "b.json", Path(d) / "a.json"
            b.write_text(json.dumps(before))
            a.write_text(json.dumps(after))
            return mg.main(["compare", "--before", str(b), "--after", str(a)])

    def test_exit_codes(self):
        ok = snap(passed=["a"])
        self.assertEqual(self.run_compare(ok, ok), 0)
        self.assertEqual(self.run_compare(ok, snap(failed=["a"])), 1)

    def test_a_missing_baseline_file_is_an_error(self):
        self.assertEqual(mg.main(["compare", "--before", "/nonexistent.json", "--after", "/nonexistent.json"]), 2)


if __name__ == "__main__":
    unittest.main()
