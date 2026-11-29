#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export PYTHONDONTWRITEBYTECODE=1

if command -v python3 >/dev/null 2>&1; then
  py_cmd=(python3)
elif command -v python >/dev/null 2>&1; then
  py_cmd=(python)
else
  echo "Error: python3 or python is required on PATH." >&2
  exit 1
fi

for skill_dir in skills/*/; do
  [[ -d "$skill_dir" ]] || continue
  skill_name="$(basename "$skill_dir")"

  compile_targets=()
  [[ -d "${skill_dir}scripts" ]] && compile_targets+=("${skill_dir}scripts")
  [[ -d "${skill_dir}tests" ]] && compile_targets+=("${skill_dir}tests")

  if [[ ${#compile_targets[@]} -gt 0 ]]; then
    echo "==> Compile-checking ${skill_name}"
    "${py_cmd[@]}" -m compileall -q "${compile_targets[@]}"
  fi

  if [[ -d "${skill_dir}tests" ]]; then
    echo "==> Running unit tests for ${skill_name}"
    "${py_cmd[@]}" -m unittest discover -s "${skill_dir}tests" -p 'test_*.py' -v
  fi
done

echo "==> Running repository contract tests"
"${py_cmd[@]}" -m unittest discover -s tests -v
