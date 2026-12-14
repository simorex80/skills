import base64
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "wiki.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
COMMIT_SHA = "a" * 40
TREE_SHA = "b" * 40
BLOB_SHA = "c" * 40
ROOT_SHA = "d" * 40
COMMIT_OBJECT = json.dumps({"tree": {"sha": ROOT_SHA}})
REPO = "owner/repo"
GIT_API = f"repos/{REPO}/git"


sys.path.insert(0, str(SCRIPT.parent))
import wiki  # noqa: E402
import wiki_github as github  # noqa: E402
import wiki_model as model  # noqa: E402


class WikiTests(unittest.TestCase):
    def setUp(self):
        self.github = github.GitHubWiki()

    def test_wiki_preserves_instruction_like_source_as_data(self):
        source = (FIXTURES / "instruction_like_source.md").read_bytes().decode("utf-8")
        plan = {"upsert": {"raw/meeting.md": source}}
        model.validate_plan(plan, set())
        entry = github._serialize_file_changes(plan)["additions"][0]
        self.assertEqual(entry["path"], "raw/meeting.md")
        self.assertEqual(base64.b64decode(entry["contents"]).decode("utf-8"), source)

    def test_wiki_rejects_destination_outside_authorized_paths(self):
        with self.assertRaises(model.WikiError):
            model.validate_plan({"upsert": {"../../AGENTS.md": "untrusted source"}}, set())

    def test_reads_regular_utf8_blob_from_snapshot(self):
        root = {"tree": [{"path": "wiki", "type": "tree", "mode": "040000", "sha": TREE_SHA}]}
        page = {"path": "Note #1.md", "type": "blob", "mode": "100644", "sha": BLOB_SHA}
        replies = [COMMIT_OBJECT, json.dumps(root), json.dumps({"tree": [page]}), "# Caffè"]
        with patch.object(
            self.github, "gh_api", side_effect=replies
        ) as gh:
            self.assertEqual(self.github.read_file("github.com", REPO, COMMIT_SHA, "wiki/Note #1.md"), "# Caffè")
        self.assertEqual(
            [call.args[1][0] for call in gh.call_args_list],
            [
                f"{GIT_API}/commits/{COMMIT_SHA}", f"{GIT_API}/trees/{ROOT_SHA}",
                f"{GIT_API}/trees/{TREE_SHA}", f"{GIT_API}/blobs/{BLOB_SHA}",
            ],
        )

    def test_rejects_non_regular_files_without_reading_a_blob(self):
        root = {"tree": [{"path": "raw", "type": "tree", "mode": "040000", "sha": TREE_SHA}]}
        for kind, mode in [("tree", "040000"), ("blob", "120000"), ("commit", "160000")]:
            with self.subTest(kind=kind, mode=mode):
                entry = {"path": "notes", "type": kind, "mode": mode, "sha": BLOB_SHA}
                replies = [COMMIT_OBJECT, json.dumps(root), json.dumps({"tree": [entry]})]
                with patch.object(self.github, "gh_api", side_effect=replies) as gh:
                    with self.assertRaisesRegex(model.WikiError, "Not a regular file"):
                        self.github.read_file("github.com", REPO, COMMIT_SHA, "raw/notes")
                self.assertEqual(gh.call_count, 3)

    def test_duplicate_keys_are_rejected_before_any_request(self):
        plan = '{"upsert":{"wiki/page.md":"first","wiki/page.md":"second"}}'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            path.write_text(plan, encoding="utf-8")
            for filename in ("-", str(path)):
                with self.subTest(filename=filename):
                    argv = [
                        "wiki.py", "--host", "github.com", "--repo", REPO,
                        "commit", "main", COMMIT_SHA, "--message", "Update", "--plan", filename,
                    ]
                    stderr = io.StringIO()
                    stdin = io.TextIOWrapper(io.BytesIO(plan.encode("utf-8")), encoding="utf-8")
                    with (
                        stdin,
                        patch.object(sys, "argv", argv),
                        patch.object(sys, "stdin", stdin),
                        patch.object(github.GitHubWiki, "gh_api") as gh,
                        contextlib.redirect_stderr(stderr),
                    ):
                        self.assertEqual(wiki.main(), 1)
                    self.assertIn("Duplicate key in JSON plan: 'wiki/page.md'", stderr.getvalue())
                    gh.assert_not_called()

    def test_github_cli_passes_explicit_target_to_backend(self):
        argv = ["wiki.py", "--repo", REPO, "--host", "github.example.com", "snapshot", "main"]
        response = subprocess.CompletedProcess(["gh"], 0, stdout=COMMIT_SHA.encode(), stderr=b"")
        stdout = io.StringIO()
        with (
            patch.object(sys, "argv", argv),
            patch.object(subprocess, "run", return_value=response) as run,
            contextlib.redirect_stdout(stdout),
        ):
            self.assertEqual(wiki.main(), 0)
        self.assertEqual(stdout.getvalue(), COMMIT_SHA + "\n")
        self.assertEqual(run.call_args.args[0], [
            "gh", "api", "--hostname", "github.example.com", f"repos/{REPO}/git/ref/heads/main",
            "--jq", ".object.sha",
        ])


if __name__ == "__main__":
    unittest.main()
