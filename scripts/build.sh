#!/usr/bin/env bash
#
# Build the release zip: the integration with its version set and
# tesla_fleet_api vendored (scripts/vendor.py). Run inside the test venv, which
# has the hacs.json floor release of Home Assistant installed.
#
# The source manifest carries version 0.0.0, because Home Assistant requires a
# version of a custom integration; only the zip gets the release version.
#
# Usage: scripts/build.sh <version> <output zip>

set -euo pipefail

[ "$#" = 2 ] || { echo "usage: scripts/build.sh <version> <output zip>" >&2; exit 2; }
version=$1
zip=$(realpath -m "$2")
tmp=$(mktemp -d)
cp -R custom_components/teslemetry "$tmp/teslemetry"
find "$tmp/teslemetry" -name __pycache__ -prune -exec rm -rf {} +
jq --arg v "$version" '.version = $v' custom_components/teslemetry/manifest.json > "$tmp/teslemetry/manifest.json"
python scripts/vendor.py build "$tmp/teslemetry"
rm -f "$zip"
( cd "$tmp/teslemetry" && zip -qr "$zip" . )
echo "built $zip"
