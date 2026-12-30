#!/usr/bin/env bash
#
# Pre-release build for hass-teslemetry.
#
# Usage:  ./release.sh daily [--publish]
#
# One channel: every build is a GitHub pre-release v<UTC Y.M.D> (a second build
# on the same UTC day takes .1, .2, ...), built from the commit checked out.
# The owner promotes a tested pre-release to latest; this script never does.
#   1. Version from today's UTC date.
#   2. Exit 0 with nothing published when the integration equals the newest
#      daily tag's (manifest version ignored).
#   3. Gates: subentry translations, ruff, compiled translations, pytest on the
#      hacs.json floor release.
#   4. Build the zip with tesla_fleet_api vendored (scripts/build.sh), run the
#      tests against it (scripts/smoke.sh), and resolve its requirements under
#      core's constraints.
#   5. With --publish: tag, publish the pre-release with the zip. On GitHub
#      Actions, the step's output `tag` names what was published.
#
# Exit 0: published, or nothing new. Non-zero: a gate or the run failed, nothing
# published, unless the error says partial publish: the tag is pushed without
# its release. Without --publish the run is a dry run that pushes nothing.

set -euo pipefail

REPO="Teslemetry/hass-teslemetry"
CORE_REPO="home-assistant/core"
INTEGRATION="custom_components/teslemetry"

log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
info() { printf '    %s\n' "$*"; }
die()  { printf '\n\033[1;31mFAIL: %s\033[0m\n' "$*" >&2; exit 1; }

parse_args() {
  PUBLISH=0
  local mode=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      daily)     mode=daily ;;
      --publish) PUBLISH=1 ;;
      *) die "unknown argument: $1 (usage: ./release.sh daily [--publish])" ;;
    esac
    shift
  done
  [ "$mode" = daily ] || die "usage: ./release.sh daily [--publish]"
}

preflight() {
  log "Preflight"
  local tool
  for tool in gh jq git uv zip; do
    command -v "$tool" >/dev/null 2>&1 || die "required tool not found: $tool"
  done
  [ -z "$(git status --porcelain)" ] || die "working tree is dirty - start from a clean checkout"
  git fetch --quiet --tags origin '+refs/heads/main:refs/remotes/origin/main' \
    || die "could not fetch origin"
  if [ "$PUBLISH" = 1 ] && [ "$(git rev-parse HEAD)" != "$(git rev-parse refs/remotes/origin/main)" ]; then
    die "--publish builds only from origin/main, and HEAD is $(git rev-parse HEAD)"
  fi
  FLOOR=$(jq -r '.homeassistant // ""' hacs.json)
  [[ "$FLOOR" =~ ^[0-9]{4}\.[0-9]+\.[0-9]+$ ]] \
    || die "hacs.json homeassistant floor '$FLOOR' is not a full core version (e.g. 2026.11.0)"
  info "head=$(git rev-parse --short HEAD) floor=$FLOOR publish=$PUBLISH"
}

# The first free v<UTC Y.M.D>, then .1, .2, ... AwesomeVersion orders
# 2026.10.5 < 2026.10.5.1 < 2026.10.6.
determine_version() {
  log "Version"
  local base n=0
  base=$(date -u +%Y.%-m.%-d)
  VERSION=$base
  while git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null; do
    n=$((n + 1))
    VERSION="$base.$n"
  done
  info "new version: $VERSION (pre-release)"
}

# Exit 0 when the integration, which is all the zip ships, equals the newest
# daily tag's, manifest version ignored. Tags before the move to
# custom_components keep the integration under homeassistant/components.
skip_if_unchanged() {
  local last path
  last=$(git tag -l 'v[0-9][0-9][0-9][0-9].*' | sort -V | tail -1)
  [ -n "$last" ] || return 0
  path=$INTEGRATION
  git cat-file -e "$last:$path" 2>/dev/null || path=homeassistant/components/teslemetry
  if git diff --quiet "$last:$path" "HEAD:$INTEGRATION" -- . ':(exclude)manifest.json' \
     && cmp -s <(git show "$last:$path/manifest.json" | jq -S 'del(.version)') \
               <(jq -S 'del(.version)' "$INTEGRATION/manifest.json"); then
    log "Integration is identical to $last - nothing published"
    exit 0
  fi
  info "integration differs from $last"
}

core_constraints_gate() {
  local newest
  newest=$(gh api "repos/$CORE_REPO/releases/latest" --jq .tag_name) \
    || die "could not read the newest core release"
  scripts/gates.sh core-constraints "$ZIP" "$FLOOR" "$newest"
}

# HACS reads only the 30 newest releases. If latest falls out of that window,
# users are no longer offered it, so refuse at 25 newer.
release_window_guard() {
  log "Gate: latest release stays inside the 30-release window"
  local latest newer
  latest=$(gh api "repos/$REPO/releases/latest" --jq '.tag_name') \
    || die "could not read the latest release on $REPO"
  newer=$(gh api "repos/$REPO/releases?per_page=100" \
            | jq --arg t "$latest" '[.[] | select(.draft | not) | .tag_name] | (index($t) // length)') \
    || die "could not list releases on $REPO"
  [ "$newer" -lt 25 ] \
    || die "$newer releases are newer than latest $latest. Promote a tested pre-release to latest first."
  info "$newer releases newer than latest $latest"
}

# The same checks as the CI workflow, on the hacs.json floor release. This is
# the publish gate.
test_gate() {
  log "Gate: lint and tests on Home Assistant $FLOOR"
  uv venv -q --clear .release-venv --python "$(cat .python-version)"
  # shellcheck disable=SC1091
  source .release-venv/bin/activate
  # shellcheck disable=SC2046  # one argument per requirement
  uv pip install -q -r requirements_test.txt $(jq -r '.requirements[]' "$INTEGRATION/manifest.json")
  [ "$(python -c 'import homeassistant.const as c; print(c.__version__)')" = "$FLOOR" ] \
    || die "requirements_test.txt does not pin the hacs.json floor $FLOOR"
  ruff check .
  ruff format --check .
  python scripts/translations.py --check
  python -m pytest -q -n auto tests
  deactivate
  info "green on $FLOOR"
}

# The zip HACS installs into custom_components/teslemetry, with tesla_fleet_api
# vendored, and its smoke test against the shipped files.
build_zip() {
  log "Build and smoke test the zip"
  ZIP="$(mktemp -d)/teslemetry.zip"
  # shellcheck disable=SC1091
  source .release-venv/bin/activate
  scripts/build.sh "$VERSION" "$ZIP"
  scripts/smoke.sh "$ZIP"
  deactivate
}

release_notes() {
  NOTES=$(mktemp)
  printf '> ⚠️ **Requires Home Assistant %s**\n>\n> This pre-release requires Home Assistant %s or newer. On an older Home Assistant it will not install.\n\n' \
    "${FLOOR%.*}" "$FLOOR" > "$NOTES"
}

# `::error::` makes GitHub Actions show the line as the run's error.
partial_publish() {
  local found=0
  git ls-remote --exit-code origin "refs/tags/v$VERSION" >/dev/null 2>&1 || found=$?
  # 2 is git's answer that origin has no such tag; any other failure leaves it
  # unknown, so it still reports.
  [ "$found" != 2 ] || return 0
  printf '::error::Partial publish: tag v%s is pushed, but creating its release did not finish. Until the integration changes again, later runs publish nothing. Check %s for a release or draft of v%s, then finish it, or delete it and the tag (git push origin :refs/tags/v%s) and run again.\n' \
    "$VERSION" "$REPO" "$VERSION" "$VERSION"
}

publish() {
  if [ "$PUBLISH" != 1 ]; then
    log "DRY RUN (no --publish flag)"
    info "Every gate passed. With --publish this run would tag v$VERSION and publish it as the pre-release \"Pre-release v$VERSION\" on $REPO."
    exit 0
  fi
  log "Publish"
  local last
  last=$(git tag -l 'v[0-9][0-9][0-9][0-9].*' | sort -V | tail -1)
  git tag -a "v$VERSION" -m "Pre-release $VERSION"
  # A trap, so that a cancelled or timed-out run says it too, set before the push:
  # origin can accept the tag while the push is still running.
  trap partial_publish EXIT
  git push origin "v$VERSION"
  gh release create "v$VERSION" "$ZIP" --repo "$REPO" --prerelease \
    -t "Pre-release v$VERSION" -F "$NOTES" --generate-notes ${last:+--notes-start-tag "$last"}
  trap - EXIT
  [ -z "${GITHUB_OUTPUT:-}" ] || echo "tag=v$VERSION" >> "$GITHUB_OUTPUT"
  log "Published v$VERSION (prerelease) on $REPO"
}

main() {
  parse_args "$@"
  preflight
  determine_version
  skip_if_unchanged
  scripts/gates.sh subentry-translations
  [ "$PUBLISH" != 1 ] || release_window_guard
  test_gate
  build_zip
  core_constraints_gate
  release_notes
  publish
}

main "$@"
