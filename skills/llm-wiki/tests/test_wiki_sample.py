"""Verify that the public sample satisfies the Wiki helper's contract."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))
import wiki_github as github  # noqa: E402
import wiki_model as model  # noqa: E402


class SampleTests(unittest.TestCase):
    def test_public_sample_conforms(self):
        sample = REPO_ROOT / "examples" / "llm-wiki" / "sample-memory"
        self.assertTrue(sample.is_dir(), f"Public sample missing from source checkout: {sample}")
        files = {path.relative_to(sample).as_posix(): path.read_text(encoding="utf-8")
                 for path in sample.rglob("*") if path.is_file()}
        for path in ("AGENTS.md", "memory.yaml", "raw/.gitkeep"):
            self.assertEqual(files.get(path), model.DEFAULT_FILES[path])
        oids = {path: f"{i + 1:040x}" for i, path in enumerate(files)}
        by_oid = {oid: files[path] for path, oid in oids.items()}
        client = github.GitHubWiki()
        with patch.object(client, "_snapshot_entries", return_value=oids), \
             patch.object(client, "read_blob", side_effect=lambda h, r, oid: by_oid[oid]):
            self.assertEqual(client.lint_memory("github.com", "o/r", "a" * 40)["issues"], [])
