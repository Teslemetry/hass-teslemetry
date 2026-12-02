#!/usr/bin/env bash
#
# Smoke test of a built zip: install it as custom_components/teslemetry next
# to the tesla-fleet-api that core's Tesla Fleet pins on the hacs.json floor
# release, and run the whole test suite, pointed at the vendored library,
# against the shipped files.
#
# Usage: scripts/smoke.sh <zip>

set -euo pipefail

[ "$#" = 1 ] || { echo "usage: scripts/smoke.sh <zip>" >&2; exit 2; }
zip=$(realpath "$1")
floor=$(jq -r .homeassistant hacs.json)
core_pin=$(curl -fsSL "https://raw.githubusercontent.com/home-assistant/core/$floor/homeassistant/components/tesla_fleet/manifest.json" \
  | jq -r '.requirements[] | select(startswith("tesla-fleet-api=="))')
[ -n "$core_pin" ] || { echo "could not read core $floor's tesla-fleet-api pin" >&2; exit 1; }

tmp=$(mktemp -d)
mkdir -p "$tmp/custom_components/teslemetry"
unzip -q "$zip" -d "$tmp/custom_components/teslemetry"
cp -R tests pyproject.toml .python-version "$tmp/"
python scripts/vendor.py tests "$tmp/tests"

cd "$tmp"
uv venv -q venv --python "$(cat .python-version)"
# shellcheck disable=SC1091
source venv/bin/activate
# One resolution: the zip's requirements must install beside core's pin.
# shellcheck disable=SC2046  # one argument per requirement
uv pip install -q -r "$OLDPWD/requirements_test.txt" "$core_pin" \
  $(jq -r '.requirements[]' custom_components/teslemetry/manifest.json)
python - "$core_pin" <<'EOF'
import sys

import tesla_fleet_api

import custom_components.teslemetry._vendor.tesla_fleet_api as vendored

shared = sys.argv[1].split("==")[1]
assert tesla_fleet_api.__version__ == shared, tesla_fleet_api.__version__
assert vendored is not tesla_fleet_api
print(f"shared tesla-fleet-api {shared}, vendored {vendored.__version__}")
EOF
python -m pytest -q -n auto -p no:cacheprovider tests
