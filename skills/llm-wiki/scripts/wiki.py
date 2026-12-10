"""Command-line entry point for local and GitHub LLM Wiki backends."""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

import wiki_model as model
from wiki_model import WikiError


# Cumulative limits for one command invocation; they bound lint and pre-commit validation.
MAX_REQUESTS = 1_000
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
MAX_RUN_SECONDS = 600


COMMIT_QUERY = """
mutation CommitWiki($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) {
    commit { oid url }
  }
}
"""


def parse_host(value: str) -> str:
    host = value.lower()
    labels = host.split(".")
    if len(host) > 253 or len(labels) < 2 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in labels
    ):
        raise argparse.ArgumentTypeError("Use a GitHub hostname without a scheme or port.")
    return host


def parse_repo(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", value):
        raise argparse.ArgumentTypeError("Use OWNER/REPO.")
    if value.split("/")[1] in {".", ".."}:
        raise argparse.ArgumentTypeError("Use a valid repository name.")
    return value


def parse_sha(value: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{40}", value):
        raise argparse.ArgumentTypeError("Use a full 40-character commit SHA.")
    return value.lower()


class _Budget:
    """Requests, response bytes and wall-clock time spent by one command."""

    def __init__(self) -> None:
        self.requests = 0
        self.response_bytes = 0
        self.deadline = time.monotonic() + MAX_RUN_SECONDS

    def before_request(self) -> None:
        if self.requests >= MAX_REQUESTS:
            raise WikiError(f"GitHub request budget exhausted ({MAX_REQUESTS} requests); "
                            "the operation is incomplete and no further request was sent.")
        if time.monotonic() >= self.deadline:
            raise WikiError(f"Time budget exhausted ({MAX_RUN_SECONDS} seconds); "
                            "the operation is incomplete and no further request was sent.")
        self.requests += 1

    def timeout(self) -> float:
        return max(0.001, min(60.0, self.deadline - time.monotonic()))
    def after_response(self, size: int) -> None:
        self.response_bytes += size
        if self.response_bytes > MAX_RESPONSE_BYTES:
            raise WikiError(f"Response budget exhausted ({MAX_RESPONSE_BYTES} bytes); "
                            "the operation is incomplete and no further request was sent.")


_budget = _Budget()


def reset_budget() -> None:
    global _budget
    _budget = _Budget()


def gh_api(host: str, args: list[str], payload: dict | None = None) -> str:
    command = ["gh", "api", "--hostname", host, *args]
    _budget.before_request()
    try:
        result = subprocess.run(
            command,
            input=None if payload is None else json.dumps(payload).encode("utf-8"),
            stdin=subprocess.DEVNULL if payload is None else None,
            capture_output=True,
            timeout=_budget.timeout(),
            check=False,
        )
    except FileNotFoundError as exc:
        raise WikiError("Install GitHub CLI (gh) in this environment.") from exc
    except subprocess.TimeoutExpired as exc:
        raise WikiError("GitHub request timed out. Verify the branch before retrying a write.") from exc
    if result.returncode:
        diagnostic = result.stderr.decode("utf-8", errors="replace").strip()
        raise WikiError(diagnostic or f"gh exited with status {result.returncode}.")
    _budget.after_response(len(result.stdout))
    return result.stdout.decode("utf-8")


def snapshot(host: str, repo: str, branch: str) -> str:
    if not branch or branch.startswith("refs/") or branch == "HEAD":
        raise WikiError("Use the existing branch name without the refs/heads/ prefix.")
    endpoint = f"repos/{repo}/git/ref/heads/{quote(branch, safe='/')}"
    return parse_sha(gh_api(host, [endpoint, "--jq", ".object.sha"]).strip())


def read_file(host: str, repo: str, sha: str, path: str) -> str:
    parts = model.wiki_path(path).split("/")
    endpoint = f"repos/{repo}/git"
    commit_object = json.loads(gh_api(host, [f"{endpoint}/commits/{sha}"]))
    object_sha = parse_sha(commit_object["tree"]["sha"])
    for index, part in enumerate(parts):
        tree = json.loads(gh_api(host, [f"{endpoint}/trees/{object_sha}"]))
        entry = next((item for item in tree["tree"] if item["path"] == part), None)
        if entry is None:
            if tree.get("truncated"):
                raise WikiError(f"Cannot verify {path!r} because GitHub truncated the tree.")
            raise WikiError(f"File not found: {path!r}.")
        if index == len(parts) - 1:
            if entry["type"] != "blob" or entry["mode"] not in {"100644", "100755"}:
                raise WikiError(f"Not a regular file: {path!r}.")
        elif entry["type"] != "tree" or entry["mode"] != "040000":
            raise WikiError(f"Path does not traverse only directories: {path!r}.")
        object_sha = parse_sha(entry["sha"])
    return gh_api(host, [f"{endpoint}/blobs/{object_sha}", "-H", "Accept: application/vnd.github.raw+json"])


def read_blob(host: str, repo: str, oid: str) -> str:
    return gh_api(host, [f"repos/{repo}/git/blobs/{parse_sha(oid)}",
                         "-H", "Accept: application/vnd.github.raw+json"])


def _snapshot_reader(host: str, repo: str, entries: dict[str, str | None]) -> Callable[[str], str]:
    """Read snapshot files by blob OID: one request per distinct blob, cached."""
    cache: dict[str, str | UnicodeDecodeError] = {}

    def page(path: str) -> str:
        model.wiki_path(path)
        oid = entries[path]
        if oid is None:
            raise WikiError("Cannot read a non-regular file.")
        if oid not in cache:
            try:
                cache[oid] = read_blob(host, repo, oid)
            except UnicodeDecodeError as exc:
                cache[oid] = exc
        content = cache[oid]
        if isinstance(content, UnicodeDecodeError):
            raise content
        return content

    return page


def _snapshot_entries(host: str, repo: str, sha: str) -> dict[str, str | None]:
    """Get a complete recursive tree anchored at the supplied commit."""
    endpoint = f"repos/{repo}/git"
    commit_obj = json.loads(gh_api(host, [f"{endpoint}/commits/{sha}"]))
    tree_sha = parse_sha(commit_obj["tree"]["sha"])
    tree = json.loads(gh_api(host, [f"{endpoint}/trees/{tree_sha}?recursive=1"]))
    if tree.get("truncated"):
        raise WikiError("Repository tree is truncated: cannot safely inspect the memory.")
    return {
        item["path"]: (parse_sha(item["sha"]) if item.get("type") == "blob"
                       and item.get("mode") in {"100644", "100755"} else None)
        for item in tree["tree"]
    }


def list_files(host: str, repo: str, sha: str) -> list[str]:
    return sorted(path for path, oid in _snapshot_entries(host, repo, sha).items() if oid)


def init_memory(host: str, repo: str, branch: str) -> dict:
    sha = snapshot(host, repo, branch)
    existing = set(list_files(host, repo, sha))
    if set(model.DEFAULT_FILES).issubset(existing):
        # Presence alone is insufficient: refuse a corrupted or incompatible manifest.
        manifest = read_file(host, repo, sha, "memory.yaml")
        if not model.matches_default("memory.yaml", manifest):
            raise WikiError("Existing memory.yaml differs from the supported V1 schema. "
                            "Run Lint and align the repository through a reviewed change.")
        return {"status": "already_initialized", "sha": sha}
    if existing.intersection(model.DEFAULT_FILES) or any(
        name.startswith(("wiki/", "raw/")) for name in existing
    ):
        raise WikiError("Partial memory exists; refusing to overwrite it.")
    plan = {"upsert": dict(model.DEFAULT_FILES)}
    return {"status": "initialized", **commit(host, repo, branch, sha, "Initialize LLM Wiki", plan, bootstrap=True)}


def lint_memory(host: str, repo: str, sha: str) -> dict:
    entries = _snapshot_entries(host, repo, sha)
    files = {path for path, oid in entries.items() if oid}
    return {"sha": sha, **model.lint_report(files, _snapshot_reader(host, repo, entries))}


def file_changes(plan: object, *, bootstrap: bool = False) -> dict[str, list[dict[str, str]]]:
    if not isinstance(plan, dict) or set(plan) - {"upsert", "delete"}:
        raise WikiError("Provide a JSON object containing upsert and/or delete.")
    upsert = plan.get("upsert", {})
    delete = plan.get("delete", [])
    if not isinstance(upsert, dict) or not isinstance(delete, list):
        raise WikiError("Use an object for upsert and an array for delete.")
    if not upsert and not delete:
        raise WikiError("Provide at least one file change.")
    if not all(isinstance(path, str) for path in delete):
        raise WikiError("Every deletion must name a file.")
    if len(set(delete)) != len(delete) or set(delete).intersection(upsert):
        raise WikiError("Provide each changed path once.")
    if {"wiki/index.md", "wiki/log.md", "log.md"}.intersection(delete):
        raise WikiError("The wiki index and log cannot be deleted.")

    additions = []
    for path, content in upsert.items():
        if not isinstance(content, str):
            raise WikiError("Each upsert value must contain the complete Markdown text.")
        additions.append({
            "path": path if bootstrap and path in model.DEFAULT_FILES else model.wiki_path(path, writable=True),
            "contents": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        })
    changes = {}
    if additions:
        changes["additions"] = additions
    if delete:
        changes["deletions"] = [{"path": model.wiki_path(path, writable=True)} for path in delete]
    return changes


def commit(host: str, repo: str, branch: str, sha: str, message: str, plan: object, *, bootstrap: bool = False) -> dict:
    if not message.strip() or "\n" in message or "\r" in message:
        raise WikiError("Provide a single-line commit message.")
    entries = _snapshot_entries(host, repo, sha)
    model.validate_plan(plan, set(entries), bootstrap=bootstrap)
    if bootstrap:
        if any(path in model.DEFAULT_FILES or path.startswith(("wiki/", "raw/"))
               or path in {"wiki", "raw"} for path in entries):
            raise WikiError("Partial memory exists; refusing to overwrite it.")
    else:
        model.validate_update(entries, _snapshot_reader(host, repo, entries), plan)
    changes = file_changes(plan, bootstrap=bootstrap)
    if snapshot(host, repo, branch) != sha:
        raise WikiError("Branch advanced. Read a new snapshot and recompute the changes.")
    payload = {
        "query": COMMIT_QUERY,
        "variables": {
            "input": {
                "branch": {"repositoryNameWithOwner": repo, "branchName": branch},
                "expectedHeadOid": sha,
                "message": {"headline": message},
                "fileChanges": changes,
            },
        },
    }
    response = json.loads(gh_api(host, ["graphql", "--input", "-"], payload))
    if response.get("errors"):
        raise WikiError("GitHub rejected the commit. Check the branch head and permissions.")
    result = response.get("data", {}).get("createCommitOnBranch", {}).get("commit")
    if not result or not result.get("oid") or not result.get("url"):
        raise WikiError("Commit outcome is unconfirmed. Check the branch before retrying.")
    return result


def _unique_plan_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise WikiError(f"Duplicate key in JSON plan: {key!r}.")
        result[key] = value
    return result


def _load_plan(name: str) -> object:
    if name == "-":
        return json.load(sys.stdin.buffer, object_pairs_hook=_unique_plan_keys)
    with open(name, encoding="utf-8") as plan_file:
        return json.load(plan_file, object_pairs_hook=_unique_plan_keys)


def _local_main(argv: list[str]) -> int:
    from wiki_local import LocalWiki

    parser = argparse.ArgumentParser(prog="wiki.py local", description="Work with a local LLM Wiki.")
    parser.add_argument("--root", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "lint", "list"):
        commands.add_parser(command)
    read = commands.add_parser("read")
    read.add_argument("path")
    read.add_argument("--with-version", action="store_true", help="Return JSON with content and its version.")
    commands.add_parser("apply").add_argument("--plan", required=True, help="UTF-8 JSON file, or - for stdin.")
    args = parser.parse_args(argv)
    try:
        local = LocalWiki(args.root)
        if args.command == "read":
            if args.with_version:
                print(json.dumps(local.read_with_version(args.path)))
            else:
                sys.stdout.buffer.write(local.read(args.path).encode("utf-8"))
        elif args.command == "apply":
            print(json.dumps(local.apply(_load_plan(args.plan))))
        else:
            operation = {"init": local.init, "lint": local.lint, "list": local.list_files}
            print(json.dumps(operation[args.command]()))
    except (WikiError, OSError, ValueError) as exc:
        print(f"llm-wiki: {exc}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    if sys.argv[1:2] == ["local"]:
        return _local_main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, type=parse_host)
    parser.add_argument("--repo", required=True, type=parse_repo)
    commands = parser.add_subparsers(dest="command", required=True)
    get_snapshot = commands.add_parser("snapshot")
    get_snapshot.add_argument("branch")
    listing = commands.add_parser("list")
    listing.add_argument("sha", type=parse_sha)
    initial = commands.add_parser("init")
    initial.add_argument("branch")
    lint = commands.add_parser("lint")
    lint.add_argument("sha", type=parse_sha)
    read = commands.add_parser("read")
    read.add_argument("sha", type=parse_sha)
    read.add_argument("path")
    write = commands.add_parser("commit")
    write.add_argument("branch")
    write.add_argument("sha", type=parse_sha)
    write.add_argument("--message", required=True)
    write.add_argument("--plan", required=True, help="UTF-8 JSON file, or - for stdin.")
    args = parser.parse_args()
    reset_budget()
    try:
        if args.command == "snapshot":
            print(snapshot(args.host, args.repo, args.branch))
        elif args.command == "list":
            print(json.dumps(list_files(args.host, args.repo, args.sha)))
        elif args.command == "init":
            print(json.dumps(init_memory(args.host, args.repo, args.branch)))
        elif args.command == "lint":
            print(json.dumps(lint_memory(args.host, args.repo, args.sha)))
        elif args.command == "read":
            content = read_file(args.host, args.repo, args.sha, args.path)
            sys.stdout.buffer.write(content.encode("utf-8"))
        else:
            print(json.dumps(commit(args.host, args.repo, args.branch, args.sha, args.message, _load_plan(args.plan))))
    except (WikiError, OSError, ValueError, argparse.ArgumentTypeError) as exc:
        print(f"llm-wiki: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
