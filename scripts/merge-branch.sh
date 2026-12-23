#!/usr/bin/env bash
# Merge a ref into the current branch, for the holding-branch sync and release
# workflows. llms.txt and llms-full.txt are generated, so conflicts in them are
# resolved by regenerating. A conflict anywhere else aborts the merge.
#
# Usage: scripts/merge-branch.sh <ref>
set -euo pipefail

ref=$1
branch=$(git rev-parse --abbrev-ref HEAD)

if git merge-base --is-ancestor "$ref" HEAD; then
  echo "$branch already contains $ref."
  exit 0
fi
# Nothing to combine, so nothing to regenerate.
if git merge-base --is-ancestor HEAD "$ref"; then
  git merge --quiet --ff-only "$ref"
  exit 0
fi

if ! git merge --no-ff --no-commit "$ref"; then
  conflicts=$(git diff --name-only --diff-filter=U | grep -vxE 'llms(-full)?\.txt' || true)
  if [ -n "$conflicts" ]; then
    git merge --abort
    echo "Merging $ref into $branch conflicts in:" >&2
    echo "$conflicts" >&2
    exit 1
  fi
fi

node scripts/gen-llms-txt.mjs
git add llms.txt llms-full.txt
git commit --quiet -m "Merge ${ref#origin/} into $branch"
