import os
import unittest
from unittest.mock import patch

import integration_live


class IntegrationTargetTests(unittest.TestCase):
    def test_uses_explicit_disposable_workflow_repository(self):
        with patch.dict(os.environ, {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": "example/wiki-fixture",
            "WIKI_TEST_REPO": "example/wiki-fixture",
            "GH_TOKEN": "synthetic",
        }, clear=True):
            self.assertEqual(integration_live.integration_target(), "example/wiki-fixture")

    def test_rejects_missing_or_mismatched_configuration(self):
        valid = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": "example/wiki-fixture",
            "WIKI_TEST_REPO": "example/wiki-fixture",
            "GH_TOKEN": "synthetic",
        }
        for key, value in (
            ("GITHUB_ACTIONS", ""),
            ("WIKI_TEST_REPO", ""),
            ("GITHUB_REPOSITORY", "example/another-repo"),
            ("GH_TOKEN", ""),
        ):
            with self.subTest(key=key), patch.dict(os.environ, {**valid, key: value}, clear=True):
                with self.assertRaisesRegex(RuntimeError, "disposable"):
                    integration_live.integration_target()

    def test_rejects_malformed_repository(self):
        with patch.dict(os.environ, {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": "example/..",
            "WIKI_TEST_REPO": "example/..",
            "GH_TOKEN": "synthetic",
        }, clear=True):
            with self.assertRaisesRegex(RuntimeError, "disposable"):
                integration_live.integration_target()
