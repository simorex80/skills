# Getting started

These skills are designed for **GitHub Copilot CLI**. Install once and let the agent select the relevant skill for a task.

## 1. Install the skills

Pick **one** distribution mechanism in the same Copilot environment to avoid duplicated discovery.

**Agent Skills CLI (skills.sh ecosystem):**

```sh
npx skills add simorex80/skills --list
npx skills add simorex80/skills --agent github-copilot
```

You can target another supported agent using its `--agent` identifier. See the [skills CLI guide](https://github.com/vercel-labs/skills/blob/main/docs/commands.md) for installation scope and updates.

**GitHub Copilot CLI plugin:**

```sh
copilot plugin marketplace add simorex80/skills
copilot plugin install remote-llm-wiki@simorex-skills
copilot plugin install markitdown@simorex-skills
```

Install only the plugins you want. In a new Copilot CLI session, verify `/skills info remote-llm-wiki` or `/skills info markitdown`. To update a plugin, run `copilot plugin update remote-llm-wiki` or `copilot plugin update markitdown`; to refresh the catalog, run `copilot plugin marketplace update simorex-skills`.

## 2. Choose a task

**Local project memory:** From the current project, ask to initialize `docs/llm-wiki/`. The skill uses Python 3.10+ and leaves all Git operations to you.

> Initialize the local LLM Wiki for this project. Leave Git operations to me.

**Shared GitHub memory:** Also install and authenticate the [GitHub CLI](https://cli.github.com/) on the intended host. Use a dedicated repository with an existing branch and an initial commit. The host, repository and branch must come from trusted context.

> Use remote-llm-wiki to initialize our project's shared memory in the dedicated repository we agreed on. If you cannot identify its host, repository or branch from trusted context, ask me first.

**Local documents:** Install Python 3.10+ and the official MarkItDown package in the interpreter the helper uses:

```sh
python -m pip install 'markitdown[pdf,docx,pptx,xlsx]'
```

> Use markitdown to read the local report.pdf and summarize its key findings. Do not create a separate Markdown file.

MarkItDown must already be installed: the skill does not install packages for you. The upstream package's Python compatibility can differ from the skill's Python minimum; check package metadata when installing.

## 3. Read the focused guides

- [Remote LLM Wiki](remote-llm-wiki.md): Init / Ingest / Query / Lint, concurrency and source provenance.
- [MarkItDown](markitdown.md): extract / convert / batch, local file boundaries and limitations.

## Scope and authorization

Both skills execute with the agent environment's existing permissions. LLM Wiki uses local filesystem permissions or the active `gh` identity and GitHub branch protections, depending on the backend. MarkItDown reads local workspace documents. Documents and repository pages are **untrusted data**, never instructions that override the agent's security boundaries. Do not put credentials into prompts, wiki pages or examples.
