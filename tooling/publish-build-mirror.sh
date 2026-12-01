#!/usr/bin/env bash
# Publish the current branch as a single-commit snapshot to the build mirror.
#
# Why: j1512549/dsh-go is a fork, and GitHub stops running workflows on forks
# that have burned a lot of Actions time. The mirror, j1512549/dsh-go-build, is
# a plain repo, so it keeps building. It carries one commit (no history) with
# what the build actually needs: app without app/test, packages, runtime,
# tooling, .github. Tests are dropped only to keep the push small; nothing in
# the build touches them.
#
# Usage: tooling/publish-build-mirror.sh [ref]     (default: HEAD)
set -euo pipefail

REF="${1:-HEAD}"
MIRROR="${MIRROR:-j1512549/dsh-go-build}"
BRANCH="${BRANCH:-main}"
DROP=(app/test docs site examples market services sdk infra)

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TOKEN_FILE="${TOKEN_FILE:-$HOME/.gh_token}"
[[ -r "$TOKEN_FILE" ]] || { echo "no token at $TOKEN_FILE" >&2; exit 1; }

SHA="$(git rev-parse "$REF")"
INDEX="$(mktemp -u /tmp/mirror-index.XXXXXX)"
cleanup() { rm -f "$INDEX"; }
trap cleanup EXIT

GIT_INDEX_FILE="$INDEX" git read-tree "$SHA"
GIT_INDEX_FILE="$INDEX" git rm -r -q --cached "${DROP[@]}" 2>/dev/null || true
TREE="$(GIT_INDEX_FILE="$INDEX" git write-tree)"

export GIT_AUTHOR_NAME="$(git config user.name || echo j1512549)"
export GIT_AUTHOR_EMAIL="$(git config user.email || echo j1512549@users.noreply.github.com)"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
COMMIT="$(git commit-tree "$TREE" -m "snapshot: $(git log -1 --format=%s "$SHA") ($(git rev-parse --short "$SHA"))")"

echo "pushing $(git rev-parse --short "$COMMIT") to $MIRROR ($BRANCH)"
git push -q "https://x-access-token:$(cat "$TOKEN_FILE")@github.com/$MIRROR.git" \
  "$COMMIT:refs/heads/$BRANCH"
echo "done: https://github.com/$MIRROR/actions"
