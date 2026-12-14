import contextlib
import importlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class ScanSkillsTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((SCRIPTS / "scan_skills.py").is_file(), "Missing SkillEvaluator runner")
        with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
            self.scan = importlib.import_module("scan_skills")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def report(self, folder, score=50, *, overall=True, security="passed"):
        (folder / "skillevaluator-output-fixture.json").write_text(
            json.dumps({
                "overall_passed": overall,
                "results": [{
                    "validator": "Security Scan",
                    "status": security,
                    "skillspector_applicability": {"raw_risk_score": score},
                }],
            }),
            encoding="utf-8",
        )

    def test_requires_zero_exit_passing_checks_and_raw_risk_at_most_fifty(self):
        for score, overall, security, exit_code, expected in (
            (50, True, "passed", 0, True),
            (51, True, "passed", 0, False),
            (50, False, "passed", 0, False),
            (50, True, "failed", 0, False),
            (50, True, "passed", 1, False),
        ):
            with self.subTest(score=score, overall=overall, security=security, exit_code=exit_code):
                self.report(self.root, score, overall=overall, security=security)
                self.assertEqual(self.scan.read_verdict(self.root, exit_code), (expected, score))

    def test_rejects_missing_ambiguous_and_invalid_evidence(self):
        with self.assertRaises(ValueError):
            self.scan.read_verdict(self.root, 0)
        for score in (True, "50", -1, 101, None):
            with self.subTest(score=score):
                self.report(self.root, score)
                with self.assertRaises(ValueError):
                    self.scan.read_verdict(self.root, 0)
        self.report(self.root)
        (self.root / "skillevaluator-output-duplicate.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.scan.read_verdict(self.root, 0)

    def test_scans_every_skill_and_replays_its_log_with_workflow_commands_disabled(self):
        for name in ("skills/a-blocked", "skills/b-incomplete", "skills/z-passed", ".agents/skills/internal"):
            directory = self.root / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").touch()
        reports = self.root / "reports"
        summary = self.root / "summary.md"
        output = io.StringIO()

        def fake_scan(command, *, cwd, stdout, stderr, check):
            self.assertEqual(cwd, self.root)
            self.assertIn("--no-llm", command)
            folder = Path(command[command.index("-o") + 1])
            if folder.name != "b-incomplete":
                self.report(folder, 51 if folder.name == "a-blocked" else 50)
            stdout.write(f"::notice::fixture output for {folder.name}\n".encode())
            return subprocess.CompletedProcess(command, 0)

        with patch.object(self.scan.subprocess, "run", side_effect=fake_scan) as process:
            with contextlib.redirect_stdout(output):
                self.assertEqual(self.scan.run(self.root, reports, summary), 1)
        self.assertEqual(process.call_count, 3)
        text = summary.read_text(encoding="utf-8")
        self.assertIn("**1 passed**", text)
        self.assertIn("**1 blocked**", text)
        self.assertIn("**1 incomplete**", text)
        self.assertIn("skills/z-passed/", text)
        self.assertNotIn(".agents", text)
        lines = iter(output.getvalue().splitlines())
        tokens = set()
        for name in ("a-blocked", "b-incomplete", "z-passed"):
            with self.subTest(skill=name):
                message = f"::notice::fixture output for {name}"
                self.assertEqual(
                    (reports / "skills" / name / "scan.log").read_bytes(),
                    (message + "\n").encode(),
                )
                self.assertEqual(next(lines, None), f"::group::'skills/{name}'")
                stop = next(lines, "")
                self.assertRegex(stop, r"^::stop-commands::[0-9a-f]{32}$")
                token = stop.removeprefix("::stop-commands::")
                self.assertNotIn(token, tokens)
                tokens.add(token)
                self.assertEqual(next(lines, None), message)
                self.assertEqual(next(lines, None), f"::{token}::")
                self.assertEqual(next(lines, None), "::endgroup::")
        self.assertEqual(list(lines), [])
