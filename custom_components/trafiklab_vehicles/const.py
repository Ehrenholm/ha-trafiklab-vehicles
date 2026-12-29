"""Constants for the Trafiklab Live Vehicles integration."""

from __future__ import annotations

from datetime import time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

DOMAIN: Final = "trafiklab_vehicles"
NAME: Final = "Trafiklab Live Vehicles"

# The `source` attribute of every geo_location entity. Dashboards (for example
# the Flightradar Radar Card) pick our entities by this value.
SOURCE: Final = DOMAIN

ATTRIBUTION: Final = "Data from Trafiklab / Samtrafiken (GTFS Regional, CC0 1.0)"

CONF_REALTIME_KEY: Final = "realtime_key"
CONF_STATIC_KEY: Final = "static_key"
CONF_OPERATOR: Final = "operator"
CONF_CENTER: Final = "center"
CONF_RADIUS: Final = "radius"
CONF_MODES: Final = "modes"
CONF_LINES: Final = "lines"
CONF_SCAN_INTERVAL: Final = "scan_interval"

DEFAULT_OPERATOR: Final = "sl"
DEFAULT_CENTER: Final = "zone.home"
DEFAULT_RADIUS_KM: Final = 3.0
# A Bronze realtime key allows 30 000 calls a month: one call every ~86 s.
# 90 s keeps a fresh Bronze key inside its quota; with the free Silver upgrade
# (2 000 000 calls a month) 10-30 s is fine.
DEFAULT_SCAN_INTERVAL: Final = 90
MIN_SCAN_INTERVAL: Final = 10
MAX_SCAN_INTERVAL: Final = 3600
MIN_RADIUS_KM: Final = 0.2
MAX_RADIUS_KM: Final = 25.0

MODE_BUS: Final = "bus"
MODE_METRO: Final = "metro"
MODE_TRAIN: Final = "train"
MODE_TRAM: Final = "tram"
MODE_FERRY: Final = "ferry"
MODE_OTHER: Final = "other"
MODE_UNKNOWN: Final = "unknown"
ALL_MODES: Final = (MODE_BUS, MODE_METRO, MODE_TRAIN, MODE_TRAM, MODE_FERRY)

MODE_LABELS: Final = {
    MODE_BUS: "Bus",
    MODE_METRO: "Metro",
    MODE_TRAIN: "Train",
    MODE_TRAM: "Tram",
    MODE_FERRY: "Ferry",
    MODE_OTHER: "Vehicle",
    MODE_UNKNOWN: "Vehicle",
}

# Operators in GTFS Regional that publish VehiclePositions. Any other
# abbreviation from Trafiklab's list can be typed in the config flow.
KNOWN_OPERATORS: Final = {
    "sl": "SL (Stockholm)",
    "ul": "UL (Uppsala)",
    "otraf": "Östgötatrafiken",
    "skane": "Skånetrafiken",
    "jlt": "Jönköpings länstrafik",
    "krono": "Länstrafiken Kronoberg",
    "klt": "Kalmar länstrafik",
    "gotland": "Region Gotland",
    "blekinge": "Blekingetrafiken",
    "varm": "Värmlandstrafik",
    "orebro": "Länstrafiken Örebro",
    "vastmanland": "VL (Västmanland)",
    "dt": "Dalatrafik",
    "xt": "X-trafik",
    "dintur": "Din Tur (Västernorrland)",
}

REALTIME_URL: Final = "https://opendata.samtrafiken.se/gtfs-rt/{operator}/VehiclePositions.pb"
STATIC_URL: Final = "https://opendata.samtrafiken.se/gtfs/{operator}/{operator}.zip"

# Vehicles whose last report is older than this are dropped, also while the
# feed cannot be reached.
STALE_AFTER: Final = timedelta(minutes=2)
# Never create more geo_location entities than this per config entry: the
# nearest ones win. Keeps a huge radius from flooding the state machine.
MAX_VEHICLES: Final = 150

# Static data: Bronze allows only 50 downloads a month, so download at most
# once a day, and after a failure wait before trying again. Trafiklab publishes
# the day's data between 03:00 and 07:00 Swedish time, so the daily download
# waits until this Swedish time and then gets the new data.
STATIC_READY_TIME: Final = time(7, 30)
# Loaded here, once: creating a ZoneInfo can read the time zone database from
# disk, and Home Assistant imports integrations outside the event loop.
STATIC_TIME_ZONE: Final = ZoneInfo("Europe/Stockholm")
STATIC_RETRY_AFTER_ERROR: Final = timedelta(hours=6)
STATIC_RETRY_AFTER_AUTH_ERROR: Final = timedelta(hours=24)
STATIC_CHECK_INTERVAL: Final = timedelta(hours=1)
# Keep only trips whose service runs in this window around today.
STATIC_DAYS_BEFORE: Final = 1
STATIC_DAYS_AFTER: Final = 2

# Back-off for the realtime feed after errors.
BACKOFF_MAX: Final = timedelta(minutes=15)
AUTH_BACKOFF: Final = timedelta(minutes=30)
