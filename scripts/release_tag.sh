#!/bin/bash
# Publish a DroneCAD release tag (run by the maintainer on the Linux/cloud side).  The Windows auto-update only ever builds tags
# named vMAJOR.MINOR.PATCH, so this script is the gate: it refuses unless the release is really ready.
#
#   scripts/release_tag.sh vX.Y.Z --results /tmp/test_results.txt [--push]
#
# Refuses unless: the tag is vMAJOR.MINOR.PATCH and does not exist yet; the working tree is clean; the branch is main and equals
# origin/main; the four version files agree with the tag (desktop/launcher.py APP_VERSION, desktop/installer.iss AppVer,
# backend/dronecad/app/main.py FastAPI version, pyproject.toml version); and the results file written by scripts/run_tests_resumable.sh
# has ALL_DONE, one 'passed' line for EVERY backend/tests/test_*.py, and no 'failed'/'error' line.
# It creates an annotated tag.  It pushes the tag to origin only with --push.
set -u
TAG="" ; RESULTS="" ; PUSH=0
while [ $# -gt 0 ]; do
  case "$1" in
    --results) RESULTS="${2:-}"; shift 2 ;;
    --push) PUSH=1; shift ;;
    -h|--help) sed -n 2,13p "$0"; exit 0 ;;
    -*) echo "REFUSED: unknown option $1" >&2; exit 2 ;;
    *) TAG="$1"; shift ;;
  esac
done
die() { echo "REFUSED: $*" >&2; exit 1; }

[[ "$TAG" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || die "tag must look like v1.2.3 (got '${TAG}')"
VER="${TAG#v}"
[ -n "$RESULTS" ] && [ -f "$RESULTS" ] || die "give the test results file: --results /tmp/test_results.txt (from scripts/run_tests_resumable.sh)"
cd "$(git rev-parse --show-toplevel)" || die "not inside a git repository"

git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && die "tag $TAG already exists"
[ -z "$(git status --porcelain)" ] || die "working tree is not clean (commit or stash first)"
[ "$(git rev-parse --abbrev-ref HEAD)" = "main" ] || die "not on branch main"
git fetch -q origin main || die "cannot fetch origin/main"
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || die "main is not identical to origin/main (pull or push first)"

# version files must all equal the tag: APP_VERSION is what makes the app install the new rule files (launcher.prepare_config)
get() { sed -nE "$2" "$1" | head -1; }
declare -A V
V[desktop/launcher.py]=$(get desktop/launcher.py 's/^APP_VERSION *= *"([^"]+)".*/\1/p')
V[desktop/installer.iss]=$(get desktop/installer.iss 's/^ *#define +AppVer +"([^"]+)".*/\1/p')
V[backend/dronecad/app/main.py]=$(get backend/dronecad/app/main.py 's/.*FastAPI\(.*version *= *"([^"]+)".*/\1/p')
V[pyproject.toml]=$(get pyproject.toml 's/^version *= *"([^"]+)".*/\1/p')
bad=0
for f in "${!V[@]}"; do
  if [ "${V[$f]}" != "$VER" ]; then echo "  version mismatch: $f says '${V[$f]}', tag says '$VER'" >&2; bad=1; fi
done
[ $bad -eq 0 ] || die "version files do not match the tag (bump APP_VERSION and the other three, commit, push, then tag)"

# test results: complete, every test file present and passing
grep -q '^ALL_DONE' "$RESULTS" || die "results file has no ALL_DONE line (test run unfinished)"
grep -qiE 'failed|error' "$RESULTS" && die "results file contains failed/error lines"
for t in backend/tests/test_*.py; do
  name="tests/$(basename "$t")"
  line=$(grep -F "$name " "$RESULTS" | tail -1)
  [ -n "$line" ] || die "no result recorded for $name"
  echo "$line" | grep -q 'passed' || die "no 'passed' in the result line for $name"
done

git tag -a "$TAG" -m "DroneCAD $TAG" || die "could not create tag"
echo "Created annotated tag $TAG at $(git rev-parse --short HEAD)."
if [ $PUSH -eq 1 ]; then
  git push origin "$TAG" || die "tag created locally but push failed"
  echo "Pushed $TAG to origin: the Windows PCs will pick it up at the next login."
else
  echo "Not pushed. To publish:  git push origin $TAG"
fi
