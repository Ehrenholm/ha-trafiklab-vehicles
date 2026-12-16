# Trafiklab Live Vehicles

[![Release](https://img.shields.io/github/v/release/Ehrenholm/ha-trafiklab-vehicles)](https://github.com/Ehrenholm/ha-trafiklab-vehicles/releases/latest)
[![Validate](https://github.com/Ehrenholm/ha-trafiklab-vehicles/actions/workflows/validate.yaml/badge.svg)](https://github.com/Ehrenholm/ha-trafiklab-vehicles/actions/workflows/validate.yaml)
[![Tests](https://github.com/Ehrenholm/ha-trafiklab-vehicles/actions/workflows/tests.yaml/badge.svg)](https://github.com/Ehrenholm/ha-trafiklab-vehicles/actions/workflows/tests.yaml)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-support%20me-ff5f5f?logo=ko-fi&logoColor=white)](https://ko-fi.com/ehrenholm)

A Home Assistant integration that shows live public-transport vehicles near you as
`geo_location` entities: buses, metro, pendeltåg and other trains, trams and boats. Each
vehicle inside a circle around your home (or any zone) becomes an entity with its line,
destination, bearing and speed. The entity is removed again when the vehicle leaves the
circle.

It reads the vehicle positions of [Trafiklab](https://www.trafiklab.se/)'s
**GTFS Regional** dataset from Samtrafiken. That covers SL (Stockholm), UL (Uppsala),
Östgötatrafiken, Skånetrafiken and many other Swedish operators.

Other integrations cover departures from a stop (HASL) or a single route (GTFS-RT
integrations). This one covers *every vehicle in an area*. That is what a map or a radar
card needs, for example the
[Flightradar Radar Card](https://github.com/Ehrenholm/flightradar-radar-card).

> Not affiliated with or endorsed by Trafiklab, Samtrafiken or any transport operator.

## Contents

- [How it works](#how-it-works)
- [Getting API keys](#getting-api-keys)
- [Quotas](#quotas)
- [Installation](#installation)
- [Configuration](#configuration)
- [Entities and attributes](#entities-and-attributes)
- [Keep the database small (recorder)](#keep-the-database-small-recorder)
- [Errors and back-off](#errors-and-back-off)
- [Using it on a map or radar](#using-it-on-a-map-or-radar)
- [Development](#development)
- [Data licence and attribution](#data-licence-and-attribution)

## How it works

1. **Realtime:** every scan interval the integration downloads the operator's
   `VehiclePositions` GTFS-RT feed:

   ```
   https://opendata.samtrafiken.se/gtfs-rt/{operator}/VehiclePositions.pb?key=…
   ```

   The feed covers the whole operator (for SL, a couple of thousand vehicles) and has no
   server-side area filter. The integration filters by distance locally: first a cheap
   bounding box, then the exact distance. Only vehicles inside your radius go further.
   It drops reports older than two minutes. A vehicle already on the map stays until it
   is 10 % beyond the radius, so a bus driving along the edge does not flicker in and
   out. At most the 150 nearest vehicles are kept.

2. **Static:** the realtime feed mostly carries only a `trip_id`. To turn that into
   "Bus 676 → Norrtälje", the integration downloads the operator's GTFS static zip
   **once a day, shortly after 07:30 Swedish time**. Trafiklab publishes the day's data between
   03:00 and 07:00, so the download always gets the new data:

   ```
   https://opendata.samtrafiken.se/gtfs/{operator}/{operator}.zip?key=…
   ```

   It reads only `routes.txt`, `trips.txt` and the calendar files, streaming them from
   the zip. It keeps only trips that run from yesterday to two days ahead. The result is a
   trip_id → (line, mode, destination) lookup, saved as a small gzip file in
   `.storage/trafiklab_vehicles/`. The zip is then deleted. After a restart the lookup
   loads from that file, so a restart never downloads the zip again.

   Until the first download has finished, vehicles still show, with mode `unknown`.

Several areas for the same operator share one static lookup and one daily download.
They also share the realtime feed: when one area has just downloaded it, the others use
that response instead of making their own call.

The integration has no Python requirements. It decodes the GTFS-RT protobuf with a
small built-in decoder, because the official `gtfs-realtime-bindings` package is tied
to protobuf versions that conflict with the one Home Assistant pins. The tests check the
decoder against the official bindings.

## Getting API keys

1. Create a free account at [trafiklab.se](https://www.trafiklab.se/) and log in.
2. Create a **project** (any name).
3. Add two APIs to the project:
   - **GTFS Regional Realtime**
   - **GTFS Regional Static**
4. Each API gets its own key. Copy both. You enter them when you add the integration.

Keys can take a few minutes to activate.

## Quotas

Trafiklab limits each key by level. New keys are **Bronze**. Trafiklab's GTFS Regional
page lists:

| Level  | Realtime calls/month | Realtime calls/min | Static downloads/month |
|--------|---------------------:|-------------------:|-----------------------:|
| Bronze |               30 000 |                 50 |                     50 |
| Silver |            2 000 000 |                250 |                    250 |
| Gold   |           22 500 000 |                500 |                  2 500 |

What that means here:

- **Realtime:** one poll is one call. 30 000 calls a month is one call every ~86 s, so
  the default scan interval is **90 s**, which keeps a Bronze key inside its quota.
  For a smoother map, ask Trafiklab for the **free upgrade to Silver**. You do that from
  the project page on trafiklab.se, with a short description of your use. Then lower the
  interval to 10–30 s (30 s ≈ 86 400 calls a month).
- Areas with the same operator and realtime key share calls. When an area polls and
  another area downloaded the feed less than ¾ of a scan interval ago, it uses that
  response. Two areas with the same interval cost about the same as one; areas with
  different intervals cost no more than the most frequent one, roughly. A different
  realtime key always makes its own calls.
- **Static:** one download a day is ~30 a month, inside Bronze's 50. The first start
  can add one extra download that day. A failed download
  waits 6 h before the next try, and a rejected key waits 24 h, so a broken key cannot
  use up the quota.

## Installation

<!-- ha-marketplace:exclude-start -->
### HACS (custom repository)

1. HACS → ⋮ → Custom repositories → add `https://github.com/Ehrenholm/ha-trafiklab-vehicles`,
   category **Integration**.
2. Install **Trafiklab Live Vehicles** and restart Home Assistant.

<!-- ha-marketplace:exclude-end -->

### Manual (fallback)

Use this if you do not use HACS.

1. Download the latest release from
   [Releases](https://github.com/Ehrenholm/ha-trafiklab-vehicles/releases/latest)
   (**Source code (zip)**) and unpack it.
2. Copy the `custom_components/trafiklab_vehicles` folder into your Home Assistant
   `config/custom_components/` folder.
3. Restart Home Assistant, then add **Trafiklab Live Vehicles** under
   Settings → Devices & services.

To update, replace the folder with the one from the new release and restart.

Requires Home Assistant 2025.3 or newer.

## Configuration

Settings → Devices & services → **Add integration** → *Trafiklab Live Vehicles*.

The setup screens are in English and Swedish; Home Assistant picks the one matching your
language setting.

**Step 1: keys**

| Field | Notes |
|---|---|
| GTFS Regional Realtime API key | Checked with one call when you submit |
| GTFS Regional Static API key | Used for the daily download only |
| Operator | GTFS Regional abbreviation, default `sl`. Pick from the list or type another one from [Trafiklab's operator table](https://www.trafiklab.se/api/gtfs-datasets/gtfs-regional/), e.g. `ul`, `otraf`, `skane` |

**Step 2: area** (can be changed later under *Configure*)

| Field | Default | Notes |
|---|---|---|
| Centre | `zone.home` | Home or any zone. The zone's current position is used on every poll |
| Radius | 3 km | 0.2–25 km |
| Modes | all | bus, metro, train, tram, ferry |
| Only these lines | empty (all) | Line numbers as on the vehicle, e.g. `676`, `14`, `41` |
| Update interval | 90 s | See [Quotas](#quotas) |

When a mode filter (not all five modes) or a line filter is set, vehicles whose trip is
not in the static data are left out. Without filters they show with mode `unknown`.

If Trafiklab rejects a key later, Home Assistant asks you to re-enter the keys
(reauthentication).

## Entities and attributes

### One `geo_location` entity per vehicle

- **Entity id:** `geo_location.trafiklab_vehicles_<operator>_<vehicle_id>`, for example
  `geo_location.trafiklab_vehicles_sl_9031001001004720`. The id stays the same while the
  vehicle changes trips.
- **Name:** `<Mode> <line> → <destination>`, e.g. `Bus 676 → Norrtälje`,
  `Metro 14 → Mörby centrum`, `Train 41 → Södertälje centrum`. If the trip is unknown,
  the name is `Vehicle <label>` or `Vehicle <vehicle_id>`.
- **State:** distance from the centre in km.
- Vehicle entities are **not** added to the entity registry, because they come and go
  all day and would fill it. They cannot be renamed in the UI, and they are created
  again by the first poll after a restart.
- The integration fires **no events** of its own. The standard *geo-location* automation
  trigger (enter/leave a zone) still works if you want it.

| Attribute | Example | Notes |
|---|---|---|
| `source` | `trafiklab_vehicles` | Always this value; use it to pick these entities |
| `latitude`, `longitude` | `59.341`, `18.056` | |
| `distance_km` | `1.208` | Same as the state, with more precision |
| `line` | `676` | `route_short_name`; `null` if unknown |
| `mode` | `bus` | `bus`, `metro`, `train`, `tram`, `ferry`, `other` or `unknown` |
| `destination` | `Norrtälje` | `trip_headsign`; `null` if unknown |
| `bearing` | `180.0` | Degrees, 0 = north; `null` if the vehicle does not report it |
| `speed_kmh` | `30.6` | `null` if not reported |
| `vehicle_id` | `9031001001004720` | |
| `trip_id` | `14010000664460001` | |
| `route_id` | `null` | Only when the feed sends it |
| `timestamp` | `2025-12-15T11:59:50+00:00` | Time of the position report (UTC) |
| `operator` | `sl` | |
| `train_number` | `2641` | Trains only, from `trip_short_name`; left out when unknown |
| `occupancy` | `few_seats_available` | How full the vehicle is. Only operators that publish it (Östgötatrafiken, Skånetrafiken); left out otherwise. `empty`, `many_seats_available`, `few_seats_available`, `standing_room_only`, `crushed_standing_room_only`, `full`, `not_accepting_passengers` or `not_boardable` |
| `attribution` | `Data from Trafiklab / Samtrafiken …` | |

`latitude`, `longitude`, `distance_km`, `bearing`, `speed_kmh`, `timestamp` and
`occupancy` are marked as *unrecorded attributes*: even without the recorder exclude below, the database
does not store a new attribute row on every poll.

### One sensor per area

`sensor.<area name>_vehicles_in_area` (e.g. `sensor.sl_near_home_vehicles_in_area`) is
the number of vehicles inside the circle. Attributes: `by_mode` (count per mode),
`operator`, `center`, `radius_km`, `static_trips` (trips in the lookup),
`static_downloaded_at` and `last_error`. The sensor is unavailable while the realtime
feed cannot be read.

## Keep the database small (recorder)

The state of a `geo_location` entity is its distance, which changes on every poll. Each
change is a new row in the recorder database and a logbook entry. Forty vehicles polled
every 30 s give over 100 000 rows a day, and every vehicle passing by adds its own
history. That history has little value, so exclude the vehicle entities from the
recorder. This also keeps them out of the logbook and history:

```yaml
# configuration.yaml
recorder:
  exclude:
    entity_globs:
      - geo_location.trafiklab_vehicles_*
```

Restart Home Assistant after adding it. The count sensor
(`sensor.*_vehicles_in_area`) is still recorded and gives a cheap history of how busy
your area is. If you already use `recorder: exclude:`, add the glob to your existing
list.

Home Assistant does not let an integration keep its own entities out of the recorder;
only this config can. So while the vehicles are still recorded, the integration shows a
notice under **Settings → System → Repairs** with the snippet above. It disappears after
the restart once the exclude is in place. To keep the vehicle history, ignore the notice.

## Errors and back-off

| Problem | What happens |
|---|---|
| Timeout, network error, HTTP 5xx, unreadable feed | Last positions are kept; the poll interval doubles per failure (max 15 min) |
| HTTP 429 (quota used up) | Same, and the server's `Retry-After` is respected |
| HTTP 401/403 (key rejected) | Reauthentication is started; polling slows to every 30 min |
| Any of the above for more than 2 min | Vehicles whose last report is older than 2 min are removed; the count sensor becomes unavailable |
| Static download fails | Cached lookup is kept; retry after 6 h (24 h if the key is rejected) |

The first error is logged as a warning, then quietly until the feed recovers. When it
recovers, the normal interval returns.

To report a problem, attach the diagnostics: **Settings → Devices & services →
Trafiklab Live Vehicles → ⋮ on the area → Download diagnostics**. The file shows the
state of both feeds and the static data. API keys and vehicle positions are removed from
it, so it does not reveal where you live.

## Using it on a map or radar

The entities work with Home Assistant's map card:

```yaml
type: map
geo_location_sources:
  - trafiklab_vehicles
```

The [Flightradar Radar Card](https://github.com/Ehrenholm/flightradar-radar-card) picks
`geo_location` entities by their `source` too (support for transit vehicles is planned).

Building your own card? [docs/card-developers.md](docs/card-developers.md) lists the
entity ids, attributes and update behaviour that stay stable between versions.

## Development

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python scripts/check_integration.py   # offline subset of hassfest
```

The tests use a GTFS-RT feed shaped like SL's (`tests/fixtures/sl_vehicle_positions.pb`)
and a tiny static zip (`tests/fixtures/sl_static.zip`), both generated by
`scripts/make_fixtures.py`. To test against real data, record a feed with your key (see
the script's docstring).

GitHub Actions runs the tests (`tests.yaml`), and the real hassfest and the HACS
validation (`validate.yaml`).

## Data licence and attribution

Vehicle positions and timetable data come from **Trafiklab / Samtrafiken**
([GTFS Regional](https://www.trafiklab.se/api/gtfs-datasets/gtfs-regional/)). Trafiklab
publishes the data under the
[CC0 1.0 Universal Public Domain Dedication](https://creativecommons.org/publicdomain/zero/1.0/deed.en).
CC0 needs no attribution, but we credit the source gladly. In line with the licence,
nothing here implies endorsement by Trafiklab, Samtrafiken or the operators.

The code in this repository is under the [MIT licence](LICENSE).
