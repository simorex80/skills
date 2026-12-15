"""Bounded MarkItDown extraction, local publication, and opt-in services.

The parent process checks paths and publishes completed files without replacing them.
The worker imports Microsoft's MarkItDown Python API in a timeout-controlled process.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import parity
from parity import FORMATS, MAX_OUTPUT_BYTES, MAX_SOURCE_BYTES

MAX_BATCH_FILES = 100
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 300
LOCAL_OPERATIONS = ("local", "local-comments")


class ConversionError(Exception):
    """Validation, conversion, or publication failed."""


def local_path(value: str) -> Path:
    scheme = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value)
    windows_drive = os.name == "nt" and scheme and scheme.end() == 2 and not value[2:].startswith("//")
    if not value or value.replace("\\", "/").startswith("//") or (scheme and not windows_drive):
        raise ConversionError("Only local filesystem paths are supported.")
    return Path(value)


def source_path(workspace: Path, value: str, local_format: bool = True) -> Path:
    try:
        path = (workspace / local_path(value)).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ConversionError(f"Cannot resolve source: {exc}") from exc
    if not path.is_relative_to(workspace) or not path.is_file():
        raise ConversionError("Source must be a regular file inside the workspace.")
    if local_format and path.suffix.lower() not in FORMATS:
        raise ConversionError(f"Unsupported source format: {path.suffix}.")
    size = path.stat().st_size
    if size > MAX_SOURCE_BYTES:
        raise ConversionError(f"Source exceeds {MAX_SOURCE_BYTES} byte limit.")
    return path


def destination_path(workspace: Path, value: str) -> Path:
    proposed = workspace / local_path(value)
    if proposed.suffix.lower() != ".md":
        raise ConversionError("Destination must end with .md.")
    parent = proposed.parent.resolve(strict=True) if proposed.parent.exists() else proposed.parent.resolve()
    if not parent.is_relative_to(workspace):
        raise ConversionError("Destination must be inside the workspace.")
    return parent / proposed.name


# The worker is not a CLI subcommand: only _run_worker starts it, after the parent
# has validated the source path. Loading by path keeps __main__ from running.
WORKER_BOOTSTRAP = (
    "import runpy, sys; "
    "module = runpy.run_path(sys.argv[1], run_name='markitdown_skill_worker'); "
    "sys.exit(module['_worker'](sys.argv[2], module['Path'](sys.argv[3]), *sys.argv[4:]))"
)


def _run_worker(source: Path | str, temporary: Path, timeout: int,
                operation: str = "local", provider: str = "") -> None:
    script = Path(__file__).resolve()
    command = [sys.executable, "-c", WORKER_BOOTSTRAP, str(script),
               str(source), str(temporary.resolve()), operation, provider]
    try:
        # -c puts the working directory on sys.path; use this script's directory
        # so files in the user's workspace cannot shadow the markitdown package.
        result = subprocess.run(command, cwd=script.parent, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ConversionError(f"Conversion timed out after {timeout} seconds.") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace")[:500].strip()
        raise ConversionError(f"MarkItDown failed (exit {result.returncode}): {detail}")
    if not temporary.is_file():
        raise ConversionError("MarkItDown did not produce Markdown.")
    if temporary.stat().st_size > MAX_OUTPUT_BYTES:
        raise ConversionError(f"Markdown exceeds {MAX_OUTPUT_BYTES} byte limit.")
    if not temporary.read_text(encoding="utf-8").strip():
        hint = (" (the source may require OCR)"
                if operation in LOCAL_OPERATIONS and Path(source).suffix.lower() == ".pdf" else "")
        raise ConversionError(f"Empty Markdown{hint}.")


def _limit_worker_resources() -> None:
    """Bound worker CPU time, virtual memory, and file size on Linux.

    These limits do not implement filesystem, network or syscall isolation.
    The parent still enforces a shorter wall-clock timeout.
    """
    if not sys.platform.startswith("linux"):
        return
    import resource

    memory_limit = 4 * 1024 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (MAX_TIMEOUT + 5, MAX_TIMEOUT + 10))


def _worker(source: Path | str, temporary: Path, operation: str = "local",
            provider: str = "") -> int:
    """Dispatch a validated operation in the timeout-controlled subprocess."""
    try:
        _limit_worker_resources()
        if operation in {"local", "local-comments", "cloud"}:
            path = Path(source)
            with path.open("rb") as stream:
                markdown = (parity.cloud(provider, stream, path.name) if operation == "cloud"
                            else parity.convert_local_stream(
                                stream, path.name, include_comments=operation == "local-comments"))
        elif operation == "fetch":
            markdown = parity.fetch(str(source))
        elif operation == "youtube":
            markdown = parity.youtube(str(source))
        else:
            raise ConversionError("Unknown conversion operation.")
        if not isinstance(markdown, str):
            raise ConversionError("MarkItDown returned no text content.")
        content = markdown.encode("utf-8")
        if len(content) > MAX_OUTPUT_BYTES:
            raise ConversionError("Markdown exceeds output size limit.")
        temporary.write_bytes(content)
        return 0
    except Exception as exc:
        detail = f": {exc}" if operation in LOCAL_OPERATIONS or isinstance(exc, parity.InputError) else ""
        print(f"{type(exc).__name__}{detail}", file=sys.stderr)
        return 1


def _local_operation(include_comments: bool) -> tuple[str, ...]:
    return ("local-comments",) if include_comments else ()


def extract(workspace: Path, source_value: str, timeout: int = DEFAULT_TIMEOUT,
            include_comments: bool = False) -> str:
    source = source_path(workspace, source_value)
    with TemporaryDirectory(prefix="markitdown-") as directory:
        temporary = Path(directory) / "result.md"
        _run_worker(source, temporary, timeout, *_local_operation(include_comments))
        return temporary.read_text(encoding="utf-8")


def extract_opt_in(workspace: Path, operation: str, value: str, timeout: int, provider: str) -> str:
    source = source_path(workspace, value, local_format=False) if operation == "cloud" else value
    with TemporaryDirectory(prefix="markitdown-") as directory:
        temporary = Path(directory) / "result.md"
        _run_worker(source, temporary, timeout, operation, provider)
        return temporary.read_text(encoding="utf-8")


def _remove_empty_parents(created: list[Path]) -> None:
    for path in reversed(created):
        try:
            path.rmdir()
        except OSError:
            break


def _create_parents(directory: Path) -> list[Path]:
    missing = []
    while not directory.exists():
        missing.append(directory)
        directory = directory.parent
    created = []
    try:
        for path in reversed(missing):
            try:
                path.mkdir()
            except FileExistsError:
                if not path.is_dir():
                    raise
            else:
                created.append(path)
    except BaseException:
        _remove_empty_parents(created)
        raise
    return created


def _publish(temporary: Path, destination: Path) -> None:
    try:
        os.link(temporary, destination)
        return
    except FileExistsError as exc:
        raise ConversionError(f"Destination already exists: {destination}.") from exc
    except OSError as exc:
        if not isinstance(exc, PermissionError) and exc.errno not in (
            errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP
        ) and getattr(exc, "winerror", None) not in (1, 50):
            raise

    with temporary.open("rb") as source:
        try:
            output = destination.open("xb")
        except FileExistsError as exc:
            raise ConversionError(f"Destination already exists: {destination}.") from exc
        identity = None
        try:
            with output:
                identity = os.fstat(output.fileno())
                shutil.copyfileobj(source, output)
        except BaseException:
            try:
                if identity is not None and os.path.samestat(identity, destination.lstat()):
                    destination.unlink()
            except FileNotFoundError:
                pass
            raise


def convert(workspace: Path, source_value: str, destination_value: str | None = None,
            timeout: int = DEFAULT_TIMEOUT, include_comments: bool = False) -> Path:
    source = source_path(workspace, source_value)
    destination = destination_path(workspace, destination_value or str(source.with_suffix(".md")))
    if os.path.lexists(destination):
        raise ConversionError(f"Destination already exists: {destination}.")
    created = _create_parents(destination.parent)
    try:
        destination = destination_path(workspace, str(destination))
        with TemporaryDirectory(prefix=".markitdown-", dir=destination.parent) as directory:
            temporary = Path(directory) / "result.md"
            _run_worker(source, temporary, timeout, *_local_operation(include_comments))
            _publish(temporary, destination)
    except BaseException:
        _remove_empty_parents(created)
        raise
    return destination


def batch(workspace: Path, input_dir: str, output_dir: str, recursive: bool = False,
          timeout: int = DEFAULT_TIMEOUT, skip_existing: bool = False,
          keep_extension: bool = False, include_comments: bool = False) -> dict:
    directory = (workspace / local_path(input_dir)).resolve(strict=True)
    if not directory.is_relative_to(workspace) or not directory.is_dir():
        raise ConversionError("Input directory must be inside the workspace.")
    target_root = (workspace / local_path(output_dir)).resolve()
    if not target_root.is_relative_to(workspace) or target_root == directory:
        raise ConversionError("Output directory must be inside the workspace and differ from input.")
    if target_root.is_relative_to(directory):
        raise ConversionError("Output directory cannot be nested inside input directory.")
    candidates = sorted(directory.rglob("*") if recursive else directory.iterdir())
    sources = [p for p in candidates if p.is_file() and p.suffix.lower() in FORMATS - {".md"}]
    # Two distinct formats can map to the same Markdown destination.
    # Reject the whole batch before publishing any output.
    def markdown_name(relative: Path) -> Path:
        return relative.with_name(relative.name + ".md") if keep_extension else relative.with_suffix(".md")

    destinations: dict[str, Path] = {}
    for entry in sources:
        target = str(markdown_name(entry.relative_to(directory))).casefold()
        if target in destinations:
            other = destinations[target]
            hint = "" if keep_extension else " Use --keep-extension to write <name>.<ext>.md."
            raise ConversionError(
                f"Batch destination collision: {other.relative_to(directory)} and "
                f"{entry.relative_to(directory)}.{hint}"
            )
        destinations[target] = entry
    if len(sources) > MAX_BATCH_FILES:
        raise ConversionError(f"Batch exceeds {MAX_BATCH_FILES} file limit.")
    summary: dict = {"converted": [], "skipped": [], "failed": []}
    for entry in sources:
        relative = entry.relative_to(directory)
        destination = target_root / markdown_name(relative)
        try:
            if skip_existing and os.path.lexists(destination_path(workspace, str(destination))):
                summary["skipped"].append(destination.relative_to(workspace).as_posix())
                continue
            path = convert(workspace, str(entry), str(destination), timeout, include_comments)
            summary["converted"].append(path.relative_to(workspace).as_posix())
        except (ConversionError, OSError, ValueError) as exc:
            summary["failed"].append({"source": relative.as_posix(), "error": str(exc)})
    return summary


def _timeout(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Timeout must be an integer.") from exc
    if not 1 <= number <= MAX_TIMEOUT:
        raise argparse.ArgumentTypeError(f"Timeout must be between 1 and {MAX_TIMEOUT} seconds.")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name in ("extract", "convert", "batch", "fetch", "youtube", "cloud"):
        command = subcommands.add_parser(name)
        command.add_argument("--timeout", type=_timeout, default=DEFAULT_TIMEOUT)
        if name == "batch":
            command.add_argument("directory")
            command.add_argument("--output-dir", required=True)
            command.add_argument("--recursive", action="store_true")
            command.add_argument("--skip-existing", action="store_true",
                                 help="Report existing destinations as skipped instead of failed.")
            command.add_argument("--keep-extension", action="store_true",
                                 help="Write <name>.<ext>.md so same-named sources do not collide.")
        else:
            if name == "cloud":
                command.add_argument("provider", choices=parity.PROVIDERS)
            command.add_argument("source")
            if name == "convert":
                command.add_argument("--output")
        if name in ("extract", "convert", "batch"):
            command.add_argument("--include-comments", action="store_true",
                                 help="Keep Word (.docx) comments as footnote-style notes.")
    args = parser.parse_args(argv)
    try:
        workspace = Path.cwd().resolve()
        if args.command == "extract":
            markdown = extract(workspace, args.source, args.timeout, args.include_comments)
            sys.stdout.buffer.write(markdown.encode("utf-8"))
        elif args.command == "convert":
            destination = convert(workspace, args.source, args.output, args.timeout,
                                  args.include_comments)
            sys.stdout.buffer.write(f"{destination}{os.linesep}".encode("utf-8"))
        elif args.command == "batch":
            result = batch(workspace, args.directory, args.output_dir,
                           recursive=args.recursive, timeout=args.timeout,
                           skip_existing=args.skip_existing, keep_extension=args.keep_extension,
                           include_comments=args.include_comments)
            summary = json.dumps(result, ensure_ascii=False)
            sys.stdout.buffer.write(f"{summary}{os.linesep}".encode("utf-8"))
            return 1 if result["failed"] else 0
        else:
            markdown = extract_opt_in(workspace, args.command, args.source, args.timeout,
                                      getattr(args, "provider", ""))
            sys.stdout.buffer.write(markdown.encode("utf-8"))
    except (ConversionError, OSError, RuntimeError, ValueError) as exc:
        print(f"markitdown skill: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
