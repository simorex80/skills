import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import wiki_model as model


class WikiModelTest(unittest.TestCase):
    def test_local_backend_runs_without_github_or_cli_module(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(scripts / "wiki_local.py", root / "wiki_local.py")
            shutil.copyfile(scripts / "wiki_model.py", root / "wiki_model.py")
            result = subprocess.run(
                [sys.executable, "-E", "-S", "-c",
                 "from pathlib import Path; from wiki_local import LocalWiki; "
                 "wiki = LocalWiki(Path('memory')); wiki.init(); "
                 "assert wiki.lint()['issues'] == []"],
                cwd=root, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            index = root / "memory" / "wiki" / "index.md"
            self.assertEqual(index.read_text(encoding="utf-8").splitlines()[0], "# Index")

    def test_validate_update_requires_source_summary_and_ingest(self):
        pages = dict(model.DEFAULT_FILES)
        entries = dict.fromkeys(pages, "file")
        plan = {"upsert": {
            "raw/decision.md": "# Decision\n",
            "wiki/log.md": pages["wiki/log.md"] + "\n## [2026-12-10] update | Decision\n",
        }}
        with self.assertRaisesRegex(model.WikiError, "Append an ingest entry"):
            model.validate_update(entries, pages.__getitem__, plan)
        plan["upsert"]["wiki/log.md"] = plan["upsert"]["wiki/log.md"].replace("update", "ingest")
        with self.assertRaisesRegex(model.WikiError, "missing_source_summary"):
            model.validate_update(entries, pages.__getitem__, plan)
        plan["upsert"]["wiki/sources/decision.md"] = "[Original](../../raw/decision.md)\n"
        plan["upsert"]["wiki/index.md"] = pages["wiki/index.md"].replace(
            "## Sources\n", "## Sources\n\n- [Decision](sources/decision.md)\n"
        )
        self.assertIsNone(model.validate_update(entries, pages.__getitem__, plan))
