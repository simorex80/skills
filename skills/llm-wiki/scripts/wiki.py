"""Command-line entry point for local and GitHub LLM Wiki backends."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from wiki_model import WikiError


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
    versions = commands.add_parser("versions", help="Print the expected-version map for paths.")
    versions.add_argument("paths", nargs="+")
    commands.add_parser("apply").add_argument("--plan", required=True, help="UTF-8 JSON file, or - for stdin.")
    args = parser.parse_args(argv)
    try:
        local = LocalWiki(args.root)
        if args.command == "read":
            if args.with_version:
                print(json.dumps(local.read_with_version(args.path)))
            else:
                sys.stdout.buffer.write(local.read(args.path).encode("utf-8"))
        elif args.command == "versions":
            print(json.dumps(local.versions(args.paths)))
        elif args.command == "apply":
            print(json.dumps(local.apply(_load_plan(args.plan))))
        else:
            operation = {"init": local.init, "lint": local.lint, "list": local.list_files}
            print(json.dumps(operation[args.command]()))
    except (WikiError, OSError, ValueError) as exc:
        print(f"llm-wiki: {exc}", file=sys.stderr)
        return 1
    return 0


def _github_main(argv: list[str]) -> int:
    from wiki_github import GitHubWiki, parse_host, parse_repo, parse_sha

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
    args = parser.parse_args(argv)
    github = GitHubWiki()
    try:
        if args.command == "snapshot":
            print(github.snapshot(args.host, args.repo, args.branch))
        elif args.command == "list":
            print(json.dumps(github.list_files(args.host, args.repo, args.sha)))
        elif args.command == "init":
            print(json.dumps(github.init_memory(args.host, args.repo, args.branch)))
        elif args.command == "lint":
            print(json.dumps(github.lint_memory(args.host, args.repo, args.sha)))
        elif args.command == "read":
            content = github.read_file(args.host, args.repo, args.sha, args.path)
            sys.stdout.buffer.write(content.encode("utf-8"))
        else:
            print(json.dumps(github.commit(args.host, args.repo, args.branch, args.sha, args.message, _load_plan(args.plan))))
    except (WikiError, OSError, ValueError, argparse.ArgumentTypeError) as exc:
        print(f"llm-wiki: {exc}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    argv = sys.argv[1:]
    if argv[:1] == ["local"]:
        return _local_main(argv[1:])
    return _github_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
