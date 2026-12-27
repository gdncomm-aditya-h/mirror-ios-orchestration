#!/usr/bin/env python3
"""Reclaim disk used by the ticket flow. Dry run unless --apply.

  clean.py [--repo owner/repo] [--apply] [--categories logs,evidence,slots,pr-reply] [--slots a,b]
           [--older-than DAYS] [--log-max-mb MB]

logs      build logs above --log-max-mb (default 50) are cut to their last 5000 lines
evidence  ticket folders in <flow home>/evidence older than --older-than days (default 14), unless the ticket has an
          open or draft PR (asked in the default repo, the reviewed repos and the repo each folder's `.repo` names),
          a claimed slot, an armed gate or a worktree. A failed `gh` call keeps every folder.
slots     DerivedData and SwiftPackages of the chosen free slots (never selected by default)
pr-reply  the retired <pool>/pr-reply worktree, removed only when it has no uncommitted changes (never by default)
Default categories: logs,evidence. Exit 0 on success, 2 on bad input.
"""
import argparse
import collections
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowconfig  # noqa: E402
import ticket_slots  # noqa: E402

KEY = re.compile(r"[A-Z][A-Z0-9]*-\d+")
BUSY_SECONDS = 3600
KEEP_LINES = 5000


def ticket_key(folder):
    m = KEY.match(folder)
    return m.group(0) if m else None


def tree_size(path):
    if path.is_file():
        return path.stat().st_size
    return sum(f.lstat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def newest(path):
    times = [f.stat().st_mtime for f in path.rglob("*") if f.is_file()]
    return max(times, default=path.stat().st_mtime)


def plan_evidence(evidence, older_days, now, protected):
    return [d for d in sorted(evidence.glob("*")) if d.is_dir() and ticket_key(d.name) and ticket_key(d.name) not in protected
            and now - newest(d) > older_days * 86400]


def plan_logs(evidence, max_mb, now, protected, skip):
    out = []
    for f in sorted(evidence.glob("*/**/*.log")):
        key = ticket_key(f.relative_to(evidence).parts[0])
        if (f.stat().st_size > max_mb * 1024 * 1024 and now - f.stat().st_mtime > BUSY_SECONDS
                and key not in protected and not any(s in f.parents for s in skip)):
            out.append(f)
    return out


def truncate_log(path, keep_lines=KEEP_LINES):
    """Keep the last keep_lines lines under a one-line note. Returns the bytes freed, 0 when the file is short."""
    before = path.stat().st_size
    with open(path, "rb") as f:
        tail = collections.deque(f, maxlen=keep_lines + 1)
    if len(tail) <= keep_lines:
        return 0
    kept = list(tail)[1:]
    note = f"[cut by clean: {before - sum(map(len, kept))} bytes removed]\n".encode()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(note + b"".join(kept))
    os.replace(tmp, path)
    return before - path.stat().st_size


def open_pr_keys(repos, run=subprocess.run):
    """Ticket keys named in the title or branch of open and draft PRs, or None when any lookup fails."""
    keys = set()
    for repo in repos:
        r = run(["gh", "pr", "list", "--repo", repo, "--state", "open", "--limit", "500",
                 "--json", "title,headRefName"], capture_output=True, text=True)
        if r.returncode:
            return None
        try:
            for pr in json.loads(r.stdout):
                keys.update(KEY.findall(pr["title"] + " " + pr["headRefName"]))
        except (ValueError, KeyError):
            return None
    return keys


def flow_repos():
    reviewed = (flowconfig.home() / "state" / "review-open-prs").glob("*.json")
    return sorted({flowconfig.load()["defaultRepo"], *(p.stem.replace("__", "/", 1) for p in reviewed)})


def evidence_repos(evidence):
    """Repos named by the `.repo` file that `ticket_slots.py acquire` leaves in each ticket's evidence folder."""
    out = set()
    for f in evidence.glob("*/.repo"):
        try:
            out.add(f.read_text().strip())
        except OSError:
            pass
    return out - {""}


def protected_keys(pool, st):
    """Keys with a claimed slot, an armed gate or a worktree in the pool of this checkout."""
    import ticket_gate
    keys = set()
    for claim in st.glob("*.json"):
        try:
            keys.add(json.loads(claim.read_text())["key"])
        except (OSError, ValueError, KeyError):
            pass
    keys.update(k for d in pool.glob("*") if (k := ticket_key(d.name)))
    gate = ticket_gate.state_dir() / "active"
    keys.update(f.name for f in gate.glob("*") if ticket_gate.is_active(f.name))
    return keys


def fmt(n):
    if n is None:
        return "-"
    return f"{n / 1024 ** 3:.1f}G" if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f}M"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--categories", default="logs,evidence")
    ap.add_argument("--slots", default="")
    ap.add_argument("--older-than", type=int, default=14)
    ap.add_argument("--log-max-mb", type=int, default=50)
    args = ap.parse_args(argv)
    cats = set(args.categories.split(","))
    if not cats <= {"logs", "evidence", "slots", "pr-reply"}:
        print("error: --categories takes logs, evidence, slots, pr-reply", file=sys.stderr)
        return 2
    now = time.time()
    evidence = flowconfig.home() / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    root = ticket_slots.run("git", "rev-parse", "--show-toplevel", check=False)
    repo = args.repo or (ticket_slots.repo_slug(Path(root)) if root else flowconfig.load()["defaultRepo"])
    pool, st = (ticket_slots.pool_dirs(repo, Path(root))[1:] if root else (Path("/nonexistent"),) * 2)
    protected = protected_keys(pool, st)
    open_keys = open_pr_keys(sorted({*flow_repos(), *evidence_repos(evidence)}))  # also the repos tickets were done in
    rows, freed = [], 0

    deleted = []
    if "evidence" in cats:
        if open_keys is None:
            rows.append(("evidence", 0, 0, "kept: could not ask GitHub for open PRs"))
        else:
            deleted = plan_evidence(evidence, args.older_than, now, protected | open_keys)
            size = sum(tree_size(d) for d in deleted)
            rows.append(("evidence", len(deleted), size, f"delete folders older than {args.older_than} days"))
            if args.apply:
                for d in deleted:
                    subprocess.run(["rm", "-rf", str(d)], check=True)
            freed += size
    if "logs" in cats:
        logs = plan_logs(evidence, args.log_max_mb, now, protected, set(deleted))
        sizes = {f: f.stat().st_size for f in logs}
        gain = 0
        for f in logs:
            if args.apply:
                gain += truncate_log(f)
            else:
                gain += sizes[f]
        rows.append(("logs", len(logs), gain, f"cut to the last {KEEP_LINES} lines"))
        freed += gain
    if "slots" in cats:
        picked = [s for s in args.slots.split(",") if s]
        for s in picked:
            cmd = [sys.executable, str(Path(__file__).with_name("ticket_slots.py")), "--repo", repo, "clean-cache", s]
            if args.apply:
                r = subprocess.run(cmd, capture_output=True, text=True)
                print((r.stdout or r.stderr).strip())
            else:
                print(f"slot-{s}: would clear DerivedData and SwiftPackages (next build there is a full build)")
        rows.append(("slots", len(picked), None, "DerivedData and SwiftPackages of free slots"))
    if "pr-reply" in cats:
        wt = pool / "pr-reply"
        size = tree_size(wt) if wt.is_dir() else 0
        if not wt.is_dir():
            rows.append(("pr-reply", 0, 0, "none"))
        else:
            try:  # a failing status must not read as clean
                kept = "uncommitted changes" if ticket_slots.run("git", "status", "--porcelain", cwd=wt) else ""
                if not kept and args.apply:
                    ticket_slots.run("git", "worktree", "remove", str(wt), cwd=wt)
            except ticket_slots.Fail as e:
                kept = str(e)
            if kept:
                print(f"pr-reply: kept ({kept})")
                rows.append(("pr-reply", 0, 0, f"kept: {kept}"))
            else:
                rows.append(("pr-reply", 1, size, "remove the retired pr-reply worktree (its branch stays)"))
                freed += size

    print(f"{'category':<10} {'items':>5} {'size':>7}  action")
    for name, n, size, note in rows:
        print(f"{name:<10} {n:>5} {fmt(size):>7}  {note}")
    print(f"{'freed' if args.apply else 'would free'}: {fmt(freed)}" + ("" if args.apply else "  (dry run, add --apply)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
