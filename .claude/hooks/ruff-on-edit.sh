#!/usr/bin/env bash
# PostToolUse-Hook: formatiert und lintet eine von Claude geänderte Python-Datei mit Ruff.
# Verbleibende Lint-Fehler gehen per Exit-Code 2 an Claude zurück, damit sie sofort behoben werden.
file=$(python3 -c 'import json, sys; print(json.load(sys.stdin).get("tool_input", {}).get("file_path", ""))')
case "$file" in
  *.py) ;;
  *) exit 0 ;;
esac
ruff="${CLAUDE_PROJECT_DIR:-.}/.venv/bin/ruff"
[ -x "$ruff" ] || ruff="$(command -v ruff)" || exit 0
"$ruff" format --quiet "$file"
if ! out=$("$ruff" check --fix --quiet "$file" 2>&1); then
  echo "$out" >&2
  exit 2
fi
exit 0
