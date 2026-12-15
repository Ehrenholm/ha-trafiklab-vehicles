"""Regenerate the test fixtures.

tests/fixtures/sl_vehicle_positions.pb is a GTFS-RT FeedMessage shaped like
SL's VehiclePositions feed (ids, field usage), built with the official
gtfs-realtime-bindings so the built-in decoder is tested against real
protobuf encoding. Replace it with a recorded feed when you have a key:

    curl --compressed -o tests/fixtures/sl_vehicle_positions.pb \
      "https://opendata.samtrafiken.se/gtfs-rt/sl/VehiclePositions.pb?key=$KEY"

(then adapt the expected values in tests/test_realtime.py).

tests/fixtures/sl_static.zip is a tiny GTFS static zip with routes.txt,
trips.txt, calendar.txt and calendar_dates.txt.

Run: python scripts/make_fixtures.py   (needs gtfs-realtime-bindings)
"""

from pathlib import Path
import zipfile

from google.transit import gtfs_realtime_pb2

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
FEED_TIMESTAMP = 1765800000  # 2025-12-15 12:00:00 UTC

# Home in the tests: Stockholm Centralstation area.
HOME = (59.3303, 18.0586)

VEHICLES = [
    # entity id, vehicle id, label, trip id, route id, lat, lon, bearing, speed m/s, age s
    (
        "1",
        "9031001001004719",
        "4719",
        "14010000664452803",
        "",
        59.3326,
        18.0649,
        87.0,
        8.5,
        5,
    ),  # bus 1 -> Stora Essingen, ~0.4 km
    (
        "2",
        "9031001001004720",
        "",
        "14010000664460001",
        "",
        59.3410,
        18.0560,
        180.0,
        0.0,
        10,
    ),  # bus 676 -> Norrtälje, ~1.2 km
    (
        "3",
        "9031001003000101",
        "",
        "14010000700000011",
        "",
        59.3310,
        18.0590,
        0.0,
        15.0,
        2,
    ),  # metro 14 -> Mörby centrum, ~0.1 km
    (
        "4",
        "9031001004000201",
        "",
        "14010000800000021",
        "",
        59.3200,
        18.0700,
        200.0,
        20.0,
        3,
    ),  # train 41 -> Södertälje, ~1.3 km
    (
        "5",
        "9031001005000301",
        "",
        "14010000900000031",
        "",
        59.3250,
        18.0800,
        45.0,
        4.0,
        4,
    ),  # ferry 80 -> Nacka strand, ~1.3 km
    (
        "6",
        "9031001001009999",
        "",
        "99999999999999999",
        "",
        59.3350,
        18.0500,
        270.0,
        6.0,
        6,
    ),  # unknown trip, ~0.7 km
    (
        "7",
        "9031001001008888",
        "",
        "14010000664452804",
        "",
        59.5000,
        18.3000,
        0.0,
        10.0,
        5,
    ),  # bus far away (~22 km)
    (
        "8",
        "9031001001007777",
        "",
        "14010000664452805",
        "",
        59.3330,
        18.0600,
        0.0,
        0.0,
        600,
    ),  # stale (10 min old)
    (
        "9",
        "9031001006000401",
        "",
        "",
        "9011001000700000",
        59.3290,
        18.0550,
        10.0,
        5.0,
        1,
    ),  # tram by route_id only
]


def make_feed() -> bytes:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.incrementality = gtfs_realtime_pb2.FeedHeader.FULL_DATASET
    feed.header.timestamp = FEED_TIMESTAMP
    for eid, vid, label, trip, route, lat, lon, bearing, speed, age in VEHICLES:
        ent = feed.entity.add()
        ent.id = eid
        vp = ent.vehicle
        if trip:
            vp.trip.trip_id = trip
            vp.trip.schedule_relationship = 0
            vp.trip.start_date = "20251215"
        if route:
            vp.trip.route_id = route
        vp.position.latitude = lat
        vp.position.longitude = lon
        vp.position.bearing = bearing
        vp.position.speed = speed
        vp.timestamp = FEED_TIMESTAMP - age
        vp.vehicle.id = vid
        if label:
            vp.vehicle.label = label
        vp.current_status = 2
    # A trip update entity without a vehicle must be ignored.
    ent = feed.entity.add()
    ent.id = "tu-1"
    ent.trip_update.trip.trip_id = "14010000664452803"
    return feed.SerializeToString()


ROUTES = """route_id,agency_id,route_short_name,route_long_name,route_type,route_url
9011001000100000,14010000000001001,1,,700,
9011001067600000,14010000000001001,676,,700,
9011001001400000,14010000000001001,14,,401,
9011001004100000,14010000000001001,41,,100,
9011001008000000,14010000000001001,80,,1000,
9011001000700000,14010000000001001,7,,900,
"""

TRIPS = """route_id,service_id,trip_id,trip_headsign,direction_id,shape_id
9011001000100000,1,14010000664452803,Stora Essingen,0,1
9011001000100000,1,14010000664452804,Stora Essingen,0,1
9011001000100000,1,14010000664452805,Stora Essingen,0,1
9011001067600000,1,14010000664460001,Norrtälje,0,2
9011001001400000,2,14010000700000011,Mörby centrum,1,3
9011001004100000,1,14010000800000021,Södertälje centrum,0,4
9011001008000000,3,14010000900000031,Nacka strand,0,5
9011001000100000,9,14010000999999999,Old trip,0,1
"""

# service 1 runs every day of December 2025; 2 is added by calendar_dates on
# the test day; 3 runs weekdays; 9 ended in 2024 and must be filtered out.
CALENDAR = """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
1,1,1,1,1,1,1,1,20251201,20251231
3,1,1,1,1,1,0,0,20251201,20251231
9,1,1,1,1,1,1,1,20240101,20241231
"""

CALENDAR_DATES = """service_id,date,exception_type
2,20251215,1
9,20251215,2
"""


def make_static() -> None:
    with zipfile.ZipFile(FIXTURES / "sl_static.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("routes.txt", "﻿" + ROUTES)
        zf.writestr("trips.txt", TRIPS)
        zf.writestr("calendar.txt", CALENDAR)
        zf.writestr("calendar_dates.txt", CALENDAR_DATES)
        zf.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\n1,X,59,18\n")


if __name__ == "__main__":
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "sl_vehicle_positions.pb").write_bytes(make_feed())
    make_static()
    print("Wrote", *sorted(p.name for p in FIXTURES.iterdir()))
