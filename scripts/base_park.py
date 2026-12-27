#!/usr/bin/env python3
"""Set the ticket's changes aside to run red tests on the untouched base, then bring them back.

  base_park.py park <KEY> --base <ref>    stash everything, check out the merge base with <ref>
  base_park.py restore <KEY>              back to the branch, re-apply the stash, check nothing changed

Run inside the ticket's worktree. Exit: 0, or 2 on an error. An error never drops the stash.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError(f"git {args[0]}: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def fingerprint():
    text = git("status", "--porcelain") + git("diff", "HEAD", "--binary")
    return hashlib.sha1(text.encode()).hexdigest()


def park(state, key, base):
    if state.exists():
        raise RuntimeError(f"changes are already parked, run `restore {key}` first")
    branch = git("branch", "--show-current")
    if not branch:
        raise RuntimeError("detached HEAD, nothing to return to")
    target = git("merge-base", base, "HEAD")
    data = {"branch": branch, "fingerprint": fingerprint(), "stash": None}
    if git("status", "--porcelain"):
        git("stash", "push", "--include-untracked", "-m", f"ios-flow-base-{key}")
        data["stash"] = git("rev-parse", "stash@{0}")
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps(data))
    git("switch", "--detach", target)


def restore(state, key):
    data = json.loads(state.read_text())
    git("switch", data["branch"])
    if data["stash"]:
        git("stash", "apply", "--index", data["stash"])
    if fingerprint() != data["fingerprint"]:
        raise RuntimeError(f"the worktree differs from before the park, stash {data['stash']} is kept")
    if data["stash"]:
        # other worktrees share the stash list, so drop by commit, never "the top one"
        for line in git("stash", "list", "--format=%gd %H").splitlines():
            ref, sha = line.split()
            if sha == data["stash"]:
                git("stash", "drop", ref)
                break
    state.unlink()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["park", "restore"])
    ap.add_argument("key")
    ap.add_argument("--base")
    args = ap.parse_args(argv)
    state = Path.home() / ".claude" / "ios-ticket-flow" / "parked" / f"{args.key}.json"
    try:
        if args.cmd == "park":
            if not args.base:
                raise RuntimeError("park needs --base")
            park(state, args.key, args.base)
        else:
            restore(state, args.key)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"{args.cmd}: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
