"""Shared test values; keep in step with scripts/make_fixtures.py."""

from datetime import UTC, datetime
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"
FEED = (FIXTURES / "sl_vehicle_positions.pb").read_bytes()
STATIC_ZIP = (FIXTURES / "sl_static.zip").read_bytes()
FEED_TIMESTAMP = 1765800000
NOW = datetime.fromtimestamp(FEED_TIMESTAMP, UTC)  # 2025-12-15 12:00 UTC
HOME = (59.3303, 18.0586)

REALTIME_URL = "https://opendata.samtrafiken.se/gtfs-rt/sl/VehiclePositions.pb"
STATIC_URL = "https://opendata.samtrafiken.se/gtfs/sl/sl.zip"

# Vehicles inside 3 km of HOME with fresh reports.
IN_AREA = {
    "9031001001004719",  # bus 1
    "9031001001004720",  # bus 676
    "9031001003000101",  # metro 14
    "9031001004000201",  # train 41
    "9031001005000301",  # ferry 80
    "9031001001009999",  # unknown trip
    "9031001006000401",  # tram 7, route_id only
}
