"""Working-tree storage for LLM Wiki. No Git or network operations."""

import ntpath
import os
import stat
import tempfile
from pathlib import Path, PureWindowsPath

import wiki

_is_reserved = getattr(ntpath, "isreserved", None)


def _metadata(path: Path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _redirect(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


class LocalWiki:
    def __init__(self, root: Path):
        self.root = Path(os.path.abspath(root))

    def _path(self, name: str | None = None) -> Path:
        path = self.root
        if name is not None:
            wiki.wiki_path(name)
            for part in name.split("/"):
                if (part.endswith((" ", ".")) or (
                        _is_reserved(part) if _is_reserved else PureWindowsPath(part).is_reserved())
                        or any(c in '<>:"|?*' for c in part)):
                    raise wiki.WikiError(f"Unsafe local filename: {name!r}")
            path = path.joinpath(*name.split("/"))
        for parent in reversed(path.parents):
            info = _metadata(parent)
            if info and (_redirect(info) or not stat.S_ISDIR(info.st_mode)):
                raise wiki.WikiError(f"Not a regular directory or redirected path: {parent}")
        info = _metadata(path)
        if info and (_redirect(info) or not (
            stat.S_ISDIR(info.st_mode) if name is None else stat.S_ISREG(info.st_mode)
        )):
            raise wiki.WikiError(f"Not a regular wiki path or redirected path: {path}")
        return path

    def _entries(self) -> dict[str, str | None]:
        root = self._path()
        entries: dict[str, str | None] = {}
        if not root.exists():
            return entries
        pending = [root]
        while pending:
            for child in pending.pop().iterdir():
                name = child.relative_to(root).as_posix()
                info = child.lstat()
                entries[name] = None
                if not _redirect(info):
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(child)
                    elif stat.S_ISREG(info.st_mode):
                        entries[name] = name
        return entries

    def list_files(self) -> list[str]:
        return sorted(path for path, identifier in self._entries().items() if identifier is not None)

    def read(self, path: str) -> str:
        return self._path(path).read_bytes().decode("utf-8")

    def lint(self) -> dict:
        files = set(self.list_files())
        issues, unchecked = wiki._inspect(files, self.read)
        result = {"files_checked": len(wiki._wiki_pages(files)), "issues": issues,
                  "semantic_review_required": True}
        if unchecked:
            result["unchecked_anchors"] = unchecked
        return result

    def init(self) -> dict:
        entries = self._entries()
        if all(entries.get(path) is not None for path in wiki.DEFAULT_FILES):
            if not wiki.matches_default("memory.yaml", self.read("memory.yaml")):
                raise wiki.WikiError("Existing memory.yaml differs from the supported V1 schema.")
            return {"status": "already_initialized", "written": [], "deleted": []}
        if any(self._key(name.split("/")[0]) in {
            self._key(path.split("/")[0]) for path in wiki.DEFAULT_FILES
        } for name in entries):
            raise wiki.WikiError("Partial memory exists; refusing to overwrite it.")
        return self._write(dict(wiki.DEFAULT_FILES), [], status="initialized")

    @staticmethod
    def _key(name: str) -> str:
        # macOS volumes can also be case-insensitive; resolve existing aliases below.
        return os.path.normcase(name)

    def apply(self, plan: object) -> dict:
        entries = self._entries()
        wiki.validate_plan(plan, set(entries))
        upsert = plan.get("upsert", {})
        delete = plan.get("delete", [])
        existing_keys = {self._key(path): path for path in entries}
        file_keys = {self._key(path) for path in [*upsert, *delete]}
        seen = {}
        for name in [*upsert, *delete]:
            path = self._path(name)
            for parent in [path, *path.parents]:
                if parent == self.root:
                    break
                relative = parent.relative_to(self.root).as_posix()
                key = self._key(relative)
                if (parent != path and key in file_keys
                        or key in seen and seen[key] != relative):
                    raise wiki.WikiError(f"Conflicting local path: {name!r}")
                seen[key] = relative
                existing = existing_keys.get(key)
                if name.startswith("raw/") and parent == path and path.exists():
                    raise wiki.WikiError(f"Raw source is immutable: {name}")
                if (existing is not None and existing != relative
                        or existing is None and parent.exists()):
                    raise wiki.WikiError(f"Local path aliases an existing entry: {name!r}")
        for name in delete:
            if entries.get(name) is None:
                raise wiki.WikiError(f"Cannot delete a missing or nonregular file: {name!r}")
        wiki.validate_update(entries, self.read, plan)
        return self._write(upsert, delete, status="applied")

    def _write(self, upsert: dict[str, str], delete: list[str], *, status: str) -> dict:
        for name in [*upsert, *delete]:
            self._path(name)
        written, deleted = [], []
        try:
            for name, content in sorted(upsert.items()):
                path = self._path(name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path = self._path(name)
                data = content.encode("utf-8")
                if status == "initialized" or name.startswith("raw/"):
                    with path.open("xb") as handle:
                        written.append(name)
                        handle.write(data)
                else:
                    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                        temporary = Path(handle.name)
                        try:
                            handle.write(data)
                            handle.close()
                            os.replace(temporary, self._path(name))
                        finally:
                            handle.close()
                            temporary.unlink(missing_ok=True)
                    written.append(name)
            for name in sorted(delete):
                self._path(name).unlink()
                deleted.append(name)
        except (OSError, wiki.WikiError) as exc:
            raise wiki.WikiError(
                f"Local write failed: {exc}; check written paths {written!r} and deleted paths {deleted!r}."
            ) from exc
        return {"status": status, "written": written, "deleted": deleted}
