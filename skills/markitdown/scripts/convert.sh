#!/usr/bin/env bash
set -euo pipefail

script_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [ -n "${MARKITDOWN_PYTHON:-}" ]; then
    # Explicit interpreter, for example the Python of a pipx or virtual environment.
    case "$MARKITDOWN_PYTHON" in
        /*) ;;
        *) printf '%s\n' 'MARKITDOWN_PYTHON must be an absolute path to an existing Python executable.' >&2; exit 127 ;;
    esac
    if [ ! -f "$MARKITDOWN_PYTHON" ] || [ ! -x "$MARKITDOWN_PYTHON" ]; then
        printf '%s\n' 'MARKITDOWN_PYTHON must be an absolute path to an existing Python executable.' >&2
        exit 127
    fi
    exec "$MARKITDOWN_PYTHON" "$script_dir/convert.py" "$@"
fi
if command -v python3 >/dev/null 2>&1; then
    exec python3 "$script_dir/convert.py" "$@"
fi
if command -v python >/dev/null 2>&1; then
    exec python "$script_dir/convert.py" "$@"
fi
printf '%s\n' 'MarkItDown requires Python 3.10+ on PATH, or MARKITDOWN_PYTHON.' >&2
exit 127
