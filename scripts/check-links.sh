#!/usr/bin/env bash
# Broken link check, shared by CI and the release workflow.
output=$(mint broken-links --check-anchors --check-redirects 2>&1) && exit 0
# Ignore non-HTTP protocol links (cursor://, vscode:, etc.)
if echo "$output" | grep '⎿' | grep -qvE '(cursor://|vscode:)'; then
  echo "$output"
  exit 1
fi
echo "Only non-HTTP protocol links found — ignoring"
