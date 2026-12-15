"""Tests for the diagnostics download."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from .const import FEED, IN_AREA, REALTIME_URL, STATIC_URL, STATIC_ZIP


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """Keys are redacted, positions left out, the state of both feeds included."""
    aioclient_mock.get(REALTIME_URL, content=FEED)
    aioclient_mock.get(STATIC_URL, content=STATIC_ZIP)
    assert await async_setup_component(hass, "diagnostics", {})
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    diag = await get_diagnostics_for_config_entry(hass, hass_client, config_entry)

    assert diag["entry"]["data"]["realtime_key"] == "**REDACTED**"
    assert diag["entry"]["data"]["static_key"] == "**REDACTED**"
    assert diag["entry"]["data"]["operator"] == "sl"
    assert diag["realtime"]["feed_ok"] is True
    assert diag["realtime"]["areas_sharing_feed"] == 1
    assert diag["static"]["trips"] == 7
    assert diag["vehicles"]["count"] == len(IN_AREA)
    text = json.dumps(diag)
    assert "rt-key" not in text
    assert "st-key" not in text
    assert "latitude" not in text
    assert "longitude" not in text
