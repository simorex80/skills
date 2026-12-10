import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import wiki


class WikiModelTest(unittest.TestCase):
    def test_validate_update_requires_source_summary_and_ingest(self):
        self.assertTrue(hasattr(wiki, "validate_update"))
        pages = dict(wiki.DEFAULT_FILES)
        entries = dict.fromkeys(pages, "file")
        plan = {"upsert": {
            "raw/decision.md": "# Decision\n",
            "wiki/log.md": pages["wiki/log.md"] + "\n## [2026-12-10] update | Decision\n",
        }}
        with self.assertRaisesRegex(wiki.WikiError, "Append an ingest entry"):
            wiki.validate_update(entries, pages.__getitem__, plan)
        plan["upsert"]["wiki/log.md"] = plan["upsert"]["wiki/log.md"].replace("update", "ingest")
        with self.assertRaisesRegex(wiki.WikiError, "missing_source_summary"):
            wiki.validate_update(entries, pages.__getitem__, plan)
        plan["upsert"]["wiki/sources/decision.md"] = "[Original](../../raw/decision.md)\n"
        plan["upsert"]["wiki/index.md"] = pages["wiki/index.md"].replace(
            "## Sources\n", "## Sources\n\n- [Decision](sources/decision.md)\n"
        )
        self.assertIsNone(wiki.validate_update(entries, pages.__getitem__, plan))
