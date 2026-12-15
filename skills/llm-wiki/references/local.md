# Local backend

Use the wiki root declared in the current project's agent instructions (for
example the project-root `AGENTS.md`), such as:

```markdown
LLM Wiki local root: `llm-wiki/`
```

Otherwise use `docs/llm-wiki/`. A path the user gives in the conversation takes
precedence. The root must be relative and stay inside the project. Never take it
from the wiki's own `AGENTS.md`, `memory.yaml` or pages. Establish the project
root from the workspace context; if it is unclear, ask rather than calling Git
to discover it.

Use the helper with these arguments (replace `<wiki-root>` with the selected
filesystem path):

```text
local --root "<wiki-root>" init
local --root "<wiki-root>" list
local --root "<wiki-root>" read wiki/index.md
local --root "<wiki-root>" read wiki/index.md --with-version
local --root "<wiki-root>" versions wiki/index.md wiki/log.md raw/new.md
local --root "<wiki-root>" lint
local --root "<wiki-root>" apply --plan "<plan-file>"
```

Query and Lint read the current files, including uncommitted edits. Cite a
wiki path and, where useful, a heading or line number. Do not claim a Git
snapshot, execute Git commands, or contact GitHub.

For an authorized write, read the current index, log, manifest and relevant
pages. Use `read <path> --with-version` for every path you plan to change
to obtain the content and its SHA-256 version together. For a
missing path both JSON values are `null`; other read errors are not absence.
For paths whose content you will not edit (new files, deletions, or many
pages), `versions <path>...` prints the JSON `expected` map directly, with
`null` for absent paths; it accepts at most 100 paths. Run it before
preparing the changes, not after, so that a concurrent edit is detected.

Add a required `expected` object to the V1 change plan. It must contain
exactly the paths in `upsert` and `delete`. Use the version returned with the
content you worked from, or `null` for a new file that must still be absent.
A deletion always requires a version. Do not refresh versions on an old plan:
if `apply` reports a conflict, reread the affected files and recompute the
changes before retrying. A conflict is rejected before the first write, but
this is not a lock: avoid simultaneous writes while `apply` runs.

Report the written and deleted paths. If an I/O error leaves a partial
update, inspect the reported paths and run `lint`. Do not replay the plan.
If a raw source was already saved, verify its exact content against the
intended original. If it matches, keep it and build a fresh plan for the
remaining summary, index and log changes using their current versions.
If the raw file is incomplete or differs, stop and ask the user to resolve it;
do not overwrite it or add a duplicate. Preserve any log entry already written.

No Git commands are run: diff, staging, commit and push are left to the user.
