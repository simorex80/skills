# Changelog

All notable changes to this repository are documented in this file.

## [Unreleased]

### Documentation
- `llm-wiki`: the local wiki root can be declared in the project's agent instructions (for example ``LLM Wiki local root: `llm-wiki/` `` in the project-root `AGENTS.md`); `docs/llm-wiki/` remains the default.

## [0.3.0] - 2026-12-15

### Changed
- Standardized the LLM Wiki skill and plugin identifier on `llm-wiki`. Existing installations require a fresh install under the new identifier.
- Renamed the [Marketplace tests workflow](.github/workflows/marketplace-tests.yml) and its `Marketplace tests passed` check. The workflow now discovers offline unittest suites for distributed skills, in addition to the existing runtime matrices and smoke tests.
- Extended the marketplace tests and [`.github/workflows/skill-evaluator.yml`](.github/workflows/skill-evaluator.yml) to run on `push` to `main`, added `windows-latest` coverage for `llm-wiki`, enabled `pull_request` validation on [`.github/workflows/skills-distribution.yml`](.github/workflows/skills-distribution.yml), and configured PR `concurrency` across workflows.
- Clarified multi-agent support (GitHub Copilot CLI, Claude Code, and `skills.sh`) in [`README.md`](README.md) and [`plugin.json`](plugin.json).

### Added
- Unified local test scripts [`scripts/test-all.sh`](scripts/test-all.sh) and [`scripts/test-all.ps1`](scripts/test-all.ps1) to compile-check and run all skill and repository contract tests.
- Contributor guide and checklist [`docs/creating-a-skill.md`](docs/creating-a-skill.md) for adding new skills.
- `markitdown`: opt-in `--include-comments` for `extract`, `convert` and `batch` keeps DOCX reviewer comments, which were previously dropped.
- `markitdown`: opt-in `--keep-extension` for `batch` writes `<name>.<ext>.md`, so sources that differ only by extension no longer collide; the collision error now suggests it.
- `markitdown`: the PowerShell and Bash launchers honour `MARKITDOWN_PYTHON` (absolute interpreter path) for MarkItDown installed via pipx or a virtual environment.
- `llm-wiki`: local `versions <path>...` command prints the `expected` map for `apply` in a single call.

### Fixed
- [`scripts/test-all.ps1`](scripts/test-all.ps1) no longer fails on PowerShell 7 with an ambiguous `-p` parameter; `-v` is also passed to `unittest` instead of being consumed as `-Verbose`.

### Documentation
- `markitdown`: documented spreadsheet artifacts (`NaN`, `Unnamed: N`, merged cells) and the Windows console UTF-8 workaround.
- `llm-wiki`: documented conventions for binary sources, flat `raw/` naming, superseding immutable sources, and splitting ingests above 100 changes.

## Current Distributed Versions

- **Marketplace catalogs** (`.github/plugin/marketplace.json`, `.claude-plugin/marketplace.json`): `1.0.0`
- **Root plugin manifest** (`plugin.json`): `0.3.0`
- **`llm-wiki`** (`skills/llm-wiki/`): `0.3.0`
- **`markitdown`** (`skills/markitdown/`): `0.3.0`
