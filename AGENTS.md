# Agent instructions

This repository is the Teslemetry custom integration for Home Assistant, installed from HACS and the Home Assistant Marketplace. The integration is in `custom_components/teslemetry/`, its tests in `tests/components/teslemetry/`. The domain stays `teslemetry`, the release asset `teslemetry.zip` and the tags `v<UTC Y.M.D>`, so every existing install keeps updating with its config entries untouched.

Core `home-assistant/core` still ships its own `teslemetry`. This repository is the source of truth for everything the custom integration ships; nothing is synced from core.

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

`hacs.json` `homeassistant` is the oldest Home Assistant release the zip supports. `requirements_test.txt` pins `pytest-homeassistant` to the same release, which pins `homeassistant`, so the tests run on exactly the floor. Move both together; CI and `release.sh` fail when they differ. Users on an older Home Assistant keep being offered the last release that supported them.

The integration may only use core API the floor release has. Bridge newer API inside the integration; never depend on unreleased core code. Raise the floor only when something needs or benefits from it.

## Releases

```bash
./release.sh daily            # dry run: gates and tests; pushes nothing
./release.sh daily --publish  # publishes the pre-release v<UTC Y.M.D>
```

`release.sh` owns the steps; its header lists them. There is one channel: every build is a GitHub pre-release built from `main`. The owner promotes a tested pre-release to latest (`gh release edit v<version> --repo Teslemetry/hass-teslemetry --prerelease=false --latest`). The script never builds latest.

A systemd timer (`~/tools/hacs-release/hacs-release.sh`) runs `release.sh daily --publish` at 00:00 UTC from a clean `origin/main` checkout. Exit 0: published, or the integration equals the newest daily tag's (nothing published). Exit 1: a gate or the run failed, nothing published.

The source manifest carries `"version": "0.0.0"`, which Home Assistant requires of a custom integration; the build sets the release version in the zip only.

## Vendored tesla-fleet-api

The source manifest pins `tesla-fleet-api` and the tests run on that PyPI copy. `scripts/build.sh` vendors the pin into `_vendor/` of the zip (`scripts/vendor.py`), because Home Assistant installs every integration's requirements into one environment, where core's Tesla Fleet and Tessie pin their own version. `scripts/smoke.sh` runs the whole suite against the zip beside core's pin; CI runs it and hassfest on the zip. Library bumps therefore need no core bump.

`tesla-protocol` cannot be vendored: protobuf registers each `.proto` file once per process, so it stays a shared requirement and must stay backward compatible (additive only) within a major. A breaking `tesla-protocol` major needs a coordinated core bump of Tesla Fleet and Tessie.

HACS reads only the 30 newest releases, so `--publish` refuses when 25 or more are newer than latest. Promote a tested pre-release first.

Branches: PRs merge into `main`. A `release-<version>` branch is cut from a promoted tag only for a hotfix, tagged `v<date>.N`, and the fix also lands on `main`. Unfinished features ship dark behind Labs `preview_features` or are not merged.

## Fixes shared with core

New features land only here. A bug fix lands here as its own PR and, when the code also exists in core, as a core PR through the usual core flow. A fix that lands in core first is ported here as its own PR. Tests and code keep core's layout and conventions (`pytest_homeassistant` helpers, ruff config, `strings.json`), so a core diff ports by rewriting `homeassistant/components/teslemetry` to `custom_components/teslemetry`.

Conventions: HA coding conventions, f-strings, type hints, American English, sentence case, minimal try blocks, lazy logging without periods or the integration name, entity names through `_attr_translation_key`. Ruff owns formatting.

## Custom-integration-only code

These exist only in this repository and have no core counterpart.

- **`beta_migration_fix`** (`__init__.py`) — backfills `auth_implementation` for early beta installs. No test sets up such an entry, so a dropped call ships green.
- **Opt-in ClickStack log shipping** — `logship.py`, the `logship` block in `async_setup_entry`, and the `ship_logs_to_clickstack` option in `config_flow.py`. The option alone authorizes shipping. Do not tie it to the live DEBUG log level: that drops shipping on restart whenever the user's debug-logging choice is not persistent. The shipper takes the logger name from `LOGGER.name`, never a hardcoded name: the integration runs as `custom_components.teslemetry`.
- **`hacs_migrate_subentry_entities`** (`__init__.py`) — standing registry normalization for any install that ever ran the entity-parenting subentry layout (v5.2.0, v5.3.0, v6.0.0, v6.0.1). Runs before any inventory or subentry cleanup and moves Teslemetry entities and devices onto the main entry, except a paired energy site's battery unit devices and their entities, without changing unique IDs or entity IDs, preserving every config-holder subentry and its local-control credentials. Retire only with evidence that no such install can still upgrade directly, removing the function, its call, its tests, and this bullet together.
- **`hacs_remove_empty_holder_subentries`** (`__init__.py`) — removes the unpaired auto-created holder subentries older builds left behind. It MUST run after `hacs_migrate_subentry_entities` in `async_setup_entry`: run first, it removes holders that still own records. Retire with `hacs_migrate_subentry_entities`.
- **`issue_tracker`** (`manifest.json`) — points Home Assistant's "report issue" link at this repository's tracker.
- **Config entry version** — `version`/`minor_version` only ever go forward. A user who returns to core must find an entry version core can migrate.

## Compat shims for older core releases

Each is **TEMPORARY**: retire the shim, its test adaptations and its bullet together once the floor meets the condition.

- **Boolean config entry returns** (`__init__.py`) — `async_setup_entry`, `async_unload_entry` and `async_migrate_entry` return `bool`, and unload calls `async_unload_platforms`, never `async_unload_platforms_or_raise`. Retire once the floor lets `async_setup_entry` return `None` and has `async_unload_platforms_or_raise`.
- **Climate temperature attributes** (`climate.py`) — the climate entities set `_attr_temperature_unit`, `_attr_current_temperature` and `_attr_target_temperature`, not the `_attr_native_*` forms. Retire once the floor has `_attr_native_temperature_unit` on `ClimateEntity`.
- **DeviceInfo key access** (`__init__.py`, `config_flow.py`) — `async_setup_energy_device` sets `energysite.device["model"]` and `["sw_version"]` by key and registers with `async_get_or_create(**energysite.device)`, and `_energy_site_name` reads `energy_data.device.get("name")`. Retire once the floor's device registry has `async_get_or_create_device`.
- **`hacs_issue_registry`** (imported as `ir`) — local issue refreshes and the `config_subentry_id` keyword where core lacks them; its docstring states the retirement conditions. `test_init.py`'s `CORE_LINKS_ISSUES_TO_SUBENTRIES` skips the subentry-link assertions on such a core.

## Maintaining this file

Keep this file for knowledge useful to almost every future agent session in this project. Do not repeat what the code already shows; point to the authoritative file or command instead. Record current facts only: no dated entries, no history. Prefer rewriting or pruning entries over appending new ones.
