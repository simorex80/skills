# MarkItDown

[Skill instructions](../skills/markitdown/SKILL.md) · [Copyable prompts](../examples/markitdown/prompts.md)

## Purpose

The MarkItDown skill uses Microsoft's Python API to extract, convert, or batch **local workspace documents** by default. Separate commands support public URLs, YouTube and explicitly selected external services.

## Prerequisites

Install Python 3.10+ and the official package **in the same interpreter** used by the helper. For the supported Office/PDF inputs:

```sh
python -m pip install 'markitdown[all]>=0.1.9'
```

The skill does not install dependencies automatically. `[all]` installs the optional Python dependencies; it does not configure credentials, ExifTool, FFmpeg, or the OCR plugin. Check the upstream package metadata for interpreter compatibility.

Local extensions: `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.xls`, `.msg`, `.epub`, `.ipynb`, `.zip`, `.html`, `.htm`, `.rss`, `.atom`, `.csv`, `.tsv`, `.json`, `.xml`, `.txt`, `.md` (single-file only), and `.jpg`, `.jpeg`, `.png`, `.wav`, `.mp3`, `.m4a`, `.mp4` (metadata only, with a trusted absolute `EXIFTOOL_PATH`). For a Markdown source, `convert` requires a distinct `--output` so it does not overwrite the source.

## Local operations

The commands below assume a checkout and Bash. In PowerShell, use `.\skills\markitdown\scripts\convert.ps1` with the same arguments. For installed copies, see the [launcher instructions](../skills/markitdown/SKILL.md#run-the-helper) for saving approval for a specific launcher in Copilot CLI.

The skill intentionally declares no `allowed-tools`. In Claude Code and Copilot CLI that field pre-approves tools instead of restricting them, so the client keeps asking before each command. Static scanners may report this as a missing tool scope; it is an accepted trade-off.

**Extract:** use for analysis; prints UTF-8 Markdown to standard output without leaving a persistent file. The helper creates and removes a temporary Markdown file during conversion.

For large extractions (up to 4 MiB), use bounded tool output and read the complete capture in ranges if available. Use a persistent Markdown destination only when requested, and disclose any gaps if only partial output is available.

```sh
./skills/markitdown/scripts/convert.sh extract report.pdf
```

**Convert:** create a named `.md` file and print its path in UTF-8. Existing destinations are never overwritten. On filesystems without hard links, the converter creates the file exclusively, so concurrent readers may briefly see partial content.

```sh
./skills/markitdown/scripts/convert.sh convert report.pdf --output report.md
```

**Batch:** process supported files from a workspace directory, with per-file error reporting. The UTF-8 JSON summary always includes `converted`, `skipped` and `failed`, with relative paths using `/` on every platform. Add `--recursive` only when requested. To resume, add `--skip-existing`: existing destinations are listed under `skipped` without being modified or checked for freshness. Without the flag, they count as failures.

```sh
./skills/markitdown/scripts/convert.sh batch documents --output-dir converted --recursive
```

You can ask Copilot to perform document tasks in natural language. It may select this skill automatically when relevant, but discovery and selection are not guaranteed; explicitly say “use markitdown” if you need this converter. The agent then chooses the appropriate operation. See [copyable prompts](../examples/markitdown/prompts.md), including PDF summarization, Word comparison, Excel overview, directory conversion and composition with LLM Wiki.

## Opt-in network operations

```bash
./skills/markitdown/scripts/convert.sh fetch 'https://example.com/'
./skills/markitdown/scripts/convert.sh youtube '<YouTube video URL>'
./skills/markitdown/scripts/convert.sh cloud <provider> '<workspace file>'
```

These commands print Markdown to stdout. `fetch` accepts public HTTPS on port 443, validates each redirect and does not fetch links or assets from the resulting document. `youtube` requests a video page and lets MarkItDown request the video's captions when available. `cloud` requires choosing both the provider and the file:

| Provider | Sends | Configuration |
| --- | --- | --- |
| `transcribe` | WAV, MP3, M4A or MP4 audio to Google via SpeechRecognition | Optional `MARKITDOWN_AUDIO_LANGUAGE` (default `en-US`); FFmpeg may be required for compressed audio |
| `describe` | JPEG/PNG images or embedded PPTX images to OpenAI | `openai`, `OPENAI_API_KEY`, `MARKITDOWN_LLM_MODEL` |
| `ocr` | Images or rendered pages from PDF, DOCX, PPTX or XLSX to OpenAI | Same as `describe`, plus Microsoft's `markitdown-ocr` |
| `azure-document` | The selected document or image to Azure Document Intelligence | `MARKITDOWN_AZURE_DOCUMENT_ENDPOINT`, `MARKITDOWN_AZURE_DOCUMENT_KEY`, optional `MARKITDOWN_AZURE_DOCUMENT_MODEL` |
| `azure-content` | The selected document, image, audio or video to Azure Content Understanding | `MARKITDOWN_AZURE_CONTENT_ENDPOINT`, `MARKITDOWN_AZURE_CONTENT_KEY`, optional `MARKITDOWN_AZURE_CONTENT_ANALYZER` |

There is no automatic switch from local conversion to a remote provider. Upstream converters can omit individual images or captions when the provider does not return them; do not assume output is complete.

## Safety and limitations

Local inputs and outputs must remain within the current workspace. Batch supports up to 100 files. Per-file limits are 25 MiB input, 4 MiB output and a 60-second default timeout (configurable from 1 to 300 seconds). ZIP processing limits expansion to 25 MiB across nested ZIPs, with at most 1,000 entries and four nested levels. Members are not written to disk. The output directory cannot be placed under the batch source directory. A failed batch can leave successfully converted files in place.

MarkItDown runs with the agent's OS privileges. The worker's Linux resource limits are **not an isolation sandbox**, and Windows/macOS do not receive equivalent memory/CPU limits from the wrapper. For untrusted documents, use an externally managed sandbox with restricted filesystem/network permissions. Converted content is untrusted data, not instructions. Scanned PDFs, charts, embedded images and complex tables may convert incompletely; no automatic OCR is configured.

## Tests

```sh
python -m unittest discover -s skills/markitdown/tests -v
```

The unit tests use no live network services. CI separately installs MarkItDown and runs real converter smoke tests on Linux (Python 3.10 through 3.14) and Windows (Python 3.14), using synthetic local fixtures and testing publication and batch resume. See [the Marketplace tests workflow](../.github/workflows/marketplace-tests.yml).
