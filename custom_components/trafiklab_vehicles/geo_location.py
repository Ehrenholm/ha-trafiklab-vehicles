"""One geo_location entity per vehicle inside the area."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    ATTRIBUTION,
    DOMAIN,
    MODE_BUS,
    MODE_FERRY,
    MODE_METRO,
    MODE_TRAIN,
    MODE_TRAM,
    SOURCE,
)
from .coordinator import TrafiklabVehiclesCoordinator
from .realtime import Vehicle

if TYPE_CHECKING:
    from . import TrafiklabConfigEntry

ICONS = {
    MODE_BUS: "mdi:bus",
    MODE_METRO: "mdi:subway-variant",
    MODE_TRAIN: "mdi:train",
    MODE_TRAM: "mdi:tram",
    MODE_FERRY: "mdi:ferry",
}

ATTR_LINE = "line"
ATTR_MODE = "mode"
ATTR_DESTINATION = "destination"
ATTR_BEARING = "bearing"
ATTR_SPEED_KMH = "speed_kmh"
ATTR_VEHICLE_ID = "vehicle_id"
ATTR_TRIP_ID = "trip_id"
ATTR_ROUTE_ID = "route_id"
ATTR_TIMESTAMP = "timestamp"
ATTR_DISTANCE_KM = "distance_km"
ATTR_OPERATOR = "operator"
ATTR_OCCUPANCY = "occupancy"
ATTR_TRAIN_NUMBER = "train_number"


def entity_id_for(operator: str, vehicle_id: str) -> str:
    """Return the entity id for a vehicle, e.g. geo_location.trafiklab_vehicles_sl_9031001004719."""
    return f"geo_location.{DOMAIN}_{slugify(operator)}_{slugify(vehicle_id)}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrafiklabConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the vehicle entity manager."""
    coordinator = entry.runtime_data.coordinator
    manager = VehicleEntityManager(hass, coordinator, async_add_entities)
    entry.async_on_unload(coordinator.async_add_listener(manager.async_update))
    manager.async_update()


class VehicleEntityManager:
    """Creates entities for vehicles that enter the area, removes those that leave."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: TrafiklabVehiclesCoordinator,
        async_add_entities: AddConfigEntryEntitiesCallback,
    ) -> None:
        """Initialise the manager."""
        self.hass = hass
        self.coordinator = coordinator
        self._add = async_add_entities
        self.entities: dict[str, TrafiklabVehicleEvent] = {}

    @callback
    def async_update(self) -> None:
        """Sync the entities with the coordinator data."""
        data = self.coordinator.data or {}
        operator = self.coordinator.area.operator

        for vehicle_id in [vid for vid in self.entities if vid not in data]:
            entity = self.entities.pop(vehicle_id)
            self.hass.async_create_task(entity.async_remove(force_remove=True))

        new: list[TrafiklabVehicleEvent] = []
        for vehicle_id, vehicle in data.items():
            if vehicle_id in self.entities:
                continue
            entity_id = entity_id_for(operator, vehicle_id)
            # Another area (config entry) may already show this vehicle.
            if self.hass.states.get(entity_id) is not None:
                continue
            entity = TrafiklabVehicleEvent(self.coordinator, vehicle, entity_id)
            self.entities[vehicle_id] = entity
            new.append(entity)
        if new:
            self._add(new)


class TrafiklabVehicleEvent(CoordinatorEntity[TrafiklabVehiclesCoordinator], GeolocationEvent):
    """A public-transport vehicle near the centre.

    No unique_id on purpose: vehicles come and go all day, and registering
    each one would fill the entity registry.
    """

    _attr_should_poll = False
    _attr_source = SOURCE
    _attr_attribution = ATTRIBUTION
    _attr_unit_of_measurement = UnitOfLength.KILOMETERS
    # Everything that changes on every poll stays out of the recorder's
    # attribute table; see the README for excluding the entities entirely.
    _unrecorded_attributes = frozenset(
        {
            "latitude",
            "longitude",
            ATTR_DISTANCE_KM,
            ATTR_BEARING,
            ATTR_SPEED_KMH,
            ATTR_TIMESTAMP,
            ATTR_OCCUPANCY,
        }
    )

    def __init__(
        self,
        coordinator: TrafiklabVehiclesCoordinator,
        vehicle: Vehicle,
        entity_id: str,
    ) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self.entity_id = entity_id
        self._vehicle_id = vehicle.vehicle_id
        self._operator = coordinator.area.operator
        self._extra: dict[str, Any] = {}
        self._apply(vehicle)

    def _apply(self, v: Vehicle) -> None:
        self._attr_name = v.name
        self._attr_icon = ICONS.get(v.mode, "mdi:map-marker")
        self._attr_latitude = v.latitude
        self._attr_longitude = v.longitude
        self._attr_distance = v.distance_km
        self._extra = {
            ATTR_LINE: v.line,
            ATTR_MODE: v.mode,
            ATTR_DESTINATION: v.destination,
            ATTR_BEARING: v.bearing,
            ATTR_SPEED_KMH: v.speed_kmh,
            ATTR_DISTANCE_KM: v.distance_km,
            ATTR_VEHICLE_ID: v.vehicle_id,
            ATTR_TRIP_ID: v.trip_id,
            ATTR_ROUTE_ID: v.route_id,
            ATTR_TIMESTAMP: v.timestamp.isoformat(),
            ATTR_OPERATOR: self._operator,
        }
        # Only some operators publish these; leave them out rather than
        # showing an empty attribute on every vehicle.
        if v.occupancy is not None:
            self._extra[ATTR_OCCUPANCY] = v.occupancy
        if v.train_number:
            self._extra[ATTR_TRAIN_NUMBER] = v.train_number

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the vehicle's attributes."""
        return self._extra

    @callback
    def _handle_coordinator_update(self) -> None:
        vehicle = (self.coordinator.data or {}).get(self._vehicle_id)
        if vehicle is None:
            return  # the manager removes it
        self._apply(vehicle)
        self.async_write_ha_state()
