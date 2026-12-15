"""Fixtures for Trafiklab Live Vehicles tests."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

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

from .const import HOME, NOW


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in all tests."""
    return


@pytest.fixture(autouse=True)
async def home_location(hass: HomeAssistant, freezer, tmp_path) -> None:
    """Put home near Stockholm C and freeze time at the feed's timestamp.

    The config dir is a fresh tmp dir so the static cache never leaks between
    tests.
    """
    freezer.move_to(NOW)
    hass.config.config_dir = str(tmp_path)
    await hass.config.async_update(
        latitude=HOME[0], longitude=HOME[1], time_zone="Europe/Stockholm"
    )


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A configured SL area."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="SL near Home",
        data={CONF_REALTIME_KEY: "rt-key", CONF_STATIC_KEY: "st-key", CONF_OPERATOR: "sl"},
        options={
            CONF_CENTER: "zone.home",
            CONF_RADIUS: 3.0,
            CONF_MODES: ["bus", "metro", "train", "tram", "ferry"],
            CONF_LINES: [],
            CONF_SCAN_INTERVAL: 30,
        },
        unique_id="sl_zone.home",
    )
