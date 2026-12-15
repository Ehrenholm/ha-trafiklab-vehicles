"""Tests for the GTFS static lookup."""

from __future__ import annotations

from datetime import date
import gzip
import zipfile

import pytest

from custom_components.trafiklab_vehicles.static import (
    StaticLookup,
    TripInfo,
    load_cache,
    mode_from_route_type,
    parse_static_zip,
    save_cache,
)

from .const import FIXTURES

TODAY = date(2025, 12, 15)


@pytest.mark.parametrize(
    ("route_type", "mode"),
    [
        ("700", "bus"),
        ("714", "bus"),
        ("3", "bus"),
        ("200", "bus"),
        ("401", "metro"),
        ("1", "metro"),
        ("100", "train"),
        ("106", "train"),
        ("2", "train"),
        ("900", "tram"),
        ("0", "tram"),
        ("1000", "ferry"),
        ("4", "ferry"),
        ("1200", "ferry"),
        ("1501", "other"),
        ("", "unknown"),
        (None, "unknown"),
        ("x", "unknown"),
    ],
)
def test_mode_from_route_type(route_type, mode) -> None:
    """Basic and extended route types map to our modes."""
    assert mode_from_route_type(route_type) == mode


def test_parse_static_zip() -> None:
    """Only trips running around today are kept; info is interned."""
    lookup = parse_static_zip(FIXTURES / "sl_static.zip", TODAY)
    assert lookup.get("14010000664460001") == TripInfo("676", "bus", "Norrtälje")
    assert lookup.get("14010000700000011") == TripInfo("14", "metro", "Mörby centrum")
    assert lookup.get("14010000800000021") == TripInfo("41", "train", "Södertälje centrum")
    assert lookup.get("14010000900000031") == TripInfo("80", "ferry", "Nacka strand")
    # service 9 ended in 2024
    assert lookup.get("14010000999999999") is None
    assert len(lookup) == 7
    # same line and destination share one object
    assert lookup.get("14010000664452803") is lookup.get("14010000664452804")
    # route fallback when the trip is unknown
    assert lookup.get("nope", "9011001000700000") == TripInfo("7", "tram", "")
    assert lookup.get(None, None) is None


def test_parse_weekday_service() -> None:
    """A weekday-only service is dropped when the whole window is a weekend."""
    # Sat 20 + Sun 21 Dec, with 1 day before (Fri 19) -> service 3 still runs Fri.
    assert parse_static_zip(FIXTURES / "sl_static.zip", date(2025, 12, 20)).get("14010000900000031")
    lookup = parse_static_zip(
        FIXTURES / "sl_static.zip", date(2025, 12, 21), days_before=0, days_after=0
    )
    assert lookup.get("14010000900000031") is None


def test_no_calendar_keeps_all(tmp_path) -> None:
    """Without calendar files every trip is kept."""
    src = zipfile.ZipFile(FIXTURES / "sl_static.zip")
    path = tmp_path / "gtfs.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name in ("routes.txt", "trips.txt"):
            zf.writestr(f"gtfs/{name}", src.read(name))
    lookup = parse_static_zip(path, TODAY)
    assert len(lookup) == 8


def test_missing_trips_raises(tmp_path) -> None:
    """A zip without trips.txt is an error."""
    path = tmp_path / "gtfs.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("routes.txt", "route_id,route_short_name,route_type\n1,1,700\n")
    with pytest.raises(ValueError):
        parse_static_zip(path, TODAY)


def test_cache_roundtrip(tmp_path) -> None:
    """The cache stores trips and routes and restores interning."""
    lookup = parse_static_zip(FIXTURES / "sl_static.zip", TODAY)
    path = tmp_path / "sub" / "sl_lookup.csv.gz"
    save_cache(lookup, path)
    loaded = load_cache(path)
    assert isinstance(loaded, StaticLookup)
    assert loaded.trips == lookup.trips
    assert loaded.routes == lookup.routes
    assert loaded.built == TODAY
    assert loaded.get("14010000664452803") is loaded.get("14010000664452804")


def test_cache_missing_or_corrupt(tmp_path) -> None:
    """A missing or corrupt cache gives None."""
    assert load_cache(tmp_path / "none.csv.gz") is None
    bad = tmp_path / "bad.csv.gz"
    bad.write_bytes(b"not gzip")
    assert load_cache(bad) is None


def _zip_with_train_numbers(tmp_path):
    path = tmp_path / "gtfs.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "routes.txt",
            "route_id,route_short_name,route_type\nr1,41,106\nr2,676,700\nr3,,101\n",
        )
        zf.writestr(
            "trips.txt",
            "route_id,service_id,trip_id,trip_headsign,trip_short_name\n"
            "r1,1,t1,Södertälje centrum,2641\n"
            "r2,1,t2,Norrtälje,12345\n"
            "r2,1,t3,Norrtälje,12346\n"
            "r3,1,t4,Stockholm C,537\n",
        )
    return path


def test_train_number(tmp_path) -> None:
    """Trains keep trip_short_name as the train number; buses do not."""
    lookup = parse_static_zip(_zip_with_train_numbers(tmp_path), TODAY)
    assert lookup.get("t1") == TripInfo("41", "train", "Södertälje centrum", "2641")
    # A bus's trip_short_name is dropped, so identical bus trips share one object.
    assert lookup.get("t2") == TripInfo("676", "bus", "Norrtälje")
    assert lookup.get("t2") is lookup.get("t3")
    # A train route without a line falls back to the train number as the line.
    assert lookup.get("t4") == TripInfo("537", "train", "Stockholm C", "537")

    path = tmp_path / "lookup.csv.gz"
    save_cache(lookup, path)
    assert load_cache(path).trips == lookup.trips


def test_reads_version_1_cache(tmp_path) -> None:
    """A cache from version 0.1.0 (no train numbers) still loads."""
    path = tmp_path / "old.csv.gz"
    with gzip.open(path, "wt", encoding="utf-8", newline="") as fh:
        fh.write("#v,1,2025-12-15\nr,r1,41,train,\nt,t1,41,train,Södertälje centrum\n")
    lookup = load_cache(path)
    assert lookup is not None
    assert lookup.get("t1") == TripInfo("41", "train", "Södertälje centrum")
    assert lookup.built == TODAY
