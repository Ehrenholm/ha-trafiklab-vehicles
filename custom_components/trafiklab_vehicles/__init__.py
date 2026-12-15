"""Trafiklab Live Vehicles: public-transport vehicles near you as geo_location entities."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import CONF_OPERATOR, CONF_STATIC_KEY
from .coordinator import TrafiklabVehiclesCoordinator
from .static_manager import StaticDataManager, async_get_manager, async_release_manager

PLATFORMS: list[Platform] = [Platform.GEO_LOCATION, Platform.SENSOR]


@dataclass(slots=True)
class TrafiklabRuntimeData:
    """Objects owned by one config entry."""

    coordinator: TrafiklabVehiclesCoordinator
    static: StaticDataManager


type TrafiklabConfigEntry = ConfigEntry[TrafiklabRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: TrafiklabConfigEntry) -> bool:
    """Set up an area from a config entry."""
    static = await async_get_manager(
        hass, entry.data[CONF_OPERATOR], entry.data.get(CONF_STATIC_KEY, "")
    )
    coordinator = TrafiklabVehiclesCoordinator(hass, entry, static)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        async_release_manager(hass, static)
        raise

    entry.runtime_data = TrafiklabRuntimeData(coordinator, static)
    entry.async_on_unload(lambda: async_release_manager(hass, static))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TrafiklabConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: TrafiklabConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
