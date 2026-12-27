import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

from gitfixture import SCRIPTS, git, make_repo

spec = importlib.util.spec_from_file_location("select_suites", SCRIPTS / "select_suites.py")
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

T = "App/UnitTests"


def suite(name, body=""):
    return f"@Suite struct {name} {{\n    @Test func a() {{ {body} }}\n}}\n"


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = make_repo(Path(self.tmp.name).resolve(), "app", files={
            "App/Src/CartService.swift": "final class CartService {}\n",
            "App/Src/Money+Format.swift": "extension String {}\n",
            f"{T}/CartServiceTests.swift": suite("CartServiceTests"),
            f"{T}/CartViewModelTests.swift": suite("CartViewModelTests", "_ = CartService()"),
            f"{T}/StringTests.swift": suite("OtherTests", "_ = String()"),
        })

    def tearDown(self):
        self.tmp.cleanup()

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ss.main(["--repo", str(self.repo), "--test-dir", T, *args])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue().split(), err.getvalue()

    def test_name_and_reference_matches(self):
        got, _ = self.run_main("--files", "App/Src/CartService.swift")
        self.assertEqual(got, ["UnitTests/CartServiceTests", "UnitTests/CartViewModelTests"])

    def test_an_extension_is_not_a_changed_type(self):
        got, err = self.run_main("--files", "App/Src/Money+Format.swift")
        self.assertEqual(got, [])
        self.assertIn("no tests: App/Src/Money+Format.swift", err)

    def test_diff_against_base_includes_changed_test_files(self):
        (self.repo / "App/Src/CartService.swift").write_text("final class CartService { let a = 1 }\n")
        (self.repo / f"{T}/NewTests.swift").write_text(suite("NewTests"))
        got, _ = self.run_main("--base", "develop")
        self.assertEqual(got, ["UnitTests/CartServiceTests", "UnitTests/CartViewModelTests", "UnitTests/NewTests"])

    def test_above_the_cap_only_name_matches_remain(self):
        for i in range(30):
            (self.repo / f"{T}/R{i}Tests.swift").write_text(suite(f"R{i}Tests", "_ = CartService()"))
        got, err = self.run_main("--files", "App/Src/CartService.swift")
        self.assertEqual(got, ["UnitTests/CartServiceTests"])
        self.assertIn("name matches only", err)


if __name__ == "__main__":
    unittest.main()
