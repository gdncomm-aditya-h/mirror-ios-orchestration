#!/usr/bin/env python3
"""Regression gate of the verify step: a snapshot of the selected suites' results, and a comparison.

  module_gate.py snapshot --xcresult <bundle> --suites T/A,T/B --out <file>
  module_gate.py compare  --before <file> --after <file> [--base <ref>] [--repo <dir>] [--flaky id,id] [--json]

The suites come from select_suites.py. `snapshot` saves them (its scope) with the passed and failed test ids of
one `.xcresult`. The after run must cover the baseline's scope, else `compare` exits 2. A test that failed now
and did not fail before is a new failure. The one exception: its suite already exists on <base> but was not in the
baseline run, so nobody knows how it did before; it is listed as unknown. A test that passed before and has no
result now is listed as missing; it does not fail the gate, because a test can be removed on purpose.

Exit: 0 pass, 1 new failure, 2 error.
"""
import argparse
import json
import os
import subprocess
import sys


def parse_tests(doc):
    """{"passed": [id], "failed": [id]} from `xcresulttool get test-results tests` JSON. Id = bundle/suite/test."""
    res = {"passed": [], "failed": []}

    def walk(node, bundle):
        if node.get("nodeType") == "Unit test bundle" or node.get("nodeType") == "UI test bundle":
            bundle = node.get("name", "")
        if node.get("nodeType") == "Test Case":
            tid = f"{bundle}/{node.get('nodeIdentifier') or node.get('name')}"
            if node.get("result") == "Passed":
                res["passed"].append(tid)
            elif node.get("result") == "Failed":
                res["failed"].append(tid)
        for child in node.get("children", []):
            walk(child, bundle)

    for node in doc.get("testNodes", []):
        walk(node, "")
    return res


def compare(before, after, flaky=(), on_base=lambda suite: False):
    """Compare two snapshots. `on_base(suite name)` says whether the suite existed before the change."""
    # a snapshot from plugin 1.14 lists modules, not suites, as its scope: compare its test results only
    scope = set() if "modules" in before else set(before.get("scope", []))
    missing = sorted(scope - set(after.get("scope", [])))
    if missing:
        raise ValueError(f"the after run did not cover the baseline's suites: {', '.join(missing)}")
    failed_before = set(before["tests"]["failed"])
    passed_before = set(before["tests"]["passed"])
    failed_after = after["tests"]["failed"]
    flaky = set(flaky)
    ran = {s.split("/")[-1] for s in scope}
    new, unknown = [], []
    for t in failed_after:
        if t in failed_before or t in flaky:
            continue
        suite = t.split("/")[1] if t.count("/") > 1 else ""
        (unknown if t not in passed_before and suite not in ran and on_base(suite) else new).append(t)
    return {"newFailures": new, "unknownFailures": unknown,
            "preExisting": [t for t in failed_after if t in failed_before],
            "missing": sorted(passed_before - set(after["tests"]["passed"]) - set(failed_after)),
            "flaky": [t for t in failed_after if t in flaky and t not in failed_before]}


def snapshot(xcresult, suites):
    r = subprocess.run(["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", xcresult],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"xcresulttool: {r.stderr.strip()[:200]}")
    tests = parse_tests(json.loads(r.stdout))
    if not tests["passed"] and not tests["failed"]:
        raise ValueError("no test results in the bundle: the run did not execute")
    return {"tests": tests, "scope": sorted(set(suites))}


def _load(path):
    with open(os.path.expanduser(path)) as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("--xcresult", required=True)
    s.add_argument("--suites", required=True)
    s.add_argument("--out", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--before", required=True)
    c.add_argument("--after", required=True)
    c.add_argument("--base")
    c.add_argument("--repo", default=".")
    c.add_argument("--flaky", default="")
    c.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "snapshot":
            snap = snapshot(args.xcresult, [x for x in args.suites.split(",") if x])
            out = os.path.expanduser(args.out)
            os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
            with open(out, "w") as f:
                json.dump(snap, f, indent=1)
            print(f"snapshot: {len(snap['tests']['passed'])} passed, {len(snap['tests']['failed'])} failed, "
                  f"{len(snap['scope'])} suites")
            return 0

        def on_base(suite):
            if not args.base:
                return True
            pattern = r"(struct|class|actor|extension) +" + suite + r"([^A-Za-z0-9_]|$)"
            return subprocess.run(["git", "grep", "-qE", pattern, args.base, "--", "*.swift"], cwd=args.repo,
                                  capture_output=True).returncode == 0

        res = compare(_load(args.before), _load(args.after), [t for t in args.flaky.split(",") if t], on_base)
        bad = bool(res["newFailures"])
        if args.json:
            print(json.dumps(res, indent=1))
        else:
            print(f"regression: {'FAIL' if bad else 'PASS'}")
            for t in res["newFailures"]:
                print(f"  new failure: {t}")
            for key, label in (("unknownFailures", "failed, its suite was not in the baseline run"),
                               ("preExisting", "failed before the change too"), ("flaky", "flaky, passed on re-run"),
                               ("missing", "passed before, no result now")):
                if res[key]:
                    print(f"  {label}: {', '.join(res[key])}")
        return 1 if bad else 0
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
