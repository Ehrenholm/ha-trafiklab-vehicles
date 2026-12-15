"""Tests for filtering the feed to the area."""

from __future__ import annotations

from datetime import date

from custom_components.trafiklab_vehicles.const import ALL_MODES
from custom_components.trafiklab_vehicles.realtime import haversine_km, parse_feed
from custom_components.trafiklab_vehicles.static import parse_static_zip

from .const import FEED, FIXTURES, HOME, IN_AREA, NOW

LOOKUP = parse_static_zip(FIXTURES / "sl_static.zip", date(2025, 12, 15))


def _parse(**kwargs):
    args = {
        "center": HOME,
        "radius_km": 3.0,
        "lookup": LOOKUP,
        "modes": ALL_MODES,
        "lines": [],
        "now": NOW,
        "max_age_s": 120,
        "max_vehicles": 150,
    }
    args.update(kwargs)
    return parse_feed(FEED, **args)


def test_haversine() -> None:
    """Stockholm C to Uppsala C is about 64 km."""
    assert 63 < haversine_km(59.3303, 18.0586, 59.8586, 17.6454) < 65


def test_area_filter_and_enrichment() -> None:
    """Far and stale vehicles are dropped; the rest get line data, sorted by distance."""
    vehicles = _parse()
    assert {v.vehicle_id for v in vehicles} == IN_AREA
    assert [v.distance_km for v in vehicles] == sorted(v.distance_km for v in vehicles)

    by_id = {v.vehicle_id: v for v in vehicles}
    bus = by_id["9031001001004720"]
    assert bus.name == "Bus 676 → Norrtälje"
    assert (bus.line, bus.mode, bus.destination) == ("676", "bus", "Norrtälje")
    assert bus.trip_id == "14010000664460001"
    assert bus.speed_kmh == 0.0
    assert bus.bearing == 180.0
    assert bus.timestamp.timestamp() == NOW.timestamp() - 10

    assert by_id["9031001001004719"].speed_kmh == 30.6  # 8.5 m/s
    assert by_id["9031001001004719"].label == "4719"
    assert by_id["9031001003000101"].name == "Metro 14 → Mörby centrum"
    assert by_id["9031001004000201"].name == "Train 41 → Södertälje centrum"
    assert by_id["9031001005000301"].name == "Ferry 80 → Nacka strand"
    assert by_id["9031001006000401"].name == "Tram 7"
    unknown = by_id["9031001001009999"]
    assert (unknown.mode, unknown.line, unknown.destination) == ("unknown", None, None)
    assert unknown.name == "Vehicle 9031001001009999"


def test_without_lookup() -> None:
    """Before the static data is loaded, vehicles still show, mode unknown."""
    vehicles = _parse(lookup=None)
    assert {v.vehicle_id for v in vehicles} == IN_AREA
    assert {v.mode for v in vehicles} == {"unknown"}
    assert {v.vehicle_id for v in _parse(lookup=None, modes=["bus"])} == set()


def test_mode_filter_drops_unknown() -> None:
    """A mode filter keeps only those modes (unknown trips are dropped)."""
    vehicles = _parse(modes=["bus"])
    assert {v.vehicle_id for v in vehicles} == {"9031001001004719", "9031001001004720"}
    vehicles = _parse(modes=["metro", "tram"])
    assert {v.mode for v in vehicles} == {"metro", "tram"}


def test_line_filter() -> None:
    """A line filter keeps only those lines."""
    assert [v.vehicle_id for v in _parse(lines=["676", " 14 "])] == [
        "9031001003000101",
        "9031001001004720",
    ]


def test_max_vehicles_keeps_nearest() -> None:
    """The cap keeps the nearest vehicles."""
    vehicles = _parse(max_vehicles=2)
    assert [v.vehicle_id for v in vehicles] == ["9031001003000101", "9031001006000401"]


def test_edge_hysteresis() -> None:
    """A shown vehicle stays until it is 10 % beyond the radius."""
    bus = next(v for v in _parse() if v.vehicle_id == "9031001001004720")
    radius = bus.distance_km / 1.05  # bus is 5 % outside
    assert "9031001001004720" not in {v.vehicle_id for v in _parse(radius_km=radius)}
    kept = _parse(radius_km=radius, keep_ids=["9031001001004720"])
    assert "9031001001004720" in {v.vehicle_id for v in kept}
    radius = bus.distance_km / 1.2  # 20 % outside: dropped even if shown
    assert "9031001001004720" not in {
        v.vehicle_id for v in _parse(radius_km=radius, keep_ids=["9031001001004720"])
    }
