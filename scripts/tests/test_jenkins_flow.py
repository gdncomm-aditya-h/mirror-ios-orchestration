import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from gitfixture import SCRIPTS, env, git, make_repo

FLOW = str(SCRIPTS / "jenkins_flow.py")
GATE = str(SCRIPTS / "ticket_gate.py")
JOB = "/job/GitHub/job/gdncomm/job/GDN/job/RND-APPS/job/ai-agent-jenkins-runner/job/main/"


def build(number, mode, key, result="SUCCESS", building=False, ts=2_000_000):
    props = f"github.repo.url=x\njira.ticket.url=https://j.example/browse/{key}\nbranch.base=develop"
    return {"number": number, "url": f"BASE{JOB}{number}/", "building": building, "result": result, "timestamp": ts,
            "actions": [{"parameters": [{"name": "AGENT_MODE", "value": mode},
                                        {"name": "OVERRIDE_PROPERTIES", "value": props}]}]}


class Jenkins:
    """A stub of the runner job: answers /api/json with `status` and `builds`, and wfapi/describe with `stages`."""

    def __init__(self, status=200, builds=None, stages=None):
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith(JOB + "api/json"):
                    body = {"builds": [dict(b, url=b["url"].replace("BASE", outer.base)) for b in outer.builds]}
                    code = outer.status
                elif self.path.endswith("wfapi/describe"):
                    body, code = {"stages": outer.stages}, 200
                else:
                    body, code = {}, 404
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *a):
                pass

        self.status, self.builds, self.stages = status, builds or [], stages or []
        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        self.ghlog = Path(self.tmp.name) / "gh.log"

    def tearDown(self):
        self.tmp.cleanup()

    def fake_gh(self, list_json="[]", fail=False):
        gh = self.bin / "gh"
        gh.write_text(f"#!/bin/sh\necho \"$@\" >> {self.ghlog}\n"
                      f"[ \"$1 $2\" = \"pr list\" ] && echo '{list_json}'\n" + ("exit 1\n" if fail else "exit 0\n"))
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)

    def run_flow(self, *args, cwd=None, url=None, extra_env=None):
        e = env(self.home)
        e["PATH"] = f"{self.bin}:{e['PATH']}"
        for v in ("JENKINS_CI_URL", "JENKINS_CI_USER_ID", "JENKINS_CI_TOKEN"):
            e.pop(v, None)
        if url:
            e.update(JENKINS_CI_URL=url, JENKINS_CI_USER_ID="uid-secret", JENKINS_CI_TOKEN="tok-secret")
        e.update(extra_env or {})
        r = subprocess.run([sys.executable, FLOW, *args], cwd=cwd, capture_output=True, text=True, env=e)
        self.assertNotIn("tok-secret", r.stdout + r.stderr)
        self.assertNotIn("uid-secret", r.stdout + r.stderr)
        return r.returncode, json.loads(r.stdout)

    # detect
    def test_detect_names_missing_variables_and_never_prints_values(self):
        code, res = self.run_flow("detect")
        self.assertEqual((code, res["ok"], res["check"]), (1, False, "env"))
        for v in ("JENKINS_CI_URL", "JENKINS_CI_USER_ID", "JENKINS_CI_TOKEN"):
            self.assertIn(v, res["reason"])

    def test_detect_job_answers(self):
        for status, ok, text in ((200, True, None), (401, False, "credentials rejected"), (404, False, "not found")):
            j = Jenkins(status=status)
            self.addCleanup(j.close)
            code, res = self.run_flow("detect", url=j.base)
            self.assertEqual(res["ok"], ok, res)
            self.assertEqual(code, 0 if ok else 1)
            if text:
                self.assertIn(text, res["reason"])

    def test_detect_no_answer_is_not_ready_not_a_crash(self):
        code, res = self.run_flow("detect", url="http://127.0.0.1:9")
        self.assertEqual((code, res["ok"], res["check"]), (1, False, "job"))
        self.assertIn("no answer", res["reason"])

    # poll
    def poll(self, j, **kw):
        return self.run_flow("poll", "IOS-1", "--mode", kw.get("mode", "IMPLEMENTATION"), "--since", "1000000", url=j.base)

    def test_poll_queued_then_success(self):
        j = Jenkins(builds=[])
        self.addCleanup(j.close)
        self.assertEqual(self.poll(j), (0, {"state": "queued"}))
        j.builds = [build(7, "IMPLEMENTATION", "IOS-1")]
        code, res = self.poll(j)
        self.assertEqual((code, res["state"], res["build"]), (0, "SUCCESS", 7))

    def test_poll_picks_only_this_ticket_mode_and_time(self):
        j = Jenkins(builds=[build(9, "PLAN", "IOS-1"), build(8, "IMPLEMENTATION", "IOS-10"),
                            build(7, "IMPLEMENTATION", "IOS-1", ts=500)])
        self.addCleanup(j.close)
        self.assertEqual(self.poll(j), (0, {"state": "queued"}))  # IOS-10 is not IOS-1; build 7 is older than since

    def test_poll_running_and_failed_with_stage(self):
        j = Jenkins(builds=[build(7, "IMPLEMENTATION", "IOS-1", result=None, building=True)])
        self.addCleanup(j.close)
        self.assertEqual(self.poll(j)[1]["state"], "running")
        j.builds = [build(7, "IMPLEMENTATION", "IOS-1", result="FAILURE")]
        j.stages = [{"name": "Clone", "status": "SUCCESS"}, {"name": "Ensure PR Exists", "status": "FAILED"}]
        code, res = self.poll(j)
        self.assertEqual((code, res["state"], res["failed_stage"]), (1, "FAILURE", "Ensure PR Exists"))

    # pr-draft
    def test_pr_draft_makes_a_ready_pr_a_draft(self):
        self.fake_gh('[{"number":12,"isDraft":false,"url":"https://x/12"}]')
        code, res = self.run_flow("pr-draft", "IOS-1", "--repo", "o/r")
        self.assertEqual((code, res["pr"], res["branch"]), (0, 12, "ai/IOS-1"))
        self.assertIn("pr ready --undo 12 -R o/r", self.ghlog.read_text())

    def test_pr_draft_leaves_a_draft_alone_and_needs_exactly_one_pr(self):
        self.fake_gh('[{"number":12,"isDraft":true,"url":"u"}]')
        self.assertEqual(self.run_flow("pr-draft", "IOS-1", "--repo", "o/r")[0], 0)
        self.assertNotIn("--undo", self.ghlog.read_text())
        self.fake_gh("[]")
        code, res = self.run_flow("pr-draft", "IOS-1", "--repo", "o/r")
        self.assertEqual((code, res["ok"]), (1, False))

    # soft-reset
    def ai_branch(self, key="IOS-1"):
        repo = make_repo(self.tmp.name, "app")
        e = env(self.home)
        git(repo, "switch", "-q", "-c", f"ai/{key}", e=e)
        (repo / "j.txt").write_text("jenkins\n")
        git(repo, "add", "-A", e=e)
        git(repo, "commit", "-q", "-m", "jenkins", e=e)
        git(repo, "push", "-q", "-u", "origin", f"ai/{key}", e=e)
        return repo

    def test_soft_reset_stages_the_jenkins_diff(self):
        repo = self.ai_branch()
        code, res = self.run_flow("soft-reset", "--base", "develop", cwd=repo)
        self.assertEqual((code, res["staged_files"]), (0, 1))
        self.assertEqual(git(repo, "status", "--porcelain", e=env(self.home)), "A  j.txt")

    def test_soft_reset_refuses_when_it_would_lose_or_mix_work(self):
        repo = self.ai_branch()
        e = env(self.home)
        (repo / "local.txt").write_text("mine\n")
        code, res = self.run_flow("soft-reset", "--base", "develop", cwd=repo)
        self.assertEqual(code, 2)
        self.assertIn("uncommitted", res["reason"])
        git(repo, "add", "-A", e=e)
        git(repo, "commit", "-q", "-m", "local only", e=e)
        code, res = self.run_flow("soft-reset", "--base", "develop", cwd=repo)
        self.assertEqual(code, 2)
        self.assertIn("local commits", res["reason"])
        git(repo, "switch", "-q", "develop", e=e)
        self.assertEqual(self.run_flow("soft-reset", "--base", "develop", cwd=repo)[0], 2)

    # label
    def test_label_needs_a_verified_marker_that_still_matches(self):
        repo = self.ai_branch()
        e = env(self.home)
        self.fake_gh()
        self.run_flow("soft-reset", "--base", "develop", cwd=repo)
        gate = lambda *a: subprocess.run([sys.executable, GATE, *a], cwd=repo, capture_output=True, text=True, env=e)
        label = lambda: self.run_flow("label", "12", "--repo", "o/r", "--key", "IOS-1", cwd=repo)
        self.assertEqual(label()[0], 2)  # no marker
        gate("mark-active", "IOS-1")
        gate("record-review", "IOS-1", "0")
        self.assertEqual(gate("mark-verified", "IOS-1").returncode, 0)
        code, res = label()
        self.assertEqual((code, res["label"]), (0, "validation-complete"))
        self.assertIn("pr edit 12 -R o/r --add-label validation-complete", self.ghlog.read_text())
        (repo / "j.txt").write_text("edited after verify\n")
        self.assertEqual(label()[0], 2)  # the marker no longer matches the files


if __name__ == "__main__":
    unittest.main()
