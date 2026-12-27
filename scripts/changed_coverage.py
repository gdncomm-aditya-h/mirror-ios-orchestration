#!/usr/bin/env python3
"""Unit-test coverage of the lines a ticket changed (the verify gate's coverage check).

  changed_coverage.py --xcresult <result.xcresult> --base <ref> [--min 90] [--json] [--repo <dir>]

Changed lines = what the working tree adds against the merge-base of <base> and HEAD, plus whole untracked
Swift files. Only production Swift counts: test files, Pods and packages are skipped, and so are the files
the run-tests report hides with `-b` (views, routers, constants, DTOs, plain models). The coverage of each
remaining changed line comes from `xcrun xccov view --archive --file`. Lines the compiler does not count
(comments, braces, declarations) are ignored, so the result is covered / executable changed lines.
Files the result bundle has no data for (another module, an extension target) are listed as no-data and left out
of the percentage when other files were measured: they are a warning, not a failure. When nothing at all was
measured (every counted file has no data) the check is `not_measured` and exits 2, never a pass.

Exit: 0 at or above --min, or when no changed line can be unit tested; 1 below --min; 2 on an error or when nothing
was measured.

shortcut: the business-logic file filter is read from run-tests' generate_report.py by AST; if that file
moves or changes shape the filter is skipped (and said so) and every production file counts, upgrade to a
shared module when run-tests next changes.
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys

HUNK_RX = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
LINE_RX = re.compile(r"^\s*(\d+):\s+(\*|\d+)(?!\d)")
THIRD_PARTY = ("Pods/", "SwiftPackages/", "ExtFrameworks/", "Carthage/")
FILTER_NAMES = {"NON_BUSINESS_NAMES", "NON_BUSINESS_DIRS", "NON_BUSINESS_RX", "VIEWMODEL_RX", "KEEP_RX",
                "VIEW_DIR_RX", "MODEL_RX", "HELPER_RX", "UI_RX", "EXT", "_name_regex", "has_ui_code", "exclude_reason"}


def is_test_file(rel):
    """A test file lives in a test folder, or is named `...Tests.swift`. A name ending in singular `Test`
    (`ABTest.swift`, `SpeedTest.swift`) is business code unless a test folder holds it."""
    return rel.endswith("Tests.swift") or any(part.endswith(("Tests", "UITests", "XCUITest")) or "SwiftTesting" in part
                                              for part in rel.split("/")[:-1])


def parse_diff(text):
    """{path: set(line numbers added)} from `git diff -U0` output."""
    out, path = {}, None
    for line in text.splitlines():
        if line.startswith("+++ "):
            name = line[4:].rstrip("\t").strip('"')
            path = name[2:] if name.startswith("b/") else None
        elif path and (m := HUNK_RX.match(line)):
            start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            out.setdefault(path, set()).update(range(start, start + count))
    return out


def parse_xccov(text):
    """{line: execution count, or None when the line is not executable} from `xccov view --file` output."""
    out = {}
    for line in text.splitlines():
        if m := LINE_RX.match(line):
            out[int(m.group(1))] = None if m.group(2) == "*" else int(m.group(2))
    return out


def load_business_filter(report_py, root="."):
    """Return exclude_reason(rel) from run-tests' generate_report.py, or None when it cannot be read.
    `root` is the repo root that `rel` is relative to (helpers are read to look for UI code)."""
    try:
        with open(report_py) as f:
            tree = ast.parse(f.read())
        keep = []
        for node in tree.body:
            names = [t.id for t in node.targets if isinstance(t, ast.Name)] if isinstance(node, ast.Assign) else []
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names = [node.target.id]
            if isinstance(node, ast.FunctionDef):
                names = [node.name]
            if FILTER_NAMES & set(names):
                keep.append(node)
        ns = {"os": os, "re": re, "root": root}
        exec(compile(ast.Module(body=keep, type_ignores=[]), report_py, "exec"), ns)
        ns["exclude_reason"]("A/B.swift")  # fails here, not mid-run, when a needed name was not extracted
        return ns["exclude_reason"]
    except Exception:
        return None


def evaluate(changed, coverage_for, exclude_reason=None):
    """changed: {path: set(lines)}; coverage_for(path) -> {line: count|None} or None when there is no data."""
    files, skipped, no_data = [], [], []
    for path, lines in sorted(changed.items()):
        if not path.endswith(".swift") or is_test_file(path) or any("/" + d in "/" + path for d in THIRD_PARTY):
            continue
        if not lines:  # a deletion-only change has no line to measure
            continue
        why = exclude_reason(path) if exclude_reason else None
        if why:
            skipped.append({"path": path, "reason": why})
            continue
        cov = coverage_for(path)
        if cov is None:
            no_data.append(path)
            continue
        executable = sorted(n for n in lines if cov.get(n) is not None)
        covered = [n for n in executable if cov[n] > 0]
        if executable:
            files.append({"path": path, "executable": len(executable), "covered": len(covered),
                          "uncovered": [n for n in executable if cov[n] == 0]})
    total = sum(f["executable"] for f in files)
    hit = sum(f["covered"] for f in files)
    return {"files": files, "skipped": skipped, "no_data": no_data, "executable": total, "covered": hit,
            "percent": 100.0 * hit / total if total else None}


def ranges(nums):
    out, start, prev = [], None, None
    for n in nums + [None]:
        if start is None:
            start = prev = n
        elif n is not None and n == prev + 1:
            prev = n
        else:
            out.append(str(start) if start == prev else f"{start}-{prev}")
            start = prev = n
    return ",".join(out)


def run(cmd, cwd, check=True):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                           else f"{cmd[0]} failed")
    return r.stdout


def changed_lines(repo, base):
    root = run(["git", "rev-parse", "--show-toplevel"], repo).strip()
    merge_base = run(["git", "merge-base", base, "HEAD"], root).strip()
    changed = parse_diff(run(["git", "-c", "core.quotepath=off", "diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", merge_base, "--", "*.swift"], root))
    for rel in run(["git", "ls-files", "-z", "--others", "--exclude-standard", "--", "*.swift"], root).split("\0"):
        if rel:
            with open(os.path.join(root, rel), errors="replace") as f:
                changed[rel] = set(range(1, sum(1 for _ in f) + 1))
    return root, changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--xcresult", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--min", type=float, default=90.0)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        root, changed = changed_lines(args.repo, args.base)
        if not os.path.exists(args.xcresult):
            raise RuntimeError(f"no result bundle at {args.xcresult}")
        newest = max((os.path.getmtime(os.path.join(root, p)) for p in changed
                      if os.path.exists(os.path.join(root, p))), default=0)
        if os.path.getmtime(args.xcresult) < newest:
            raise RuntimeError("the result bundle is older than the changed files: re-run the tests first")

        def coverage_for(rel):
            r = subprocess.run(["xcrun", "xccov", "view", "--archive", "--file", os.path.join(root, rel),
                                args.xcresult], capture_output=True, text=True)
            return (parse_xccov(r.stdout) or None) if r.returncode == 0 else None

        report = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "run-tests", "scripts",
                              "generate_report.py")
        exclude = load_business_filter(report, root)
        res = evaluate(changed, coverage_for, exclude)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    res["min"] = args.min
    res["business_filter"] = exclude is not None
    if res["percent"] is None and res["no_data"]:
        res["status"] = "not_measured"
    elif res["percent"] is None:
        res["status"] = "n/a"
    else:
        res["status"] = "pass" if res["covered"] * 100 >= args.min * res["executable"] else "fail"
    if args.json:
        print(json.dumps(res, indent=1))
    else:
        if res["status"] == "n/a":
            print("changed-line coverage: n/a, no changed line can be unit tested")
        elif res["status"] == "not_measured":
            print("changed-line coverage: NOT MEASURED, the result bundle has no data for any changed file")
        else:
            print(f"changed-line coverage: {res['percent']:.1f}% ({res['covered']}/{res['executable']}), "
                  f"min {args.min:g}%: {res['status'].upper()}")
        for f in res["files"]:
            tail = f"  uncovered: {ranges(f['uncovered'])}" if f["uncovered"] else ""
            note = f"  ({f['note']})" if f.get("note") else ""
            print(f"  {f['path']}  {f['covered']}/{f['executable']}{tail}{note}")
        if res["no_data"]:
            print(f"  WARNING no coverage data, not counted: {', '.join(res['no_data'])}. "
                  "Run the tests of their module to measure them.")
        if res["skipped"]:
            print(f"  skipped as non-business: {', '.join(s['path'].rsplit('/', 1)[-1] for s in res['skipped'])}")
        if not exclude:
            print("  note: business-logic filter unavailable, every changed production file counted")
    return {"fail": 1, "not_measured": 2}.get(res["status"], 0)


if __name__ == "__main__":
    sys.exit(main())
