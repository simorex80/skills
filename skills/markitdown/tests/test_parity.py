import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import parity


def archive(entries):
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as output:
        for name, content in entries:
            output.writestr(name, content)
    stream.seek(0)
    return stream


class LocalParityTests(unittest.TestCase):
    def test_archive_converts_supported_entries_and_records_unsupported_files(self):
        stream = archive([("docs/hello.txt", b"hello"), ("program.exe", b"fixture")])
        with patch.object(parity, "_convert_builtin", return_value="hello") as convert:
            result = parity.convert_local_stream(stream, "sample.zip")
        self.assertIn("docs/hello.txt", result)
        self.assertIn("hello", result)
        self.assertIn("program.exe", result)
        self.assertEqual(convert.call_count, 1)

    def test_archive_rejects_escaping_member(self):
        with self.assertRaisesRegex(ValueError, "Unsafe archive member"):
            parity.convert_local_stream(archive([("../hello.txt", b"hello")]), "sample.zip")

    def test_nested_archive_shares_expansion_budget(self):
        inner = archive([("large.txt", b"x" * 4096)]).getvalue()
        with patch.object(parity, "MAX_SOURCE_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "expanded bytes"):
                parity.convert_local_stream(archive([("inner.zip", inner)]), "sample.zip")

    def test_archives_with_only_unsupported_entries_fail(self):
        with self.assertRaisesRegex(ValueError, "no supported files"):
            parity.convert_local_stream(archive([("a.exe", b"fixture")]), "sample.zip")

    def test_xls_uses_explicit_excel_converter(self):
        with patch.object(parity, "_convert_builtin", return_value="row") as convert:
            self.assertEqual(parity.convert_local_stream(io.BytesIO(b"fixture"), "BOOK.XLS"), "row")
        self.assertEqual(convert.call_args.args[2], "XlsConverter")

    def test_docx_comments_are_opt_in(self):
        with patch.object(parity, "_convert_builtin", return_value="doc") as convert:
            parity.convert_local_stream(io.BytesIO(b"fixture"), "notes.docx")
            self.assertNotIn("style_map", convert.call_args.kwargs)
            parity.convert_local_stream(io.BytesIO(b"fixture"), "notes.docx", include_comments=True)
            self.assertEqual(convert.call_args.kwargs["style_map"], parity.DOCX_COMMENTS_STYLE_MAP)
            parity.convert_local_stream(io.BytesIO(b"fixture"), "deck.pptx", include_comments=True)
            self.assertNotIn("style_map", convert.call_args.kwargs)

    def test_archive_forwards_docx_comment_option(self):
        stream = archive([("notes.docx", b"fixture")])
        with patch.object(parity, "_convert_builtin", return_value="doc") as convert:
            parity.convert_local_stream(stream, "sample.zip", include_comments=True)
        self.assertEqual(convert.call_args.kwargs["style_map"], parity.DOCX_COMMENTS_STYLE_MAP)

    def test_local_audio_only_reads_metadata(self):
        with patch.dict(sys.modules, {"markitdown.converters._exiftool": SimpleNamespace(
            exiftool_metadata=lambda stream, **kwargs: {"Title": "Fixture", "Ignored": "value"}
        )}), patch.object(parity, "_exiftool_path", return_value="trusted-exiftool"):
            self.assertEqual(parity.convert_local_stream(io.BytesIO(b"fixture"), "sound.wav"),
                             "Title: Fixture\n")


class NetworkParityTests(unittest.TestCase):
    def test_download_revalidates_redirect_and_does_not_connect_to_private_address(self):
        with patch.object(parity, "_public_address", side_effect=["8.8.8.8", ValueError("private")]) as dns:
            with patch.object(parity, "_request", return_value=(302, {"location": "https://private.example/"}, b"")) as request:
                with self.assertRaisesRegex(ValueError, "private"):
                    parity.download("https://public.example/")
        self.assertEqual(dns.call_count, 2)
        request.assert_called_once()

    def test_download_rejects_credentials_before_dns(self):
        with patch.object(parity, "_public_address") as dns:
            with self.assertRaisesRegex(ValueError, "public HTTPS"):
                parity.download("https://user:secret@public.example/")
        dns.assert_not_called()

    def test_fetch_converts_downloaded_text_with_explicit_filename(self):
        with patch.object(parity, "download", return_value=(b"hello", "https://public.example/path", "text/plain")):
            with patch.object(parity, "_convert_builtin", return_value="hello") as convert:
                self.assertEqual(parity.fetch("https://public.example/path"), "hello")
        self.assertEqual(convert.call_args.args[2], "PlainTextConverter")

    def test_cloud_rejects_mismatched_format_before_provider(self):
        with patch.object(parity, "_convert_builtin") as convert:
            with self.assertRaisesRegex(ValueError, "does not support"):
                parity.cloud("transcribe", io.BytesIO(b"fixture"), "report.pdf")
        convert.assert_not_called()

    def test_youtube_requires_youtube_video_url(self):
        with patch.object(parity, "download") as download:
            with self.assertRaisesRegex(ValueError, "YouTube video"):
                parity.youtube("https://example.com/watch?v=dQw4w9WgXcQ")
        download.assert_not_called()

    def test_public_dns_rejects_mixed_public_and_private_answers(self):
        answers = [(0, 0, 0, "", ("8.8.8.8", 443)), (0, 0, 0, "", ("127.0.0.1", 443))]
        with patch.object(parity.socket, "getaddrinfo", return_value=answers):
            with self.assertRaisesRegex(ValueError, "private"):
                parity._public_address("test.example")

    def test_transcription_uses_selected_operation_and_language(self):
        def transcribe(stream, audio_format, language):
            return f"{audio_format}/{language}: {stream.read().decode()}"

        with patch.dict(sys.modules, {"markitdown.converters._transcribe_audio": SimpleNamespace(
            transcribe_audio=transcribe,
        )}), patch.dict(parity.os.environ, {"MARKITDOWN_AUDIO_LANGUAGE": "it-IT"}):
            result = parity.cloud("transcribe", io.BytesIO(b"fixture"), "audio.m4a")
        self.assertEqual(result, "mp4/it-IT: fixture")
