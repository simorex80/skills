import hashlib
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
        upsert = {
            f"raw/{source}.md": "# Decision\n",
            f"wiki/sources/{source}.md": f"[Original](../../raw/{source}.md)\n",
            "wiki/index.md": self.local.read("wiki/index.md").replace(
                "## Sources\n", f"## Sources\n\n- [Decision](sources/{source}.md)\n"),
            "wiki/log.md": self.local.read("wiki/log.md") + "\n## [2026-12-10] ingest | Decision\n",
        }
        return {"upsert": upsert, "expected": {name: self.version(name) for name in upsert}}

    def version(self, name):
        path = self.root / name
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None

    def test_stale_expectation_leaves_every_file_untouched(self):
        self.local.init()
        page = "wiki/overview.md"
        for initial, current, operation in [
            (b"# Original\n", b"# Manual edit\n", "upsert"),
            (b"# Original\n", None, "upsert"),
            (None, b"# Created manually\n", "upsert"),
            (b"# Original\n", b"# Manual edit\n", "delete"),
        ]:
            with self.subTest(initial=initial, current=current, operation=operation):
                path = self.root / page
                path.unlink(missing_ok=True)
                if initial is not None:
                    path.write_bytes(initial)
                plan = self.plan()
                plan["expected"][page] = self.version(page)
                if operation == "delete":
                    plan["delete"] = [page]
                else:
                    plan["upsert"][page] = "# Planned edit\n"
                    plan["upsert"]["wiki/index.md"] += "\n[Overview](overview.md)\n"
                if current is None:
                    path.unlink()
                else:
                    path.write_bytes(current)
                before = {name: (self.root / name).read_bytes() for name in self.local.list_files()}
                with self.assertRaisesRegex(model.WikiError, r"changed.*wiki/overview\.md"):
                    self.local.apply(plan)
                self.assertEqual(
                    {name: (self.root / name).read_bytes() for name in self.local.list_files()}, before
                )

    def test_requires_exact_valid_expectations(self):
        self.local.init()
        original = self.local.read("wiki/log.md")
        expected = self.plan()["expected"]
        for invalid in [
            None, [], {}, {**expected, "wiki/overview.md": None},
            {**expected, "wiki/log.md": "not a digest"},
        ]:
            with self.subTest(invalid=invalid):
                plan = self.plan()
                if invalid is None:
                    del plan["expected"]
                else:
                    plan["expected"] = invalid
                with self.assertRaisesRegex(model.WikiError, "expected"):
                    self.local.apply(plan)
                self.assertEqual(self.local.read("wiki/log.md"), original)
                self.assertFalse((self.root / "raw/decision.md").exists())

    def test_delete_requires_matching_version(self):
        self.local.init()
        name = "wiki/overview.md"
        (self.root / name).write_bytes(b"# Overview\n")
        plan = self.plan()
        plan["delete"] = [name]
        plan["expected"][name] = None
        with self.assertRaisesRegex(model.WikiError, "expected"):
            self.local.apply(plan)
        plan["expected"][name] = self.version(name)
        self.assertEqual(self.local.apply(plan)["deleted"], [name])
        self.assertFalse((self.root / name).exists())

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

    def test_versioned_read_rejects_directory_instead_of_reporting_absence(self):
        self.local.init()
        (self.root / "wiki" / "overview.md").mkdir()
        with self.assertRaises(model.WikiError):
            self.local.read_with_version("wiki/overview.md")

    def test_versions_reports_each_path_for_an_expected_map(self):
        self.local.init()
        asset = self.root / "raw" / "assets" / "deck.pptx"
        asset.parent.mkdir(parents=True)
        asset.write_bytes(b"\x00\xffbinary")
        log = (self.root / "wiki" / "log.md").read_bytes()
        self.assertEqual(self.local.versions(["wiki/log.md", "wiki/overview.md", "raw/assets/deck.pptx"]), {
            "wiki/log.md": hashlib.sha256(log).hexdigest(),
            "wiki/overview.md": None,
            "raw/assets/deck.pptx": hashlib.sha256(b"\x00\xffbinary").hexdigest(),
        })
        plan = self.plan()
        self.assertEqual(self.local.versions(list(plan["upsert"])), plan["expected"])

    def test_versions_rejects_unsafe_directory_and_oversized_requests(self):
        self.local.init()
        (self.root / "wiki" / "overview.md").mkdir()
        for paths in (["../outside.md"], ["wiki/overview.md"], []):
            with self.subTest(paths=paths), self.assertRaises(model.WikiError):
                self.local.versions(paths)
        with self.assertRaisesRegex(model.WikiError, "at most"):
            self.local.versions([f"wiki/p{i}.md" for i in range(model.MAX_CHANGES + 1)])

    def test_redirected_ancestor_is_rejected(self):
        outside = self.root.parent.parent / "outside"
        outside.mkdir()
        (outside / "marker").write_bytes(b"untouched")
        if os.name == "nt":
            from _winapi import CreateJunction

            CreateJunction(str(outside), str(self.root.parent))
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
        plan = self.plan()
        with patch("os.replace", side_effect=PermissionError("file locked")):
            with self.assertRaisesRegex(model.WikiError, r"written.*raw/decision\.md"):
                self.local.apply(plan)
        raw = "raw/decision.md"
        original = (self.root / raw).read_bytes()
        self.assertEqual(original, plan["upsert"][raw].encode("utf-8"))
        recovery = self.plan()
        del recovery["upsert"][raw]
        del recovery["expected"][raw]
        self.assertNotIn(raw, self.local.apply(recovery)["written"])
        self.assertEqual((self.root / raw).read_bytes(), original)
        self.assertEqual(self.local.lint()["issues"], [])

    def test_plan_cannot_create_a_file_and_its_descendant(self):
        self.local.init()
        plan = self.plan()
        plan["upsert"].update({"raw/assets/a": "file", "raw/assets/a/b": "descendant"})
        plan["expected"].update({"raw/assets/a": None, "raw/assets/a/b": None})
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
            path = root / "wiki/log.md"
            raw = path.read_bytes().replace(b"\n", b"\r\n")
            path.write_bytes(raw)
            versioned = json.loads(run("read", "wiki/log.md", "--with-version"))
            self.assertEqual(versioned, {
                "content": raw.decode("utf-8"), "version": hashlib.sha256(raw).hexdigest(),
            })
            self.assertEqual(json.loads(run("read", "wiki/overview.md", "--with-version")), {
                "content": None, "version": None,
            })
            original = run("read", "wiki/log.md")
            self.assertEqual(original, raw.decode("utf-8").replace("\r\n", "\n"))
            self.assertEqual(json.loads(run("versions", "wiki/log.md", "wiki/overview.md")), {
                "wiki/log.md": versioned["version"], "wiki/overview.md": None,
            })
            self.assertIn("wiki/log.md", json.loads(run("list")))
            self.assertNotIn("sha", json.loads(run("lint")))
            plan = {
                "upsert": {"wiki/log.md": versioned["content"] + "\n## [2026-12-10] update | Example\n"},
                "expected": {"wiki/log.md": versioned["version"]},
            }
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
                (["local", "--root", str(root), "apply", "--plan", "-"],
                 '{"expected":{"wiki/log.md":null,"wiki/log.md":null}}', "duplicate"),
                (["--host", "github.com", "init", "main"], "", "--repo"),
            ]:
                result = subprocess.run([*command, *arguments], input=payload, cwd=directory,
                                        capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr.lower())
                self.assertFalse(root.exists())
