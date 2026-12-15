# Agent Skills

Reusable skills for GitHub Copilot CLI, Claude Code, and the Agent Skills CLI (`skills.sh`). Each skill provides instructions to the agent and a small local helper. This repository does **not** store project memory or user credentials.

## Skills

| Skill | Purpose | Guide | Examples |
| --- | --- | --- | --- |
| [LLM Wiki](skills/llm-wiki/SKILL.md) | Curate project memory in the current project or a dedicated GitHub repository. | [Guide](docs/llm-wiki.md) | [Prompts and sample memory](examples/llm-wiki/README.md) |
| [MarkItDown](skills/markitdown/SKILL.md) | Extract, convert, or batch local files into Markdown, with opt-in URL, YouTube and cloud operations. | [Guide](docs/markitdown.md) | [Prompts](examples/markitdown/prompts.md) |

## Install

Choose **one** installation method for a given Copilot environment; installing the same skills using both methods may produce duplicates.

### Agent Skills CLI (skills.sh ecosystem)

List the available skills before installation:

```sh
npx skills add simorex80/skills --list
```

Install both skills for GitHub Copilot (project scope):

```sh
npx skills add simorex80/skills --agent github-copilot
```

For other supported agents, select the corresponding `--agent` value. Check the [skills CLI documentation](https://github.com/vercel-labs/skills/blob/main/docs/commands.md) for supported agents and global installation.

### GitHub Copilot CLI plugins (independent)

Register the marketplace, then install only the plugins you want:

```sh
copilot plugin marketplace add simorex80/skills
copilot plugin marketplace browse simorex-skills
copilot plugin install llm-wiki@simorex-skills
copilot plugin install markitdown@simorex-skills
```

Each plugin is independent. Restart the session to verify skill discovery. To update an installed plugin, use `copilot plugin update llm-wiki` or `copilot plugin update markitdown`. Refresh the catalog with `copilot plugin marketplace update simorex-skills`.

### Claude Code plugins (independent)

```sh
claude plugin marketplace add simorex80/skills
claude plugin install llm-wiki@simorex-skills
claude plugin install markitdown@simorex-skills
```

The same `skills/<name>/SKILL.md` files are used by skills.sh, Copilot, and Claude Code; no skill content is duplicated.

See the [getting-started guide](docs/getting-started.md) for prerequisites and a quick first task.

## Documentation

- [Getting started](docs/getting-started.md)
- [LLM Wiki guide](docs/llm-wiki.md) · [prompt examples](examples/llm-wiki/prompts.md) · [sample memory](examples/llm-wiki/sample-memory/)
- [MarkItDown guide](docs/markitdown.md) · [prompt examples](examples/markitdown/prompts.md)

The `SKILL.md` files contain the operational instructions for agents. The guides explain usage for people; examples are illustrative and contain no real secrets or project data.

## Agent-assisted development

Development agents should follow [AGENTS.md](AGENTS.md), the single repository guide for architecture, contribution, security, tests, and plugin distribution. These instructions apply to maintaining this repository, not to users installing the skills.

### Review a skill locally

Use [SkillEvaluator](.agents/skills/skillevaluator/SKILL.md) to run static Tier 1 checks on the distributed skills under `skills/`. These checks cover skill structure, quality, security, secrets, dependencies, and client compatibility. No model key is needed. Static skill validation does not replace a source-level security audit of a codebase.

#### Install with pipx (Windows, Linux, and macOS)

Use Python 3.13 and [pipx](https://pipx.pypa.io/stable/installation/). Run `pipx ensurepath` and open a new terminal if the pipx application directory is not already on your `PATH`.

1. Select the Python interpreter in your shell:

   Windows (PowerShell): if Python 3.13 is missing, run `py install 3.13` with the [Python Install Manager](https://docs.python.org/3/using/windows.html).
   ```powershell
   $reviewPython = py -3.13 -c "import sys; print(sys.executable)"
   ```

   Linux and macOS: make sure `python3.13` is on your `PATH`.
   ```sh
   reviewPython=$(python3.13 -c 'import sys; print(sys.executable)')
   ```

2. In the same terminal, install the pinned SkillEvaluator and Semgrep versions for reproducible local scans; CI installs current releases. The `security` extra includes Bandit and pip-audit. Inject Semgrep so SkillEvaluator can find it in its own environment.

   ```sh
   pipx install --python "$reviewPython" "skillevaluator[security]==1.2.1"
   pipx inject skillevaluator "semgrep==1.187.0"
   ```

3. If `skillspector` is not already on your `PATH`, install the pinned PyPI release for reproducible local scans in a separate pipx environment.

   ```sh
   pipx install --python "$reviewPython" "skillspector==2.13.7"
   ```

4. Set up [Gitleaks 8.30.0](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.0) for the `code-integrity` check. It is a standalone binary, not a pipx package.

   - **Windows:** SkillEvaluator 1.2.1 does not download Gitleaks automatically. On x64 Windows, download `gitleaks_8.30.0_windows_x64.zip` and `gitleaks_8.30.0_checksums.txt` from the release. Compare `Get-FileHash .\gitleaks_8.30.0_windows_x64.zip -Algorithm SHA256` with the matching entry before extracting `gitleaks.exe` into a directory on your user `PATH`. Open a new PowerShell window after changing `PATH` and check that `gitleaks version` reports `8.30.0`. The release does not provide a native Windows ARM64 archive.
   - **Linux and macOS:** On x64 and ARM64, SkillEvaluator downloads and verifies the pinned binary when a check first needs it and no `gitleaks` is on `PATH`. For offline use or a platform without a managed build, install a compatible release binary on `PATH` before running the check.

5. In the terminal you will use for local scans, point SkillEvaluator at the SkillSpector executable on `PATH` and require Semgrep. CI also requires Semgrep, but detects the installed SkillSpector automatically without an explicit path override.

   Windows (PowerShell):
   ```powershell
   $env:SKILLEVALUATOR_SKILLSPECTOR_PATH = (Get-Command skillspector -CommandType Application -ErrorAction Stop).Source
   $env:SKILLEVALUATOR_REQUIRE_SEMGREP = '1'
   ```

   Linux and macOS (POSIX shell):
   ```sh
   export SKILLEVALUATOR_SKILLSPECTOR_PATH="$(command -v skillspector)"
   export SKILLEVALUATOR_REQUIRE_SEMGREP=1
   ```

   Then verify that SkillEvaluator can find the scanners, including Gitleaks through `code-integrity`. On a supported platform, this command can trigger the managed download:
   ```sh
   skillevaluator doctor --tier 1 --checks security,code-integrity,dependency
   ```

#### Run the review

From the repository root, validate one skill or all distributed skills:

```sh
skillevaluator validate ./skills/markitdown --tiers 1 --no-llm --continue-on-failure -r cli,json,markdown -o reports/markitdown
skillevaluator validate ./skills --tiers 1 --no-llm --continue-on-failure -r cli,json,markdown -o reports/skills
```

The [CI workflow](.github/workflows/skill-evaluator.yml) runs [the scan script](.github/scripts/scan_skills.py) against all distributed skills. The scanner and marketplace test runner share [the same discovery module](.github/scripts/discover_skills.py) for `skills/*/SKILL.md`. As each scan finishes, its output appears in that skill's group in the job log. The scan summary distinguishes passed, blocked, and incomplete scans, and per-skill logs and reports are available in the `skillevaluator-reports` artifact. Missing scanner evidence fails the gate, as does a raw SkillSpector risk score above 50; the local CLI exit code alone does not enforce that repository-specific threshold.

## Development and tests

Run all local syntax and unit test suites with the unified helper script:

```sh
./scripts/test-all.sh
```

```powershell
.\scripts\test-all.ps1
```

Or run each suite individually (on Windows, use `py -3` if `python` is not on your `PATH`):

```sh
python -m unittest discover -s skills/llm-wiki/tests -v
python -m unittest discover -s skills/markitdown/tests -v
python -m unittest discover -s tests -v
```

The [Marketplace tests workflow](.github/workflows/marketplace-tests.yml) discovers `unittest` suites in `skills/<name>/tests/` next to a `SKILL.md`. It runs each suite from its own skill directory on Python 3.14 and reports the aggregate `Marketplace tests passed` check. To run the same discovery locally with Python 3.12 or newer, use `python .github/scripts/run_marketplace_tests.py`.

The unit and regression tests run without GitHub credentials or an installed MarkItDown converter. CI also runs the skill-specific runtime matrices, native launcher smoke tests, and real converter integration smoke tests with the MarkItDown and document-generation dependencies installed.

The root `tests/` suite checks marketplace metadata and shared skill documentation requirements without importing plugin code. Tests that exercise plugin code live in `skills/<name>/tests/`, including the LLM Wiki check for its public example in the source checkout.

The [skill distribution workflow](.github/workflows/skills-distribution.yml) checks the root plugin manifest, discovers every `skills/*/SKILL.md`, and verifies standalone installation with the current skills CLI on relevant PRs, main branch changes, and weekly. It installs into a disposable directory with telemetry disabled; these are compatibility checks, not catalog registration or synthetic download events.

To **attempt** skills.sh indexing manually, open **Actions → Skill distribution → Run workflow**, select `main`, enable **request_indexing**, and run it. This makes one additional installation from the public GitHub repository with telemetry suppression flags disabled. GitHub Actions is still a CI environment, so skills.sh may disregard the event; neither a green workflow nor this input guarantees catalog listing. Leave the option unchecked for routine checks. Do not schedule indexing requests.

To contribute a new skill, follow [AGENTS.md](AGENTS.md) and the [new-skill checklist](docs/creating-a-skill.md): create `skills/<name>/SKILL.md` with matching `name` and a meaningful `description`, add any runtime-specific helpers and tests, and document prerequisites. Each skill is independently distributed as a plugin using its own `plugin.json` and `.claude-plugin/plugin.json`, plus an entry in both marketplace catalogs. Keep each plugin version aligned across its two manifests and omit it from both marketplace entries. The distribution checks discover skill directories automatically, but each new skill still needs appropriate behavioral and integration CI for its runtime. Keep operational instructions in SKILL.md and tutorials in `docs/` or `examples/`.

[GitHub Copilot CLI plugin documentation](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/plugins-finding-installing) · [Microsoft MarkItDown](https://github.com/microsoft/markitdown)
