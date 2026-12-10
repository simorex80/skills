import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import wiki_model as model

try:
    from wiki_local import LocalWiki
except ModuleNotFoundError as exc:
    if exc.name != "wiki_local":
        raise
    LocalWiki = None


class LocalWikiTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(LocalWiki)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "docs" / "llm-wiki"
        self.local = LocalWiki(self.root)

    def plan(self, source="decision"):
        return {"upsert": {
            f"raw/{source}.md": "# Decision\n",
            f"wiki/sources/{source}.md": f"[Original](../../raw/{source}.md)\n",
            "wiki/index.md": self.local.read("wiki/index.md").replace(
                "## Sources\n", f"## Sources\n\n- [Decision](sources/{source}.md)\n"),
            "wiki/log.md": self.local.read("wiki/log.md") + "\n## [2026-12-10] ingest | Decision\n",
        }}

    def test_init_and_ingest_without_subprocess_or_network(self):
        with patch("subprocess.Popen", side_effect=AssertionError), patch(
            "socket.socket", side_effect=AssertionError
        ):
            self.assertEqual(self.local.init()["written"], [
                "AGENTS.md", "memory.yaml", "raw/.gitkeep", "wiki/index.md", "wiki/log.md",
            ])
            self.assertEqual(self.local.init()["status"], "already_initialized")
            plan = self.plan()
            self.assertEqual(self.local.apply(plan)["written"], sorted(plan["upsert"]))
            self.assertEqual(self.local.read("raw/decision.md"), "# Decision\n")
            self.assertEqual(self.local.lint()["issues"], [])

    def test_partial_init_does_not_modify_files(self):
        self.root.mkdir(parents=True)
        (self.root / "memory.yaml").write_bytes(b"original")
        with self.assertRaises(model.WikiError):
            self.local.init()
        self.assertEqual(list(self.root.iterdir()), [self.root / "memory.yaml"])
        self.assertEqual((self.root / "memory.yaml").read_bytes(), b"original")

    def test_invalid_plan_does_not_write_any_file(self):
        self.local.init()
        plan = self.plan()
        original = self.local.read("wiki/index.md")
        plan["upsert"]["wiki/sources/decision.md"] = "Missing link\n"
        with self.assertRaises(model.WikiError):
            self.local.apply(plan)
        self.assertEqual(self.local.read("wiki/index.md"), original)
        self.assertFalse((self.root / "raw" / "decision.md").exists())

    def test_existing_raw_cannot_be_overwritten(self):
        self.local.init()
        self.local.apply(self.plan())
        for name in ["decision", *(["DECISION"] if os.name == "nt" else [])]:
            with self.assertRaisesRegex(model.WikiError, "immutable"):
                self.local.apply(self.plan(name))
        self.assertEqual(self.local.read("raw/decision.md"), "# Decision\n")

    def test_traversal_and_windows_aliases_are_rejected(self):
        self.local.init()
        for path in ["raw/../../outside.md", "raw/NUL.md", "raw/x:stream.md", "raw/a. /x.md"]:
            with self.subTest(path=path), self.assertRaises(model.WikiError):
                self.local.read(path)

    def test_redirected_ancestor_is_rejected(self):
        outside = self.root.parent.parent / "outside"
        outside.mkdir()
        (outside / "marker").write_bytes(b"untouched")
        if os.name == "nt":
            result = subprocess.run(
                [os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(self.root.parent), str(outside)],
                capture_output=True,
            )
            if result.returncode:
                self.skipTest("Could not create a temporary Windows junction")
        else:
            self.root.parent.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(model.WikiError, "redirect"):
            self.local.init()
        self.assertEqual([p.name for p in outside.iterdir()], ["marker"])

    def test_crlf_log_append_preserves_bytes(self):
        self.local.init()
        path = self.root / "wiki" / "log.md"
        original = path.read_bytes().replace(b"\n", b"\r\n")
        path.write_bytes(original)
        self.local.apply(self.plan())
        self.assertTrue(path.read_bytes().startswith(original))

    def test_partial_failure_reports_completed_paths(self):
        self.local.init()
        with patch("os.replace", side_effect=PermissionError("file locked")):
            with self.assertRaisesRegex(model.WikiError, r"written.*raw/decision\.md"):
                self.local.apply(self.plan())
        self.assertTrue((self.root / "raw" / "decision.md").is_file())

    def test_plan_cannot_create_a_file_and_its_descendant(self):
        self.local.init()
        plan = self.plan()
        plan["upsert"].update({"raw/assets/a": "file", "raw/assets/a/b": "descendant"})
        with self.assertRaisesRegex(model.WikiError, "Conflicting local path"):
            self.local.apply(plan)
        self.assertFalse((self.root / "raw" / "assets").exists())


class LocalCliTest(unittest.TestCase):
    def test_local_cli_operates_without_git_on_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "docs" / "wiki with spaces"

            def run(*args, input=None):
                result = subprocess.run(
                    [sys.executable, str(SCRIPTS / "wiki.py"), "local", "--root", str(root), *args],
                    env={**os.environ, "PATH": ""}, input=input, capture_output=True,
                    text=True, timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            self.assertEqual(json.loads(run("init"))["status"], "initialized")
            original = run("read", "wiki/log.md")
            self.assertIn("wiki/log.md", json.loads(run("list")))
            self.assertNotIn("sha", json.loads(run("lint")))
            plan = {"upsert": {"wiki/log.md": original + "\n## [2026-12-10] update | Example\n"}}
            self.assertEqual(json.loads(run("apply", "--plan", "-", input=json.dumps(plan)))["written"],
                             ["wiki/log.md"])
            self.assertIn("update | Example", run("read", "wiki/log.md"))

    def test_invalid_cli_requests_do_not_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "docs" / "llm-wiki"
            command = [sys.executable, str(SCRIPTS / "wiki.py")]
            for arguments, payload, error in [
                (["local", "--root", str(root), "apply", "--plan", "-"], "{", "expecting"),
                (["local", "--root", str(root), "apply", "--plan", "-"],
                 '{"upsert":{},"upsert":{}}', "duplicate"),
                (["--host", "github.com", "init", "main"], "", "--repo"),
            ]:
                result = subprocess.run([*command, *arguments], input=payload, cwd=directory,
                                        capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr.lower())
                self.assertFalse(root.exists())
