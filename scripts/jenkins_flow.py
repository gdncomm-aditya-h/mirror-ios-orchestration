#!/usr/bin/env python3
"""Helpers for the optional Jenkins phases of ticket-to-pr. Used by the jenkins-orchestration skill.

  jenkins_flow.py detect
  jenkins_flow.py trigger <MODE> --props-file <file>
  jenkins_flow.py poll <KEY> --mode <MODE> --since <ms> [--wait <seconds>]
  jenkins_flow.py pr-draft <KEY> --repo <owner/repo>
  jenkins_flow.py soft-reset --base <branch>           (run inside the ticket's worktree)
  jenkins_flow.py label <PR> --repo <owner/repo> --key <KEY> [--name <label>]   (run inside the worktree)

Every command prints one JSON object on stdout. Exit 0 is success, 1 a failed check, 2 a refused action.
The Jenkins connection comes from JENKINS_CI_URL, JENKINS_CI_USER_ID and JENKINS_CI_TOKEN. Their values are never
printed: a missing one is named, nothing more.
"""
import argparse
import base64
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

JOB_PATH = "job/GitHub/job/gdncomm/job/GDN/job/RND-APPS/job/ai-agent-jenkins-runner/job/main"
ENV_VARS = ("JENKINS_CI_URL", "JENKINS_CI_USER_ID", "JENKINS_CI_TOKEN")
HTTP_TIMEOUT = 15
DONE = {"SUCCESS", "FAILURE", "ABORTED", "UNSTABLE"}


def out(obj, code=0):
    print(json.dumps(obj))
    sys.exit(code)


def job_url():
    return os.environ["JENKINS_CI_URL"].rstrip("/") + "/" + JOB_PATH + "/"


def fetch(url):
    """(status, parsed JSON or None). Status 0 means no answer: timeout or no route (usually the VPN)."""
    auth = base64.b64encode(f"{os.environ['JENKINS_CI_USER_ID']}:{os.environ['JENKINS_CI_TOKEN']}".encode()).decode()
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {auth}"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, None


def missing_env():
    return [v for v in ENV_VARS if not os.environ.get(v)]


def cmd_detect(_):
    if missing := missing_env():
        out({"ok": False, "check": "env", "reason": "not set: " + ", ".join(missing)}, 1)
    status, _data = fetch(job_url() + "api/json?tree=name")
    reasons = {0: "no answer within 15 seconds (is the VPN on?)", 401: "credentials rejected (401)",
               403: "credentials rejected (403)", 404: "runner job not found (404)"}
    if status == 200:
        out({"ok": True})
    out({"ok": False, "check": "job", "reason": reasons.get(status, f"unexpected answer {status}")}, 1)


def find_trigger_script():
    """The newest installed run-in-jenkins-ai-agent/trigger_run.sh, never a hardcoded path."""
    pattern = os.path.expanduser("~/.claude/plugins/cache/*/jenkins-ai-agent/*/skills/run-in-jenkins-ai-agent/scripts/trigger_run.sh")
    found = glob.glob(pattern)
    key = lambda p: [int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", p.split("/jenkins-ai-agent/")[1].split("/")[0])]
    return max(found, key=key) if found else None


def cmd_trigger(a):
    if missing := missing_env():
        out({"ok": False, "reason": "not set: " + ", ".join(missing)}, 1)
    script = find_trigger_script()
    if not script:
        out({"ok": False, "reason": "the jenkins-ai-agent plugin is not installed"}, 1)
    props = Path(a.props_file).read_text()
    since = int(time.time() * 1000) - 5000  # the runner's clock may lag ours a little
    r = subprocess.run(["bash", script, a.mode, props], capture_output=True, text=True)
    tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])
    out({"ok": r.returncode == 0, "since": since, "tail": tail}, 0 if r.returncode == 0 else 1)


def params(build):
    return {p["name"]: p.get("value") for act in build.get("actions", []) for p in act.get("parameters", [])}


def matching_build(builds, key, mode, since):
    """The newest build of this mode for this ticket that started after `since`."""
    ticket = re.compile(r"^jira\.ticket\.url=\S*/" + re.escape(key) + r"\s*$", re.M)
    for b in sorted(builds, key=lambda b: -b["number"]):
        p = params(b)
        if b.get("timestamp", 0) >= since and p.get("AGENT_MODE") == mode and ticket.search(p.get("OVERRIDE_PROPERTIES") or ""):
            return b
    return None


def failed_stage(build_url):
    status, data = fetch(build_url + "wfapi/describe")
    if status == 200 and data:
        return next((s["name"] for s in data.get("stages", []) if s.get("status") in ("FAILED", "ABORTED")), None)
    return None


def cmd_poll(a):
    if missing := missing_env():
        out({"state": "error", "reason": "not set: " + ", ".join(missing)}, 1)
    tree = "builds[number,url,building,result,timestamp,actions[parameters[name,value]]]{0,20}"
    deadline = time.time() + a.wait
    while True:
        status, data = fetch(job_url() + "api/json?tree=" + tree)
        if status != 200:
            out({"state": "error", "reason": f"Jenkins answered {status}" if status else "no answer from Jenkins"}, 1)
        b = matching_build(data.get("builds", []), a.key, a.mode, a.since)
        state = "queued" if not b else "running" if b.get("building") else (b.get("result") or "running")
        if state in DONE or time.time() >= deadline:
            res = {"state": state}
            if b:
                res.update(build=b["number"], url=b["url"])
                if state in DONE and state != "SUCCESS":
                    res["failed_stage"] = failed_stage(b["url"])
            out(res, 0 if state in ("SUCCESS", "queued", "running") else 1)
        time.sleep(min(30, max(1, deadline - time.time())))


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def cmd_pr_draft(a):
    branch = f"ai/{a.key}"
    r = gh("pr", "list", "-R", a.repo, "--head", branch, "--state", "open", "--json", "number,isDraft,url")
    if r.returncode != 0:
        out({"ok": False, "reason": "gh pr list failed: " + r.stderr.strip()[:200]}, 1)
    prs = json.loads(r.stdout or "[]")
    if len(prs) != 1:
        out({"ok": False, "reason": f"expected one open PR from {branch}, found {len(prs)}"}, 1)
    pr = prs[0]
    if not pr["isDraft"]:
        r = gh("pr", "ready", "--undo", str(pr["number"]), "-R", a.repo)
        if r.returncode != 0:
            out({"ok": False, "reason": "gh pr ready --undo failed: " + r.stderr.strip()[:200]}, 1)
    out({"ok": True, "pr": pr["number"], "url": pr["url"], "branch": branch})


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def cmd_soft_reset(a):
    """Turn the Jenkins commits into staged changes so the gate, audit and verify see them like local work."""
    branch = git("branch", "--show-current").stdout.strip()
    if not branch.startswith("ai/"):
        out({"ok": False, "reason": f"branch is '{branch}', not an ai/<KEY> branch"}, 2)
    if git("fetch", "--quiet", "origin").returncode != 0:
        out({"ok": False, "reason": "git fetch failed"}, 1)
    dirty = [l for l in git("status", "--porcelain").stdout.splitlines() if ".jira-context/" not in l]
    if dirty:
        out({"ok": False, "reason": "uncommitted changes would be mixed in: " + "; ".join(dirty[:5])}, 2)
    head = git("rev-parse", "HEAD").stdout.strip()
    remote = git("rev-parse", f"origin/{branch}").stdout.strip()
    if not remote or head != remote:
        out({"ok": False, "reason": f"HEAD is not origin/{branch}: local commits would be rewritten"}, 2)
    if git("reset", "--soft", f"origin/{a.base}").returncode != 0:
        out({"ok": False, "reason": f"git reset --soft origin/{a.base} failed"}, 1)
    files = git("diff", "--cached", "--name-only").stdout.split()
    out({"ok": True, "branch": branch, "staged_files": len(files)})


def load_gate():
    path = Path(__file__).resolve().parent / "ticket_gate.py"
    spec = importlib.util.spec_from_file_location("ticket_gate", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cmd_label(a):
    """Add the validation label only while the verified marker still matches the files on disk."""
    gate = load_gate()
    marker = gate.state_dir() / "verified" / a.key
    if not marker.exists() or not gate.matches_verified(marker, str(Path.cwd())):
        out({"ok": False, "reason": f"{a.key} is not verified for the files in this worktree: run verify-ticket first"}, 2)
    r = gh("pr", "edit", str(a.pr), "-R", a.repo, "--add-label", a.name)
    if r.returncode != 0:
        out({"ok": False, "reason": "gh pr edit failed: " + r.stderr.strip()[:200]}, 1)
    out({"ok": True, "pr": a.pr, "label": a.name})


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("detect").set_defaults(fn=cmd_detect)
    t = sub.add_parser("trigger")
    t.add_argument("mode")
    t.add_argument("--props-file", required=True)
    t.set_defaults(fn=cmd_trigger)
    q = sub.add_parser("poll")
    q.add_argument("key")
    q.add_argument("--mode", required=True)
    q.add_argument("--since", type=int, required=True)
    q.add_argument("--wait", type=int, default=0)
    q.set_defaults(fn=cmd_poll)
    d = sub.add_parser("pr-draft")
    d.add_argument("key")
    d.add_argument("--repo", required=True)
    d.set_defaults(fn=cmd_pr_draft)
    s = sub.add_parser("soft-reset")
    s.add_argument("--base", required=True)
    s.set_defaults(fn=cmd_soft_reset)
    l = sub.add_parser("label")
    l.add_argument("pr", type=int)
    l.add_argument("--repo", required=True)
    l.add_argument("--key", required=True)
    l.add_argument("--name", default="validation-complete")
    l.set_defaults(fn=cmd_label)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
