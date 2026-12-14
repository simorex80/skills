import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import wiki_github as github
import wiki_model as model


class GitHubBackendTests(unittest.TestCase):
    def test_command_budgets_are_independent(self):
        sha = "a" * 40
        response = subprocess.CompletedProcess(["gh"], 0, stdout=sha.encode(), stderr=b"")
        with patch.object(github, "MAX_REQUESTS", 1), patch("subprocess.run", return_value=response) as run:
            first = github.GitHubWiki()
            second = github.GitHubWiki()
            self.assertEqual(first.snapshot("github.com", "org/wiki", "main"), sha)
            self.assertEqual(second.snapshot("github.com", "org/wiki", "main"), sha)
            with self.assertRaisesRegex(model.WikiError, "request budget exhausted"):
                first.snapshot("github.com", "org/wiki", "main")
            self.assertEqual(run.call_count, 2)
