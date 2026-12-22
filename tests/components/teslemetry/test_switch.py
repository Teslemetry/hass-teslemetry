"""Test the Teslemetry switch platform."""

import asyncio
from collections.abc import Generator
from copy import deepcopy
from datetime import timedelta
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from bleak.exc import BleakError
from cryptography.hazmat.primitives.asymmetric import ec
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from syrupy.assertion import SnapshotAssertion
from tesla_fleet_api.exceptions import (
    BluetoothTimeout,
    InvalidCommand,
    InvalidRequest,
    TeslaFleetError,
)
from tesla_fleet_api.tesla.vehicle.bluetooth import VehicleBluetooth

# pylint: disable-next=no-name-in-module
from tesla_protocol.command.car_server_pb2 import (
    ChargeOnSolarFeature,
    GetChargeOnSolarFeatureResponse,
)

# pylint: disable-next=no-name-in-module
from tesla_protocol.command.vcsec_pb2 import VehicleSleepStatus_E, VehicleStatus
from teslemetry_stream import Signal

from custom_components.teslemetry.const import (
    DOMAIN,
    LABS_CHARGE_ON_SOLAR_FEATURE,
    LOGGER,
)
from custom_components.teslemetry.coordinator import ENERGY_CONFIG_INTERVAL
from homeassistant.components.bluetooth import BluetoothChange
from homeassistant.components.labs import async_update_preview_feature
from homeassistant.components.number import (
    ATTR_VALUE,
    DOMAIN as NUMBER_DOMAIN,
    SERVICE_SET_VALUE,
)
from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from . import (
    assert_entities,
    assert_entities_alt,
    mock_ble_config_entry,
    mock_config_entry,
    refresh_entity,
    reload_platform,
    setup_paired_platform,
    setup_platform,
)
from .const import (
    COMMAND_ERRORS,
    COMMAND_OK,
    CONFIG_JSON_APPLIED,
    METADATA,
    PRODUCTS,
    VEHICLE_DATA_ALT,
    VIN,
)


async def _async_enable_charge_on_solar_preview_feature(hass: HomeAssistant) -> None:
    """Enable the Teslemetry charge-on-solar preview feature."""
    assert await async_setup_component(hass, "labs", {})
    await async_update_preview_feature(hass, DOMAIN, LABS_CHARGE_ON_SOLAR_FEATURE, True)


async def test_switch(
    hass: HomeAssistant,
    snapshot: SnapshotAssertion,
    entity_registry: er.EntityRegistry,
    mock_legacy: AsyncMock,
) -> None:
    """Tests that the switch entities are correct."""

    entry = await setup_platform(hass, [Platform.SWITCH])
    assert_entities(hass, entry.entry_id, entity_registry, snapshot)


async def test_switch_alt(
    hass: HomeAssistant,
    snapshot: SnapshotAssertion,
    entity_registry: er.EntityRegistry,
    mock_vehicle_data: AsyncMock,
    mock_legacy: AsyncMock,
) -> None:
    """Tests that the switch entities are correct."""

    mock_vehicle_data.return_value = VEHICLE_DATA_ALT
    entry = await setup_platform(hass, [Platform.SWITCH])
    assert_entities_alt(hass, entry.entry_id, entity_registry, snapshot)


@pytest.mark.parametrize(
    ("config", "created"),
    [
        pytest.param({"car_type": "models"}, False, id="models"),
        pytest.param({"car_type": "models2"}, False, id="models2"),
        pytest.param({"car_type": "modelx"}, False, id="modelx"),
        pytest.param({"car_type": "model3"}, True, id="model3"),
        pytest.param({"car_type": "tamarind"}, True, id="tamarind"),
        pytest.param({}, True, id="missing"),
    ],
)
async def test_auto_steering_wheel_heat_car_type(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_metadata: AsyncMock,
    config: dict[str, str],
    created: bool,
) -> None:
    """Older Model S and X reject the auto steering wheel heat command."""
    metadata = deepcopy(METADATA)
    metadata["vehicles"][VIN]["config"] = config
    mock_metadata.return_value = metadata

    await setup_platform(hass, [Platform.SWITCH])

    assert (
        entity_registry.async_get_entity_id(
            SWITCH_DOMAIN,
            "teslemetry",
            f"{VIN}-climate_state_auto_steering_wheel_heat",
        )
        is not None
    ) is created


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.parametrize(
    ("name", "on", "off"),
    [
        ("test_charge", "Vehicle.charge_start", "Vehicle.charge_stop"),
        (
            "test_auto_seat_climate_left",
            "Vehicle.remote_auto_seat_climate_request",
            "Vehicle.remote_auto_seat_climate_request",
        ),
        (
            "test_auto_seat_climate_right",
            "Vehicle.remote_auto_seat_climate_request",
            "Vehicle.remote_auto_seat_climate_request",
        ),
        (
            "test_auto_steering_wheel_heater",
            "Vehicle.remote_auto_steering_wheel_heat_climate_request",
            "Vehicle.remote_auto_steering_wheel_heat_climate_request",
        ),
        (
            "test_defrost",
            "Vehicle.set_preconditioning_max",
            "Vehicle.set_preconditioning_max",
        ),
        (
            "energy_site_storm_watch",
            "EnergySite.storm_mode",
            "EnergySite.storm_mode",
        ),
        (
            "energy_site_allow_charging_from_grid",
            "EnergySite.grid_import_export",
            "EnergySite.grid_import_export",
        ),
        (
            "test_sentry_mode",
            "Vehicle.set_sentry_mode",
            "Vehicle.set_sentry_mode",
        ),
    ],
)
async def test_switch_services(
    hass: HomeAssistant, name: str, on: str, off: str
) -> None:
    """Tests that the switch service calls work."""

    await setup_platform(hass, [Platform.SWITCH])

    entity_id = f"switch.{name}"
    with patch(
        f"tesla_fleet_api.teslemetry.{on}",
        return_value=COMMAND_OK,
    ) as call:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: entity_id},
            blocking=True,
        )
        state = hass.states.get(entity_id)
        assert state.state == STATE_ON
        call.assert_called_once()

    with patch(
        f"tesla_fleet_api.teslemetry.{off}",
        return_value=COMMAND_OK,
    ) as call:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: entity_id},
            blocking=True,
        )
        state = hass.states.get(entity_id)
        assert state.state == STATE_OFF
        call.assert_called_once()


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.parametrize("response", COMMAND_ERRORS)
async def test_switch_command_errors(hass: HomeAssistant, response: dict) -> None:
    """Tests that vehicle command failures raise HomeAssistantError."""

    await setup_platform(hass, [Platform.SWITCH])

    with (
        patch(
            "tesla_fleet_api.teslemetry.Vehicle.charge_start",
            return_value=response,
        ),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.test_charge"},
            blocking=True,
        )


@pytest.mark.parametrize(
    ("service", "method", "reason", "expected"),
    [
        pytest.param(
            SERVICE_TURN_ON,
            "Vehicle.charge_start",
            "is_charging",
            STATE_ON,
            id="charge_start_is_charging",
        ),
        pytest.param(
            SERVICE_TURN_OFF,
            "Vehicle.charge_stop",
            "not_charging",
            STATE_OFF,
            id="charge_stop_not_charging",
        ),
    ],
)
async def test_switch_charge_accepted_reason(
    hass: HomeAssistant, service: str, method: str, reason: str, expected: str
) -> None:
    """Tests that charge commands already in the requested state do not raise."""

    await setup_platform(hass, [Platform.SWITCH])

    with patch(
        f"tesla_fleet_api.teslemetry.{method}",
        return_value={"response": {"result": False, "reason": reason}},
    ) as call:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            service,
            {ATTR_ENTITY_ID: "switch.test_charge"},
            blocking=True,
        )
    call.assert_called_once()
    assert hass.states.get("switch.test_charge").state == expected


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.parametrize(
    ("side_effect", "message"),
    [
        pytest.param(
            InvalidCommand,
            "Command returned exception: The data request or command is unknown.",
            id="no_data",
        ),
        pytest.param(
            InvalidRequest(
                {"error": "invalid_request", "error_description": "detail from server"}
            ),
            "Command returned exception: detail from server",
            id="error_description",
        ),
        pytest.param(
            InvalidRequest(
                {
                    "response": None,
                    "error": "vehicle rejected the command",
                    "error_description": "",
                }
            ),
            "Command returned exception: vehicle rejected the command",
            id="error",
        ),
        pytest.param(
            InvalidCommand({"error": "invalid_command", "error_description": ""}),
            "Command returned exception: The data request or command is unknown.",
            id="error_is_key",
        ),
        pytest.param(
            InvalidRequest({"response": None}),
            "Command returned exception: The request body is not valid",
            id="no_error_detail",
        ),
    ],
)
async def test_switch_command_exception(
    hass: HomeAssistant,
    side_effect: type[TeslaFleetError] | TeslaFleetError,
    message: str,
) -> None:
    """Tests that an energy command SDK exception raises HomeAssistantError."""

    await setup_platform(hass, [Platform.SWITCH])

    with (
        patch(
            "tesla_fleet_api.teslemetry.EnergySite.storm_mode",
            side_effect=side_effect,
        ),
        pytest.raises(HomeAssistantError, match=f"^{message}$"),
    ):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.energy_site_storm_watch"},
            blocking=True,
        )


async def test_switch_streaming(
    hass: HomeAssistant,
    mock_vehicle_data: AsyncMock,
    mock_add_listener: AsyncMock,
) -> None:
    """Tests that the switch entities with streaming are correct."""

    entry = await setup_platform(hass, [Platform.SWITCH])

    # Stream update
    mock_add_listener.send(
        {
            "vin": VEHICLE_DATA_ALT["response"]["vin"],
            "data": {
                Signal.SENTRY_MODE: "SentryModeStateIdle",
                Signal.AUTO_SEAT_CLIMATE_LEFT: True,
                Signal.AUTO_SEAT_CLIMATE_RIGHT: False,
                Signal.HVAC_STEERING_WHEEL_HEAT_AUTO: True,
                Signal.DEFROST_MODE: "DefrostModeStateOff",
                Signal.DETAILED_CHARGE_STATE: "DetailedChargeStateCharging",
            },
            "createdAt": "2024-10-04T10:45:17.537Z",
        }
    )
    await hass.async_block_till_done()

    # Reload the entry
    await reload_platform(hass, entry, [Platform.SWITCH])

    # Assert the entities restored their values with concrete assertions
    assert hass.states.get("switch.test_sentry_mode").state == STATE_ON
    assert hass.states.get("switch.test_auto_seat_climate_left").state == STATE_ON
    assert hass.states.get("switch.test_auto_seat_climate_right").state == STATE_OFF
    assert hass.states.get("switch.test_auto_steering_wheel_heater").state == STATE_ON
    assert hass.states.get("switch.test_defrost").state == STATE_OFF
    assert hass.states.get("switch.test_charge").state == STATE_ON


@pytest.mark.parametrize(
    ("mode", "state"),
    [
        ("DefrostModeStateOff", STATE_OFF),
        ("DefrostModeStateNormal", STATE_ON),
        ("DefrostModeStateMax", STATE_ON),
        ("DefrostModeStateAutoDefog", STATE_OFF),
        ("DefrostModeStateUnknown", STATE_OFF),
    ],
)
async def test_switch_streaming_defrost(
    hass: HomeAssistant,
    mock_vehicle_data: AsyncMock,
    mock_add_listener: AsyncMock,
    mode: str,
    state: str,
) -> None:
    """Tests that only the defrost modes the switch controls read as on."""

    await setup_platform(hass, [Platform.SWITCH])

    mock_add_listener.send(
        {
            "vin": VEHICLE_DATA_ALT["response"]["vin"],
            "data": {Signal.DEFROST_MODE: mode},
            "createdAt": "2024-10-04T10:45:17.537Z",
        }
    )
    await hass.async_block_till_done()

    assert hass.states.get("switch.test_defrost").state == state


async def test_charge_on_solar_switch_disabled_by_default(
    hass: HomeAssistant,
) -> None:
    """Test charge-on-solar switch is disabled by default."""
    await setup_platform(hass, [Platform.SWITCH])

    assert hass.states.get("switch.test_charge_on_solar") is None


async def test_charge_on_solar_switch_enabled_by_labs(
    hass: HomeAssistant,
) -> None:
    """Test charge-on-solar switch appears when Labs feature is enabled."""
    await _async_enable_charge_on_solar_preview_feature(hass)
    await setup_platform(hass, [Platform.SWITCH])

    assert (state := hass.states.get("switch.test_charge_on_solar")) is not None
    assert state.attributes["assumed_state"] is True


@pytest.mark.parametrize(
    ("service", "enabled", "expected_state"),
    [
        (SERVICE_TURN_ON, True, STATE_ON),
        (SERVICE_TURN_OFF, False, STATE_OFF),
    ],
)
async def test_charge_on_solar_switch_services(
    hass: HomeAssistant,
    service: str,
    enabled: bool,
    expected_state: str,
) -> None:
    """Test charge-on-solar switch service calls use the default lower limit."""
    await _async_enable_charge_on_solar_preview_feature(hass)

    with patch("teslemetry_stream.TeslemetryStreamVehicle.listen_ChargeLimitSoc") as (
        listener
    ):
        listener.return_value = lambda: None
        entry = await setup_platform(hass, [Platform.SWITCH])

        for call in listener.call_args_list:
            call.args[0](91)

        with patch(
            "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
            return_value=COMMAND_OK,
        ) as command:
            await hass.services.async_call(
                SWITCH_DOMAIN,
                service,
                {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
                blocking=True,
            )
            command.assert_called_once_with(
                enabled=enabled,
                lower_charge_limit=20,
                upper_charge_limit=91,
            )

        assert (state := hass.states.get("switch.test_charge_on_solar")) is not None
        assert state.state == expected_state
        assert state.attributes["assumed_state"] is True

        await reload_platform(hass, entry, [Platform.SWITCH])

        assert (restored := hass.states.get("switch.test_charge_on_solar")) is not None
        assert restored.state == expected_state
        assert restored.attributes["assumed_state"] is True


async def test_charge_on_solar_switch_services_polling(
    hass: HomeAssistant,
    mock_legacy: AsyncMock,
) -> None:
    """Test charge-on-solar switch service calls fetch the polled charge limit."""
    await _async_enable_charge_on_solar_preview_feature(hass)
    await setup_platform(hass, [Platform.SWITCH])

    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
            blocking=True,
        )
        command.assert_called_once_with(
            enabled=True,
            lower_charge_limit=20,
            upper_charge_limit=80,
        )

    assert (state := hass.states.get("switch.test_charge_on_solar")) is not None
    assert state.state == STATE_ON


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "mock_old_firmware")
async def test_charge_on_solar_switch_services_old_firmware(
    hass: HomeAssistant,
) -> None:
    """Test a non-polling vehicle below the streaming firmware still fetches the polled charge limit."""
    await _async_enable_charge_on_solar_preview_feature(hass)
    # The charge limit number is the polling entity that reads the coordinator.
    await setup_platform(hass, [Platform.SWITCH, Platform.NUMBER])

    # This vehicle's raw poll flag is off, so its coordinator gets no initial
    # refresh; refresh it so the charge limit is known.
    await refresh_entity(hass, "number.test_charge_limit")

    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
            blocking=True,
        )
        command.assert_called_once_with(
            enabled=True,
            lower_charge_limit=20,
            upper_charge_limit=80,
        )

    assert (state := hass.states.get("switch.test_charge_on_solar")) is not None
    assert state.state == STATE_ON


async def test_charge_on_solar_switch_uses_lower_limit_number(
    hass: HomeAssistant,
) -> None:
    """Test the switch sends the value set on the lower limit number entity."""
    await _async_enable_charge_on_solar_preview_feature(hass)

    with patch("teslemetry_stream.TeslemetryStreamVehicle.listen_ChargeLimitSoc") as (
        listener
    ):
        listener.return_value = lambda: None
        await setup_platform(hass, [Platform.SWITCH, Platform.NUMBER])

        for call in listener.call_args_list:
            call.args[0](91)
        await hass.async_block_till_done()

    await hass.services.async_call(
        NUMBER_DOMAIN,
        SERVICE_SET_VALUE,
        {ATTR_ENTITY_ID: "number.test_charge_on_solar_lower_limit", ATTR_VALUE: 40},
        blocking=True,
    )

    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
            blocking=True,
        )
        command.assert_called_once_with(
            enabled=True,
            lower_charge_limit=40,
            upper_charge_limit=91,
        )


async def test_charge_on_solar_switch_turn_on_uses_restored_charge_limit(
    hass: HomeAssistant,
) -> None:
    """Test turning on after a restart uses the restored charge limit, not a guess."""
    await _async_enable_charge_on_solar_preview_feature(hass)

    with patch("teslemetry_stream.TeslemetryStreamVehicle.listen_ChargeLimitSoc") as (
        listener
    ):
        listener.return_value = lambda: None
        entry = await setup_platform(hass, [Platform.SWITCH])

        for call in listener.call_args_list:
            call.args[0](65)

        await reload_platform(hass, entry, [Platform.SWITCH])

        with patch(
            "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
            return_value=COMMAND_OK,
        ) as command:
            await hass.services.async_call(
                SWITCH_DOMAIN,
                SERVICE_TURN_ON,
                {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
                blocking=True,
            )
            command.assert_called_once_with(
                enabled=True,
                lower_charge_limit=20,
                upper_charge_limit=65,
            )


async def test_charge_on_solar_switch_uses_limit_when_number_disabled(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
) -> None:
    """Test the switch still sends the user's limit once the number entity is registry-disabled."""
    await _async_enable_charge_on_solar_preview_feature(hass)

    with patch("teslemetry_stream.TeslemetryStreamVehicle.listen_ChargeLimitSoc") as (
        listener
    ):
        listener.return_value = lambda: None
        entry = await setup_platform(hass, [Platform.SWITCH, Platform.NUMBER])

        await hass.services.async_call(
            NUMBER_DOMAIN,
            SERVICE_SET_VALUE,
            {
                ATTR_ENTITY_ID: "number.test_charge_on_solar_lower_limit",
                ATTR_VALUE: 35,
            },
            blocking=True,
        )

        entity_registry.async_update_entity(
            "number.test_charge_on_solar_lower_limit",
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        await hass.async_block_till_done()

        await reload_platform(hass, entry, [Platform.SWITCH, Platform.NUMBER])

    assert hass.states.get("number.test_charge_on_solar_lower_limit") is None

    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
            blocking=True,
        )
        command.assert_called_once_with(
            enabled=True,
            lower_charge_limit=35,
            upper_charge_limit=None,
        )


async def test_charge_on_solar_switch_uses_stored_limit_when_number_disabled(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    entity_registry: er.EntityRegistry,
) -> None:
    """Test the switch sends the stored limit after a restart with the number long disabled."""
    await _async_enable_charge_on_solar_preview_feature(hass)
    entry = mock_config_entry()
    entry.add_to_hass(hass)
    # No restore state exists for the disabled number, as once it has expired.
    hass_storage[f"{DOMAIN}.charge_on_solar.{entry.entry_id}"] = {
        "version": 1,
        "data": {VIN: {"enabled": False, "lower_limit": 35, "charge_limit_soc": None}},
    }
    entity_registry.async_get_or_create(
        NUMBER_DOMAIN,
        DOMAIN,
        f"{VIN}-charge_on_solar_lower_limit",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )

    with patch(
        "custom_components.teslemetry.PLATFORMS",
        [Platform.SWITCH, Platform.NUMBER],
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert hass.states.get("number.test_charge_on_solar_lower_limit") is None
    assert (state := hass.states.get("switch.test_charge_on_solar")) is not None
    assert state.state == STATE_OFF

    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
            blocking=True,
        )
        command.assert_called_once_with(
            enabled=True,
            lower_charge_limit=35,
            upper_charge_limit=None,
        )


async def test_charge_on_solar_switch_turn_on_omits_unknown_charge_limit(
    hass: HomeAssistant,
) -> None:
    """Test turning on omits the upper limit rather than guessing when unknown."""
    await _async_enable_charge_on_solar_preview_feature(hass)

    with patch("teslemetry_stream.TeslemetryStreamVehicle.listen_ChargeLimitSoc") as (
        listener
    ):
        listener.return_value = lambda: None
        await setup_platform(hass, [Platform.SWITCH])

        with patch(
            "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
            return_value=COMMAND_OK,
        ) as command:
            await hass.services.async_call(
                SWITCH_DOMAIN,
                SERVICE_TURN_ON,
                {ATTR_ENTITY_ID: "switch.test_charge_on_solar"},
                blocking=True,
            )
            command.assert_called_once_with(
                enabled=True,
                lower_charge_limit=20,
                upper_charge_limit=None,
            )


SWITCH_CHARGE_ON_SOLAR = "switch.test_charge_on_solar"
NUMBER_CHARGE_ON_SOLAR_LOWER_LIMIT = "number.test_charge_on_solar_lower_limit"
AWAKE = VehicleStatus(
    vehicleSleepStatus=VehicleSleepStatus_E.VEHICLE_SLEEP_STATUS_AWAKE
)
ASLEEP = VehicleStatus(
    vehicleSleepStatus=VehicleSleepStatus_E.VEHICLE_SLEEP_STATUS_ASLEEP
)


def _charge_on_solar_reply(enabled: bool, lower_limit: float) -> dict[str, Any]:
    """Return a Bluetooth charge-on-solar reply as the library delivers it."""
    return {
        "response": {
            "result": True,
            "reason": "",
            "getChargeOnSolarFeatureResponse": GetChargeOnSolarFeatureResponse(
                charge_on_solar=ChargeOnSolarFeature(
                    enabled=enabled, lower_charge_limit=lower_limit
                )
            ),
        }
    }


@pytest.fixture
def mock_online_products(mock_products: MagicMock) -> None:
    """List the vehicle as online, so it is known to be awake at setup."""
    products = deepcopy(PRODUCTS)
    products["response"][0]["state"] = "online"
    mock_products.return_value = products


@pytest.fixture
def mock_bluetooth_vehicle(
    mock_online_products: None,
) -> Generator[tuple[AsyncMock, MagicMock]]:
    """Back the paired vehicle with a Bluetooth double that is in range and awake."""
    bluetooth_vehicle = AsyncMock(spec=VehicleBluetooth)
    bluetooth_vehicle.vehicle_state.return_value = AWAKE
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        False, 30
    )
    ble_lookup = MagicMock(return_value=MagicMock())
    with (
        patch(
            "custom_components.teslemetry.async_ble_device_from_address",
            ble_lookup,
        ),
        patch("custom_components.teslemetry.helpers.TeslaBluetooth") as parent,
    ):
        parent.return_value.get_private_key = AsyncMock()
        parent.return_value.vehicles.createBluetooth.return_value = bluetooth_vehicle
        yield bluetooth_vehicle, ble_lookup


async def _async_setup_stored_charge_on_solar(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    entry: MockConfigEntry,
    charge_limit_soc: int | None = 80,
    wait_for_read: bool = True,
) -> None:
    """Set up the charge-on-solar entities with the feature stored as enabled."""
    await _async_enable_charge_on_solar_preview_feature(hass)
    entry.add_to_hass(hass)
    hass_storage[f"{DOMAIN}.charge_on_solar.{entry.entry_id}"] = {
        "version": 1,
        "data": {
            VIN: {
                "enabled": True,
                "lower_limit": 20,
                "charge_limit_soc": charge_limit_soc,
            }
        },
    }
    with patch(
        "custom_components.teslemetry.PLATFORMS",
        [Platform.SWITCH, Platform.NUMBER],
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=wait_for_read)


def _assert_charge_on_solar(
    hass: HomeAssistant, switch_state: str, lower_limit: str
) -> None:
    """Assert the charge-on-solar switch and lower limit number states."""
    assert (switch := hass.states.get(SWITCH_CHARGE_ON_SOLAR)) is not None
    assert switch.state == switch_state
    assert (number := hass.states.get(NUMBER_CHARGE_ON_SOLAR_LOWER_LIMIT)) is not None
    assert number.state == lower_limit


async def test_charge_on_solar_bluetooth_read(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test the settings are read over Bluetooth at setup and take over the stored ones."""
    bluetooth_vehicle, _ = mock_bluetooth_vehicle

    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )

    bluetooth_vehicle.get_charge_on_solar.assert_called_once_with()
    _assert_charge_on_solar(hass, STATE_OFF, "30")


async def test_charge_on_solar_bluetooth_read_caps_lower_limit(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test a lower limit read above the charge limit is capped to it, as the switch sends it."""
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        True, 90
    )
    entry = mock_ble_config_entry()

    await _async_setup_stored_charge_on_solar(hass, hass_storage, entry)

    _assert_charge_on_solar(hass, STATE_ON, "80")
    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: SWITCH_CHARGE_ON_SOLAR},
            blocking=True,
        )
    command.assert_called_once_with(
        enabled=True, lower_charge_limit=80, upper_charge_limit=80
    )
    await hass.async_block_till_done()
    assert (
        hass_storage[f"{DOMAIN}.charge_on_solar.{entry.entry_id}"]["data"][VIN][
            "lower_limit"
        ]
        == 80
    )


async def test_charge_on_solar_bluetooth_read_unknown_charge_limit(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test the lower limit read is taken as is while the charge limit is unknown."""
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        True, 90
    )

    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry(), charge_limit_soc=None
    )

    _assert_charge_on_solar(hass, STATE_ON, "90")


@pytest.mark.parametrize(
    ("in_range", "vehicle_state", "read", "read_count"),
    [
        pytest.param(False, {"return_value": AWAKE}, {}, 0, id="out_of_range"),
        pytest.param(True, {"return_value": ASLEEP}, {}, 0, id="asleep"),
        pytest.param(
            True,
            {"return_value": {"response": {"result": False, "reason": "error"}}},
            {},
            0,
            id="vcsec_error",
        ),
        pytest.param(True, {"side_effect": BleakError}, {}, 0, id="state_error"),
        pytest.param(
            True, {"return_value": AWAKE}, {"side_effect": TimeoutError}, 1, id="error"
        ),
        pytest.param(
            True,
            {"return_value": AWAKE},
            {"side_effect": TeslaFleetError},
            1,
            id="library_error",
        ),
        pytest.param(
            True,
            {"return_value": AWAKE},
            {"return_value": {"response": {"result": False, "reason": ""}}},
            1,
            id="no_settings",
        ),
        pytest.param(
            True,
            {"return_value": AWAKE},
            {
                "return_value": {
                    "response": {
                        "result": True,
                        "reason": "",
                        "getChargeOnSolarFeatureResponse": (
                            GetChargeOnSolarFeatureResponse()
                        ),
                    }
                }
            },
            1,
            id="empty_settings",
        ),
        pytest.param(
            True,
            {"return_value": AWAKE},
            {
                "return_value": {
                    "response": {
                        **_charge_on_solar_reply(False, 30)["response"],
                        "result": False,
                    }
                }
            },
            1,
            id="failed_with_settings",
        ),
    ],
)
async def test_charge_on_solar_bluetooth_read_keeps_settings(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
    in_range: bool,
    vehicle_state: dict[str, Any],
    read: dict[str, Any],
    read_count: int,
) -> None:
    """Test the stored settings are kept, never woken for, when Bluetooth cannot read them.

    An unreadable vehicle is routine, so it must not be logged as an error.
    """
    bluetooth_vehicle, ble_lookup = mock_bluetooth_vehicle
    ble_lookup.return_value = MagicMock() if in_range else None
    bluetooth_vehicle.vehicle_state.configure_mock(**vehicle_state)
    bluetooth_vehicle.get_charge_on_solar.configure_mock(**read)

    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )

    assert bluetooth_vehicle.get_charge_on_solar.call_count == read_count
    bluetooth_vehicle.wake_up.assert_not_called()
    _assert_charge_on_solar(hass, STATE_ON, "20")
    assert not [
        record
        for record in caplog.records
        if record.levelno >= logging.ERROR
        or (record.name == LOGGER.name and record.levelno >= logging.WARNING)
    ]


@pytest.mark.usefixtures("mock_online_products")
async def test_charge_on_solar_bluetooth_read_never_wakes_car_falling_asleep(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
) -> None:
    """Test a car that falls asleep after reporting awake is not woken for the read.

    The wake happens inside the Bluetooth library, so this runs the real backend
    with only its radio stood in: the security computer reports awake, then asleep,
    and the asleep infotainment computer answers nothing.
    """
    bluetooth_vehicle = VehicleBluetooth(
        MagicMock(),
        VIN,
        key=ec.generate_private_key(ec.SECP256R1()),
        keepalive_interval=None,
    )
    states = iter([AWAKE])
    with (
        patch.object(
            bluetooth_vehicle,
            "vehicle_state",
            AsyncMock(side_effect=lambda: next(states, ASLEEP)),
        ),
        patch.object(bluetooth_vehicle, "_send", side_effect=BluetoothTimeout),
        # The library waits this long for a booting infotainment computer.
        patch.object(bluetooth_vehicle, "_infotainment_boot_timeout", 0.1),
        patch.object(bluetooth_vehicle, "connect_if_needed"),
        patch.object(bluetooth_vehicle, "wake_up") as wake_up,
        patch(
            "custom_components.teslemetry.async_ble_device_from_address",
            return_value=MagicMock(),
        ),
        patch("custom_components.teslemetry.helpers.TeslaBluetooth") as parent,
    ):
        parent.return_value.get_private_key = AsyncMock()
        parent.return_value.vehicles.createBluetooth.return_value = bluetooth_vehicle
        await _async_setup_stored_charge_on_solar(
            hass, hass_storage, mock_ble_config_entry()
        )

    wake_up.assert_not_called()
    _assert_charge_on_solar(hass, STATE_ON, "20")


async def test_charge_on_solar_bluetooth_read_interval(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test the settings are read over Bluetooth again every 20 minutes."""
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        True, 45
    )

    freezer.tick(timedelta(minutes=19))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert bluetooth_vehicle.get_charge_on_solar.call_count == 1
    _assert_charge_on_solar(hass, STATE_OFF, "30")

    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert bluetooth_vehicle.get_charge_on_solar.call_count == 2
    _assert_charge_on_solar(hass, STATE_ON, "45")


async def _async_start_slow_read(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    bluetooth_vehicle: AsyncMock,
    reply: dict[str, Any],
) -> asyncio.Event:
    """Start the read due after 20 minutes, returning the event that lets it finish."""
    read_started = asyncio.Event()
    release_read = asyncio.Event()

    async def slow_read() -> dict[str, Any]:
        read_started.set()
        await release_read.wait()
        return reply

    bluetooth_vehicle.get_charge_on_solar.side_effect = slow_read
    freezer.tick(timedelta(minutes=20))
    async_fire_time_changed(hass)
    async with asyncio.timeout(10):
        await read_started.wait()
    return release_read


async def test_charge_on_solar_command_during_bluetooth_read(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test a command waits for a running Bluetooth read, then wins over it.

    The one-queue plan for commands and reads: a running read always finishes.
    """
    bluetooth_vehicle, ble_lookup = mock_bluetooth_vehicle
    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )
    release_read = await _async_start_slow_read(
        hass, freezer, bluetooth_vehicle, _charge_on_solar_reply(False, 45)
    )

    # The vehicle leaves Bluetooth range, so the command goes over the cloud.
    ble_lookup.return_value = None
    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        turn_on = hass.async_create_task(
            hass.services.async_call(
                SWITCH_DOMAIN,
                SERVICE_TURN_ON,
                {ATTR_ENTITY_ID: SWITCH_CHARGE_ON_SOLAR},
                blocking=True,
            )
        )
        for _ in range(20):
            await asyncio.sleep(0)
        command.assert_not_called()
        release_read.set()
        await turn_on

    # The command keeps the lower limit the read found in the vehicle.
    command.assert_called_once_with(
        enabled=True, lower_charge_limit=45, upper_charge_limit=80
    )
    _assert_charge_on_solar(hass, STATE_ON, "45")


@pytest.mark.parametrize(
    ("read_enabled", "sent", "switch_state"),
    [
        pytest.param(
            True,
            [{"enabled": True, "lower_charge_limit": 35, "upper_charge_limit": 80}],
            STATE_ON,
            id="on",
        ),
        # Turned off in the Tesla app: a new lower limit must not turn it on again.
        pytest.param(False, [], STATE_OFF, id="turned_off"),
    ],
)
async def test_charge_on_solar_lower_limit_during_bluetooth_read(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
    read_enabled: bool,
    sent: list[dict[str, Any]],
    switch_state: str,
) -> None:
    """Test a lower limit change waits for a running Bluetooth read, then wins over it.

    The one-queue plan for commands and reads: a running read always finishes.
    """
    bluetooth_vehicle, ble_lookup = mock_bluetooth_vehicle
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        True, 30
    )
    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )
    release_read = await _async_start_slow_read(
        hass, freezer, bluetooth_vehicle, _charge_on_solar_reply(read_enabled, 45)
    )

    # The vehicle leaves Bluetooth range, so the command goes over the cloud.
    ble_lookup.return_value = None
    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        return_value=COMMAND_OK,
    ) as command:
        set_value = hass.async_create_task(
            hass.services.async_call(
                NUMBER_DOMAIN,
                SERVICE_SET_VALUE,
                {ATTR_ENTITY_ID: NUMBER_CHARGE_ON_SOLAR_LOWER_LIMIT, ATTR_VALUE: 35},
                blocking=True,
            )
        )
        for _ in range(20):
            await asyncio.sleep(0)
        command.assert_not_called()
        release_read.set()
        await set_value

    assert [call.kwargs for call in command.call_args_list] == sent
    _assert_charge_on_solar(hass, switch_state, "35")


@pytest.mark.parametrize("in_range", [True, False], ids=["in_range", "out_of_range"])
@pytest.mark.parametrize(
    ("setup_reply", "domain", "service", "data", "sent", "lower_limit"),
    [
        pytest.param(
            _charge_on_solar_reply(False, 30),
            SWITCH_DOMAIN,
            SERVICE_TURN_ON,
            {ATTR_ENTITY_ID: SWITCH_CHARGE_ON_SOLAR},
            {"enabled": True, "lower_charge_limit": 30, "upper_charge_limit": 80},
            30,
            id="switch",
        ),
        pytest.param(
            _charge_on_solar_reply(True, 30),
            NUMBER_DOMAIN,
            SERVICE_SET_VALUE,
            {ATTR_ENTITY_ID: NUMBER_CHARGE_ON_SOLAR_LOWER_LIMIT, ATTR_VALUE: 35},
            {"enabled": True, "lower_charge_limit": 35, "upper_charge_limit": 80},
            35,
            id="lower_limit",
        ),
    ],
)
async def test_charge_on_solar_bluetooth_read_due_during_command(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
    in_range: bool,
    setup_reply: dict[str, Any],
    domain: str,
    service: str,
    data: dict[str, Any],
    sent: dict[str, Any],
    lower_limit: int,
) -> None:
    """Test a read due during a slow command runs after it.

    Run any earlier, the car would answer with its settings from before the command,
    which must not replace the settings the command just sent. The command always
    goes over the cloud, so the router queues it whether or not the car is in range.
    """
    bluetooth_vehicle, ble_lookup = mock_bluetooth_vehicle
    bluetooth_vehicle.get_charge_on_solar.return_value = setup_reply
    entry = mock_ble_config_entry()
    await _async_setup_stored_charge_on_solar(hass, hass_storage, entry)
    command_started = asyncio.Event()
    release_command = asyncio.Event()
    car_reply = setup_reply

    async def slow_command(**kwargs: Any) -> dict[str, Any]:
        nonlocal car_reply
        command_started.set()
        await release_command.wait()
        car_reply = _charge_on_solar_reply(
            kwargs["enabled"], kwargs["lower_charge_limit"]
        )
        return COMMAND_OK

    async def read() -> dict[str, Any]:
        return car_reply

    bluetooth_vehicle.get_charge_on_solar.side_effect = read
    ble_lookup.return_value = MagicMock() if in_range else None
    with patch(
        "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
        side_effect=slow_command,
    ) as command:
        call = hass.async_create_task(
            hass.services.async_call(domain, service, data, blocking=True)
        )
        await command_started.wait()
        ble_lookup.return_value = MagicMock()
        freezer.tick(timedelta(minutes=20))
        async_fire_time_changed(hass)
        for _ in range(20):
            await asyncio.sleep(0)
        assert bluetooth_vehicle.get_charge_on_solar.call_count == 1
        release_command.set()
        await call
        await hass.async_block_till_done(wait_background_tasks=True)
        # Fire the store's delayed write.
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    command.assert_called_once_with(**sent)
    assert bluetooth_vehicle.get_charge_on_solar.call_count == 2
    _assert_charge_on_solar(hass, STATE_ON, str(lower_limit))
    assert hass_storage[f"{DOMAIN}.charge_on_solar.{entry.entry_id}"]["data"][VIN] == {
        "enabled": True,
        "lower_limit": lower_limit,
        "charge_limit_soc": 80,
    }


def _state_event(state: str) -> dict[str, Any]:
    """Return a stream event reporting the vehicle's state."""
    return {"vin": VIN, "createdAt": "2026-12-19T00:00:00.000Z", "state": state}


def _connectivity_event(interface: str, status: str) -> dict[str, Any]:
    """Return a stream event reporting one of the vehicle's networks."""
    return {
        "vin": VIN,
        "createdAt": "2026-12-19T00:00:00.000Z",
        "networkInterface": interface,
        "status": status,
    }


@pytest.mark.parametrize(
    ("asleep", "awake"),
    [
        pytest.param([_state_event("asleep")], _state_event("online"), id="state"),
        pytest.param(
            [
                _connectivity_event("cellular", "DISCONNECTED"),
                _connectivity_event("wifi", "DISCONNECTED"),
            ],
            _connectivity_event("cellular", "CONNECTED"),
            id="cellular",
        ),
        pytest.param(
            [
                _connectivity_event("cellular", "DISCONNECTED"),
                _connectivity_event("wifi", "DISCONNECTED"),
            ],
            _connectivity_event("wifi", "CONNECTED"),
            id="wifi",
        ),
    ],
)
async def test_charge_on_solar_bluetooth_read_follows_stream(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_add_listener: MagicMock,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
    asleep: list[dict[str, Any]],
    awake: dict[str, Any],
) -> None:
    """Test a car the stream shows asleep is left alone, and read once it wakes.

    The one-queue plan: the stream's state and connectivity tell the router when the
    car is awake.
    """
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )
    bluetooth_vehicle.vehicle_state.reset_mock()
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        True, 45
    )

    for event in asleep:
        mock_add_listener.send(event)
    freezer.tick(timedelta(minutes=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    bluetooth_vehicle.vehicle_state.assert_not_called()
    _assert_charge_on_solar(hass, STATE_OFF, "30")

    mock_add_listener.send(awake)
    await hass.async_block_till_done(wait_background_tasks=True)
    _assert_charge_on_solar(hass, STATE_ON, "45")


async def test_charge_on_solar_bluetooth_read_survives_network_swap(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_add_listener: MagicMock,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test an awake car that only loses one network keeps being read.

    The one-queue plan: either network connected means the car is awake.
    """
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    await _async_setup_stored_charge_on_solar(
        hass, hass_storage, mock_ble_config_entry()
    )
    bluetooth_vehicle.get_charge_on_solar.return_value = _charge_on_solar_reply(
        True, 45
    )

    mock_add_listener.send(_connectivity_event("wifi", "CONNECTED"))
    mock_add_listener.send(_connectivity_event("cellular", "DISCONNECTED"))
    freezer.tick(timedelta(minutes=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    _assert_charge_on_solar(hass, STATE_ON, "45")


@pytest.mark.parametrize(
    ("away", "reads"),
    [
        pytest.param(timedelta(minutes=19), 1, id="edge_of_range"),
        pytest.param(timedelta(minutes=20), 2, id="came_home"),
    ],
)
async def test_charge_on_solar_bluetooth_read_on_return_to_range(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
    away: timedelta,
    reads: int,
) -> None:
    """Test an awake car is read when it comes home, but not each time it flickers.

    The one-queue plan: coming into Bluetooth range queues the reads. Reading more
    often than a car needs to fall asleep would keep one parked at the edge awake.
    """
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    with (
        patch(
            "custom_components.teslemetry.bluetooth.async_address_present",
            return_value=True,
        ),
        patch(
            "custom_components.teslemetry.bluetooth.async_register_callback"
        ) as register_seen,
        patch(
            "custom_components.teslemetry.bluetooth.async_track_unavailable"
        ) as register_gone,
    ):
        await _async_setup_stored_charge_on_solar(
            hass, hass_storage, mock_ble_config_entry()
        )
    seen = register_seen.call_args.args[1]
    gone = register_gone.call_args.args[1]
    assert bluetooth_vehicle.get_charge_on_solar.call_count == 1

    left = 1000.0
    gone(MagicMock(time=left))
    # Only the first advertisement after the absence is a return.
    for seconds in (0, 1):
        seen(
            MagicMock(time=left + away.total_seconds() + seconds),
            BluetoothChange.ADVERTISEMENT,
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    assert bluetooth_vehicle.get_charge_on_solar.call_count == reads


async def test_unload_waits_for_bluetooth_read(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test unloading lets a running read finish before closing the Bluetooth link.

    A read still running after the disconnect would open the link again and leave it
    open, which can keep the vehicle awake.
    """
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    entry = mock_ble_config_entry()
    await _async_setup_stored_charge_on_solar(hass, hass_storage, entry)
    release_read = await _async_start_slow_read(
        hass, freezer, bluetooth_vehicle, _charge_on_solar_reply(True, 45)
    )

    unload = hass.async_create_task(hass.config_entries.async_unload(entry.entry_id))
    for _ in range(20):
        await asyncio.sleep(0)
    bluetooth_vehicle.disconnect.assert_not_called()

    release_read.set()
    assert await unload
    bluetooth_vehicle.disconnect.assert_awaited_once()


async def test_charge_on_solar_bluetooth_read_survives_restart(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test settings read over Bluetooth are kept over a reload with the vehicle out of range."""
    bluetooth_vehicle, ble_lookup = mock_bluetooth_vehicle
    entry = mock_ble_config_entry()
    await _async_setup_stored_charge_on_solar(hass, hass_storage, entry)
    _assert_charge_on_solar(hass, STATE_OFF, "30")

    ble_lookup.return_value = None
    with patch(
        "custom_components.teslemetry.PLATFORMS",
        [Platform.SWITCH, Platform.NUMBER],
    ):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert bluetooth_vehicle.get_charge_on_solar.call_count == 1
    _assert_charge_on_solar(hass, STATE_OFF, "30")


async def test_charge_on_solar_slow_bluetooth_read_does_not_hold_up_setup(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_bluetooth_vehicle: tuple[AsyncMock, MagicMock],
) -> None:
    """Test setup finishes with the stored settings while the first read is unanswered."""
    bluetooth_vehicle, _ = mock_bluetooth_vehicle
    read_started = asyncio.Event()
    release_read = asyncio.Event()

    async def slow_read() -> dict[str, Any]:
        read_started.set()
        await release_read.wait()
        return _charge_on_solar_reply(False, 30)

    bluetooth_vehicle.get_charge_on_solar.side_effect = slow_read
    entry = mock_ble_config_entry()

    # Bounded so a setup that waits for the read fails instead of hanging.
    async with asyncio.timeout(10):
        await _async_setup_stored_charge_on_solar(
            hass, hass_storage, entry, wait_for_read=False
        )

    assert read_started.is_set()
    assert entry.state is ConfigEntryState.LOADED
    _assert_charge_on_solar(hass, STATE_ON, "20")

    release_read.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    _assert_charge_on_solar(hass, STATE_OFF, "30")


async def test_charge_on_solar_never_read_over_cloud(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test a vehicle without Bluetooth never pays for a cloud read of the settings."""
    with patch("tesla_fleet_api.teslemetry.Vehicle.get_charge_on_solar") as cloud_read:
        await _async_setup_stored_charge_on_solar(
            hass, hass_storage, mock_config_entry()
        )
        with patch(
            "tesla_fleet_api.teslemetry.Vehicle.charge_on_solar",
            return_value=COMMAND_OK,
        ):
            await hass.services.async_call(
                SWITCH_DOMAIN,
                SERVICE_TURN_OFF,
                {ATTR_ENTITY_ID: SWITCH_CHARGE_ON_SOLAR},
                blocking=True,
            )
        freezer.tick(timedelta(hours=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    cloud_read.assert_not_called()
    _assert_charge_on_solar(hass, STATE_OFF, "20")


async def test_disable_charge_on_solar_preview_removes_registry_entries(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
) -> None:
    """Test disabling preview removes charge-on-solar switch from entity registry."""
    await _async_enable_charge_on_solar_preview_feature(hass)
    entry = await setup_platform(hass, [Platform.SWITCH])

    assert entity_registry.async_get("switch.test_charge_on_solar") is not None

    with patch.object(hass.config_entries, "async_schedule_reload"):
        await async_update_preview_feature(
            hass, DOMAIN, LABS_CHARGE_ON_SOLAR_FEATURE, False
        )
        await hass.async_block_till_done()

    await reload_platform(hass, entry, [Platform.SWITCH])

    assert entity_registry.async_get("switch.test_charge_on_solar") is None


SOLAR_CURTAILMENT_ENTITY_ID = "switch.energy_site_solar_curtailment"


async def test_solar_curtailment_switch_unknown_from_cloud(hass: HomeAssistant) -> None:
    """Test solar curtailment is unknown when only cloud site_info reports the site."""
    await setup_platform(hass, [Platform.SWITCH])

    assert hass.states.get(SOLAR_CURTAILMENT_ENTITY_ID).state == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("service", "enabled", "expected_state"),
    [
        pytest.param(SERVICE_TURN_ON, True, STATE_ON, id="turn_on"),
        pytest.param(SERVICE_TURN_OFF, False, STATE_OFF, id="turn_off"),
    ],
)
async def test_solar_curtailment_switch_cloud(
    hass: HomeAssistant, service: str, enabled: bool, expected_state: str
) -> None:
    """Test solar curtailment is sent through Teslemetry for a paired site."""
    await setup_platform(hass, [Platform.SWITCH])

    with patch(
        "tesla_fleet_api.teslemetry.EnergySite.set_on_grid_solar_curtailment",
        return_value=CONFIG_JSON_APPLIED,
    ) as call:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            service,
            {ATTR_ENTITY_ID: SOLAR_CURTAILMENT_ENTITY_ID},
            blocking=True,
        )
    call.assert_awaited_once_with(enabled)
    assert hass.states.get(SOLAR_CURTAILMENT_ENTITY_ID).state == expected_state


@pytest.mark.parametrize(
    ("service", "enabled", "expected_state"),
    [
        pytest.param(SERVICE_TURN_ON, True, STATE_ON, id="turn_on"),
        pytest.param(SERVICE_TURN_OFF, False, STATE_OFF, id="turn_off"),
    ],
)
async def test_solar_curtailment_switch_local(
    hass: HomeAssistant, service: str, enabled: bool, expected_state: str
) -> None:
    """Test solar curtailment is sent to the local gateway of a site with local control."""
    await setup_paired_platform(hass, [Platform.SWITCH])

    with (
        patch(
            "tesla_fleet_api.tesla.powerwall.PowerwallEnergySite.set_on_grid_solar_curtailment",
            return_value=CONFIG_JSON_APPLIED,
        ) as local,
        patch(
            "tesla_fleet_api.teslemetry.EnergySite.set_on_grid_solar_curtailment"
        ) as cloud,
    ):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            service,
            {ATTR_ENTITY_ID: SOLAR_CURTAILMENT_ENTITY_ID},
            blocking=True,
        )
    local.assert_awaited_once_with(enabled)
    cloud.assert_not_called()
    assert hass.states.get(SOLAR_CURTAILMENT_ENTITY_ID).state == expected_state


@pytest.mark.parametrize(
    ("enabled", "expected_state"),
    [pytest.param(True, STATE_ON, id="on"), pytest.param(False, STATE_OFF, id="off")],
)
async def test_solar_curtailment_switch_from_local_config(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_powerwall_local_config: AsyncMock,
    enabled: bool,
    expected_state: str,
) -> None:
    """Test solar curtailment follows the local gateway's config.json."""
    mock_powerwall_local_config.return_value = {
        "on_grid_solar_curtailment_enabled": enabled
    }
    await setup_paired_platform(hass, [Platform.SWITCH])

    freezer.tick(ENERGY_CONFIG_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert hass.states.get(SOLAR_CURTAILMENT_ENTITY_ID).state == expected_state
