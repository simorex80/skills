import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class MarketplaceTestRunnerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def suite(self, location, module, body, *, manifest=True):
        skill = self.root / location
        tests = skill / "tests"
        tests.mkdir(parents=True, exist_ok=True)
        if manifest:
            (skill / "SKILL.md").touch()
        (tests / module).write_text(
            "from pathlib import Path\n"
            "import unittest\n"
            "class Suite(unittest.TestCase):\n"
            "    def test_sample(self):\n"
            f"        {body}\n",
            encoding="utf-8",
        )

    def run_marketplace(self):
        scripts = self.root / ".github" / "scripts"
        scripts.mkdir(parents=True)
        for name in ("marketplace_skills.py", "run_marketplace_tests.py"):
            self.assertTrue((SCRIPTS / name).is_file(), f"Missing CI script: {name}")
            shutil.copyfile(SCRIPTS / name, scripts / name)
        return subprocess.run(
            [sys.executable, "-B", str(scripts / "run_marketplace_tests.py")],
            cwd=self.root.parent,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_runs_only_distributed_unittest_suites_from_their_own_directory(self):
        self.suite("skills/example", "test_sample.py", "self.assertEqual(Path.cwd().name, 'example')")
        self.suite("skills/another", "test_sample.py", "self.assertEqual(Path.cwd().name, 'another')")
        self.suite("skills/example", "integration_smoke.py", "self.fail('Must not run')")
        self.suite("skills/unlisted", "test_sample.py", "self.fail('Must not run')", manifest=False)
        self.suite(".agents/skills/internal", "test_sample.py", "self.fail('Must not run')")
        result = self.run_marketplace()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("skills/example", result.stdout)
        self.assertIn("skills/another", result.stdout)
        self.assertEqual(result.stderr.count("Ran 1 test"), 2, result.stderr)

    def test_keeps_running_after_a_suite_fails_and_reports_failure(self):
        self.suite("skills/a-first", "test_sample.py", "self.fail('Expected fixture failure')")
        self.suite("skills/z-last", "test_sample.py", "self.assertTrue(True)")
        result = self.run_marketplace()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Expected fixture failure", result.stderr)
        self.assertIn("skills/z-last", result.stdout)
        self.assertEqual(result.stderr.count("Ran 1 test"), 2, result.stderr)

    def test_rejects_linked_test_directories_before_running_them(self):
        self.suite("outside", "test_sample.py", "self.fail('Must not run')")
        (self.root / "skills" / "linked").mkdir(parents=True)
        (self.root / "skills" / "linked" / "SKILL.md").touch()
        linked = self.root / "skills" / "linked" / "tests"
        try:
            os.symlink(self.root / "outside" / "tests", linked, target_is_directory=True)
        except OSError as exc:
            if sys.platform == "win32" and exc.winerror == 1314:
                self.skipTest("Creating symlinks requires Windows Developer Mode or elevation")
            raise
        result = self.run_marketplace()
        self.assertEqual(result.returncode, 1)
        self.assertIn("linked path", result.stderr.lower())
        self.assertNotIn("Must not run", result.stderr)

    def test_skips_distributed_skills_without_a_unittest_suite(self):
        self.suite("skills/smoke-only", "launcher_smoke.py", "self.fail('Must not run')")
        result = self.run_marketplace()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No marketplace unittest suites", result.stdout)
        self.assertEqual(result.stderr, "")
