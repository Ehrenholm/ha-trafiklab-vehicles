"""End-to-end tests: setup, entities, errors, static cache, unload."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.trafiklab_vehicles.const import (
    CONF_LINES,
    CONF_MODES,
    DOMAIN,
    STATIC_TIME_ZONE,
)
from custom_components.trafiklab_vehicles.geo_location import entity_id_for
from custom_components.trafiklab_vehicles.static_manager import latest_publication

from .const import FEED, IN_AREA, REALTIME_URL, STATIC_URL, STATIC_ZIP

BUS_676 = entity_id_for("sl", "9031001001004720")
SENSOR = "sensor.sl_near_home_vehicles_in_area"


def _geo_ids(hass: HomeAssistant) -> set[str]:
    return set(hass.states.async_entity_ids("geo_location"))


def _expected_ids(ids=IN_AREA) -> set[str]:
    return {entity_id_for("sl", vid) for vid in ids}


def _mock_ok(aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, content=FEED)
    aioclient_mock.get(STATIC_URL, content=STATIC_ZIP)


def _calls(aioclient_mock: AiohttpClientMocker, url: str) -> int:
    return sum(1 for call in aioclient_mock.mock_calls if str(call[1]).startswith(url))


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_setup_creates_entities(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Vehicles in the area become geo_location entities with full attributes."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert _geo_ids(hass) == _expected_ids()
    # The static data downloads in the background, once, with the static key.
    assert _calls(aioclient_mock, STATIC_URL) == 1
    static_call = next(c for c in aioclient_mock.mock_calls if str(c[1]).startswith(STATIC_URL))
    assert static_call[1].query["key"] == "st-key"

    # The first poll ran before the static data was loaded; the next has lines.
    await _tick(hass, freezer, 30)
    state = hass.states.get(BUS_676)
    assert state is not None
    assert state.name == "Bus 676 → Norrtälje"
    assert state.state == "1.2"  # km, rounded by GeolocationEvent
    attrs = state.attributes
    assert attrs["source"] == "trafiklab_vehicles"
    assert attrs["line"] == "676"
    assert attrs["mode"] == "bus"
    assert attrs["destination"] == "Norrtälje"
    assert attrs["vehicle_id"] == "9031001001004720"
    assert attrs["trip_id"] == "14010000664460001"
    assert attrs["bearing"] == 180.0
    assert attrs["speed_kmh"] == 0.0
    assert attrs["operator"] == "sl"
    assert attrs["timestamp"] == "2025-12-15T11:59:50+00:00"
    assert attrs["latitude"] == pytest.approx(59.341, abs=1e-4)
    assert attrs["unit_of_measurement"] == "km"
    assert attrs["icon"] == "mdi:bus"
    assert "Trafiklab" in attrs["attribution"]
    assert hass.states.get(entity_id_for("sl", "9031001003000101")).attributes["icon"] == (
        "mdi:subway-variant"
    )

    sensor = hass.states.get(SENSOR)
    assert sensor.state == "7"
    assert sensor.attributes["by_mode"] == {
        "bus": 2,
        "metro": 1,
        "train": 1,
        "ferry": 1,
        "tram": 1,
        "unknown": 1,
    }
    assert sensor.attributes["static_trips"] == 7

    # Vehicles are not put in the entity registry; the sensor is.
    registry = er.async_get(hass)
    assert registry.async_get(BUS_676) is None
    assert registry.async_get(SENSOR) is not None

    # Static cache written to .storage/trafiklab_vehicles.
    assert Path(hass.config.path(".storage", DOMAIN, "sl_lookup.csv.gz")).exists()
    assert not Path(hass.config.path(".storage", DOMAIN, "sl.zip.part")).exists()


async def test_unrecorded_attributes(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Volatile attributes are marked unrecorded."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data.coordinator
    entity = next(
        e for e in hass.data["entity_components"]["geo_location"].entities if e.entity_id == BUS_676
    )
    unrecorded = entity._state_info["unrecorded_attributes"]
    assert {
        "latitude",
        "longitude",
        "bearing",
        "speed_kmh",
        "timestamp",
        "distance_km",
    } <= unrecorded
    assert "source" not in unrecorded
    assert coordinator.update_interval == timedelta(seconds=30)


async def test_vehicles_enter_and_leave(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Entities are removed when vehicles leave and created when they come back."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    assert len(_geo_ids(hass)) == 7

    # An empty feed (header only) removes every vehicle.
    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, content=b"\x0a\x05\x0a\x032.0")
    await _tick(hass, freezer, 30)
    assert _geo_ids(hass) == set()
    assert hass.states.get(SENSOR).state == "0"

    # The feed's vehicles are now 60 s older; still fresh enough.
    _mock_ok(aioclient_mock)
    await _tick(hass, freezer, 30)
    assert _geo_ids(hass) == _expected_ids()


async def test_errors_keep_then_expire(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """On errors the last positions stay, polling backs off, stale vehicles expire."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data.coordinator

    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, status=500)
    await _tick(hass, freezer, 30)
    assert _geo_ids(hass) == _expected_ids()  # kept
    assert coordinator.failures == 1
    assert coordinator.update_interval == timedelta(seconds=60)
    assert hass.states.get(SENSOR).state == "7"

    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, exc=TimeoutError())
    await _tick(hass, freezer, 60)
    # Reports are now 90-100 s old (bus 676 was 10 s old at the start).
    assert BUS_676 in _geo_ids(hass)
    assert coordinator.update_interval == timedelta(seconds=120)

    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, status=429, headers={"Retry-After": "600"})
    await _tick(hass, freezer, 120)
    # Every report is now older than two minutes.
    assert _geo_ids(hass) == set()
    assert coordinator.update_interval == timedelta(seconds=600)
    assert hass.states.get(SENSOR).state == STATE_UNAVAILABLE
    assert "Rate limited" in coordinator.last_error

    # Recovery resets the interval.
    _mock_ok(aioclient_mock)
    await _tick(hass, freezer, 600)
    assert coordinator.failures == 0
    assert coordinator.update_interval == timedelta(seconds=30)
    assert hass.states.get(SENSOR).state == "0"  # feed is now 13 min old: all stale


async def test_garbage_feed_is_an_error(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A feed that is not protobuf (e.g. an HTML error page) keeps the last data."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, content=b"<html>\xff\xff\xff\xff</html>")
    await _tick(hass, freezer, 30)
    coordinator = config_entry.runtime_data.coordinator
    assert coordinator.failures == 1
    assert "Bad realtime data" in coordinator.last_error
    assert _geo_ids(hass) == _expected_ids()


async def test_auth_error_starts_reauth(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A rejected key while running starts reauth and backs off."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, status=401)
    await _tick(hass, freezer, 30)
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    assert config_entry.runtime_data.coordinator.update_interval == timedelta(minutes=30)


async def test_setup_auth_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A rejected key at startup fails setup with reauth."""
    aioclient_mock.get(REALTIME_URL, status=403)
    aioclient_mock.get(STATIC_URL, content=STATIC_ZIP)
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert hass.data[DOMAIN]["static"] == {}


async def test_setup_not_ready(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A network error at startup retries later."""
    aioclient_mock.get(REALTIME_URL, exc=TimeoutError())
    aioclient_mock.get(STATIC_URL, content=STATIC_ZIP)
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_static_cache_survives_restart(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A reload uses the cache; the next download waits for 07:30 the next day."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    assert _calls(aioclient_mock, STATIC_URL) == 1

    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    # Lines are known on the very first poll after the restart.
    assert hass.states.get(BUS_676).name == "Bus 676 → Norrtälje"

    # Downloaded at 13:00 local time. Hourly checks do nothing until Trafiklab
    # has published the next day's data: 18 h later it is 07:00, still too early.
    for _ in range(18):
        freezer.tick(timedelta(hours=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    # 08:00: the first check after 07:30 downloads.
    freezer.tick(timedelta(hours=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _calls(aioclient_mock, STATIC_URL) == 2
    # And not again until 07:30 the day after.
    for _ in range(23):
        freezer.tick(timedelta(hours=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert _calls(aioclient_mock, STATIC_URL) == 2
    freezer.tick(timedelta(hours=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _calls(aioclient_mock, STATIC_URL) == 3


async def test_static_errors_back_off(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A failed static download is retried after 6 h, a rejected key after 24 h."""
    aioclient_mock.get(REALTIME_URL, content=FEED)
    aioclient_mock.get(STATIC_URL, status=500)
    await _setup(hass, config_entry)
    static = config_entry.runtime_data.static
    assert static.lookup is None
    assert "failed" in static.last_error
    assert _calls(aioclient_mock, STATIC_URL) == 1
    # Vehicles still show, without line data.
    assert hass.states.get(BUS_676).attributes["mode"] == "unknown"

    for _ in range(5):
        await _tick(hass, freezer, 3600)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    aioclient_mock.clear_requests()
    aioclient_mock.get(REALTIME_URL, content=FEED)
    aioclient_mock.get(STATIC_URL, status=401)
    await _tick(hass, freezer, 3601)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    assert "rejected" in static.last_error
    for _ in range(23):
        await _tick(hass, freezer, 3600)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    await _tick(hass, freezer, 3601)
    assert _calls(aioclient_mock, STATIC_URL) == 2


async def test_static_not_a_zip(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A body that is not a zip backs off like any other failure."""
    aioclient_mock.get(REALTIME_URL, content=FEED)
    aioclient_mock.get(STATIC_URL, content=b"<html>maintenance</html>")
    await _setup(hass, config_entry)
    static = config_entry.runtime_data.static
    assert static.lookup is None
    assert "failed" in static.last_error
    for _ in range(5):
        await _tick(hass, freezer, 3600)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    assert not Path(hass.config.path(".storage", DOMAIN, "sl.zip.part")).exists()


async def test_filters_from_options(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Mode and line filters apply; changing options reloads the entry."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_MODES: ["bus"], CONF_LINES: ["676"]}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _geo_ids(hass) == {BUS_676}


async def test_zone_center(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """A zone far away from every vehicle gives no entities."""
    hass.states.async_set("zone.uppsala", "0", {"latitude": 59.8586, "longitude": 17.6454})
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, "center": "zone.uppsala"}
    )
    _mock_ok(aioclient_mock)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _geo_ids(hass) == set()
    assert hass.states.get(SENSOR).state == "0"
    assert hass.states.get(SENSOR).attributes["center"] == "zone.uppsala"


async def test_unload_removes_entities(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Unloading removes vehicles and stops the static manager."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert _geo_ids(hass) == set()
    assert hass.data[DOMAIN]["static"] == {}


async def test_two_areas_share_static_and_vehicles(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Two SL areas download the static data once and never duplicate a vehicle."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    second = MockConfigEntry(
        domain=DOMAIN,
        title="SL near Work",
        data=dict(config_entry.data),
        options={**config_entry.options, "center": "zone.work"},
        unique_id="sl_zone.work",
    )
    hass.states.async_set("zone.work", "0", {"latitude": 59.331, "longitude": 18.059})
    await _setup(hass, second)
    assert _calls(aioclient_mock, STATIC_URL) == 1
    assert _geo_ids(hass) == _expected_ids()
    assert hass.states.get("sensor.sl_near_work_vehicles_in_area").state == "7"


async def test_two_areas_share_realtime_calls(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Two areas of the same operator and key use one realtime call per poll."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    second = MockConfigEntry(
        domain=DOMAIN,
        title="SL near Work",
        data=dict(config_entry.data),
        options={**config_entry.options, "center": "zone.work"},
        unique_id="sl_zone.work",
    )
    hass.states.async_set("zone.work", "0", {"latitude": 59.331, "longitude": 18.059})
    await _setup(hass, second)
    assert _calls(aioclient_mock, REALTIME_URL) == 1
    assert hass.states.get("sensor.sl_near_work_vehicles_in_area").state == "7"

    for polls in range(2, 5):
        await _tick(hass, freezer, 30)
        assert _calls(aioclient_mock, REALTIME_URL) == polls

    # A different key is a different quota: it gets its own calls.
    third = MockConfigEntry(
        domain=DOMAIN,
        title="SL other key",
        data={**config_entry.data, "realtime_key": "other-key"},
        options={**config_entry.options, "center": "zone.work"},
        unique_id="sl_zone.work_other",
    )
    await _setup(hass, third)
    assert _calls(aioclient_mock, REALTIME_URL) == 5

    # Unloading every area forgets the shared feeds.
    for entry in (config_entry, second, third):
        assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.data[DOMAIN]["feeds"] == {}


async def test_recorder_repair_issue(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A Repairs notice suggests the exclude while the recorder saves vehicles."""
    _mock_ok(aioclient_mock)
    hass.config.components.add("recorder")
    issues = ir.async_get(hass)
    with patch(
        "homeassistant.components.recorder.is_entity_recorded", return_value=True
    ) as recorded:
        await _setup(hass, config_entry)
    recorded.assert_called_with(hass, "geo_location.trafiklab_vehicles_sl_0")
    issue = issues.async_get_issue(DOMAIN, "recorder_not_excluded")
    assert issue is not None
    assert issue.translation_placeholders == {"glob": "geo_location.trafiklab_vehicles_*"}

    # Once the user has excluded the entities, the notice goes away.
    with patch("homeassistant.components.recorder.is_entity_recorded", return_value=False):
        assert await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert issues.async_get_issue(DOMAIN, "recorder_not_excluded") is None


async def test_no_repair_issue_without_recorder(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Without the recorder there is nothing to suggest."""
    _mock_ok(aioclient_mock)
    await _setup(hass, config_entry)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "recorder_not_excluded") is None


@pytest.mark.parametrize(
    ("local_now", "expected"),
    [
        ("2025-12-15 13:00", "2025-12-15 07:30"),
        ("2025-12-15 07:30", "2025-12-15 07:30"),
        ("2025-12-15 07:29", "2025-12-14 07:30"),
        ("2025-12-15 00:10", "2025-12-14 07:30"),
        # The night summer time ends: still 07:30 local, not 06:30.
        ("2025-10-26 09:00", "2025-10-26 07:30"),
    ],
)
async def test_latest_publication(hass: HomeAssistant, local_now: str, expected: str) -> None:
    """The daily download waits for 07:30 Swedish time."""
    tz = dt_util.get_time_zone("Europe/Stockholm")
    now = datetime.fromisoformat(local_now).replace(tzinfo=tz)
    ready = latest_publication(dt_util.as_utc(now))
    assert ready == datetime.fromisoformat(expected).replace(tzinfo=tz)
    assert ready.strftime("%H:%M") == "07:30"


async def test_latest_publication_other_time_zone(hass: HomeAssistant) -> None:
    """A Home Assistant in another time zone still waits for 07:30 in Sweden."""
    await hass.config.async_update(time_zone="America/New_York")
    # 02:00 in New York is 08:00 in Stockholm: today's data is out.
    now = datetime(2025, 12, 15, 2, 0, tzinfo=dt_util.get_time_zone("America/New_York"))
    ready = latest_publication(now)
    assert ready == datetime(2025, 12, 15, 7, 30, tzinfo=dt_util.get_time_zone("Europe/Stockholm"))


async def test_latest_publication_does_not_load_the_time_zone(hass: HomeAssistant) -> None:
    """It runs in the event loop, so it must reuse the zone loaded at import."""
    # With an empty cache, looking the zone up again would read it from disk
    # and return a new object.
    ZoneInfo.clear_cache(only_keys=["Europe/Stockholm"])
    assert latest_publication(dt_util.utcnow()).tzinfo is STATIC_TIME_ZONE
