#!/usr/bin/env python3
"""The test suites a change needs: suites named after a changed file, and suites that mention a changed type.

  select_suites.py (--base <ref> | --files <path>...) [--repo <dir>] [--test-dir <rel dir>] [--cap 30]

`--base` reads the diff of the working tree; `--files` takes the plan's file list before any code exists.
Prints one `<test target>/<Suite>` per line, the value `run_tests.sh -o` takes. A changed test file is always
included. A changed type is a top-level struct, class, enum, actor or protocol declared in a changed file, not an
extension. Above the cap, only name matches and changed test files stay. stderr says so, and lists each changed
file with no suite as `no tests: <file>`.

Exit: 0, or 2 on an error.
"""
import argparse
import os
import re
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "skills", "run-tests", "scripts"))
import changed_coverage as cc  # noqa: E402
import list_suites  # noqa: E402
import repo_profile  # noqa: E402


def default_test_dir(root):
    prof = repo_profile.detect(root)
    return os.path.normpath(os.path.join(prof.get("appDir") or ".", prof.get("unitTarget") or "BliBliMobile-SwiftTesting"))


def select(root, files, test_dir, cap=30):
    """(sorted suite names, changed production files with no suite, True when the cap dropped reference matches)."""
    prefix = test_dir.strip("/") + "/"
    tests = {}
    for f in sorted((root / test_dir).rglob("*.swift")):
        text = f.read_text(errors="replace")
        tests[f.relative_to(root).as_posix()] = (f.stem, text, list_suites.suites(text))
    named, referenced, uncovered = set(), set(), []
    for rel in files:
        if not rel.endswith(".swift") or any("/" + d in "/" + rel for d in cc.THIRD_PARTY):
            continue
        if rel.startswith(prefix):
            named.update(tests.get(rel, ("", "", []))[2])
            continue
        if cc.is_test_file(rel):
            continue
        stem = Path(rel).stem
        source = (root / rel).read_text(errors="replace") if (root / rel).is_file() else ""
        types = [m.group("name") for m in list_suites.DECL.finditer(source) if m.group("kind") != "extension"]
        mention = re.compile(r"\b(?:%s)\b" % "|".join(types)) if types else None
        hit = False
        for test_stem, text, suites in tests.values():
            if test_stem in (stem + "Tests", stem + "Test"):
                named.update(suites)
            elif mention and mention.search(text):
                referenced.update(suites)
            else:
                continue
            hit = hit or bool(suites)
        if not hit:
            uncovered.append(rel)
    if len(named | referenced) > cap:
        return sorted(named), uncovered, True
    return sorted(named | referenced), uncovered, False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--base")
    what.add_argument("--files", nargs="+")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--test-dir")
    ap.add_argument("--cap", type=int, default=30)
    args = ap.parse_args(argv)
    try:
        root = Path(cc.run(["git", "rev-parse", "--show-toplevel"], args.repo).strip())
        files = args.files if args.files else sorted(cc.changed_lines(args.repo, args.base)[1])
        test_dir = args.test_dir or default_test_dir(root)
        if not (root / test_dir).is_dir():
            raise RuntimeError(f"no test folder at {root / test_dir}")
        suites, uncovered, capped = select(root, files, test_dir, args.cap)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    target = Path(test_dir).name
    for name in suites:
        print(f"{target}/{name}")
    if capped:
        print(f"more than {args.cap} suites: name matches only", file=sys.stderr)
    for rel in uncovered:
        print(f"no tests: {rel}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
