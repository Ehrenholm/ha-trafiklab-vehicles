"""Keeps the GTFS static lookup fresh without exceeding the static quota."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from pathlib import Path
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import TrafiklabAuthError, TrafiklabClient, TrafiklabRateLimitError
from .const import (
    DOMAIN,
    STATIC_CHECK_INTERVAL,
    STATIC_DAYS_AFTER,
    STATIC_DAYS_BEFORE,
    STATIC_READY_TIME,
    STATIC_RETRY_AFTER_AUTH_ERROR,
    STATIC_RETRY_AFTER_ERROR,
    STATIC_TIME_ZONE,
)
from .static import StaticLookup, load_cache, parse_static_zip, save_cache

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1


class StaticDataManager:
    """Loads the cached lookup and refreshes it once a day.

    The download runs at the first hourly check after STATIC_READY_TIME, when
    Trafiklab has published the day's data, so it always gets fresh data and
    never runs twice for the same publication.

    One manager per operator is shared by all config entries for that
    operator, so two areas never download the same zip twice.
    """

    def __init__(self, hass: HomeAssistant, operator: str, key: str) -> None:
        """Initialise the manager."""
        self.hass = hass
        self.operator = operator
        self.key = key
        self.lookup: StaticLookup | None = None
        self.last_error: str | None = None
        self._client = TrafiklabClient(async_get_clientsession(hass), operator)
        self._dir = Path(hass.config.path(".storage", DOMAIN))
        self._cache_path = self._dir / f"{operator}_lookup.csv.gz"
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, f"{DOMAIN}.{operator}_static"
        )
        self._meta: dict[str, Any] = {}
        self._unsub: CALLBACK_TYPE | None = None
        self._running = False
        self.users = 0

    @property
    def downloaded_at(self) -> datetime | None:
        """When the static data was last downloaded."""
        value = self._meta.get("downloaded_at")
        return dt_util.parse_datetime(value) if value else None

    async def async_start(self) -> None:
        """Load the cache, then refresh in the background when due."""
        self._meta = await self._store.async_load() or {}
        self.lookup = await self.hass.async_add_executor_job(load_cache, self._cache_path)
        if self.lookup is not None:
            _LOGGER.debug(
                "Loaded %d cached trips for %s (built %s)",
                len(self.lookup),
                self.operator,
                self.lookup.built,
            )
        self._unsub = async_track_time_interval(
            self.hass, self._async_tick, STATIC_CHECK_INTERVAL, cancel_on_shutdown=True
        )
        self.hass.async_create_background_task(
            self.async_refresh_if_due(), f"{DOMAIN} static refresh {self.operator}"
        )

    @callback
    def async_stop(self) -> None:
        """Stop the periodic check."""
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def _async_tick(self, _now: datetime) -> None:
        await self.async_refresh_if_due()

    def is_due(self, now: datetime | None = None) -> bool:
        """Return True when a download may and should happen now."""
        now = now or dt_util.utcnow()
        if (nxt := self._meta.get("next_attempt")) and (
            (nxt_dt := dt_util.parse_datetime(nxt)) and now < nxt_dt
        ):
            return False
        if self.lookup is None:
            return True
        downloaded = self.downloaded_at
        return downloaded is None or downloaded < latest_publication(now)

    async def async_refresh_if_due(self) -> None:
        """Download and parse the static zip if it is due."""
        if self._running or not self.is_due():
            return
        self._running = True
        try:
            await self._async_refresh()
        finally:
            self._running = False

    async def _async_refresh(self) -> None:
        now = dt_util.utcnow()
        self._meta["last_attempt"] = now.isoformat()
        zip_path = self._dir / f"{self.operator}.zip.part"
        await self.hass.async_add_executor_job(self._dir.mkdir, 0o755, True, True)
        fh = await self.hass.async_add_executor_job(open, zip_path, "wb")
        closed = False
        try:

            async def write(chunk: bytes) -> None:
                await self.hass.async_add_executor_job(fh.write, chunk)

            # No conditional GET: the lookup keeps only trips running around
            # the day it was built, so it must be rebuilt daily anyway.
            await self._client.download_static(self.key, write)
            await self.hass.async_add_executor_job(fh.close)
            closed = True
            lookup = await self.hass.async_add_executor_job(self._parse_and_cache, zip_path)
            self.lookup = lookup
            _LOGGER.info("Loaded GTFS static data for %s: %d trips", self.operator, len(lookup))
            self._meta.update(
                downloaded_at=now.isoformat(),
                next_attempt=None,
                last_error=None,
            )
            self.last_error = None
        except TrafiklabAuthError as err:
            self._fail(now, STATIC_RETRY_AFTER_AUTH_ERROR, f"Static API key rejected: {err}")
        except TrafiklabRateLimitError as err:
            wait = max(STATIC_RETRY_AFTER_ERROR, timedelta(seconds=err.retry_after or 0))
            self._fail(now, wait, "Static data quota used up")
        except Exception as err:  # noqa: BLE001
            # Anything else (network, a non-zip body, a malformed file) must
            # also back off, or every hourly check would use up the quota.
            self._fail(now, STATIC_RETRY_AFTER_ERROR, f"Static data download failed: {err}")
        finally:
            if not closed:
                await self.hass.async_add_executor_job(fh.close)
            await self.hass.async_add_executor_job(_unlink, zip_path)
            await self._store.async_save(self._meta)

    def _fail(self, now: datetime, wait: timedelta, message: str) -> None:
        self.last_error = message
        self._meta["last_error"] = message
        self._meta["next_attempt"] = (now + wait).isoformat()
        level = logging.WARNING if self.lookup is None else logging.INFO
        _LOGGER.log(
            level,
            "%s (%s); next try after %s%s",
            message,
            self.operator,
            dt_util.as_local(now + wait).strftime("%Y-%m-%d %H:%M"),
            "" if self.lookup is None else ", keeping the cached data",
        )

    def _parse_and_cache(self, zip_path: Path) -> StaticLookup:
        today = dt_util.now().date()
        lookup = parse_static_zip(zip_path, today, STATIC_DAYS_BEFORE, STATIC_DAYS_AFTER)
        save_cache(lookup, self._cache_path)
        return lookup


def latest_publication(now: datetime) -> datetime:
    """Return the most recent STATIC_READY_TIME at or before now.

    Trafiklab publishes on Swedish time, so this uses Stockholm time whatever
    time zone Home Assistant runs in.
    """
    local = now.astimezone(dt_util.get_time_zone(STATIC_TIME_ZONE))
    ready = local.replace(
        hour=STATIC_READY_TIME.hour,
        minute=STATIC_READY_TIME.minute,
        second=0,
        microsecond=0,
    )
    if local < ready:
        ready = (local - timedelta(days=1)).replace(
            hour=STATIC_READY_TIME.hour,
            minute=STATIC_READY_TIME.minute,
            second=0,
            microsecond=0,
        )
    return ready


def _unlink(path: Path) -> None:
    path.unlink(missing_ok=True)


async def async_get_manager(hass: HomeAssistant, operator: str, key: str) -> StaticDataManager:
    """Return the shared manager for an operator, starting it if needed."""
    managers: dict[str, StaticDataManager] = hass.data.setdefault(DOMAIN, {}).setdefault(
        "static", {}
    )
    manager = managers.get(operator)
    if manager is None:
        manager = StaticDataManager(hass, operator, key)
        managers[operator] = manager
        await manager.async_start()
    elif key and manager.key != key:
        manager.key = key
    manager.users += 1
    return manager


@callback
def async_release_manager(hass: HomeAssistant, manager: StaticDataManager) -> None:
    """Drop a user of the manager; stop it when nobody uses it."""
    manager.users -= 1
    if manager.users <= 0:
        manager.async_stop()
        hass.data.get(DOMAIN, {}).get("static", {}).pop(manager.operator, None)
