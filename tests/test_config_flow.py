"""Tests for the config and options flow."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.trafiklab_vehicles.const import (
    CONF_CENTER,
    CONF_LINES,
    CONF_MODES,
    CONF_OPERATOR,
    CONF_RADIUS,
    CONF_REALTIME_KEY,
    CONF_SCAN_INTERVAL,
    CONF_STATIC_KEY,
    DOMAIN,
)

from .const import FEED, REALTIME_URL

USER_INPUT = {CONF_REALTIME_KEY: " rt-key ", CONF_STATIC_KEY: "st-key", CONF_OPERATOR: "SL"}
AREA_INPUT = {
    CONF_CENTER: "zone.home",
    CONF_RADIUS: 2.5,
    CONF_MODES: ["bus", "tram"],
    CONF_LINES: ["676", " "],
    CONF_SCAN_INTERVAL: 60,
}


@pytest.fixture(autouse=True)
def no_setup():
    """Do not set up the entry after the flow."""
    with patch("custom_components.trafiklab_vehicles.async_setup_entry", return_value=True):
        yield


async def test_full_flow(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The user enters keys, then the area."""
    aioclient_mock.get(REALTIME_URL, content=FEED)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "area"
    assert aioclient_mock.call_count == 1
    assert aioclient_mock.mock_calls[0][1].query["key"] == "rt-key"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], AREA_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"SL (Stockholm) near {hass.config.location_name}"
    assert result["data"] == {
        CONF_REALTIME_KEY: "rt-key",
        CONF_STATIC_KEY: "st-key",
        CONF_OPERATOR: "sl",
    }
    assert result["options"] == {
        CONF_CENTER: "zone.home",
        CONF_RADIUS: 2.5,
        CONF_MODES: ["bus", "tram"],
        CONF_LINES: ["676"],
        CONF_SCAN_INTERVAL: 60,
    }
    assert result["result"].unique_id == "sl_zone.home"


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, "invalid_auth"),
        (403, "invalid_auth"),
        (404, "unknown_operator"),
        (429, "rate_limited"),
        (500, "cannot_connect"),
    ],
)
async def test_user_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, status: int, error: str
) -> None:
    """HTTP errors show on the form, and the user can retry."""
    aioclient_mock.get(REALTIME_URL, status=status)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, content=FEED)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["step_id"] == "area"


async def test_timeout(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A timeout is cannot_connect."""
    aioclient_mock.get(REALTIME_URL, exc=TimeoutError())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """The same operator and centre cannot be added twice."""
    config_entry.add_to_hass(hass)
    aioclient_mock.get(REALTIME_URL, content=FEED)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], AREA_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """New keys replace the old ones."""
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    aioclient_mock.get(REALTIME_URL, status=401)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REALTIME_KEY: "bad", CONF_STATIC_KEY: "st2"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, content=FEED)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_REALTIME_KEY: "new", CONF_STATIC_KEY: "st2"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_REALTIME_KEY] == "new"
    assert config_entry.data[CONF_STATIC_KEY] == "st2"


async def test_options_flow(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """The area can be changed later."""
    config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**AREA_INPUT, CONF_RADIUS: 5, CONF_LINES: []}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_RADIUS] == 5.0
    assert config_entry.options[CONF_LINES] == []
    assert config_entry.options[CONF_MODES] == ["bus", "tram"]
