# Agent instructions

This repository is the Teslemetry custom integration for Home Assistant, installed from HACS and the Home Assistant Marketplace. The integration is in `custom_components/teslemetry/`, its tests in `tests/components/teslemetry/`. The domain stays `teslemetry`, the release asset `teslemetry.zip` and the tags `v<UTC Y.M.D>`, so every existing install keeps updating with its config entries untouched.

Core `home-assistant/core` still ships its own `teslemetry`. Everything the custom integration ships is in this repository; nothing is synced from core automatically.

## Commands

```bash
uv venv .venv --python "$(cat .python-version)" && . .venv/bin/activate
uv pip install -r requirements_test.txt $(jq -r '.requirements[]' custom_components/teslemetry/manifest.json)
ruff check . && ruff format --check .
python scripts/translations.py          # compile strings.json into translations/en.json
python -m pytest -n auto tests
```

Edit `strings.json`, never `translations/en.json`; run `scripts/translations.py` and commit both. CI fails when they differ. `strings.json` keeps core's `[%key:...%]` references, resolved against the installed Home Assistant.

## Home Assistant floor

`hacs.json` `homeassistant` is the oldest Home Assistant release the zip supports. `requirements_test.txt` pins `pytest-homeassistant` to the same release, which pins `homeassistant`, so the tests run on exactly the floor. Move both together; CI and `release.sh` fail when they differ. CI also runs the tests on the newest release; that job reports and never blocks a merge. Users on an older Home Assistant keep being offered the last release that supported them.

The integration may only use core API the floor release has. Bridge newer API inside the integration; never depend on unreleased core code. Raise the floor only when something needs or benefits from it.

Compat shims for the floor are commented `HACS stable-core compat` or `TEMPORARY`. When raising it, retire every shim the new floor makes unnecessary, together with its test adaptations.

## Releases

```bash
./release.sh daily            # dry run: gates and tests; pushes nothing
./release.sh daily --publish  # publishes the pre-release v<UTC Y.M.D>
```

`release.sh` owns the steps; its header lists them. There is one channel: every build is a GitHub pre-release built from `main`. The owner promotes a tested pre-release to latest (`gh release edit v<version> --repo Teslemetry/hass-teslemetry --prerelease=false --latest`). The script never builds latest.

`.github/workflows/nightly.yml` runs `release.sh daily --publish` on `main` at 00:00 UTC and posts what it published to the nightly Discord channel; `release.yml` posts only releases a person publishes. Starting it by hand (`gh workflow run nightly.yml`) is a dry run unless given `-f dry_run=false`.

## Vendored tesla-fleet-api

The release zip vendors `tesla-fleet-api` (`scripts/vendor.py`), so library bumps need no core bump.

`tesla-protocol` cannot be vendored, so it stays a shared requirement and must stay backward compatible (additive only) within a major. A breaking `tesla-protocol` major needs a coordinated core bump of Tesla Fleet and Tessie.

Branches: PRs merge into `main`. A `release-<version>` branch is cut from a promoted tag only for a hotfix, tagged `v<date>.N`, and the fix also lands on `main`. Unfinished features ship dark behind Labs `preview_features` or are not merged.

## Fixes shared with core

New features land here first, then go to core as we can, with at most five core PRs open at a time. Core is authoritative: feedback and changes on a PR merged into core are ported back here, even when that is a breaking change. The custom integration stays backward compatible with core. A bug fix lands here as its own PR and, when the code also exists in core, as a core PR through the usual core flow. A fix that lands in core first is ported here as its own PR. Tests and code keep core's layout and conventions (`pytest_homeassistant` helpers, ruff config, `strings.json`), so a core diff ports by rewriting `homeassistant/components/teslemetry` to `custom_components/teslemetry`.

Conventions: HA coding conventions, f-strings, type hints, American English, sentence case, minimal try blocks, lazy logging without periods or the integration name, entity names through `_attr_translation_key`. Ruff owns formatting.

## Code with no core counterpart

Code commented `HACS-only`, and the `version` and `issue_tracker` keys of `manifest.json`, exist only here, and its `report_issue_url` points at this repository; keep all of these when porting a core change.

Config entry `version`/`minor_version` only ever go forward. A user who returns to core must find an entry version core can migrate.

## Maintaining this file

Keep this file for knowledge useful to almost every future agent session in this project. Do not repeat what the code already shows; point to the authoritative file or command instead. Record current facts only: no dated entries, no history. Prefer rewriting or pruning entries over appending new ones.
