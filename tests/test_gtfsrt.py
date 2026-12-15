"""Tests for the built-in GTFS-RT decoder."""

from __future__ import annotations

from google.transit import gtfs_realtime_pb2
import pytest

from custom_components.trafiklab_vehicles.const import ALL_MODES
from custom_components.trafiklab_vehicles.gtfsrt import DecodeError, decode_vehicle_positions
from custom_components.trafiklab_vehicles.realtime import parse_feed

from .const import FEED, FEED_TIMESTAMP, HOME, NOW


def test_matches_official_bindings() -> None:
    """Every field we read equals what the official bindings decode."""
    header_ts, vehicles = decode_vehicle_positions(FEED)
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(FEED)
    expected = [e for e in feed.entity if e.HasField("vehicle")]

    assert header_ts == FEED_TIMESTAMP == feed.header.timestamp
    assert len(vehicles) == len(expected) == 9
    for raw, ent in zip(vehicles, expected, strict=True):
        vp = ent.vehicle
        assert raw.entity_id == ent.id
        assert raw.vehicle_id == vp.vehicle.id
        assert raw.label == vp.vehicle.label
        assert raw.trip_id == vp.trip.trip_id
        assert raw.route_id == vp.trip.route_id
        assert raw.latitude == vp.position.latitude
        assert raw.longitude == vp.position.longitude
        assert raw.bearing == vp.position.bearing
        assert raw.speed == vp.position.speed
        assert raw.timestamp == vp.timestamp


def test_missing_optional_fields() -> None:
    """Fields absent from the feed stay None/empty."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    ent = feed.entity.add()
    ent.id = "x"
    ent.vehicle.position.latitude = 59.0
    ent.vehicle.position.longitude = 18.0
    header_ts, vehicles = decode_vehicle_positions(feed.SerializeToString())
    assert header_ts == 0
    (raw,) = vehicles
    assert raw.entity_id == "x"
    assert raw.vehicle_id == ""
    assert raw.bearing is None
    assert raw.speed is None
    assert raw.timestamp == 0
    assert raw.occupancy is None


def test_occupancy() -> None:
    """occupancy_status is read; the area filter turns it into a name."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    for i, status in enumerate(
        (
            gtfs_realtime_pb2.VehiclePosition.FEW_SEATS_AVAILABLE,
            gtfs_realtime_pb2.VehiclePosition.EMPTY,
            gtfs_realtime_pb2.VehiclePosition.NO_DATA_AVAILABLE,
        )
    ):
        ent = feed.entity.add()
        ent.id = str(i)
        ent.vehicle.vehicle.id = f"v{i}"
        ent.vehicle.position.latitude = HOME[0]
        ent.vehicle.position.longitude = HOME[1]
        ent.vehicle.timestamp = FEED_TIMESTAMP
        ent.vehicle.occupancy_status = status
    data = feed.SerializeToString()

    _, vehicles = decode_vehicle_positions(data)
    assert [v.occupancy for v in vehicles] == [2, 0, 7]

    found = parse_feed(
        data,
        center=HOME,
        radius_km=1.0,
        lookup=None,
        modes=ALL_MODES,
        lines=[],
        now=NOW,
        max_age_s=120,
        max_vehicles=10,
    )
    by_id = {v.vehicle_id: v.occupancy for v in found}
    assert by_id == {"v0": "few_seats_available", "v1": "empty", "v2": None}


def test_empty_feed() -> None:
    """An empty message has no vehicles."""
    assert decode_vehicle_positions(b"") == (0, [])


@pytest.mark.parametrize("data", [FEED[:-3], b"\x12\xff\xff\xff\xff\x0f", b"\x0f"])
def test_garbage_raises(data: bytes) -> None:
    """Truncated or malformed data raises DecodeError."""
    with pytest.raises(DecodeError):
        decode_vehicle_positions(data)
