#!/usr/bin/env bash
# Re-base our rc.5 line onto a new upstream tag.
#
# What it does, in the order it does it:
#   1. fetch the upstream tags, branch rc5-<version> off the requested tag
#   2. copy the engine side over from the previous rc5 branch: locks, patches,
#      patches-extra (the rc.5 source tree is pinned, so those keep working)
#   3. rewrite runtime/build-runtime.sh back to rc.5 and re-add the apply.mjs
#      call, bumping RUNTIME_REVISION so caches don't lie
#   4. re-land our own App-shell changes through tooling/app-overlay/apply.py
#   5. commit, then print the two things only a human can do
#
# Usage:
#   tooling/upgrade.sh v1.5.0 [--from rc5-1.4] [--revision r17] [--no-commit]
#
# Exit 0 means the tree builds the same engine and carries every feature we
# own; the remaining work is judging whatever upstream added that we lack.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TAG=""
FROM="rc5-1.4"
REVISION=""
COMMIT=1
UPSTREAM_REMOTE="upstream"
DSH_VERSION="0.2.2-rc.5"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --from) FROM="$2"; shift 2 ;;
    --revision) REVISION="$2"; shift 2 ;;
    --no-commit) COMMIT=0; shift ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) TAG="$1"; shift ;;
  esac
done

die() { echo "error: $*" >&2; exit 1; }
note() { echo "  $*"; }

[[ -n "$TAG" ]] || die "give an upstream tag, e.g. v1.5.0"

[[ -z "$(git status --porcelain)" ]] || die "working tree is not clean; commit or stash first"

git remote get-url "$UPSTREAM_REMOTE" >/dev/null 2>&1 || \
  git remote add "$UPSTREAM_REMOTE" https://github.com/ccch1mneyyy/dsh-go.git
git fetch -q --tags "$UPSTREAM_REMOTE" || die "cannot fetch upstream tags"
git rev-parse -q --verify "refs/tags/$TAG^{commit}" >/dev/null || die "upstream tag $TAG not found"
git rev-parse -q --verify "$FROM^{commit}" >/dev/null || die "base ref $FROM not found"

VERSION="${TAG#v}"
VERSION="${VERSION%.0}"          # v1.5.0 -> 1.5, v1.5.1 stays 1.5
BRANCH="rc5-$VERSION"
git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null && \
  die "branch $BRANCH already exists; delete it or pick another base"

echo "upstream $TAG ($(git rev-parse --short "$TAG^{commit}")) -> branch $BRANCH off $FROM"

# --- 2. the engine side, unchanged by rc.5 being pinned ----------------------

git checkout -q -B "$BRANCH" "$TAG^{commit}"
for path in runtime/locks/dsh-0.2.2-rc.5 runtime/patches runtime/patches-extra; do
  git checkout -q "$FROM" -- "$path" 2>/dev/null || die "cannot take $path from $FROM"
  note "carried $path"
done
git checkout -q "$FROM" -- .github/workflows/apk-rc5.yml
note "carried .github/workflows/apk-rc5.yml"
git checkout -q "$FROM" -- tooling/app-overlay tooling/upgrade.sh
note "carried tooling/app-overlay + tooling/upgrade.sh"

# --- 3. build-runtime.sh: pin rc.5, re-add apply.mjs, bump the revision ------

script="runtime/build-runtime.sh"
[[ -f "$script" ]] || die "$script missing on $TAG"

python3 - "$script" "$DSH_VERSION" "$REVISION" <<'PY'
import re, sys, pathlib

path, want_dsh, want_rev = sys.argv[1], sys.argv[2], sys.argv[3]
text = pathlib.Path(path).read_text(encoding="utf-8")

# DSH_VERSION: rc.5 for every one of our builds
m = re.search(r'^DSH_VERSION="\$\{DSH_VERSION:-([^}]*)\}"', text, re.M)
if not m:
    sys.exit("build-runtime.sh: no DSH_VERSION line")
text = text[:m.start(1)] + want_dsh + text[m.end(1):]

# RUNTIME_REVISION: bump so the download cache and the manifest both notice
m = re.search(r'^RUNTIME_REVISION="\$\{RUNTIME_REVISION:-r(\d+)\}"', text, re.M)
if not m:
    sys.exit("build-runtime.sh: no RUNTIME_REVISION line")
old = int(m.group(1))
new = int(re.sub(r'\D', '', want_rev)) if want_rev else old + 1
if want_rev and not want_rev.startswith("r"):
    sys.exit("--revision wants the rNN form, e.g. r17")
text = text[:m.start(1)] + f"r{new}" + text[m.end(1):]

# the extra bundle edits, right after patch-dsh wrote the engine tree
if "patches-extra/apply.mjs" not in text:
    lines = text.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if "patch-dsh" in line and "--target" in line), None)
    if start is None:
        sys.exit("build-runtime.sh: cannot find where patch-dsh runs")
    end = start
    while lines[end].rstrip("\n").endswith("\\"):     # skip the continuation lines
        end += 1
    indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
    insertion = (
        f'{indent}log "applying extra bundle edits (runtime/patches-extra)"\n'
        f'{indent}node "$HERE/patches-extra/apply.mjs" "$prefix" >&2\n'
    )
    lines.insert(end + 1, insertion)
    text = "".join(lines)
pathlib.Path(path).write_text(text, encoding="utf-8")
print(f"build-runtime.sh: DSH_VERSION={want_dsh} RUNTIME_REVISION=r{new} apply.mjs wired")
PY

grep -q "DSH_VERSION=\"\${DSH_VERSION:-$DSH_VERSION}\"" "$script" || die "DSH_VERSION did not stick"
grep -q "patches-extra/apply.mjs" "$script" || die "apply.mjs call missing"
note "verified build-runtime.sh"

# --- 4. our App-shell changes ------------------------------------------------

python3 tooling/app-overlay/apply.py || die "an App-shell change needs a hand; see the list above"

# --- 5. commit ---------------------------------------------------------------

if [[ $COMMIT -eq 1 ]]; then
  git add -A
  git -c user.name="$(git config user.name || echo j1512549)" \
      -c user.email="$(git config user.email || echo j1512549@users.noreply.github.com)" \
      commit -q -m "chore: re-base the rc.5 line onto $TAG"
  note "committed on $BRANCH"
fi

cat <<EOF

next, and only you can decide these:

  1. what upstream added that we lack --
       git diff --stat $FROM "$TAG" -- runtime/patches
     then judge each new diff against the rc.5 tree: hunk old hit once = port it,
     new already there = skip, neither = rewrite by hand for rc.5.

  2. pins for the new engine tree --
       rsync -a --delete node/node_modules.pristine/ node/node_modules/
       python3 -I runtime/lib/rtbuild.py patch-dsh --prefix node \\
         --dsh-version $DSH_VERSION --target android --patches runtime/patches --record
       node runtime/patches-extra/apply.mjs node     # expect 16/16

  3. register the workflow: apk-rc5.yml must also live on the default branch,
     or the dispatch list won't show it.

  4. build: POST /repos/<you>/dsh-go/actions/workflows/apk-rc5.yml/dispatches \\
       -d '{"ref":"$BRANCH"}'
EOF
