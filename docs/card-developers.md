# Using the vehicles in a custom card

This page is for people who build a dashboard card (a map, a radar, a departure
board) on top of this integration. It describes what the integration promises to keep
stable. Anything listed here only changes in a new major version, with a note in the
release.

## Finding the vehicles

Every vehicle is one `geo_location` entity. Pick them by the `source` attribute, the same
way Home Assistant's own map card does:

```js
const vehicles = Object.values(hass.states).filter(
  (s) => s.entity_id.startsWith('geo_location.') && s.attributes.source === 'trafiklab_vehicles'
);
```

- The entity id is `geo_location.trafiklab_vehicles_<operator>_<vehicle_id>`, for example
  `geo_location.trafiklab_vehicles_sl_9031001001004720`. Filter on the `operator`
  attribute, or on the id prefix `geo_location.trafiklab_vehicles_sl_`, to show one
  operator only.
- A vehicle that is inside two configured areas exists **once**. Entities are not tied to
  an area, so a card should filter by its own centre and radius.
- Entities appear when a vehicle enters an area and are **removed** when it leaves, or
  when its last report is more than two minutes old. A card should treat a missing
  entity as "gone", not as an error.
- Vehicle entities are not in the entity registry, so they have no `unique_id` and cannot
  be picked in an entity selector. Use `source` (and optionally `operator`) in the card
  config instead of entity ids.

## Attributes

| Attribute | Type | Notes |
|---|---|---|
| `source` | string | Always `trafiklab_vehicles` |
| `latitude`, `longitude` | number | WGS84 degrees |
| `distance_km` | number | From the centre of the area that created the entity |
| `vehicle_id` | string | Stable for the physical vehicle across trips. Use it as the track id |
| `line` | string or null | The line as shown on the vehicle, e.g. `676`. `null` until the static data has loaded, or if the trip is unknown |
| `mode` | string | `bus`, `metro`, `train`, `tram`, `ferry`, `other` or `unknown` |
| `destination` | string or null | The trip's headsign |
| `bearing` | number or null | Degrees, 0 = north, clockwise. `null` when the vehicle does not report it |
| `speed_kmh` | number or null | Km/h (not knots). `null` when not reported |
| `timestamp` | string | ISO 8601, UTC: when the vehicle reported this position |
| `trip_id`, `route_id` | string or null | GTFS ids |
| `operator` | string | GTFS Regional abbreviation, e.g. `sl` |
| `train_number` | string | Trains only; **left out** when unknown |
| `occupancy` | string | Only for operators that publish it; **left out** otherwise. One of `empty`, `many_seats_available`, `few_seats_available`, `standing_room_only`, `crushed_standing_room_only`, `full`, `not_accepting_passengers`, `not_boardable` |
| `friendly_name` | string | E.g. `Bus 676 → Norrtälje` |
| `icon` | string | `mdi:bus`, `mdi:subway-variant`, `mdi:train`, `mdi:tram`, `mdi:ferry` or `mdi:map-marker` |

The state is the distance in km, rounded by Home Assistant. Use `distance_km` for the
precise value.

There is no altitude: everything is on the ground (or water).

## The area: centre and radius

Each configured area has a sensor, `sensor.<area name>_vehicles_in_area`, with these
attributes:

| Attribute | Notes |
|---|---|
| `operator` | e.g. `sl` |
| `center` | An entity id: `zone.home` or another zone. Read its `latitude`/`longitude` |
| `radius_km` | The area's radius |
| `by_mode` | Count per mode |
| `last_error` | `null` when all is well |

A card can take this sensor as its `entity` and read the centre and radius from it, so
the user does not have to type them twice. The sensor is unavailable while the realtime
feed cannot be read; the vehicle entities then keep their last positions until they are
two minutes old.

## Update rate

All vehicles update together, once per scan interval: 90 s by default, 10–30 s with a
Silver key. Between updates, positions are static. For smooth motion, dead-reckon from
`bearing` and `speed_kmh`, and cap it (a bus stops at every stop): for example, stop
extrapolating after one scan interval. `speed_kmh` is often `0` at stops and `null` on
some operators' feeds.
