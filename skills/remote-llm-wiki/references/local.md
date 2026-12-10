# Local backend

Use the current project's `docs/llm-wiki/` unless the user gives a different
trusted local target. Establish the project root from the workspace context;
if it is unclear, ask rather than calling Git to discover it.

Use the helper with these arguments (replace `<wiki-root>` with the selected
filesystem path):

```text
local --root "<wiki-root>" init
local --root "<wiki-root>" list
local --root "<wiki-root>" read wiki/index.md
local --root "<wiki-root>" lint
local --root "<wiki-root>" apply --plan "<plan-file>"
```

Query and Lint read the current files, including uncommitted edits. Cite a
wiki path and, where useful, a heading or line number. Do not claim a Git
snapshot, execute Git commands, or contact GitHub.

For an authorized write, read the current index, log, manifest and relevant
pages, then use `apply` with the V1 JSON plan. If any relevant files changed
while preparing the plan, reread them and recompute it. Report the written
and deleted paths. The helper validates before writing, but an I/O error can
leave a partial update; inspect the reported paths before retrying. No Git
commands are run: diff, staging, commit and push are left to the user.
