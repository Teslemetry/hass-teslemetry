"""Test the Teslemetry OAuth implementation (custom integration only)."""

from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.teslemetry.const import CLIENT_ID, DOMAIN, TOKEN_URL
from custom_components.teslemetry.oauth import TeslemetryImplementation
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

TOKEN = {
    "access_token": "test_access_token",
    "refresh_token": "test_refresh_token",
    "token_type": "Bearer",
    "expires_in": 60,
}


async def test_token_requests_identify_the_build(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The code exchange and a refresh both send this build's software id and version."""
    aioclient_mock.post(TOKEN_URL, json=TOKEN)
    implementation = TeslemetryImplementation(hass, DOMAIN, CLIENT_ID)
    version = str((await async_get_integration(hass, DOMAIN)).version)

    await implementation.async_resolve_external_data(
        {"code": "abcd", "state": {"redirect_uri": "https://example.com/callback"}}
    )
    await implementation.async_refresh_token(TOKEN)

    assert [call[2]["grant_type"] for call in aioclient_mock.mock_calls] == [
        "authorization_code",
        "refresh_token",
    ]
    for call in aioclient_mock.mock_calls:
        assert call[2]["software_id"] == "home-assistant-marketplace"
        assert call[2]["software_version"] == version
