#!/usr/bin/env bash
set -euo pipefail

# Build a clean submission archive excluding local environments, secrets,
# databases, dependency directories, and generated build outputs.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEFAULT_OUT="${REPO_ROOT}/dist/queuemind-ai-submission.tar.gz"
OUTPUT_PATH="${1:-$DEFAULT_OUT}"

mkdir -p "$(dirname "$OUTPUT_PATH")"

tar -C "$REPO_ROOT" -czf "$OUTPUT_PATH" \
  --exclude='./.git' \
  --exclude='./dist' \
  --exclude='./build' \
  --exclude='./.venv' \
  --exclude='./venv' \
  --exclude='./.env' \
  --exclude='./.env.local' \
  --exclude='./.env.*.local' \
  --exclude='./agent/.env' \
  --exclude='./agent/.env.local' \
  --exclude='./agent/.env.*.local' \
  --exclude='./web/.env' \
  --exclude='./web/.env.local' \
  --exclude='./web/.env.*.local' \
  --exclude='node_modules' \
  --exclude='.eve' \
  --exclude='.output' \
  --exclude='.next' \
  --exclude='coverage' \
  --exclude='__pycache__' \
  --exclude='.pytest_cache' \
  --exclude='.ruff_cache' \
  --exclude='*.egg-info' \
  --exclude='*.tsbuildinfo' \
  --exclude='*.db' \
  --exclude='*.db-journal' \
  --exclude='*.db-wal' \
  --exclude='*.db-shm' \
  --exclude='*.sqlite' \
  --exclude='*.sqlite3' \
  --exclude='*.pyc' \
  .

# Verify no forbidden files leaked into the archive.
FORBIDDEN_PATTERN='(^|/)\.git(/|$)|(^|/)\.venv(/|$)|(^|/)node_modules(/|$)|(^|/)\.eve(/|$)|(^|/)\.output(/|$)|(^|/)\.next(/|$)|(^|/)__pycache__(/|$)|\.db$|\.env$|\.env\.local$|\.tsbuildinfo$'
if tar -tzf "$OUTPUT_PATH" | grep -Eq "$FORBIDDEN_PATTERN"; then
  echo "ERROR: Forbidden artifact or secret matched in $OUTPUT_PATH:" >&2
  tar -tzf "$OUTPUT_PATH" | grep -E "$FORBIDDEN_PATTERN" >&2
  rm -f "$OUTPUT_PATH"
  exit 1
fi

echo "Created clean submission archive: $OUTPUT_PATH"
