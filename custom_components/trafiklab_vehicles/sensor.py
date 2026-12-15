"""Vehicle count sensor for an area."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN, KNOWN_OPERATORS
from .coordinator import TrafiklabVehiclesCoordinator

if TYPE_CHECKING:
    from . import TrafiklabConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrafiklabConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the count sensor."""
    async_add_entities([VehicleCountSensor(entry.runtime_data.coordinator, entry)])


class VehicleCountSensor(CoordinatorEntity[TrafiklabVehiclesCoordinator], SensorEntity):
    """Number of vehicles inside the area."""

    _attr_has_entity_name = True
    _attr_translation_key = "vehicles"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "vehicles"
    _attr_attribution = ATTRIBUTION
    _unrecorded_attributes = frozenset({"by_mode", "last_error"})

    def __init__(
        self, coordinator: TrafiklabVehiclesCoordinator, entry: TrafiklabConfigEntry
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_vehicles"
        operator = coordinator.area.operator
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Trafiklab / Samtrafiken",
            model=f"GTFS Regional ({KNOWN_OPERATORS.get(operator, operator)})",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.trafiklab.se/",
        )

    @property
    def available(self) -> bool:
        """Unavailable while the feed cannot be read."""
        return super().available and self.coordinator.feed_ok

    @property
    def native_value(self) -> int:
        """Return the number of vehicles."""
        return len(self.coordinator.data or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details about the area and the data sources."""
        coordinator = self.coordinator
        area = coordinator.area
        static = coordinator.static
        downloaded = static.downloaded_at
        return {
            "by_mode": dict(Counter(v.mode for v in (coordinator.data or {}).values())),
            "operator": area.operator,
            "center": area.center,
            "radius_km": area.radius_km,
            "static_trips": len(static.lookup) if static.lookup is not None else 0,
            "static_downloaded_at": downloaded.isoformat() if downloaded else None,
            "last_error": coordinator.last_error or static.last_error,
        }
