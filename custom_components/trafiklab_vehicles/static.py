"""GTFS static lookup: trip_id -> line, mode and destination.

The realtime feed mostly carries only a trip_id. GTFS Regional Static has the
rest, but the zip is large and the static quota is tiny (Bronze: 50 downloads
a month), so the zip is downloaded at most once a day, only routes.txt,
trips.txt and the calendar files are read from it, and the result is written
to a small gzip CSV cache that survives restarts. Everything here is plain,
blocking Python: call it from an executor.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
import gzip
import io
import logging
import os
from pathlib import Path
import zipfile

from .const import (
    MODE_BUS,
    MODE_FERRY,
    MODE_METRO,
    MODE_OTHER,
    MODE_TRAIN,
    MODE_TRAM,
    MODE_UNKNOWN,
)

_LOGGER = logging.getLogger(__name__)

# Version 2 added the train number; version 1 caches are still read.
CACHE_VERSION = "2"
READABLE_CACHE_VERSIONS = ("1", "2")


def mode_from_route_type(route_type: str | int | None) -> str:
    """Map a GTFS route_type (basic or extended) to one of our modes."""
    try:
        value = int(route_type)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return MODE_UNKNOWN
    basic = {0: MODE_TRAM, 1: MODE_METRO, 2: MODE_TRAIN, 3: MODE_BUS, 4: MODE_FERRY}
    if value in basic:
        return basic[value]
    if 5 <= value <= 12:  # cable tram, aerial lift, funicular, trolleybus, monorail
        return MODE_BUS if value == 11 else MODE_OTHER
    if 100 <= value < 200:  # railway
        return MODE_TRAIN
    if 200 <= value < 300:  # coach
        return MODE_BUS
    if 300 <= value < 400:  # suburban railway (deprecated range)
        return MODE_TRAIN
    if 400 <= value < 500:  # urban railway / metro
        return MODE_METRO
    if 700 <= value < 900:  # bus, trolleybus
        return MODE_BUS
    if 900 <= value < 1000:  # tram
        return MODE_TRAM
    if 1000 <= value < 1100 or value == 1200:  # water transport, ferry
        return MODE_FERRY
    return MODE_OTHER


@dataclass(frozen=True, slots=True)
class TripInfo:
    """What the static data tells us about one trip."""

    line: str
    mode: str
    destination: str
    train_number: str = ""


class StaticLookup:
    """In-memory lookup built from the static data.

    Many trips share line, mode and destination, so each distinct TripInfo is
    stored once and trips point at it. Only trips that run around today are
    kept, which cuts SL's trips.txt to a fraction.
    """

    def __init__(
        self,
        trips: dict[str, TripInfo],
        routes: dict[str, TripInfo],
        built: date | None = None,
    ) -> None:
        """Initialise the lookup."""
        self.trips = trips
        self.routes = routes
        self.built = built

    def __len__(self) -> int:
        """Return the number of trips."""
        return len(self.trips)

    def get(self, trip_id: str | None, route_id: str | None = None) -> TripInfo | None:
        """Return line info for a trip, falling back to its route."""
        if trip_id:
            info = self.trips.get(trip_id)
            if info is not None:
                return info
        if route_id:
            return self.routes.get(route_id)
        return None


def _open_text(zf: zipfile.ZipFile, name: str) -> io.TextIOWrapper | None:
    """Open a member of the zip as text, ignoring a leading folder."""
    for info in zf.infolist():
        if info.filename == name or info.filename.endswith("/" + name):
            return io.TextIOWrapper(zf.open(info), encoding="utf-8-sig", newline="")
    return None


def _active_services(zf: zipfile.ZipFile, today: date, before: int, after: int) -> set[str] | None:
    """Return service_ids that run on any day in the window, or None if unknown."""
    days = [today + timedelta(days=d) for d in range(-before, after + 1)]
    day_strings = {d.strftime("%Y%m%d") for d in days}
    weekday_columns = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    active: set[str] = set()
    seen_calendar = False

    if (fh := _open_text(zf, "calendar.txt")) is not None:
        with fh:
            for row in csv.DictReader(fh):
                seen_calendar = True
                start, end = row.get("start_date", ""), row.get("end_date", "")
                for d in days:
                    ds = d.strftime("%Y%m%d")
                    if start <= ds <= end and row.get(weekday_columns[d.weekday()]) == "1":
                        active.add(row["service_id"])
                        break

    if (fh := _open_text(zf, "calendar_dates.txt")) is not None:
        with fh:
            for row in csv.DictReader(fh):
                seen_calendar = True
                if row.get("date") not in day_strings:
                    continue
                # Removals (exception_type 2) are ignored: a service removed on
                # one day of the window may still run on another, and keeping
                # a few extra trips is harmless.
                if row.get("exception_type") == "1":
                    active.add(row["service_id"])

    # No calendar, or nothing runs in the window (old data): keep every trip.
    if not seen_calendar or not active:
        return None
    return active


def parse_static_zip(
    path: str | os.PathLike[str],
    today: date | None = None,
    days_before: int = 1,
    days_after: int = 2,
) -> StaticLookup:
    """Build a lookup from a GTFS zip, streaming only the needed files."""
    today = today or date.today()
    interned: dict[TripInfo, TripInfo] = {}

    def intern(info: TripInfo) -> TripInfo:
        return interned.setdefault(info, info)

    with zipfile.ZipFile(path) as zf:
        services = _active_services(zf, today, days_before, days_after)

        routes: dict[str, TripInfo] = {}
        fh = _open_text(zf, "routes.txt")
        if fh is None:
            raise ValueError("routes.txt missing from GTFS zip")
        with fh:
            for row in csv.DictReader(fh):
                line = (row.get("route_short_name") or row.get("route_long_name") or "").strip()
                routes[row["route_id"]] = intern(
                    TripInfo(line, mode_from_route_type(row.get("route_type")), "")
                )

        trips: dict[str, TripInfo] = {}
        fh = _open_text(zf, "trips.txt")
        if fh is None:
            raise ValueError("trips.txt missing from GTFS zip")
        with fh:
            for row in csv.DictReader(fh):
                if services is not None and row.get("service_id") not in services:
                    continue
                route = routes.get(row.get("route_id", ""))
                if route is None:
                    continue
                # Trafiklab: trains are known by trip_short_name (the train
                # number), with route_short_name as the line. Keep the line as
                # the line and the train number apart. Only trains keep it:
                # buses have one too, and storing it for every bus trip would
                # stop identical trips from sharing one TripInfo.
                short_name = (row.get("trip_short_name") or "").strip()
                line = route.line or short_name
                train_number = short_name if route.mode == MODE_TRAIN else ""
                trips[row["trip_id"]] = intern(
                    TripInfo(
                        line,
                        route.mode,
                        (row.get("trip_headsign") or "").strip(),
                        train_number,
                    )
                )

    _LOGGER.debug(
        "Parsed GTFS static: %d routes, %d trips, %d distinct line/destination pairs",
        len(routes),
        len(trips),
        len(interned),
    )
    return StaticLookup(trips, routes, today)


def save_cache(lookup: StaticLookup, path: Path) -> None:
    """Write the lookup as gzip CSV, atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["#v", CACHE_VERSION, lookup.built.isoformat() if lookup.built else ""])
        for route_id, info in lookup.routes.items():
            writer.writerow(["r", route_id, info.line, info.mode, info.destination, ""])
        for trip_id, info in lookup.trips.items():
            writer.writerow(
                ["t", trip_id, info.line, info.mode, info.destination, info.train_number]
            )
    os.replace(tmp, path)


def load_cache(path: Path) -> StaticLookup | None:
    """Read a cache written by save_cache, or None if missing or unreadable."""
    if not path.exists():
        return None
    interned: dict[TripInfo, TripInfo] = {}
    trips: dict[str, TripInfo] = {}
    routes: dict[str, TripInfo] = {}
    built: date | None = None
    try:
        with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if not header or header[0] != "#v" or header[1] not in READABLE_CACHE_VERSIONS:
                return None
            if len(header) > 2 and header[2]:
                built = date.fromisoformat(header[2])
            for row in reader:
                kind, key, line, mode, dest = row[:5]
                info = TripInfo(line, mode, dest, row[5] if len(row) > 5 else "")
                info = interned.setdefault(info, info)
                (trips if kind == "t" else routes)[key] = info
    except (OSError, ValueError, EOFError, csv.Error) as err:
        _LOGGER.warning("Ignoring unreadable GTFS cache %s: %s", path, err)
        return None
    return StaticLookup(trips, routes, built)
