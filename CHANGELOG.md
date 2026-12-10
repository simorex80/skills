# Changelog

All notable changes to this repository are documented in this file.

## [Unreleased]

### Changed
- Renamed the `remote-llm-wiki` skill and plugin to `llm-wiki`. Install `llm-wiki` in place of the old plugin; the old identifier is not an alias.
- Renamed the [Marketplace tests workflow](.github/workflows/marketplace-tests.yml) and its `Marketplace tests passed` check. The workflow now discovers offline unittest suites for distributed skills, in addition to the existing runtime matrices and smoke tests.
- Extended the marketplace tests and [`.github/workflows/skill-evaluator.yml`](.github/workflows/skill-evaluator.yml) to run on `push` to `main`, added `windows-latest` coverage for `remote-llm-wiki`, enabled `pull_request` validation on [`.github/workflows/skills-distribution.yml`](.github/workflows/skills-distribution.yml), and configured PR `concurrency` across workflows.
- Clarified multi-agent support (GitHub Copilot CLI, Claude Code, and `skills.sh`) in [`README.md`](README.md) and [`plugin.json`](plugin.json).

### Added
- Unified local test scripts [`scripts/test-all.sh`](scripts/test-all.sh) and [`scripts/test-all.ps1`](scripts/test-all.ps1) to compile-check and run all skill and repository contract tests.
- Contributor guide and checklist [`docs/creating-a-skill.md`](docs/creating-a-skill.md) for adding new skills.

## Current Distributed Versions

- **Marketplace catalogs** (`.github/plugin/marketplace.json`, `.claude-plugin/marketplace.json`): `1.0.0`
- **Root plugin manifest** (`plugin.json`): `0.2.0`
- **`llm-wiki`** (`skills/llm-wiki/`): `0.1.2`
- **`markitdown`** (`skills/markitdown/`): `0.1.2`
