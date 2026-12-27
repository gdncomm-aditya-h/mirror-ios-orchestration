#!/usr/bin/env python3
"""Ticket worktrees for the iOS repos, one pool per repo.

  ticket_slots.py acquire <KEY> --type <type> --base <branch> --prefix <branch prefix> [--branch <name>]
  ticket_slots.py release <KEY|slot-letter> [--dirty-action keep|stash|commit|push|discard]
  ticket_slots.py simulator <KEY>        slot, worktree and simulator the ticket already holds
  ticket_slots.py state           JSON list of the slots: branch, ticket, merged, last commit, changed files
  ticket_slots.py packages <KEY>  re-check the Swift packages of the ticket's slot (download only when they changed)
  ticket_slots.py rekey <OLD> <NEW> --branch <name>   move a ticket's slot, branch, evidence and baseline to a subtask key
  ticket_slots.py status
  ticket_slots.py pool-dir        print this repo's worktree pool folder

Run in any checkout of the repo. The repo is read from `origin`, its profile from the files (repo_profile.py).

app repo      A pool of long-lived worktrees slot-a, slot-b, ... each with its own in-tree DerivedData, Swift
              packages and simulator, so a new ticket gets an incremental build. Pool size comes from
              flowconfig.py (default 4 for BlibliIOSApp, 1 for other app repos).
package repo  No pool. One plain worktree per ticket: <pool>/<KEY>. `release` removes it when it is clean.

acquire prints one JSON object on stdout: kind, worktree, branch, reused, claimed (false when the key already held a
slot, so the caller must not release it) and, for app repos, slot, simulator, packages. `release` records the slot's
branch in <slot>.last, and acquire tries the free slot that last held the requested branch first (warm build).
Exit codes: 0 ok, 3 every slot busy (table on stderr), 4 setup failed (reason on stderr; the slot is released).

Pool folder: <main checkout parent>/worktrees/<repo>/. BlibliIOSApp keeps using the older <parent>/worktrees/ when a
slot already lives there, so existing warm builds are not lost. State: <pool>/.slots/.
Runs git stash, commit, push, reset and clean only through `release --dirty-action`; `discard` saves a patch to
<pool>/.jira-archive first and never touches ignored paths (DerivedData, SwiftPackages, .jira-context). The default,
`keep`, leaves a dirty slot as it is. `acquire` never discards.

`state` calls a branch merged when its upstream is gone (squash merges) or its tip is strictly behind origin/HEAD.

shortcut: a lock is only freed by `release`; a crashed session keeps its slot until `release <KEY>` or
`release <letter>`. `status` shows each slot's age.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowconfig  # noqa: E402
import repo_profile  # noqa: E402

LETTERS = "abcdefgh"
SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>BuildLocationStyle</key>
	<string>UseAppPreferences</string>
	<key>CustomBuildLocationType</key>
	<string>RelativeToDerivedData</string>
	<key>DerivedDataLocationStyle</key>
	<string>WorkspaceRelativePath</string>
	<key>DerivedDataCustomLocation</key>
	<string>DerivedData</string>
</dict>
</plist>
"""


class Fail(Exception):
    pass


def run(*cmd, cwd=None, check=True):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and r.returncode:
        raise Fail(f"{' '.join(cmd)}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def repo_slug(root):
    """owner/repo from origin; falls back to the folder name when there is no GitHub origin."""
    url = run("git", "config", "--get", "remote.origin.url", cwd=root, check=False)  # raw: ignores insteadOf rewrites
    tail = url.replace(":", "/")
    if tail.endswith(".git"):
        tail = tail[:-4]
    parts = [p for p in tail.split("/") if p]
    return "/".join(parts[-2:]) if len(parts) >= 2 else Path(root).name


def repo_for(args, root):
    """The repo to act on. `--repo` only names it: the folders and git state come from the current checkout, so a
    `--repo` that is not this checkout's origin would mix one repo's name with another's worktrees. That is a failure."""
    slug = repo_slug(root)
    if args.repo and "/" in slug:
        if args.repo.lower() != slug.lower():
            raise Fail(f"--repo {args.repo} does not match this checkout's origin ({slug}). Run it from a checkout of {args.repo}.")
        return slug  # canonical case: pool folders, slot counts, simulator names and profiles all compare it exactly
    return args.repo or slug


def pool_dirs(repo_name, root=None):
    """(main checkout, pool folder, state folder) for this repo."""
    common = run("git", "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=root)
    main = Path(common).parent
    legacy = main.parent / "worktrees"
    name = repo_name.split("/")[-1]
    pool = legacy if (name == "BlibliIOSApp" and (legacy / ".slots").is_dir()) else legacy / name
    return main, pool, pool / ".slots"


def slot_letters(count):
    return LETTERS[:count]


def ticket_from_branch(branch):
    m = re.fullmatch(r"([A-Z]+-\d+)(?:-part-\d+)?", branch.rsplit("/", 1)[-1])
    return m.group(1) if m else None


def info(st, slot):
    try:
        return json.loads((st / f"{slot}.json").read_text())
    except (OSError, ValueError):
        return None


def last_branch(st, slot):
    """Branch the slot was on when it was last released, or None."""
    try:
        return (st / f"{slot}.last").read_text().strip() or None
    except OSError:
        return None


def holder(st, key, letters):
    return next((s for s in letters if (i := info(st, s)) and i["key"] == key), None)


def status_text(st, letters):
    rows = []
    for s in letters:
        i = info(st, s)
        if i:
            rows.append(f"slot-{s}: {i['key']} ({int((time.time() - i['since']) / 60)} min)")
        else:
            rows.append(f"slot-{s}: free" if not (st / f"{s}.lock").exists() else f"slot-{s}: claiming")
    busy = sum(1 for s in letters if (st / f"{s}.lock").exists())
    return f"{busy}/{len(letters)} slots busy\n" + "\n".join(rows)


def changes(wt):
    """(modified, untracked) paths of a worktree. `.jira-context/` is excluded by git already."""
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=wt, capture_output=True,
                         text=True).stdout
    mod, untracked = [], []
    for line in out.splitlines():
        (untracked if line.startswith("??") else mod).append(line[3:])
    return mod, untracked


def is_merged(wt, branch):
    if not branch:
        return False
    track = run("git", "for-each-ref", "--format=%(upstream:track)", f"refs/heads/{branch}", cwd=wt, check=False)
    if track == "[gone]":
        return True
    tip = run("git", "rev-parse", branch, cwd=wt, check=False)
    head = run("git", "rev-parse", "origin/HEAD", cwd=wt, check=False)
    # A branch cut from origin/HEAD with no commit of its own is an ancestor once the base moves on: not merged.
    # The oldest reflog entry is the commit the branch was cut at; no reflog means we cannot tell, so not merged.
    cut = run("git", "reflog", "show", "--format=%H", branch, cwd=wt, check=False).splitlines()[-1:]
    return bool(tip and head and cut and tip != head and tip != cut[0]
                and subprocess.run(["git", "merge-base", "--is-ancestor", tip, head], cwd=wt).returncode == 0)


def slot_states(main, pool, st, letters):
    out = []
    for s in letters:
        wt = pool / f"slot-{s}"
        if not wt.exists():
            continue
        claim = info(st, s)
        branch = run("git", "branch", "--show-current", cwd=wt) or None
        mod, untracked = changes(wt)
        out.append({"slot": s, "claimed_by": claim["key"] if claim else None, "branch": branch,
                    "ticket": (claim["key"] if claim else None) or (ticket_from_branch(branch) if branch else None),
                    "merged": is_merged(wt, branch), "last_commit": run("git", "log", "-1", "--format=%h %s", cwd=wt),
                    "modified": mod, "untracked": untracked, "dirty": bool(mod or untracked)})
    return out


def dirty_action(wt, pool, slot, key, action):
    """Deal with the uncommitted changes of a slot. Raises Fail and leaves the slot as it was (a local commit stays
    when only the push fails). Returns a one-line message."""
    branch = run("git", "branch", "--show-current", cwd=wt) or None
    label = f"slot-{slot} {key or '-'} {branch or 'detached'}"
    if action == "stash":
        run("git", "stash", "push", "-u", "-m", label, cwd=wt)
        return f"stashed: {label}"
    if action in ("commit", "push"):
        if not branch:
            raise Fail(f"{label}: detached HEAD, there is no branch to commit to")
        if action == "push" and branch.startswith("inject/"):  # checked before anything is committed
            raise Fail(f"{label}: inject/* is a throwaway SDK integration branch and is never pushed. Use commit, stash or discard.")
        import ticket_gate
        ticket = key or ticket_from_branch(branch)
        marker = ticket_gate.state_dir() / "verified" / (ticket or "")
        if ticket and ticket_gate.is_active(ticket) and not (marker.is_file() and ticket_gate.matches_verified(marker, wt)):
            # the commit and push run here, out of the gate's sight, so the gate's own rule is applied by hand
            raise Fail(f"{label}: the gate of {ticket} is armed and this work is not verified. Use stash or discard, "
                       "or verify it first.")
        run("git", "add", "-A", cwd=wt)
        run("git", "commit", "-m", f"wip: {key or branch} leftover from slot-{slot}", cwd=wt)
        if action == "push":
            run("git", "push", "-u", "origin", branch, cwd=wt)
        return f"{'pushed' if action == 'push' else 'committed'}: {label}"
    arch = pool / ".jira-archive"
    patch = arch / f"slot-{slot}-{datetime.date.today()}.patch"
    run("git", "add", "-A", cwd=wt)
    try:
        arch.mkdir(exist_ok=True)
        if patch.exists():
            patch = patch.with_suffix(time.strftime(".%H%M%S.patch"))
        diff = subprocess.run(["git", "diff", "--cached", "--binary", "HEAD"], cwd=wt, capture_output=True).stdout
        if not diff:
            raise Fail(f"{label}: the patch would be empty, nothing discarded")
        patch.write_bytes(diff)
    except (OSError, Fail) as e:
        run("git", "reset", "-q", cwd=wt, check=False)
        raise Fail(f"cannot save the patch, nothing discarded: {e}")
    run("git", "reset", "--hard", cwd=wt)
    run("git", "clean", "-fd", cwd=wt)
    return f"discarded {label}, patch saved to {patch}"


def free(st, slot):
    (st / f"{slot}.json").unlink(missing_ok=True)
    try:
        (st / f"{slot}.lock").rmdir()
    except OSError:
        pass


def _newest_first(device):
    """Sort key for a device type, higher is newer: the oldest runtime it needs, then the number in its name."""
    gen = re.search(r"\d+", device.get("name", ""))
    return (device.get("minRuntimeVersion", 0), int(gen.group()) if gen else 0)


def pick_runtime_and_device(runtimes, devicetypes):
    """Newest available iOS runtime; iPhone 17 Pro if installed, else the newest iPhone the runtime supports.
    The order of `simctl list` is not relied on, and an iPod touch (listed in the iPhone family) is never chosen."""
    ios = [r for r in runtimes if r.get("isAvailable") and r.get("platform", "iOS") == "iOS"
           and "SimRuntime.iOS" in r.get("identifier", "")]
    if not ios:
        raise Fail("no available iOS simulator runtime (install one in Xcode > Settings > Components)")
    ios.sort(key=lambda r: [int(x) for x in r.get("version", "0").split(".") if x.isdigit()])
    newest = ios[-1]
    supported = {d.get("identifier") for d in newest.get("supportedDeviceTypes", [])}
    iphones = [d for d in devicetypes if d.get("productFamily") == "iPhone" and "iPod" not in d.get("name", "")
               and (not supported or d.get("identifier") in supported)]
    if not iphones:
        raise Fail("no iPhone simulator device type")
    chosen = next((d for d in iphones if d["name"] == "iPhone 17 Pro"), None) or max(iphones, key=_newest_first)
    return newest["identifier"], chosen["identifier"]


def sim_name(repo, slot):
    """Simulator name for a slot. BlibliIOSApp keeps `slot-<letter>` (its simulators already exist); other repos
    get the repo in the name so two repos with the same slot letter never share a device."""
    return f"slot-{slot}" if repo == "gdncomm/BlibliIOSApp" else f"{repo.split('/')[-1]}-slot-{slot}"


def simulator(repo, slot):
    name = sim_name(repo, slot)
    devs = json.loads(run("xcrun", "simctl", "list", "devices", "-j"))["devices"]
    for group in devs.values():
        for d in group:
            if d["name"] == name and d.get("isAvailable"):
                return {"name": name, "udid": d["udid"]}
    runtimes = json.loads(run("xcrun", "simctl", "list", "runtimes", "-j"))["runtimes"]
    types = json.loads(run("xcrun", "simctl", "list", "devicetypes", "-j"))["devicetypes"]
    runtime, device = pick_runtime_and_device(runtimes, types)
    return {"name": name, "udid": run("xcrun", "simctl", "create", name, device, runtime)}


def packages(wt, st, slot, profile):
    script = profile.get("packagesScript")
    app_dir = profile.get("appDir")
    if not script or not app_dir:
        return "not needed"
    proj = wt / app_dir
    if not (proj / script).exists():
        return f"no {script}"
    ws = profile.get("workspace") or ""
    parts = [proj / "SwiftPackageList.txt", proj / "Podfile.lock", proj / f"{ws}/xcshareddata/swiftpm/Package.resolved"]
    h = hashlib.sha256(b"".join(p.read_bytes() for p in parts if p.exists())).hexdigest()
    mark = st / f"{slot}.pkg"
    if mark.exists() and mark.read_text() == h and (proj / "SwiftPackages").exists():
        return "unchanged"
    for _ in range(2):  # one automatic retry: a flaky download should not need a human
        r = subprocess.run(["sh", script, "download"], cwd=proj, capture_output=True, text=True)
        if not r.returncode:
            break
    if r.returncode:
        return "failed: " + " ".join(r.stdout.splitlines()[-3:] + r.stderr.splitlines()[-3:])
    mark.write_text(h)
    return "downloaded"


def switch_branch(root, wt, branch, base):
    """Check the ticket branch out in wt: reuse a local or remote one as is (never reset), else cut from base.
    A throwaway inject/* branch is always cut afresh from base, so a second test never builds on stale develop."""
    if branch.startswith("inject/"):  # before the resume check: a slot still on this branch holds the old injection
        run("git", "switch", "--no-track", "-C", branch, f"origin/{base}", cwd=wt)
        return False
    if run("git", "branch", "--show-current", cwd=wt) == branch:
        return True  # resuming: the worktree is already on the ticket branch
    reused = bool(run("git", "branch", "--list", branch, cwd=root))
    if not reused:  # a clone may fetch only its default branch; ask for this one by name (absent on origin: no-op)
        run("git", "fetch", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}", cwd=root, check=False)
    if reused:
        run("git", "switch", branch, cwd=wt)
    elif run("git", "branch", "-r", "--list", f"origin/{branch}", cwd=root):
        reused = True
        run("git", "switch", "--no-track", "-c", branch, f"origin/{branch}", cwd=wt)
        # set the upstream by hand: --track refuses a ref outside the clone's fetch refspec
        run("git", "config", f"branch.{branch}.remote", "origin", cwd=wt)
        run("git", "config", f"branch.{branch}.merge", f"refs/heads/{branch}", cwd=wt)
    else:
        run("git", "switch", "--no-track", "-c", branch, f"origin/{base}", cwd=wt)
    return reused


def check_clean(wt, label, branch):
    """Refuse a dirty worktree, unless it already sits on the ticket branch (a resumed ticket keeps its edits)."""
    if run("git", "branch", "--show-current", cwd=wt) == branch and not branch.startswith("inject/"):
        return  # an inject branch is recut from base, so its old edits are never resumed
    dirty = [l for l in run("git", "status", "--porcelain", cwd=wt).splitlines() if ".jira-context/" not in l]
    if dirty:
        raise Fail(f"{label} has uncommitted changes, left untouched:\n" + "\n".join(dirty))


def check_held(wt, key, branch):
    """A key that already holds this worktree is never moved to another branch: parts and PR runs share the key."""
    current = run("git", "branch", "--show-current", cwd=wt, check=False) if wt.exists() else ""
    if current and current != branch:
        raise Fail(f"{key} already holds {wt.name} on {current}: not switching it to {branch}")


def setup_app(root, wt, st, slot, args, profile):
    run("git", "fetch", "--prune", "origin", cwd=root)
    if not wt.exists():
        wt.parent.mkdir(parents=True, exist_ok=True)
        run("git", "worktree", "add", "--detach", str(wt), f"origin/{args.base}", cwd=root)
    branch = args.branch or f"{args.prefix}/{args.type}/{args.key}"
    check_clean(wt, f"slot-{slot}", branch)
    exclude = Path(run("git", "rev-parse", "--path-format=absolute", "--git-path", "info/exclude", cwd=wt))
    text = exclude.read_text() if exclude.exists() else ""
    if ".jira-context/" not in text:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(text.rstrip("\n") + "\n.jira-context/\n")
    reused = switch_branch(root, wt, branch, args.base)
    ws, app_dir = profile.get("workspace"), profile.get("appDir")
    if ws and app_dir:
        d = wt / app_dir / f"{ws}/xcuserdata/{os.environ.get('USER', 'user')}.xcuserdatad"
        if not (d / "WorkspaceSettings.xcsettings").exists():
            d.mkdir(parents=True, exist_ok=True)
            (d / "WorkspaceSettings.xcsettings").write_text(SETTINGS)
    sim = None if os.environ.get("TICKET_SLOTS_NO_SIM") else simulator(args.repo or repo_slug(root), slot)
    return {"kind": "app", "slot": slot, "worktree": str(wt), "branch": branch, "reused": reused,
            "packages": packages(wt, st, slot, profile), "simulator": sim}


def acquire_package(root, pool, st, args):
    st.mkdir(parents=True, exist_ok=True)
    wt = pool / args.key
    run("git", "fetch", "--prune", "origin", cwd=root)
    if not wt.exists():
        pool.mkdir(parents=True, exist_ok=True)
        run("git", "worktree", "add", "--detach", str(wt), f"origin/{args.base}", cwd=root)
    branch = args.branch or f"{args.prefix}/{args.type}/{args.key}"
    if (st / f"{args.key}.json").exists():
        check_held(wt, args.key, branch)
    check_clean(wt, args.key, branch)
    reused = switch_branch(root, wt, branch, args.base)
    claimed = not (st / f"{args.key}.json").exists()
    (st / f"{args.key}.json").write_text(json.dumps({"key": args.key, "since": time.time(), "kind": "package"}))
    print(json.dumps({"kind": "package", "worktree": str(wt), "branch": branch, "reused": reused,
                      "simulator": None, "packages": "not needed", "claimed": claimed}, indent=2))


def acquire(args):
    root = Path(run("git", "rev-parse", "--show-toplevel"))
    repo = repo_for(args, root)
    cfg = flowconfig.load()
    kind = cfg["profile"].get(repo) or repo_profile.detect(root, repo.split("/")[-1])["kind"]
    if kind == "unknown":
        raise Fail(f"{repo}: cannot tell app from package. Ask the engineer, then run: "
                   f"flowconfig.py set profile.{repo} app|package")
    profile = repo_profile.detect(root, repo.split("/")[-1])
    profile["kind"] = kind
    main, pool, st = pool_dirs(repo, root)
    ev = flowconfig.home() / "evidence" / args.key  # clean.py asks this repo for open PRs before it deletes the folder
    ev.mkdir(parents=True, exist_ok=True)
    (ev / ".repo").write_text(repo)
    if kind == "package":
        return acquire_package(main, pool, st, args)
    letters = slot_letters(flowconfig.slots_for(cfg, repo, kind))
    st.mkdir(parents=True, exist_ok=True)
    errors, mine = [], holder(st, args.key, letters)
    branch = args.branch or f"{args.prefix}/{args.type}/{args.key}"
    if mine:
        check_held(pool / f"slot-{mine}", args.key, branch)
    warm = sorted(letters, key=lambda s: last_branch(st, s) != branch)  # the slot that last held this branch builds warm
    for s in ([mine] if mine else warm):
        if not mine:
            try:
                (st / f"{s}.lock").mkdir()  # mkdir is atomic: two sessions cannot claim the same slot
            except FileExistsError:
                continue
            (st / f"{s}.json").write_text(json.dumps({"key": args.key, "since": time.time()}))
        try:
            print(json.dumps({**setup_app(main, pool / f"slot-{s}", st, s, args, profile), "claimed": not mine},
                             indent=2))
            return
        except Fail as e:  # e.g. dirty slot: free it and try the next one
            if not mine:
                free(st, s)
            errors.append(str(e))
        except Exception as e:  # a crash in setup must not leave the slot claimed
            if not mine:
                free(st, s)
            print(f"acquire failed: slot-{s}: {type(e).__name__}: {e}", file=sys.stderr)
            sys.exit(4)
    if errors:
        print("acquire failed:\n" + "\n".join(errors) + "\nrun: ticket_slots.py state", file=sys.stderr)
        sys.exit(4)
    print(status_text(st, letters), file=sys.stderr)
    sys.exit(3)


def release(args):
    root = Path(run("git", "rev-parse", "--show-toplevel"))
    repo = repo_for(args, root)
    cfg = flowconfig.load()
    kind = cfg["profile"].get(repo) or repo_profile.detect(root, repo.split("/")[-1])["kind"]
    main, pool, st = pool_dirs(repo, root)
    if kind == "package":
        wt = pool / args.target
        (st / f"{args.target}.json").unlink(missing_ok=True)
        if wt.exists() and Path.cwd().resolve().is_relative_to(wt.resolve()):
            print(f"{args.target}: worktree kept (you are inside it; run release from the main checkout)")
        elif wt.exists() and not run("git", "status", "--porcelain", cwd=wt):
            run("git", "worktree", "remove", str(wt), cwd=main)
            print(f"removed worktree {args.target}")
        else:
            print(f"{args.target}: worktree kept (missing or has changes)")
        return
    letters = slot_letters(flowconfig.slots_for(cfg, repo, "app"))
    slot = args.target if args.target in letters else holder(st, args.target, letters)
    if not slot:
        print(f"{args.target}: no slot held")
        return
    wt = pool / f"slot-{slot}"
    ctx = wt / ".jira-context"
    if ctx.is_dir():
        arch = pool / ".jira-archive"
        arch.mkdir(exist_ok=True)
        for f in ctx.glob("*.md"):
            shutil.move(f, arch / f"{f.stem}-{datetime.date.today()}.md")
    mod, untracked = changes(wt) if wt.exists() else ([], [])
    current = run("git", "branch", "--show-current", cwd=wt, check=False) if wt.exists() else ""
    if current:
        (st / f"{slot}.last").write_text(current)
    if (mod or untracked) and args.dirty_action != "keep":
        claim = info(st, slot)
        print(dirty_action(wt, pool, slot, claim["key"] if claim else None, args.dirty_action))
        run("git", "switch", "--detach", cwd=wt)
    elif wt.exists() and not (mod or untracked):
        run("git", "switch", "--detach", cwd=wt, check=False)  # frees the branch for a later re-acquire
    free(st, slot)
    print(f"released slot-{slot}")


def rekey(args):
    """Move a ticket's claim, branch, evidence and baseline to another key (a subtask). Leaves the files untouched."""
    root = Path(run("git", "rev-parse", "--show-toplevel"))
    repo = repo_for(args, root)
    cfg = flowconfig.load()
    kind = cfg["profile"].get(repo) or repo_profile.detect(root, repo.split("/")[-1])["kind"]
    main, pool, st = pool_dirs(repo, root)
    if kind == "package":
        slot, wt, claim = None, pool / args.old, info(st, args.old)
        if not claim:
            raise Fail(f"{args.old}: no worktree held")
        if (st / f"{args.new}.json").exists() or (pool / args.new).exists():
            raise Fail(f"{args.new} already holds a worktree")
    else:
        letters = slot_letters(flowconfig.slots_for(cfg, repo, "app"))
        slot = holder(st, args.old, letters)
        if not slot:
            raise Fail(f"{args.old}: no slot held")
        if holder(st, args.new, letters):
            raise Fail(f"{args.new} already holds a slot")
        wt, claim = pool / f"slot-{slot}", info(st, slot)
    current = run("git", "branch", "--show-current", cwd=wt)
    if not current:
        raise Fail("slot is on a detached HEAD: check out the ticket branch before rekey")
    if run("git", "ls-remote", "--heads", "origin", f"refs/heads/{current}", cwd=wt):
        raise Fail(f"{current} is already on origin: a pushed branch is not renamed")
    if run("git", "ls-remote", "--heads", "origin", f"refs/heads/{args.branch}", cwd=wt):
        raise Fail(f"branch {args.branch} already exists on origin")
    if run("git", "branch", "--list", args.branch, cwd=main):
        raise Fail(f"branch {args.branch} already exists")
    run("git", "branch", "-m", args.branch, cwd=wt)
    claim["key"] = args.new
    if kind == "package":
        try:
            run("git", "worktree", "move", str(wt), str(pool / args.new), cwd=main)
        except Fail:
            run("git", "branch", "-m", current, cwd=wt, check=False)  # undo: leave the ticket exactly as it was
            raise
        wt = pool / args.new
        (st / f"{args.new}.json").write_text(json.dumps(claim))
        (st / f"{args.old}.json").unlink()
    else:
        (st / f"{slot}.json").write_text(json.dumps(claim))
    home = flowconfig.home()
    for old, new in ((home / "evidence" / args.old, home / "evidence" / args.new),
                     (home / "baselines" / f"{args.old}.json", home / "baselines" / f"{args.new}.json")):
        if old.exists() and not new.exists():
            shutil.move(str(old), str(new))
    print(json.dumps({"slot": slot, "worktree": str(wt), "branch": args.branch, "key": args.new}, indent=2))


def held_simulator(args):
    """The slot, worktree and simulator a ticket already holds. Claims and switches nothing."""
    root = Path(run("git", "rev-parse", "--show-toplevel"))
    repo = repo_for(args, root)
    _, pool, st = pool_dirs(repo, root)
    slot = holder(st, args.key, slot_letters(flowconfig.slots_for(flowconfig.load(), repo, "app")))
    if not slot:
        raise Fail(f"{args.key}: no slot held")
    sim = None if os.environ.get("TICKET_SLOTS_NO_SIM") else simulator(args.repo or repo_slug(root), slot)
    print(json.dumps({"slot": slot, "worktree": str(pool / f"slot-{slot}"), "simulator": sim}, indent=2))


def busy_reason(st, slot, wt):
    """Why a slot must not be touched, or None when it is free: claimed, locked, armed gate or uncommitted work."""
    import ticket_gate
    claim = info(st, slot)
    if claim:
        return f"claimed by {claim['key']}"
    if (st / f"{slot}.lock").exists():
        return "locked by a starting session"
    branch = run("git", "branch", "--show-current", cwd=wt, check=False)
    key = ticket_from_branch(branch) if branch else None
    if key and ticket_gate.is_active(key):
        return f"the gate of {key} is armed"
    if any(changes(wt)):
        return "uncommitted changes"
    return None


def clean_cache(args):
    """Delete DerivedData and SwiftPackages of one free slot. Prints the bytes freed; never touches the worktree."""
    root = Path(run("git", "rev-parse", "--show-toplevel"))
    repo = repo_for(args, root)
    cfg = flowconfig.load()
    profile = repo_profile.detect(root, repo.split("/")[-1])
    if (cfg["profile"].get(repo) or profile["kind"]) != "app":
        raise Fail(f"{repo} has no slots, so there is no slot cache to clear")
    _, pool, st = pool_dirs(repo, root)
    if args.slot not in slot_letters(flowconfig.slots_for(cfg, repo, "app")):
        raise Fail(f"no slot {args.slot}")
    wt = pool / f"slot-{args.slot}"
    if not wt.exists():
        raise Fail(f"slot-{args.slot} has no worktree")
    why = busy_reason(st, args.slot, wt)
    if why:
        raise Fail(f"slot-{args.slot} is not free: {why}")
    base = wt / (profile.get("appDir") or ".")
    freed = 0
    for d in (base / "DerivedData", base / "SwiftPackages"):
        if d.exists():
            freed += sum(f.lstat().st_size for f in d.rglob("*") if f.is_file() and not f.is_symlink())
            shutil.rmtree(d)
    print(f"cleared slot-{args.slot}: freed {freed} bytes")


def recheck_packages(args):
    """Re-run the package check for the slot that holds the ticket. Prints unchanged, downloaded or failed: ...
    Exit 4 on failure. Used after a sync with the base branch and before the first build."""
    root = Path(run("git", "rev-parse", "--show-toplevel"))
    repo = repo_for(args, root)
    cfg = flowconfig.load()
    profile = repo_profile.detect(root, repo.split("/")[-1])
    if (cfg["profile"].get(repo) or profile["kind"]) != "app":
        print("not needed")
        return
    _, pool, st = pool_dirs(repo, root)
    slot = holder(st, args.key, slot_letters(flowconfig.slots_for(cfg, repo, "app")))
    if not slot:
        raise Fail(f"no slot holds {args.key}")
    result = packages(pool / f"slot-{slot}", st, slot, profile)
    print(result)
    if result.startswith("failed"):
        sys.exit(4)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", help="owner/repo, default: read from origin")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("acquire")
    a.add_argument("key")
    a.add_argument("--type", required=True)
    a.add_argument("--base", required=True)
    a.add_argument("--prefix", required=True)
    a.add_argument("--branch")
    r = sub.add_parser("release")
    r.add_argument("target")
    r.add_argument("--dirty-action", choices=["keep", "stash", "commit", "push", "discard"], default="keep")
    rk = sub.add_parser("rekey")
    rk.add_argument("old")
    rk.add_argument("new")
    rk.add_argument("--branch", required=True)
    sm = sub.add_parser("simulator")
    sm.add_argument("key")
    k = sub.add_parser("packages")
    k.add_argument("key")
    c = sub.add_parser("clean-cache")
    c.add_argument("slot")
    sub.add_parser("status")
    sub.add_parser("state")
    sub.add_parser("pool-dir")
    args = p.parse_args()
    try:
        if args.cmd == "acquire":
            acquire(args)
        elif args.cmd == "packages":
            recheck_packages(args)
        elif args.cmd == "release":
            release(args)
        elif args.cmd == "rekey":
            rekey(args)
        elif args.cmd == "simulator":
            held_simulator(args)
        elif args.cmd == "clean-cache":
            clean_cache(args)
        elif args.cmd == "pool-dir":
            root = Path(run("git", "rev-parse", "--show-toplevel"))
            print(pool_dirs(repo_for(args, root), root)[1])
        elif args.cmd == "state":
            root = Path(run("git", "rev-parse", "--show-toplevel"))
            repo = repo_for(args, root)
            main, pool, st = pool_dirs(repo, root)
            run("git", "fetch", "--prune", "origin", cwd=root, check=False)  # a squash-merged branch shows as gone only after a prune; offline is fine
            print(json.dumps(slot_states(main, pool, st, slot_letters(flowconfig.slots_for(flowconfig.load(), repo, "app"))),
                             indent=2))
        else:
            root = Path(run("git", "rev-parse", "--show-toplevel"))
            repo = repo_for(args, root)
            cfg = flowconfig.load()
            _, _, st = pool_dirs(repo, root)
            print(status_text(st, slot_letters(flowconfig.slots_for(cfg, repo, "app"))))
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    main()
