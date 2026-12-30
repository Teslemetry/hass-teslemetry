#!/usr/bin/env bash
#
# Release checks that CI also runs on pull requests.
#
# Usage: scripts/gates.sh subentry-translations
#        scripts/gates.sh core-constraints <zip> <core release>...

set -euo pipefail

CORE_REPO="home-assistant/core"
INTEGRATION="custom_components/teslemetry"

log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
info() { printf '    %s\n' "$*"; }
die()  { printf '\n\033[1;31mFAIL: %s\033[0m\n' "$*" >&2; exit 1; }

# A config subentry type declared in const.py with no translations ships as a
# bare, unlabelled "+" button, and no test checks it.
subentry_translations_gate() {
  log "Gate: declared config subentry types carry translations"
  local type file
  # shellcheck disable=SC2013  # type names have no spaces
  for type in $(sed -n 's/^SUBENTRY_TYPE_[A-Z0-9_]* *= *"\([^"]*\)".*/\1/p' "$INTEGRATION/const.py"); do
    for file in "$INTEGRATION/strings.json" "$INTEGRATION/translations/en.json"; do
      jq -e --arg t "$type" '.config_subentries[$t].initiate_flow.user | type == "string" and length > 0' \
        "$file" >/dev/null 2>&1 \
        || die "config subentry type '$type' has no config_subentries.$type.initiate_flow.user in $file"
    done
    info "subentry type '$type' labelled"
  done
}

# Home Assistant installs the zip's manifest requirements under its
# package_constraints.txt, which the tests do not apply, so a conflicting pin
# passes the tests and then cannot install. Resolve them (nothing installed)
# under each release given, each at its own Python floor.
core_constraints_gate() {
  local zip=$1 ref py tmp out
  shift
  log "Gate: requirements installable on core $*"
  tmp=$(mktemp -d)
  unzip -p "$zip" manifest.json | jq -r '.requirements[]' > "$tmp/requirements.in"
  for ref in $(printf '%s\n' "$@" | sort -uV); do
    gh api -H "Accept: application/vnd.github.raw" \
      "repos/$CORE_REPO/contents/homeassistant/package_constraints.txt?ref=$ref" > "$tmp/constraints.txt" \
      || die "could not fetch core $ref package_constraints.txt"
    py=$(gh api -H "Accept: application/vnd.github.raw" "repos/$CORE_REPO/contents/pyproject.toml?ref=$ref" \
           | sed -nE 's/^requires-python *= *">= *([0-9.]+)".*/\1/p')
    [ -n "$py" ] || die "no requires-python in core $ref pyproject.toml"
    out=$(uv pip compile --no-config --quiet --python-version "$py" --python-platform linux \
            -c "$tmp/constraints.txt" -o "$tmp/resolved.txt" "$tmp/requirements.in" 2>&1) \
      || die "requirements in the zip's manifest.json do not resolve under core $ref (python >=$py) - fix the pin or raise the hacs.json floor:
$out"
    info "core $ref (python >=$py): resolves"
  done
}

case "${1:-}" in
  subentry-translations) subentry_translations_gate ;;
  core-constraints)
    [ "$#" -ge 3 ] || die "usage: scripts/gates.sh core-constraints <zip> <core release>..."
    shift
    core_constraints_gate "$@"
    ;;
  *) die "usage: scripts/gates.sh subentry-translations|core-constraints" ;;
esac
