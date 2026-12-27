import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gitfixture import SCRIPTS, env, git, make_repo

sys.path.insert(0, str(SCRIPTS))
import doctor  # noqa: E402


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"

    def tearDown(self):
        self.tmp.cleanup()

    def run_doctor(self, cwd):
        r = subprocess.run([sys.executable, str(SCRIPTS / "doctor.py")], cwd=cwd, capture_output=True, text=True,
                           env=env(self.home))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_runs_outside_a_repo_and_reports_defaults(self):
        out = self.run_doctor(self.tmp.name)
        self.assertIn("config", out)
        self.assertIn("none yet", out)
        self.assertIn("not inside a git checkout", out)

    def test_reports_expired_gate_marker(self):
        active = self.home / "state" / "gate" / "active"
        active.mkdir(parents=True)
        (active / "IOS-7").write_text(str(time.time() - 9 * 24 * 3600))
        self.assertIn("EXPIRED", self.run_doctor(self.tmp.name))

    def test_reports_repo_profile(self):
        repo = make_repo(self.tmp.name, "lib", files={"Package.swift": 'Package(name: "L")'})
        self.assertIn("package", self.run_doctor(repo))

    def test_pool_dir_prints_repo_pool(self):
        repo = make_repo(self.tmp.name, "lib2", files={"Package.swift": 'Package(name: "L")'})
        git(repo, "remote", "set-url", "origin", "git@github.com:gdncomm/lib2.git", e=env(self.home))
        r = subprocess.run([sys.executable, str(SCRIPTS / "ticket_slots.py"), "--repo", "gdncomm/lib2", "pool-dir"],
                           cwd=repo, capture_output=True, text=True, env=env(self.home))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.strip().endswith("worktrees/lib2"))


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["IOS_TICKET_FLOW_HOME"] = self.tmp.name
        self.calls = 0
        self.good = False
        self.orig = doctor.check_tools
        doctor.check_tools = self.fake_tools

    def tearDown(self):
        doctor.check_tools = self.orig
        os.environ.pop("IOS_TICKET_FLOW_HOME", None)
        self.tmp.cleanup()

    def fake_tools(self):
        self.calls += 1
        if self.good:
            return [("git", "ok", ""), ("gh", "ok", ""), ("gh auth", "ok", ""), ("xcodebuild", "ok", "")]
        return [("git", "ok", ""), ("gh", "MISSING", "x"), ("gh auth", "NOT LOGGED IN", ""), ("xcodebuild", "ok", "")]

    def test_blockers_only_for_needed_groups(self):
        rows = self.fake_tools()
        self.assertEqual(doctor.preflight(["git"], rows), [])
        self.assertEqual(doctor.preflight(["xcode"], rows), [])
        lines = doctor.preflight(["git", "gh"], rows)
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(l.startswith("BLOCKER: gh") for l in lines))
        self.assertIn("brew install gh", lines[0])
        self.assertIn("gh auth login", lines[1])

    def test_failed_checks_are_never_cached(self):
        doctor.machine_rows()
        doctor.machine_rows()
        self.assertEqual(self.calls, 2)  # a fixed `gh auth login` must show up on the very next preflight

    def test_result_is_cached_for_a_day(self):
        self.good = True
        doctor.machine_rows()
        doctor.machine_rows()
        self.assertEqual(self.calls, 1)
        doctor.machine_rows(now=time.time() + 25 * 3600)
        self.assertEqual(self.calls, 2)
        doctor.machine_rows(fresh=True)
        self.assertEqual(self.calls, 3)

    def test_new_plugin_version_invalidates_cache(self):
        self.good = True
        doctor.machine_rows()
        orig = doctor.plugin_version
        doctor.plugin_version = lambda: "9.9.9"
        try:
            doctor.machine_rows()
        finally:
            doctor.plugin_version = orig
        self.assertEqual(self.calls, 2)

    def test_stale_gate_is_a_warning_not_a_blocker(self):
        active = Path(self.tmp.name) / "state" / "gate" / "active"
        active.mkdir(parents=True)
        (active / "IOS-5").write_text(str(time.time() - 9 * 24 * 3600))
        lines = doctor.preflight(["git"], self.fake_tools())
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("WARN: gate IOS-5"))

    def test_gate_dir_in_active_folder_does_not_crash(self):
        (Path(self.tmp.name) / "state" / "gate" / "active" / "tmp").mkdir(parents=True)
        self.assertEqual(doctor.check_gate(), [("gate", "ok", "no stale markers")])

    def test_cli_is_silent_and_exits_zero_when_ready(self):
        r = subprocess.run([sys.executable, str(SCRIPTS / "doctor.py"), "--preflight", "--need", "git"],
                           capture_output=True, text=True, env=env(self.tmp.name))
        self.assertEqual((r.returncode, r.stdout), (0, ""))


class XcodeCheckTest(unittest.TestCase):
    def rows(self, version_exit):
        def fake_sh(*cmd, cwd=None):
            return (version_exit, "") if cmd[:2] == ("xcodebuild", "-version") else (0, "")
        with mock.patch.object(doctor.shutil, "which", lambda t: f"/usr/bin/{t}"), mock.patch.object(doctor, "sh", fake_sh):
            return doctor.check_tools()

    def test_shim_without_xcode_is_missing(self):
        rows = self.rows(1)
        self.assertIn(("xcodebuild", "MISSING", "app and package builds"), rows)
        self.assertTrue(doctor.preflight(["xcode"], rows)[0].startswith("BLOCKER: xcodebuild MISSING"))

    def test_working_xcode_is_ok(self):
        self.assertIn(("xcodebuild", "ok", "app and package builds"), self.rows(0))


class PluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plugins = Path(self.tmp.name) / "plugins"
        self.plugins.mkdir()
        os.environ["CLAUDE_CONFIG_DIR"] = self.tmp.name
        os.environ["IOS_TICKET_FLOW_HOME"] = self.tmp.name  # never read the engineer's real gate markers

    def tearDown(self):
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        os.environ.pop("IOS_TICKET_FLOW_HOME", None)
        self.tmp.cleanup()

    def write(self, installed, markets=("agent-plugins", "ponytail", "ecc", "claude-plugins-official", "humanizer")):
        (self.plugins / "installed_plugins.json").write_text(json.dumps({"plugins": {k: [] for k in installed}}))
        (self.plugins / "known_marketplaces.json").write_text(json.dumps({m: {} for m in markets}))

    def status(self):
        return {n: s for n, s, _ in doctor.check_plugins()}

    def test_all_installed_is_clean(self):
        self.write(["mobileapps-foundation@agent-plugins", "security-review@agent-plugins",
                    "superpowers@claude-plugins-official", "ponytail@ponytail", "ecc@ecc", "humanizer@humanizer"])
        self.assertTrue(all(s == "ok" for s in self.status().values()))
        self.assertEqual(doctor.missing_plugins(), [])
        self.assertEqual(doctor.preflight(["plugins"], doctor.check_plugins()), [])

    def test_missing_required_plugin_blocks_and_optional_does_not(self):
        self.write(["superpowers@claude-plugins-official", "ecc@ecc"])
        st = self.status()
        self.assertEqual((st["mobileapps-foundation"], st["ponytail"]), ("MISSING", "not installed"))
        lines = doctor.preflight(["plugins"], doctor.check_plugins())
        self.assertEqual(len(lines), 2)
        self.assertIn("BLOCKER: mobileapps-foundation", lines[0])
        self.assertIn("BLOCKER: security-review", lines[1])
        self.assertIn("/mobileapps-ios:setup", lines[0])

    def test_humanizer_is_optional_and_recommended(self):
        self.write(["mobileapps-foundation@agent-plugins", "security-review@agent-plugins"])
        self.assertEqual(self.status()["humanizer"], "not installed")
        self.assertEqual(doctor.preflight(["plugins"], doctor.check_plugins()), [])
        self.assertIn("humanizer", [p["name"] for p in doctor.missing_plugins()])

    def test_loose_humanizer_skill_counts_as_installed(self):
        self.write(["mobileapps-foundation@agent-plugins", "security-review@agent-plugins"])
        skill = Path(self.tmp.name) / "skills" / "humanizer"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("x")
        self.assertEqual(self.status()["humanizer"], "ok")
        self.assertNotIn("humanizer", [p["name"] for p in doctor.missing_plugins()])

    def test_loose_skill_does_not_satisfy_a_multi_skill_plugin(self):
        self.write(["mobileapps-foundation@agent-plugins"])
        skill = Path(self.tmp.name) / "skills" / "security-review"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("x")
        self.assertEqual(self.status()["security-review"], "MISSING")
        self.assertIn("security-review", [p["name"] for p in doctor.missing_plugins()])

    def test_no_audit_engine_when_ponytail_and_ecc_are_both_missing(self):
        self.write(["mobileapps-foundation@agent-plugins"])
        self.assertEqual(self.status()["audit engine"], "not installed")

    def test_install_commands_add_the_marketplace_only_when_unknown(self):
        self.write([], markets=("agent-plugins",))
        by_name = {m["name"]: m for m in doctor.missing_plugins()}
        self.assertEqual(by_name["mobileapps-foundation"]["commands"],
                         [["claude", "plugin", "install", "mobileapps-foundation@agent-plugins"]])
        self.assertEqual(by_name["ponytail"]["commands"],
                         [["claude", "plugin", "marketplace", "add", "DietrichGebert/ponytail"],
                          ["claude", "plugin", "install", "ponytail@ponytail"]])

    def test_unreadable_plugin_list_never_blocks(self):
        self.assertEqual([s for _, s, _ in doctor.check_plugins()], ["unknown"])
        self.assertIsNone(doctor.missing_plugins())
        self.assertEqual(doctor.preflight(["plugins"], doctor.check_plugins()), [])

    def test_plugins_cli_prints_json(self):
        self.write(["mobileapps-foundation@agent-plugins", "security-review@agent-plugins"])
        r = subprocess.run([sys.executable, str(SCRIPTS / "doctor.py"), "--plugins"], capture_output=True, text=True,
                           env=dict(os.environ))
        out = json.loads(r.stdout)
        self.assertTrue(out["checked"])
        self.assertEqual({m["name"] for m in out["missing"]}, {"superpowers", "ponytail", "ecc", "humanizer"})


class TestForgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = {k: os.environ.get(k) for k in ("HOME", "TEST_FORGE_DIR")}
        os.environ["HOME"] = self.tmp.name
        os.environ.pop("TEST_FORGE_DIR", None)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def make_checkout(self):
        d = Path(self.tmp.name) / "tf"
        (d / doctor.TESTFORGE_CLI).parent.mkdir(parents=True)
        (d / doctor.TESTFORGE_CLI).write_text("")
        os.environ["TEST_FORGE_DIR"] = str(d)
        return d

    def test_missing_checkout_is_optional_and_never_blocks(self):
        rows = doctor.check_testforge()
        self.assertEqual([(n, s) for n, s, _ in rows], [("testforge", "not installed")])
        self.assertIn("INSTALLATION.md", rows[0][2])
        self.assertEqual(doctor.preflight(["git", "xcode", "plugins"], rows), [])

    def test_checkout_found_by_env_var(self):
        d = self.make_checkout()
        rows = doctor.check_testforge()
        self.assertEqual((rows[0][0], rows[0][1], rows[0][2]), ("testforge", "ok", str(d)))

    def test_server_not_running_is_reported_not_blocking(self):
        self.make_checkout()
        original = doctor.TESTFORGE_PORT
        doctor.TESTFORGE_PORT = 1  # nothing listens on port 1
        try:
            rows = {n: s for n, s, _ in doctor.check_testforge()}
        finally:
            doctor.TESTFORGE_PORT = original
        self.assertEqual(rows["testforge server"], "not running")
        self.assertNotIn("not running", doctor.BAD)


if __name__ == "__main__":
    unittest.main()
