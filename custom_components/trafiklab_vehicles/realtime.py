"""Decode GTFS-RT VehiclePositions and pick the vehicles near the centre."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
import math

from .const import ALL_MODES, MODE_LABELS, MODE_UNKNOWN
from .gtfsrt import decode_vehicle_positions
from .static import StaticLookup

EARTH_RADIUS_KM = 6371.0088

# GTFS-RT OccupancyStatus. Only some operators (Östgötatrafiken, Skånetrafiken)
# publish it; NO_DATA_AVAILABLE (7) is shown as no value.
OCCUPANCY: dict[int, str] = {
    0: "empty",
    1: "many_seats_available",
    2: "few_seats_available",
    3: "standing_room_only",
    4: "crushed_standing_room_only",
    5: "full",
    6: "not_accepting_passengers",
    8: "not_boardable",
}


@dataclass(slots=True)
class Vehicle:
    """One vehicle inside the area."""

    vehicle_id: str
    latitude: float
    longitude: float
    distance_km: float
    timestamp: datetime
    trip_id: str | None
    route_id: str | None
    line: str | None
    mode: str
    destination: str | None
    bearing: float | None
    speed_kmh: float | None
    label: str | None
    occupancy: str | None = None
    train_number: str | None = None

    @property
    def name(self) -> str:
        """Friendly name, e.g. 'Bus 676 → Norrtälje'."""
        kind = MODE_LABELS.get(self.mode, "Vehicle")
        name = (
            f"{kind} {self.line}"
            if self.line
            else (f"{kind} {self.label}" if self.label else f"{kind} {self.vehicle_id}")
        )
        if self.destination:
            name = f"{name} → {self.destination}"
        return name


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def parse_feed(
    data: bytes,
    *,
    center: tuple[float, float],
    radius_km: float,
    lookup: StaticLookup | None,
    modes: Collection[str],
    lines: Collection[str],
    now: datetime,
    max_age_s: float,
    max_vehicles: int,
    keep_ids: Collection[str] = (),
    keep_margin: float = 1.1,
) -> list[Vehicle]:
    """Decode a VehiclePositions feed and return vehicles inside the radius.

    The feed covers the whole operator; filter by a cheap bounding box first,
    then by exact distance, and only then look up line data. Vehicles in
    keep_ids (already shown) stay until they are keep_margin times the radius
    away, so a bus driving along the edge does not flicker in and out.
    """
    header_ts, raw_vehicles = decode_vehicle_positions(data)

    clat, clon = center
    outer_km = radius_km * keep_margin if keep_ids else radius_km
    keep = set(keep_ids)
    dlat = outer_km / 111.0
    dlon = outer_km / (111.320 * max(math.cos(math.radians(clat)), 0.01))
    mode_filter = set(modes) if modes and set(modes) != set(ALL_MODES) else None
    line_filter = {str(x).strip().lower() for x in lines if str(x).strip()} or None
    now_ts = now.timestamp()

    found: dict[str, Vehicle] = {}
    for raw in raw_vehicles:
        lat, lon = raw.latitude, raw.longitude
        if lat is None or lon is None or (lat == 0 and lon == 0):
            continue
        if abs(lat - clat) > dlat or abs(lon - clon) > dlon:
            continue
        dist = haversine_km(clat, clon, lat, lon)
        if dist > outer_km:
            continue
        vid = raw.vehicle_id or raw.entity_id
        if not vid or (dist > radius_km and vid not in keep):
            continue

        ts = raw.timestamp or header_ts
        if ts and now_ts - ts > max_age_s:
            continue

        trip_id = raw.trip_id or None
        route_id = raw.route_id or None
        info = lookup.get(trip_id, route_id) if lookup is not None else None
        mode = info.mode if info else MODE_UNKNOWN
        line = (info.line or None) if info else None
        if mode_filter is not None and mode not in mode_filter:
            continue
        if line_filter is not None and (line is None or line.lower() not in line_filter):
            continue

        vehicle = Vehicle(
            vehicle_id=vid,
            latitude=round(lat, 6),
            longitude=round(lon, 6),
            distance_km=round(dist, 3),
            timestamp=datetime.fromtimestamp(ts or now_ts, UTC),
            trip_id=trip_id,
            route_id=route_id,
            line=line,
            mode=mode,
            destination=(info.destination or None) if info else None,
            bearing=round(raw.bearing, 1) if raw.bearing is not None else None,
            speed_kmh=round(raw.speed * 3.6, 1) if raw.speed is not None else None,
            label=raw.label or None,
            occupancy=OCCUPANCY.get(raw.occupancy) if raw.occupancy is not None else None,
            train_number=(info.train_number or None) if info else None,
        )
        # A vehicle may appear twice (old and new trip): keep the newest report.
        old = found.get(vid)
        if old is None or old.timestamp <= vehicle.timestamp:
            found[vid] = vehicle

    vehicles = sorted(found.values(), key=lambda v: v.distance_km)
    return vehicles[:max_vehicles]
