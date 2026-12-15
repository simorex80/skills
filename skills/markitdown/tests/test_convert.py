"""Deterministic MarkItDown tests: no converter installation required."""
import argparse
import errno
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "convert.py"
sys.path.insert(0, str(SCRIPT.parent))
import convert as converter  # noqa: E402


class TestConvert(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name).resolve()
        self.source = self.workspace / "manual.pdf"
        self.source.write_bytes(b"%PDF-1.4\n")

    @staticmethod
    def fake_worker(source, target, timeout):
        target.write_text("# Converted\n", encoding="utf-8")

    def test_extract_leaves_no_persistent_file(self):
        with patch.object(converter, "_run_worker", side_effect=self.fake_worker):
            result = converter.extract(self.workspace, self.source.name)
        self.assertEqual(result, "# Converted\n")
        self.assertEqual(list(self.workspace.iterdir()), [self.source])

    def test_extract_cli_writes_utf8_with_legacy_stdout_encoding(self):
        markdown = "# \u6771\n"
        def worker(source, target, timeout):
            target.write_bytes(markdown.encode("utf-8"))
        with io.TextIOWrapper(io.BytesIO(), encoding="cp1252") as stdout, \
             patch("sys.stdout", stdout), patch("sys.stderr", io.StringIO()) as stderr, \
             patch.object(Path, "cwd", return_value=self.workspace), \
             patch.object(converter, "_run_worker", side_effect=worker):
            self.assertEqual(converter.main(["extract", self.source.name]), 0, stderr.getvalue())
            stdout.flush()
            self.assertEqual(stdout.buffer.getvalue(), b"# \xe6\x9d\xb1\n")

    def test_convert_cli_reports_unicode_destination_in_utf8(self):
        source = self.workspace / "\u6771.txt"
        source.touch()
        destination = source.with_suffix(".md")
        with io.TextIOWrapper(io.BytesIO(), encoding="cp1252") as stdout, \
             patch("sys.stdout", stdout), patch("sys.stderr", io.StringIO()) as stderr, \
             patch.object(Path, "cwd", return_value=self.workspace), \
             patch.object(converter, "_run_worker", side_effect=self.fake_worker):
            self.assertEqual(converter.main(["convert", source.name]), 0, stderr.getvalue())
            stdout.flush()
            self.assertEqual(stdout.buffer.getvalue().decode("utf-8").splitlines(), [str(destination)])
        self.assertEqual(destination.read_text(encoding="utf-8"), "# Converted\n")

    def test_batch_cli_reports_unicode_paths_in_utf8(self):
        source = self.workspace / "input"
        source.mkdir()
        (source / "\u6771.txt").touch()

        def worker(path, target, timeout):
            if path.name == "\u897f.txt":
                raise converter.ConversionError("bad document")
            self.fake_worker(path, target, timeout)

        for output, status, failures in (
            ("result", 0, []),
            ("mixed", 1, [{"source": "\u897f.txt", "error": "bad document"}]),
        ):
            with self.subTest(status=status):
                if failures:
                    (source / "\u897f.txt").touch()
                with io.TextIOWrapper(io.BytesIO(), encoding="cp1252") as stdout, \
                     patch("sys.stdout", stdout), patch("sys.stderr", io.StringIO()) as stderr, \
                     patch.object(Path, "cwd", return_value=self.workspace), \
                     patch.object(converter, "_run_worker", side_effect=worker):
                    self.assertEqual(converter.main(["batch", "input", "--output-dir", output]),
                                     status, stderr.getvalue())
                    stdout.flush()
                    reply = stdout.buffer.getvalue().decode("utf-8")
                    self.assertTrue(reply, stderr.getvalue())
                    self.assertEqual(json.loads(reply), {
                        "converted": [f"{output}/\u6771.md"], "skipped": [], "failed": failures,
                    })
                self.assertEqual((self.workspace / output / "\u6771.md").read_text(encoding="utf-8"),
                                 "# Converted\n")

    def test_convert_and_cleanup(self):
        with patch.object(converter, "_run_worker", side_effect=self.fake_worker):
            result = converter.convert(self.workspace, self.source.name, "docs/result.md")
        self.assertEqual(result.read_text(encoding="utf-8"), "# Converted\n")
        self.assertEqual(list(result.parent.iterdir()), [result])

    def test_existing_destination_preserved(self):
        target = self.workspace / "manual.md"
        target.write_text("original", encoding="utf-8")
        with patch.object(converter, "_run_worker") as worker:
            with self.assertRaisesRegex(converter.ConversionError, "already exists"):
                converter.convert(self.workspace, self.source.name)
        worker.assert_not_called()
        self.assertEqual(target.read_text(encoding="utf-8"), "original")

    def test_concurrent_destination_creation_preserved(self):
        target = self.workspace / "manual.md"
        def race(source, temporary, timeout):
            self.fake_worker(source, temporary, timeout)
            target.write_text("keep", encoding="utf-8")
        with patch.object(converter, "_run_worker", side_effect=race):
            with self.assertRaisesRegex(converter.ConversionError, "already exists"):
                converter.convert(self.workspace, self.source.name)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_source_escape_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            external = Path(tmp) / "outside.pdf"
            external.touch()
            with self.assertRaisesRegex(converter.ConversionError, "workspace"):
                converter.extract(self.workspace, str(external))
            link = self.workspace / "link.pdf"
            try:
                link.symlink_to(external)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks unsupported")
            with self.assertRaisesRegex(converter.ConversionError, "workspace"):
                converter.extract(self.workspace, link.name)

    def test_destination_escape_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(converter.ConversionError, "workspace"):
                converter.convert(self.workspace, self.source.name, str(Path(tmp) / "out.md"))
            link = self.workspace / "link"
            try:
                link.symlink_to(tmp, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks unsupported")
            with self.assertRaisesRegex(converter.ConversionError, "workspace"):
                converter.convert(self.workspace, self.source.name, "link/out.md")

    def test_relative_destination_escape_rejected(self):
        with self.assertRaisesRegex(converter.ConversionError, "workspace"):
            converter.destination_path(self.workspace, "../leak.md")

    def test_remote_and_unsupported_sources_rejected(self):
        for name in ("https://example.invalid/test.pdf", "file:///tmp/test.pdf", "//server/file.pdf",
                     r"\\server\share\a.pdf", "x://example.com/test.pdf"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(converter.ConversionError, "Only local"):
                    converter.extract(self.workspace, name)
        other = self.workspace / "unsupported.exe"
        other.touch()
        with self.assertRaisesRegex(converter.ConversionError, "Unsupported"):
            converter.extract(self.workspace, other.name)

    def test_local_path_accepts_native_absolute_and_relative_paths(self):
        names = (str(self.source), self.source.name)
        if sys.platform == "win32":
            names += (r"C:\docs\a.pdf", "C:/docs/a.pdf", r".\a.pdf")
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(converter.local_path(name), Path(name))

    def test_size_limit(self):
        with patch.object(converter, "MAX_SOURCE_BYTES", 1), patch.object(converter, "_run_worker") as worker:
            with self.assertRaisesRegex(converter.ConversionError, "exceeds"):
                converter.extract(self.workspace, self.source.name)
        worker.assert_not_called()

    def test_failed_conversion_cleans_partial_result(self):
        with patch.object(converter, "_run_worker", side_effect=converter.ConversionError("failed")):
            with self.assertRaisesRegex(converter.ConversionError, "failed"):
                converter.convert(self.workspace, self.source.name)
        self.assertEqual(list(self.workspace.iterdir()), [self.source])

    def test_failed_convert_removes_created_directories(self):
        with patch.object(converter, "_run_worker", side_effect=converter.ConversionError("failed")):
            with self.assertRaisesRegex(converter.ConversionError, "failed"):
                converter.convert(self.workspace, self.source.name, "new/sub/out.md")
        self.assertFalse((self.workspace / "new").exists())

    def test_failed_convert_keeps_preexisting_directories(self):
        keep = self.workspace / "keep"
        keep.mkdir()
        with patch.object(converter, "_run_worker", side_effect=converter.ConversionError("failed")):
            with self.assertRaises(converter.ConversionError):
                converter.convert(self.workspace, self.source.name, "keep/sub/out.md")
        self.assertTrue(keep.is_dir())
        self.assertFalse((keep / "sub").exists())

    def test_failed_convert_keeps_directory_gaining_other_content(self):
        def worker(source, temporary, timeout):
            (self.workspace / "new/other.txt").write_text("keep", encoding="utf-8")
            raise converter.ConversionError("failed")

        with patch.object(converter, "_run_worker", side_effect=worker):
            with self.assertRaises(converter.ConversionError):
                converter.convert(self.workspace, self.source.name, "new/sub/out.md")
        self.assertEqual((self.workspace / "new/other.txt").read_text(encoding="utf-8"), "keep")
        self.assertFalse((self.workspace / "new/sub").exists())

    def test_publish_falls_back_without_hard_links(self):
        for error in (OSError(errno.EOPNOTSUPP, "unsupported"), PermissionError(errno.EPERM, "denied")):
            with self.subTest(error=error), \
                 patch.object(converter, "_run_worker", side_effect=self.fake_worker), \
                 patch.object(converter.os, "link", side_effect=error):
                result = converter.convert(self.workspace, self.source.name, "out/result.md")
                self.assertEqual(result.read_text(encoding="utf-8"), "# Converted\n")
                self.assertEqual(list(result.parent.iterdir()), [result])
                result.unlink()

    def test_publish_fallback_preserves_concurrent_destination(self):
        target = self.workspace / "manual.md"

        def link(source, destination):
            target.write_text("keep", encoding="utf-8")
            raise PermissionError(errno.EPERM, "denied")

        with patch.object(converter, "_run_worker", side_effect=self.fake_worker), \
             patch.object(converter.os, "link", side_effect=link):
            with self.assertRaisesRegex(converter.ConversionError, "already exists"):
                converter.convert(self.workspace, self.source.name)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def test_publish_fallback_removes_partial_file(self):
        def copy(source, destination):
            destination.write(b"partial")
            raise OSError("copy failed")

        with patch.object(converter, "_run_worker", side_effect=self.fake_worker), \
             patch.object(converter.os, "link", side_effect=OSError(errno.EOPNOTSUPP, "unsupported")), \
             patch("shutil.copyfileobj", side_effect=copy):
            with self.assertRaisesRegex(OSError, "copy failed"):
                converter.convert(self.workspace, self.source.name)
        self.assertFalse(self.source.with_suffix(".md").exists())

    def test_publish_does_not_fall_back_on_io_error(self):
        with patch.object(converter, "_run_worker", side_effect=self.fake_worker), \
             patch.object(converter.os, "link", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaisesRegex(OSError, "I/O error"):
                converter.convert(self.workspace, self.source.name)
        self.assertFalse(self.source.with_suffix(".md").exists())

    def test_worker_is_not_a_cli_subcommand(self):
        target = self.workspace / "result.md"
        with patch("sys.stderr", io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as raised:
                converter.main(["_worker", str(self.source), str(target)])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("invalid choice", stderr.getvalue())
        self.assertFalse(target.exists())

    def test_run_worker_executes_real_child_without_workspace_shadowing(self):
        with tempfile.TemporaryDirectory() as packages, tempfile.TemporaryDirectory() as out:
            package = Path(packages) / "markitdown"
            package.mkdir()
            (package / "__init__.py").write_text(
                "from types import SimpleNamespace\n"
                "StreamInfo = SimpleNamespace\n"
                "converters = SimpleNamespace(PdfConverter=object)\n"
                "class MarkItDown:\n"
                "    def __init__(self, enable_builtins, enable_plugins, archive_limits):\n"
                "        assert enable_builtins is enable_plugins is False\n"
                "    def register_converter(self, converter): pass\n"
                "    def convert_stream(self, stream, stream_info):\n"
                "        class Result:\n"
                "            text_content = '# child ' + stream_info.extension[1:]\n"
                "        return Result()\n",
                encoding="utf-8",
            )
            (package / "_archive.py").write_text(
                "from types import SimpleNamespace as ArchiveLimits\n", encoding="utf-8")
            (self.workspace / "markitdown.py").write_text(
                "raise SystemExit('workspace module must not be imported')\n", encoding="utf-8")
            result = Path(out) / "result.md"
            previous = Path.cwd()
            converter.os.chdir(self.workspace)
            self.addCleanup(converter.os.chdir, previous)
            with patch.dict(converter.os.environ, {"PYTHONPATH": packages}):
                converter._run_worker(self.source, result, 60)
            self.assertEqual(result.read_text(encoding="utf-8"), "# child pdf")

    def test_worker_timeout_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp) / "result.md"
            with patch.object(converter.subprocess, "run", side_effect=subprocess.TimeoutExpired("cmd", 1)):
                with self.assertRaisesRegex(converter.ConversionError, "timed out"):
                    converter._run_worker(self.source, result, 1)
            with patch.object(converter.subprocess, "run", return_value=subprocess.CompletedProcess([], 4, b"", b"bad document")):
                with self.assertRaisesRegex(converter.ConversionError, "bad document"):
                    converter._run_worker(self.source, result, 1)

    def test_empty_and_oversized_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp) / "result.md"
            for text, size, message in ((" \n", 100, "Empty"), ("too large", 1, "exceeds")):
                result.write_text(text, encoding="utf-8")
                with patch.object(converter, "MAX_OUTPUT_BYTES", size):
                    with patch.object(converter.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")):
                        with self.assertRaisesRegex(converter.ConversionError, message):
                            converter._run_worker(self.source, result, 1)

    def test_empty_output_ocr_hint_only_for_pdf(self):
        result = self.workspace / "result.md"
        result.touch()
        with patch.object(converter.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            with self.assertRaisesRegex(converter.ConversionError, r"^Empty Markdown\.$"):
                converter._run_worker(self.workspace / "empty.txt", result, 1)
            with self.assertRaisesRegex(converter.ConversionError, "OCR"):
                converter._run_worker(self.source, result, 1)

    def test_worker_disables_plugins(self):
        target = self.workspace / "result.md"

        with patch.object(converter.parity, "_convert_builtin", return_value="# x") as convert, \
                patch.object(converter, "_limit_worker_resources"):
            self.assertEqual(converter._worker(self.source, target), 0)
        self.assertEqual(convert.call_args.args[2], "PdfConverter")
        self.assertEqual(target.read_bytes(), b"# x")

    def test_worker_rejects_non_string_content(self):
        target = self.workspace / "result.md"
        with patch.object(converter.parity, "convert_local_stream", return_value=None), \
             patch.object(converter, "_limit_worker_resources"), \
             patch("sys.stderr", io.StringIO()) as stderr:
            self.assertEqual(converter._worker(self.source, target), 1)
            self.assertIn("returned no text content", stderr.getvalue())
        self.assertFalse(target.exists())

    def test_batch_success_and_independent_errors(self):
        folder = self.workspace / "input"
        folder.mkdir()
        (folder / "a.html").write_text("<h1>Hello</h1>", encoding="utf-8")
        (folder / "b.csv").write_text("a,b", encoding="utf-8")
        (folder / "skip.exe").touch()
        def worker(source, output, timeout):
            if source.name == "b.csv":
                raise converter.ConversionError("bad document")
            self.fake_worker(source, output, timeout)
        with patch.object(converter, "_run_worker", side_effect=worker):
            result = converter.batch(self.workspace, "input", "result")
        self.assertEqual(result["converted"], ["result/a.md"])
        self.assertEqual(result["failed"], [{"source": "b.csv", "error": "bad document"}])

    def test_batch_recursive_and_limit(self):
        nested = self.workspace / "input/nested"
        nested.mkdir(parents=True)
        (nested / "a.json").write_text('{"a":1}', encoding="utf-8")
        (nested / "b.csv").touch()
        def worker(source, output, timeout):
            if source.name == "b.csv":
                raise converter.ConversionError("bad document")
            self.fake_worker(source, output, timeout)
        with patch.object(converter, "_run_worker", side_effect=worker):
            self.assertEqual(converter.batch(self.workspace, "input", "result")["converted"], [])
            result = converter.batch(self.workspace, "input", "result", recursive=True)
        self.assertEqual(result["converted"], ["result/nested/a.md"])
        self.assertEqual(result["failed"], [{"source": "nested/b.csv", "error": "bad document"}])
        with patch.object(converter, "MAX_BATCH_FILES", 0):
            with self.assertRaisesRegex(converter.ConversionError, "limit"):
                converter.batch(self.workspace, "input", "result", recursive=True)
        with self.assertRaisesRegex(converter.ConversionError, "nested"):
            converter.batch(self.workspace, "input", "input/output")

    def batch_fixture(self):
        folder = self.workspace / "input"
        folder.mkdir()
        (folder / "a.txt").touch()
        output = self.workspace / "result"
        output.mkdir()
        return output / "a.md"

    def test_batch_skip_existing_reports_skipped(self):
        target = self.batch_fixture()
        with patch.object(converter, "_run_worker", side_effect=self.fake_worker):
            converter.batch(self.workspace, "input", "result")
        with patch.object(converter, "_run_worker") as worker:
            result = converter.batch(self.workspace, "input", "result", skip_existing=True)
        self.assertEqual(result, {"converted": [], "skipped": ["result/a.md"], "failed": []})
        worker.assert_not_called()
        self.assertEqual(target.read_text(encoding="utf-8"), "# Converted\n")

    def test_batch_without_skip_existing_still_fails_existing(self):
        target = self.batch_fixture()
        target.touch()
        result = converter.batch(self.workspace, "input", "result")
        self.assertIn("already exists", result["failed"][0]["error"])
        self.assertEqual(result["skipped"], [])

    def test_batch_skip_existing_directory_named_md(self):
        target = self.batch_fixture()
        target.mkdir()
        result = converter.batch(self.workspace, "input", "result", skip_existing=True)
        self.assertEqual(result, {"converted": [], "skipped": ["result/a.md"], "failed": []})

    def test_batch_skip_existing_dangling_symlink(self):
        target = self.batch_fixture()
        try:
            target.symlink_to(target.with_name("missing.md"))
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unsupported")
        result = converter.batch(self.workspace, "input", "result", skip_existing=True)
        self.assertEqual(result, {"converted": [], "skipped": ["result/a.md"], "failed": []})
        self.assertTrue(target.is_symlink())

    def test_batch_cli_skip_existing_exit_zero(self):
        target = self.batch_fixture()
        target.touch()
        with io.TextIOWrapper(io.BytesIO(), encoding="utf-8") as stdout, \
             patch("sys.stdout", stdout), patch.object(Path, "cwd", return_value=self.workspace):
            self.assertEqual(converter.main(["batch", "input", "--output-dir", "result",
                                             "--skip-existing"]), 0)
            stdout.flush()
            self.assertEqual(json.loads(stdout.buffer.getvalue())["skipped"], ["result/a.md"])

    def test_batch_collision_rejected_before_publication(self):
        folder = self.workspace / "input"
        folder.mkdir()
        (folder / "same.html").write_text("<h1>One</h1>", encoding="utf-8")
        (folder / "same.txt").write_text("Two", encoding="utf-8")
        with patch.object(converter, "_run_worker") as worker:
            with self.assertRaisesRegex(converter.ConversionError, "collision"):
                converter.batch(self.workspace, "input", "output")
        worker.assert_not_called()
        self.assertFalse((self.workspace / "output").exists())

    def test_batch_collision_suggests_keep_extension(self):
        folder = self.workspace / "input"
        folder.mkdir()
        (folder / "same.html").touch()
        (folder / "same.txt").touch()
        with self.assertRaisesRegex(converter.ConversionError, "--keep-extension"):
            converter.batch(self.workspace, "input", "output")

    def test_batch_keep_extension_avoids_collision(self):
        folder = self.workspace / "input"
        (folder / "sub").mkdir(parents=True)
        (folder / "same.html").touch()
        (folder / "same.txt").touch()
        (folder / "sub" / "deck.pptx").touch()
        with patch.object(converter, "_run_worker", side_effect=self.fake_worker):
            result = converter.batch(self.workspace, "input", "output",
                                     recursive=True, keep_extension=True)
        self.assertEqual(result["failed"], [])
        self.assertEqual(sorted(result["converted"]), [
            "output/same.html.md", "output/same.txt.md", "output/sub/deck.pptx.md"])

    def test_batch_keep_extension_still_rejects_case_collision(self):
        folder = self.workspace / "input"
        folder.mkdir()
        (folder / "a.txt").touch()
        (folder / "A.TXT").touch()
        if len(list(folder.iterdir())) < 2:
            self.skipTest("case-insensitive filesystem")
        with patch.object(converter, "_run_worker") as worker:
            with self.assertRaisesRegex(converter.ConversionError, "collision"):
                converter.batch(self.workspace, "input", "output", keep_extension=True)
        worker.assert_not_called()

    def test_include_comments_selects_comment_operation(self):
        calls = []
        def worker(source, target, timeout, operation="local"):
            calls.append(operation)
            self.fake_worker(source, target, timeout)
        with patch.object(converter, "_run_worker", side_effect=worker):
            converter.extract(self.workspace, self.source.name)
            converter.extract(self.workspace, self.source.name, include_comments=True)
            converter.convert(self.workspace, self.source.name, "with.md", include_comments=True)
            folder = self.workspace / "input"
            folder.mkdir()
            (folder / "a.docx").touch()
            converter.batch(self.workspace, "input", "output", include_comments=True)
        self.assertEqual(calls, ["local", "local-comments", "local-comments", "local-comments"])

    def test_include_comments_cli_flags(self):
        with patch.object(converter, "extract", return_value="# x") as extract, \
             patch.object(Path, "cwd", return_value=self.workspace), \
             patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            self.assertEqual(converter.main(["extract", "--include-comments", "a.docx"]), 0)
        self.assertTrue(extract.call_args.args[3])
        with patch.object(converter, "batch", return_value={"converted": [], "skipped": [], "failed": []}) as batch, \
             patch.object(Path, "cwd", return_value=self.workspace), \
             patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            self.assertEqual(converter.main(["batch", "in", "--output-dir", "out",
                                             "--keep-extension", "--include-comments"]), 0)
        self.assertTrue(batch.call_args.kwargs["keep_extension"])
        self.assertTrue(batch.call_args.kwargs["include_comments"])
        for argv in (["fetch", "--include-comments", "https://example.com"],
                     ["convert", "--keep-extension", "a.docx"]):
            with self.subTest(argv=argv), patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    converter.main(argv)
                self.assertEqual(raised.exception.code, 2)

    def test_worker_forwards_comment_operation(self):
        target = self.workspace / "result.md"
        with patch.object(converter.parity, "convert_local_stream", return_value="# x") as convert, \
                patch.object(converter, "_limit_worker_resources"):
            self.assertEqual(converter._worker(self.source, target, "local-comments"), 0)
        self.assertTrue(convert.call_args.kwargs["include_comments"])

    def test_timeout_validation(self):
        for invalid in ("0", "301", "non-number"):
            with self.assertRaises(argparse.ArgumentTypeError):
                converter._timeout(invalid)
        self.assertEqual(converter._timeout("30"), 30)


if __name__ == "__main__":
    unittest.main()
