#!/usr/bin/env python3
"""Size of a ticket's change against the size cap (ticket-to-pr's size check).

  diff_size.py --base <ref> [--repo <dir>]

Total = added + deleted lines of what the working tree changes against the merge-base of <base> and HEAD
(committed, staged, unstaged and untracked, read through a private copy of the index so nothing is staged). A rename\ncounts once, under its new path, even when it was never staged.
Binary files count 0. Excluded: tests (a folder ending in Tests / UITests / XCUITest or holding SwiftTesting, with all in it, or a
file ending in Tests), TestForge macros, project.pbxproj, *.xcassets, Package.resolved and __Snapshots__. Localizable strings and app-target mocks count.
The cap is flowconfig's sizeCap (default 500).

Prints JSON {total, cap, over, files: [{path, added, deleted, excluded}]}, excluded being a reason or null.
Exit 0, or 2 with {"error": ...} when git fails.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowconfig  # noqa: E402
from changed_coverage import is_test_file  # noqa: E402
from ticket_gate import MACRO_RE  # noqa: E402


def exclusion(path):
    parts = path.split("/")
    if is_test_file(path) or Path(parts[-1]).stem.endswith("Tests"):
        return "test"
    if MACRO_RE.match(path):  # TestForge records these during verify
        return "generated"
    if parts[-1] == "project.pbxproj":
        return "generated"
    if any(p.endswith(".xcassets") for p in parts):
        return "asset"
    if parts[-1] == "Package.resolved":
        return "lockfile"
    if "__Snapshots__" in parts:
        return "snapshot"
    return None


def git(cwd, *args, env=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env).stdout


def numstat(text):
    """Parse `git diff --numstat -z`: `a\td\tpath\0`, or `a\td\t\0old\0new\0` for a rename (new path kept)."""
    fields, out, i = text.split("\0"), [], 0
    while i < len(fields) and fields[i]:
        added, deleted, path = fields[i].split("\t", 2)
        if not path:  # rename: the old and new paths follow as their own fields
            path, i = fields[i + 2], i + 2
        out.append((path, 0 if added == "-" else int(added), 0 if deleted == "-" else int(deleted)))
        i += 1
    return out


def count(base, cwd):
    since = git(cwd, "merge-base", base, "HEAD").strip()
    index = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-path", "index").strip())
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        if index.exists():
            shutil.copy(index, env["GIT_INDEX_FILE"])
        # a private index sees unstaged renames and untracked files as git would after `git add -A`; the real one is untouched
        git(cwd, "add", "-A", env=env)
        files = numstat(git(cwd, "diff", "--cached", "--numstat", "-M", "-z", since, env=env))
    out = [{"path": p, "added": a, "deleted": d, "excluded": exclusion(p)} for p, a, d in files]
    total = sum(f["added"] + f["deleted"] for f in out if not f["excluded"])
    cap = flowconfig.load()["sizeCap"]
    return {"total": total, "cap": cap, "over": total > cap, "files": out}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base", required=True)
    p.add_argument("--repo", default=".")
    args = p.parse_args(argv)
    try:
        print(json.dumps(count(args.base, args.repo), indent=2))
    except subprocess.CalledProcessError as e:
        print(json.dumps({"error": (e.stderr or str(e)).strip().splitlines()[0]}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
