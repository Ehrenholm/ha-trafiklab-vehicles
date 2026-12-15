"""Trafiklab Live Vehicles: public-transport vehicles near you as geo_location entities."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import CONF_OPERATOR, CONF_STATIC_KEY, DOMAIN
from .coordinator import AreaConfig, TrafiklabVehiclesCoordinator
from .feed import SharedFeed, async_get_feed, async_release_feed
from .static_manager import StaticDataManager, async_get_manager, async_release_manager

PLATFORMS: list[Platform] = [Platform.GEO_LOCATION, Platform.SENSOR]

ISSUE_RECORDER = "recorder_not_excluded"
RECORDER_GLOB = f"geo_location.{DOMAIN}_*"
README_RECORDER_URL = (
    "https://github.com/Ehrenholm/ha-trafiklab-vehicles#keep-the-database-small-recorder"
)


@dataclass(slots=True)
class TrafiklabRuntimeData:
    """Objects owned by one config entry."""

    coordinator: TrafiklabVehiclesCoordinator
    static: StaticDataManager
    feed: SharedFeed


type TrafiklabConfigEntry = ConfigEntry[TrafiklabRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: TrafiklabConfigEntry) -> bool:
    """Set up an area from a config entry."""
    static = await async_get_manager(
        hass, entry.data[CONF_OPERATOR], entry.data.get(CONF_STATIC_KEY, "")
    )
    area = AreaConfig.from_entry(entry)
    feed = async_get_feed(hass, area.operator, area.realtime_key)
    coordinator = TrafiklabVehiclesCoordinator(hass, entry, static, feed)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        async_release_manager(hass, static)
        async_release_feed(hass, feed)
        raise

    entry.runtime_data = TrafiklabRuntimeData(coordinator, static, feed)
    _async_check_recorder(hass, area.operator)
    entry.async_on_unload(lambda: async_release_manager(hass, static))
    entry.async_on_unload(lambda: async_release_feed(hass, feed))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TrafiklabConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: TrafiklabConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _async_check_recorder(hass: HomeAssistant, operator: str) -> None:
    """Show a Repairs notice while the recorder saves the vehicle entities.

    An integration cannot keep its entities out of the recorder itself; only
    the user's recorder config can. Their history fills the database fast, so
    suggest the exclude. The user can ignore the notice to keep the history.
    """
    if "recorder" not in hass.config.components:
        return
    # Imported here: the recorder is optional (after_dependencies).
    from homeassistant.components.recorder import is_entity_recorded

    from .geo_location import entity_id_for

    if is_entity_recorded(hass, entity_id_for(operator, "0")):
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE_RECORDER,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            learn_more_url=README_RECORDER_URL,
            translation_key=ISSUE_RECORDER,
            translation_placeholders={"glob": RECORDER_GLOB},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_RECORDER)
