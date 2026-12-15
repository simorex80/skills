"""Explicit converter selection and opt-in network operations."""

import http.client
import io
import ipaddress
import os
import re
import socket
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from urllib.parse import parse_qs, urljoin, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

MAX_SOURCE_BYTES = 25 * 1024 * 1024
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")
AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".mp4")
LOCAL_CONVERTERS = {
    ".pdf": "PdfConverter", ".docx": "DocxConverter", ".pptx": "PptxConverter",
    ".xlsx": "XlsxConverter", ".xls": "XlsConverter", ".msg": "OutlookMsgConverter",
    ".epub": "EpubConverter", ".ipynb": "IpynbConverter", ".csv": "CsvConverter",
    ".html": "HtmlConverter", ".htm": "HtmlConverter", ".rss": "RssConverter",
    ".atom": "RssConverter", ".xml": "PlainTextConverter", ".txt": "PlainTextConverter",
    ".json": "PlainTextConverter", ".md": "PlainTextConverter", ".tsv": "PlainTextConverter",
    **dict.fromkeys(IMAGE_EXTENSIONS, "ImageConverter"),
}
FORMATS = frozenset((*LOCAL_CONVERTERS, *AUDIO_EXTENSIONS, ".zip"))
PROVIDERS = ("transcribe", "describe", "ocr", "azure-document", "azure-content")
# Mammoth drops Word comments unless the style map routes comment references.
DOCX_COMMENTS_STYLE_MAP = "comment-reference => sup"


class InputError(ValueError):
    """Validation message safe to show without upstream response details."""


def _convert_builtin(stream, filename, converter, url=None, mimetype=None,
                     constructor=None, configure=None, **options):
    from markitdown import MarkItDown, StreamInfo, converters
    from markitdown._archive import ArchiveLimits

    engine = MarkItDown(enable_builtins=False, enable_plugins=False, archive_limits=ArchiveLimits(
        max_member_bytes=MAX_SOURCE_BYTES, max_total_bytes=MAX_SOURCE_BYTES,
        max_entries=1000, max_depth=4,
    ))
    if configure is not None:
        configure(engine)
    elif converter is not None:
        engine.register_converter(getattr(converters, converter)(**(constructor or {})))
    info = StreamInfo(filename=filename, extension=PurePosixPath(filename).suffix.lower(),
                      url=url, mimetype=mimetype)
    result = engine.convert_stream(stream, stream_info=info, **options).text_content
    if not isinstance(result, str):
        raise ValueError("MarkItDown returned no text content.")
    return result


def convert_local_stream(stream: BinaryIO, filename: str, include_comments: bool = False) -> str:
    return _local(stream, filename, [MAX_SOURCE_BYTES, 1000], 0, include_comments)


def _exiftool_path() -> str:
    executable = os.environ.get("EXIFTOOL_PATH")
    if not executable or not Path(executable).is_absolute():
        raise InputError("Set EXIFTOOL_PATH to an absolute path to a trusted ExifTool executable.")
    return executable


def _local(stream: BinaryIO, filename: str, budget: list[int], depth: int,
           include_comments: bool = False) -> str:
    extension = PurePosixPath(filename).suffix.lower()
    if extension in AUDIO_EXTENSIONS:
        from markitdown.converters._exiftool import exiftool_metadata

        data = exiftool_metadata(stream, exiftool_path=_exiftool_path()) or {}
        fields = ("Title", "Artist", "Author", "Band", "Album", "Genre", "Track", "DateTimeOriginal",
                  "CreateDate", "NumChannels", "SampleRate", "AvgBytesPerSec", "BitsPerSample")
        return "".join(f"{field}: {data[field]}\n" for field in fields if field in data)
    if extension != ".zip":
        converter = LOCAL_CONVERTERS.get(extension)
        if converter is None:
            raise ValueError(f"Unsupported source format: {extension}.")
        if converter == "ImageConverter":
            return _convert_builtin(stream, filename, converter, exiftool_path=_exiftool_path())
        if converter == "PlainTextConverter":
            return _convert_builtin(stream, filename, converter, mimetype="text/plain")
        if converter == "DocxConverter" and include_comments:
            return _convert_builtin(stream, filename, converter, style_map=DOCX_COMMENTS_STYLE_MAP)
        return _convert_builtin(stream, filename, converter)
    if depth >= 4:
        raise ValueError("Archive nesting exceeds four levels.")
    sections = []
    output_size = 0
    skipped = []
    with ZipFile(stream) as archive:
        for entry in archive.infolist():
            budget[1] -= 1
            if budget[1] < 0:
                raise ValueError("Archive exceeds 1000 entries.")
            name = entry.filename.replace("\\", "/")
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or ":" in name or (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Unsafe archive member.")
            if entry.is_dir():
                continue
            if path.suffix.lower() not in FORMATS or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                skipped.append(name)
                continue
            if entry.file_size > budget[0]:
                raise ValueError("Archive exceeds the limit on expanded bytes.")
            with archive.open(entry) as member:
                content = member.read(budget[0] + 1)
            budget[0] -= len(content)
            if budget[0] < 0:
                raise ValueError("Archive exceeds the limit on expanded bytes.")
            text = _local(io.BytesIO(content), path.name, budget, depth + 1, include_comments)
            if text.strip():
                section = f"## File: {name!r}\n\n{text}\n\n"
                output_size += len(section.encode("utf-8"))
                if output_size > MAX_OUTPUT_BYTES:
                    raise ValueError("Markdown exceeds output size limit.")
                sections.append(section)
    if not sections:
        raise ValueError("Archive contains no supported files with extractable content.")
    sections.extend(f"- Skipped unsupported member: {name!r}\n" for name in skipped)
    return "".join(sections)


def _https_url(value):
    if any(ord(char) <= 32 or ord(char) == 127 for char in value) or "\\" in value:
        raise InputError("Expected a public HTTPS URL without credentials.")
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.port not in (None, 443) or "%" in url.hostname):
        raise InputError("Expected a public HTTPS URL without credentials.")
    return url


def _public_address(host):
    addresses = [info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    for value in addresses:
        address = ipaddress.ip_address(value)
        if not address.is_global or address.is_multicast:
            raise InputError("URL resolves to a private or reserved address.")
    if not addresses:
        raise InputError("URL has no public address.")
    return addresses[0]


def _request(url, address):
    connection = http.client.HTTPSConnection(url.hostname, timeout=15)
    # Pin the socket to the validated address without changing TLS hostname verification.
    connection._create_connection = lambda endpoint, *args: socket.create_connection(
        (address, endpoint[1]), *args)
    try:
        target = url.path or "/"
        if url.query:
            target += "?" + url.query
        connection.request("GET", target, headers={
            "Accept": "text/markdown, text/html;q=0.9, */*;q=0.8",
            "User-Agent": "MarkItDown-Skill",
        })
        with connection.getresponse() as response:
            headers = {key.lower(): value for key, value in response.getheaders()}
            data = response.read(MAX_SOURCE_BYTES + 1) if response.status == 200 else b""
            return response.status, headers, data
    finally:
        connection.close()


def download(value: str, allowed_hosts: set[str] | None = None) -> tuple[bytes, str, str]:
    for _ in range(6):
        url = _https_url(value)
        if allowed_hosts is not None and url.hostname not in allowed_hosts:
            raise InputError("Redirect leaves the allowed hosts.")
        status, headers, data = _request(url, _public_address(url.hostname))
        if status in {301, 302, 303, 307, 308} and headers.get("location"):
            value = urljoin(value, headers["location"])
            continue
        if status != 200:
            raise InputError(f"URL returned HTTP {status}.")
        if len(data) > MAX_SOURCE_BYTES:
            raise InputError("Download exceeds the input size limit.")
        return data, value, headers.get("content-type", "").split(";", 1)[0].strip().lower()
    raise InputError("URL exceeds five redirects.")


def fetch(value: str) -> str:
    data, final_url, mime = download(value)
    url = urlsplit(final_url)
    filename = PurePosixPath(url.path).name
    stream = io.BytesIO(data)
    if mime in {"text/html", "application/xhtml+xml"}:
        converter = "HtmlConverter"
        if url.hostname == "wikipedia.org" or url.hostname.endswith(".wikipedia.org"):
            converter = "WikipediaConverter"
        elif url.hostname in {"bing.com", "www.bing.com"} and url.path == "/search":
            converter = "BingSerpConverter"
        return _convert_builtin(stream, "page.html", converter, url=final_url, mimetype=mime)
    if mime in {"application/rss+xml", "application/atom+xml"}:
        return _convert_builtin(stream, "feed.xml", "RssConverter", mimetype=mime)
    if mime in {"text/plain", "text/markdown"}:
        filename = "page.txt"
    elif mime in _DOWNLOAD_EXTENSIONS:
        filename = "download" + _DOWNLOAD_EXTENSIONS[mime]
    return convert_local_stream(stream, filename)


_DOWNLOAD_EXTENSIONS = {
    "application/pdf": ".pdf", "application/zip": ".zip", "application/epub+zip": ".epub",
    "application/json": ".json", "application/xml": ".xml", "text/xml": ".xml",
    "text/csv": ".csv", "text/tab-separated-values": ".tsv",
    "application/msoutlook": ".msg", "application/vnd.ms-outlook": ".msg",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "image/jpeg": ".jpg", "image/png": ".png", "audio/mpeg": ".mp3", "audio/wav": ".wav",
    "audio/mp4": ".m4a", "video/mp4": ".mp4",
}


def youtube(value: str) -> str:
    url = _https_url(value)
    parts = url.path.strip("/").split("/")
    if url.hostname in {"youtu.be", "www.youtu.be"} and len(parts) == 1:
        video = parts[0]
    elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        video = (parse_qs(url.query).get("v", [""])[0] if parts == ["watch"]
                 else parts[1] if len(parts) == 2 and parts[0] in {"shorts", "embed"} else "")
    else:
        video = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
        raise InputError("Expected a supported YouTube video URL.")
    canonical = f"https://www.youtube.com/watch?v={video}"
    data, _, mime = download(canonical, allowed_hosts={"www.youtube.com", "youtube.com", "m.youtube.com"})
    return _convert_builtin(io.BytesIO(data), "video.html", "YouTubeConverter",
                            url=canonical, mimetype=mime)


def _required_env(name):
    value = os.environ.get(name)
    if not value:
        raise InputError(f"Configure {name} before requesting this service.")
    return value


def cloud(provider: str, stream: BinaryIO, filename: str) -> str:
    if provider not in PROVIDERS:
        raise InputError("Unknown cloud provider.")
    extension = PurePosixPath(filename).suffix.lower()
    if provider == "transcribe":
        if extension not in AUDIO_EXTENSIONS:
            raise InputError("Transcription does not support this file format.")
        from markitdown.converters._transcribe_audio import transcribe_audio

        audio_format = {".wav": "wav", ".mp3": "mp3", ".mp4": "mp4", ".m4a": "mp4"}[extension]
        return transcribe_audio(stream, audio_format=audio_format,
                                language=os.getenv("MARKITDOWN_AUDIO_LANGUAGE", "en-US"))
    if provider in {"describe", "ocr"}:
        allowed = (*IMAGE_EXTENSIONS, ".pptx") if provider == "describe" else (".pdf", ".docx", ".pptx", ".xlsx")
        if extension not in allowed:
            raise InputError(f"{provider} does not support this file format.")
        from openai import OpenAI

        model = _required_env("MARKITDOWN_LLM_MODEL")
        key = _required_env("OPENAI_API_KEY")
        with OpenAI(api_key=key, base_url="https://api.openai.com/v1") as client:
            if provider == "describe":
                return _convert_builtin(stream, filename, LOCAL_CONVERTERS[extension],
                                        llm_client=client, llm_model=model)
            from markitdown_ocr import register_converters

            return _convert_builtin(stream, filename, None, configure=lambda engine:
                                    register_converters(engine, llm_client=client, llm_model=model))
    from azure.core.credentials import AzureKeyCredential
    from markitdown.converters import ContentUnderstandingFileType, DocumentIntelligenceFileType

    document = provider == "azure-document"
    file_type = DocumentIntelligenceFileType if document else ContentUnderstandingFileType
    aliases = {".jpg": "jpeg", ".tif": "tiff", ".htm": "html"}
    kind = aliases.get(extension, extension.lstrip("."))
    if kind not in {entry.value for entry in file_type}:
        raise InputError(f"{provider} does not support this file format.")
    prefix = "MARKITDOWN_AZURE_DOCUMENT" if document else "MARKITDOWN_AZURE_CONTENT"
    endpoint = _required_env(prefix + "_ENDPOINT")
    url = _https_url(endpoint)
    if (url.path not in {"", "/"} or url.query or url.fragment
            or not url.hostname.endswith((".cognitiveservices.azure.com", ".services.ai.azure.com"))):
        raise InputError(f"Configure {prefix}_ENDPOINT as an Azure resource HTTPS origin.")
    options = {"endpoint": endpoint, "credential": AzureKeyCredential(_required_env(prefix + "_KEY")),
               "file_types": [file_type(kind)]}
    if document:
        options["model_id"] = os.getenv(prefix + "_MODEL", "prebuilt-layout")
    elif analyzer := os.getenv(prefix + "_ANALYZER"):
        options["analyzer_id"] = analyzer
    converter = "DocumentIntelligenceConverter" if document else "ContentUnderstandingConverter"
    return _convert_builtin(stream, filename, converter, constructor=options)
