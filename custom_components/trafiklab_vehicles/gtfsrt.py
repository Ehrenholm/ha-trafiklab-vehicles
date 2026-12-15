"""Minimal, dependency-free decoder for GTFS-RT VehiclePositions.

Why not gtfs-realtime-bindings? Its generated code is tied to a protobuf
runtime version (3.0.0 needs protobuf >= 7.34), while Home Assistant pins
protobuf itself (2026.2: protobuf==6.32.0). A custom integration that requires
a conflicting protobuf breaks installs, so we read the few fields we need
straight from the protobuf wire format instead. The tests check this decoder
against the official bindings.

Fields read (gtfs-realtime.proto):
  FeedMessage: header=1, entity=2
  FeedHeader: timestamp=3
  FeedEntity: id=1, vehicle=4
  VehiclePosition: trip=1, position=2, timestamp=5, vehicle=8,
                   occupancy_status=9 (enum)
  TripDescriptor: trip_id=1, route_id=5
  Position: latitude=1 (float), longitude=2 (float), bearing=3 (float),
            speed=5 (float)
  VehicleDescriptor: id=1, label=2
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import struct

_FLOAT = struct.Struct("<f")


class DecodeError(ValueError):
    """The data is not a valid protobuf message."""


@dataclass(slots=True)
class RawVehicle:
    """A VehiclePosition as read from the feed."""

    entity_id: str = ""
    vehicle_id: str = ""
    label: str = ""
    trip_id: str = ""
    route_id: str = ""
    latitude: float | None = None
    longitude: float | None = None
    bearing: float | None = None
    speed: float | None = None  # m/s
    timestamp: int = 0
    occupancy: int | None = None  # OccupancyStatus enum value


def _varint(buf: memoryview, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise DecodeError("truncated varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise DecodeError("varint too long")


def _fields(buf: memoryview) -> Iterator[tuple[int, int, object]]:
    """Yield (field_number, wire_type, value) for one message.

    Length-delimited values are memoryviews; fixed32 values are raw 4-byte
    views; varints are ints. Unknown fields are skipped by the caller.
    """
    pos = 0
    end = len(buf)
    while pos < end:
        key, pos = _varint(buf, pos)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = _varint(buf, pos)
        elif wire == 1:
            value = buf[pos : pos + 8]
            pos += 8
        elif wire == 2:
            length, pos = _varint(buf, pos)
            value = buf[pos : pos + length]
            pos += length
        elif wire == 5:
            value = buf[pos : pos + 4]
            pos += 4
        else:
            raise DecodeError(f"unsupported wire type {wire}")
        if pos > end:
            raise DecodeError("truncated field")
        yield field, wire, value


def _str(value: object) -> str:
    return bytes(value).decode("utf-8", "replace")  # type: ignore[arg-type]


def _float(value: object) -> float:
    return _FLOAT.unpack(value)[0]  # type: ignore[arg-type]


def _vehicle_position(buf: memoryview, out: RawVehicle) -> None:
    for field, wire, value in _fields(buf):
        if field == 1 and wire == 2:  # trip
            for f, w, v in _fields(value):  # type: ignore[arg-type]
                if f == 1 and w == 2:
                    out.trip_id = _str(v)
                elif f == 5 and w == 2:
                    out.route_id = _str(v)
        elif field == 2 and wire == 2:  # position
            for f, w, v in _fields(value):  # type: ignore[arg-type]
                if w != 5:
                    continue
                if f == 1:
                    out.latitude = _float(v)
                elif f == 2:
                    out.longitude = _float(v)
                elif f == 3:
                    out.bearing = _float(v)
                elif f == 5:
                    out.speed = _float(v)
        elif field == 5 and wire == 0:
            out.timestamp = value  # type: ignore[assignment]
        elif field == 9 and wire == 0:
            out.occupancy = value  # type: ignore[assignment]
        elif field == 8 and wire == 2:  # vehicle descriptor
            for f, w, v in _fields(value):  # type: ignore[arg-type]
                if f == 1 and w == 2:
                    out.vehicle_id = _str(v)
                elif f == 2 and w == 2:
                    out.label = _str(v)


def decode_vehicle_positions(data: bytes) -> tuple[int, list[RawVehicle]]:
    """Return (header timestamp, vehicles) from a FeedMessage."""
    buf = memoryview(data)
    header_ts = 0
    vehicles: list[RawVehicle] = []
    for field, wire, value in _fields(buf):
        if field == 1 and wire == 2:
            for f, w, v in _fields(value):  # type: ignore[arg-type]
                if f == 3 and w == 0:
                    header_ts = v  # type: ignore[assignment]
        elif field == 2 and wire == 2:
            raw = RawVehicle()
            has_vehicle = False
            for f, w, v in _fields(value):  # type: ignore[arg-type]
                if f == 1 and w == 2:
                    raw.entity_id = _str(v)
                elif f == 4 and w == 2:
                    has_vehicle = True
                    _vehicle_position(v, raw)  # type: ignore[arg-type]
            if has_vehicle:
                vehicles.append(raw)
    return header_ts, vehicles
