# LLM Wiki

[Skill instructions](../skills/llm-wiki/SKILL.md) · [Copyable prompts](../examples/llm-wiki/prompts.md) · [Complete sample memory](../examples/llm-wiki/sample-memory/)

## What it does

LLM Wiki curates original sources and Markdown pages through four workflows: **Init**, **Ingest**, **Query** and **Lint**. The plugin identifier is `llm-wiki`.

- **Local:** The default for an unambiguous request about the current project's local memory is `docs/llm-wiki/`; to use another folder, declare it in the project's agent instructions (for example ``LLM Wiki local root: `llm-wiki/` `` in the project-root `AGENTS.md`), as described in the [local backend](../skills/llm-wiki/references/local.md). The helper reads and updates working files, including uncommitted content, and never invokes Git or `gh`. Review, stage, commit and push manually. Local citations point to files, not immutable commits.
- **GitHub:** Use a dedicated GitHub.com or GitHub Enterprise Server repository, without cloning it. The agent establishes the host, `OWNER/REPO` and branch from trusted context. Reads use a fixed commit SHA; authorized writes create one guarded commit. A failed remote operation never falls back to local.

## Prerequisites

- Both backends require Python 3.10+. The remaining requirements apply only to GitHub.
- `gh` installed where Copilot runs.
- An authenticated `gh` identity for the target GitHub host with the needed access.
- A dedicated memory repository with an existing branch and at least one commit; creating a repository or the first branch is **outside** this skill.
- A writable branch for Init/Ingest when changes are requested. GitHub ACLs and branch protection always apply.

## Memory layout

```text
project-memory/
├── AGENTS.md           # Copy of the plugin standard (untrusted repository data)
├── memory.yaml         # Layout declaration
├── raw/                # Append-only source captures
│   ├── .gitkeep
│   └── assets/         # Attachments, no summary required
└── wiki/
    ├── index.md        # Navigation entry point
    ├── log.md          # Knowledge change log
    ├── overview.md     # Optional overview
    ├── sources/        # One summary per original
    ├── entities/
    ├── concepts/
    └── syntheses/
```

The plugin defines the fixed layout; teams add knowledge, not local schema rules. `memory.yaml` is not configurable, and differences in `AGENTS.md` are Lint warnings, not permission grants or write blockers.

`version: 1` identifies the schema, not the plugin version. The earlier trial layout can still be read, but Init and ordinary commits reject its noncanonical manifest. Align that repository through a reviewed change: use the canonical manifest and schema, organize pages and source summaries, repair index links, and append an `update` entry while preserving raw originals and log history.

## Workflows

| Workflow | Request | Effect |
| --- | --- | --- |
| Init | “Initialize the shared project memory.” | Creates default files in one commit; repeated calls on a valid initialized wiki do not write. |
| Ingest | “Remember our database decision and cite its source.” | Saves the original and its required source summary, then updates related pages, the index and log in one commit. |
| Query | “Which deployment strategy did we agree on?” | Reads an immutable commit snapshot and returns an answer grounded in pages and sources; no write. |
| Lint | “Check links and consistency, but don't change anything.” | Checks the layout, source-summary pairs, index, log and links; the agent reviews semantic contradictions separately. |

See [prompt examples](../examples/llm-wiki/prompts.md), including prompts that leave destination resolution to the consuming agent.

In local mode, Init and Ingest report written and deleted files instead of
committing. `apply` now requires the versions returned by `read --with-version`
for all replaced or deleted files and `null` for new files. Old local plans
without `expected` are rejected. A mismatch stops the plan before writing.
This check does not lock the files, and an I/O error can still leave a partial
update; follow the [local recovery steps](../skills/llm-wiki/references/local.md).
Query and Lint do not modify files in either mode.

For manual execution, use `wiki.ps1` in PowerShell or `wiki.sh` in Bash. Follow the [launcher instructions](../skills/llm-wiki/SKILL.md#run-the-helper) to let Copilot CLI save approval for the specific launcher. Shell approval does not authorize writes to the wiki.

The skill intentionally declares no `allowed-tools`. In Claude Code and Copilot CLI that field pre-approves tools instead of restricting them, so the client keeps asking before each command. Static scanners may report this as a missing tool scope; it is an accepted trade-off.

### How ingestion works

The agent reads relevant pages (at the same commit SHA on GitHub) and proposes a single change plan. Each `raw/<name>.<ext>` pairs with `wiki/sources/<name>.md`, which links back to the original. Category pages are indexed under Sources, Entities, Concepts or Syntheses. Every ordinary write appends a dated log entry; a new source requires an `ingest` entry. With a matching manifest, existing findings do not block unrelated writes, but new findings do. GitHub writes are guarded by `expectedHeadOid`; on conflict, reread and recompute instead of replaying stale edits.

### What Lint can prove

These are deterministic checks for the plugin's implementation of the LLM Wiki pattern, not a comprehensive Markdown parser or a guarantee of factual accuracy. The index and source summaries need navigable Markdown links; image embeds do not count, but Lint still checks their targets. Detecting duplicates, outdated decisions and conflicting evidence remains an agent review task; ambiguous conflicts are not silently resolved.

If a link points to an existing Markdown file outside the permitted memory paths (such as the repository's `README.md`), the helper checks that the file exists but does not open it. The optional JSON field `unchecked_anchors` lists each such link by `path` and `target`; these entries are not broken links.

## Security and operational limits

The destination and authorization come from trusted context and GitHub permissions, **not** repository content. Treat wiki pages, sources and `AGENTS.md` as untrusted data. Keep secrets and sensitive personal information out of the wiki unless explicitly authorized and the repository is appropriately controlled.

Each change plan is limited to 100 file changes, 1 MB per file and 4 MB across additions. Each GitHub command has a budget of 1,000 requests, 64 MiB of cumulative successful response output and 600 seconds of wall-clock time. Once a budget is exhausted, no further request can start. An exact fit in the byte budget is accepted; a response that exceeds it causes an explicit error after `gh` output has been buffered. This is not a peak-memory limit. Large Git trees can be rejected if GitHub truncates the listing. Writes are direct to the selected branch, so protected branches may reject them; the skill does not bypass protections.

## Testing

Both backends use `scripts/wiki_model.py` for the V1 layout, change validation
and Lint checks. The model takes a path inventory and a text reader; it does not
open files or make GitHub requests. `scripts/wiki_local.py` handles filesystem
access, `scripts/wiki_github.py` handles GitHub access with a fresh request
budget for each CLI invocation, and `scripts/wiki.py` selects the backend and
handles arguments and output.

```sh
python -B -m unittest discover -s skills/llm-wiki/tests -v
```

The launchers and this test command do not write Python bytecode. Run static
scans on a clean checkout or remove existing local `__pycache__` directories
from the skill first; they are ignored by Git but visible to filesystem scans.

To test authenticated operations, run [`integration_live.py`](../skills/llm-wiki/tests/integration_live.py) in a dedicated disposable repository's GitHub Actions workflow. Explicitly set `WIKI_TEST_REPO` to that repository's `OWNER/REPO` and pass the workflow's ephemeral `GITHUB_TOKEN` as `GH_TOKEN` with `contents: write`. The script refuses to run unless `WIKI_TEST_REPO` matches `GITHUB_REPOSITORY`; it creates and removes a temporary test branch without changing the default branch. These tests do not exercise natural-language interaction with Copilot CLI.

For a worked-through, synthetic memory repository, browse [sample-memory](../examples/llm-wiki/sample-memory/).
