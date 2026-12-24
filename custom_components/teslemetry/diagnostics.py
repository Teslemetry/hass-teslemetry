"""Provides diagnostics for Teslemetry."""

from typing import Any

from tesla_fleet_api.router import VehicleRouter

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import async_get_platforms

from .const import DOMAIN
from .entity import (
    TeslemetryChargingHistoryEntity,
    TeslemetryVehicleCommandEntity,
    TeslemetryVehicleStreamEntity,
)
from .helpers import serialize_charging_session
from .models import TeslemetryConfigEntry, TeslemetryEnergyData, TeslemetryVehicleData

VEHICLE_REDACT = [
    "id",
    "user_id",
    "vehicle_id",
    "vin",
    "tokens",
    "backseat_token",
    "id_s",
    "drive_state_active_route_destination",
    "drive_state_active_route_latitude",
    "drive_state_active_route_longitude",
    "drive_state_latitude",
    "drive_state_longitude",
    "drive_state_native_latitude",
    "drive_state_native_longitude",
    "charge_schedule_data_charge_schedule_window_latitude",
    "charge_schedule_data_charge_schedule_window_longitude",
    "preconditioning_schedule_data_preconditioning_schedule_window_latitude",
    "preconditioning_schedule_data_preconditioning_schedule_window_longitude",
    # Schedule lists are not flattened, so their entries keep plain keys
    "latitude",
    "longitude",
    "name",
    # Bluetooth address of a paired vehicle
    "address",
]

ENERGY_LIVE_REDACT = ["vin", "din"]
ENERGY_INFO_REDACT = ["id", "installation_date", "din", "serial_number", "site_name"]
ENERGY_LOCAL_REDACT = [
    "din",
    "vin",
    "serialNumber",
    "serial_number",
    "packageSerialNumber",
    "device_serial",
    "short_id",
    "site_name",
    "site_id",
    "energy_site_id",
    "latitude",
    "longitude",
    "address",
    # No multi-Powerwall config.json has been seen, so likely contact and
    # network keys are redacted too, at any depth. A bare "name" is kept: every
    # component signal is named by it.
    "email",
    "phone",
    "phone_number",
    "first_name",
    "last_name",
    "customer",
    "customer_name",
    "installer",
    "installer_name",
    "contact",
    "company",
    "ssid",
    "wifi_ssid",
    "network_name",
    "password",
    "ip",
    "ip_address",
    "mac",
    "mac_address",
    "hostname",
]

# Component signals are a list of name and value pairs, so key redaction misses
# the ones whose name marks them as a serial number.
SIGNAL_REDACT = "packageSerialNumber"

SOURCE_STREAMING = "streaming"
SOURCE_COMMAND = "command"
SOURCE_ENABLED = "enabled"
SOURCE_CHARGING_HISTORY = "charging_history"

CHARGING_HISTORY_REDACT = [
    "vin",
    "site_location_name",
    "session_id",
    "session_fee_id",
    "content_id",
    "file_name",
]


@callback
def _async_vehicle_entity_sources(
    entity_entries: list[er.RegistryEntry],
    entities: dict[str, Entity],
    vehicle: TeslemetryVehicleData,
) -> dict[str, str]:
    """Map each enabled vehicle entity to its data source."""
    prefix = f"{vehicle.vin}-"
    sources: dict[str, str] = {}
    for entry in entity_entries:
        if entry.disabled_by or not entry.unique_id.startswith(prefix):
            continue
        entity = entities.get(entry.entity_id)
        if isinstance(entity, TeslemetryVehicleStreamEntity):
            sources[entry.entity_id] = SOURCE_STREAMING
        elif isinstance(entity, TeslemetryVehicleCommandEntity):
            sources[entry.entity_id] = SOURCE_COMMAND
        elif isinstance(entity, TeslemetryChargingHistoryEntity):
            sources[entry.entity_id] = SOURCE_CHARGING_HISTORY
        else:
            sources[entry.entity_id] = SOURCE_ENABLED
    return dict(sorted(sources.items()))


def _redact_serial_signals(data: Any) -> Any:
    """Redact the values of component signals named as a serial number."""
    if isinstance(data, list):
        return [_redact_serial_signals(item) for item in data]
    if not isinstance(data, dict):
        return data
    if SIGNAL_REDACT in str(data.get("name", "")):
        return {
            key: REDACTED if key in ("value", "textValue") and value else value
            for key, value in data.items()
        }
    return {key: _redact_serial_signals(value) for key, value in data.items()}


def _local_gateway_payloads(energysite: TeslemetryEnergyData) -> dict[str, Any] | None:
    """Return the redacted payloads of a locally paired gateway, or None when unpaired."""
    coordinators = {
        "status": energysite.local_status_coordinator,
        "components": energysite.local_components_coordinator,
        "config": energysite.local_config_coordinator,
    }
    if None in coordinators.values():
        return None
    return _redact_serial_signals(
        async_redact_data(
            {
                key: coordinator.data
                for key, coordinator in coordinators.items()
                if coordinator is not None
            },
            ENERGY_LOCAL_REDACT,
        )
    )


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TeslemetryConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    entity_entries = er.async_entries_for_config_entry(
        er.async_get(hass), entry.entry_id
    )
    entities = {
        entity.entity_id: entity
        for platform in async_get_platforms(hass, DOMAIN)
        if platform.config_entry is not None
        and platform.config_entry.entry_id == entry.entry_id
        for entity in platform.entities.values()
    }
    charging_history_coordinator = entry.runtime_data.charging_history_coordinator
    vehicles = []
    for x in entry.runtime_data.vehicles:
        # A paired vehicle stays on the cloud API when its Bluetooth key fails to load.
        router = x.api if isinstance(x.api, VehicleRouter) else None
        charging_history = (
            async_redact_data(
                [
                    serialize_charging_session(session)
                    for session in charging_history_coordinator.data.get(x.vin, [])
                ],
                CHARGING_HISTORY_REDACT,
            )
            if charging_history_coordinator is not None
            and charging_history_coordinator.data is not None
            else None
        )
        vehicles.append(
            {
                "data": async_redact_data(x.coordinator.data, VEHICLE_REDACT),
                "entities": _async_vehicle_entity_sources(entity_entries, entities, x),
                "stream": {
                    "config": x.stream_vehicle.config,
                },
                "bluetooth": async_redact_data(
                    {
                        "paired": x.ble_address is not None,
                        "address": x.ble_address,
                        "backend": "router" if router else "cloud",
                        "in_range": await router.is_healthy() if router else None,
                    },
                    VEHICLE_REDACT,
                ),
                "charging_history": charging_history,
            }
        )
    energysites = [
        {
            # Wall connectors are keyed by DIN, which embeds the serial number
            "live": async_redact_data(
                {
                    **x.live_coordinator.data,
                    "wall_connectors": list(
                        x.live_coordinator.data["wall_connectors"].values()
                    ),
                },
                ENERGY_LIVE_REDACT,
            )
            if x.live_coordinator
            else None,
            "info": async_redact_data(x.info_coordinator.data, ENERGY_INFO_REDACT),
            "history": x.history_coordinator.data if x.history_coordinator else None,
            "local": _local_gateway_payloads(x),
        }
        for x in entry.runtime_data.energysites
    ]

    # Return only the relevant children
    return {
        "vehicles": vehicles,
        "energysites": energysites,
        "scopes": entry.runtime_data.scopes,
    }
