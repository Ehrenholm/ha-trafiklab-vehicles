"""Polls the realtime feed and keeps the vehicles inside the area."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
import logging
from typing import TYPE_CHECKING

from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    TrafiklabAuthError,
    TrafiklabClient,
    TrafiklabError,
    TrafiklabRateLimitError,
)
from .const import (
    ALL_MODES,
    AUTH_BACKOFF,
    BACKOFF_MAX,
    CONF_CENTER,
    CONF_LINES,
    CONF_MODES,
    CONF_OPERATOR,
    CONF_RADIUS,
    CONF_REALTIME_KEY,
    CONF_SCAN_INTERVAL,
    DEFAULT_CENTER,
    DEFAULT_RADIUS_KM,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_VEHICLES,
    STALE_AFTER,
)
from .gtfsrt import DecodeError
from .realtime import Vehicle, parse_feed

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from .static_manager import StaticDataManager

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class AreaConfig:
    """The effective settings of one config entry."""

    operator: str
    realtime_key: str
    center: str
    radius_km: float
    modes: list[str]
    lines: list[str]
    scan_interval: int

    @classmethod
    def from_entry(cls, entry: ConfigEntry) -> AreaConfig:
        """Merge data and options."""
        cfg = {**entry.data, **entry.options}
        return cls(
            operator=cfg[CONF_OPERATOR],
            realtime_key=cfg[CONF_REALTIME_KEY],
            center=cfg.get(CONF_CENTER) or DEFAULT_CENTER,
            radius_km=float(cfg.get(CONF_RADIUS, DEFAULT_RADIUS_KM)),
            modes=list(cfg.get(CONF_MODES) or ALL_MODES),
            lines=[str(x) for x in cfg.get(CONF_LINES) or []],
            scan_interval=int(cfg.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        )


class TrafiklabVehiclesCoordinator(DataUpdateCoordinator[dict[str, Vehicle]]):
    """Fetches VehiclePositions and filters them to the area.

    Errors after the first refresh do not make the entities unavailable: the
    last positions are kept, polling backs off, and vehicles whose last report
    is older than STALE_AFTER are dropped. A rejected key starts reauth.
    """

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        static: StaticDataManager,
    ) -> None:
        """Initialise the coordinator."""
        self.area = AreaConfig.from_entry(entry)
        self._base_interval = timedelta(seconds=self.area.scan_interval)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.area.operator}",
            update_interval=self._base_interval,
        )
        self.static = static
        self.client = TrafiklabClient(async_get_clientsession(hass), self.area.operator)
        self.failures = 0
        self.last_error: str | None = None
        self.last_feed_success: datetime | None = None
        self._warned_center = False

    @property
    def feed_ok(self) -> bool:
        """True when the feed was read recently enough to trust the data."""
        return (
            self.last_feed_success is not None
            and dt_util.utcnow() - self.last_feed_success <= STALE_AFTER + self._base_interval
        )

    def center(self) -> tuple[float, float]:
        """Return the centre: the configured zone, or home."""
        if self.area.center and self.area.center != DEFAULT_CENTER:
            state = self.hass.states.get(self.area.center)
            if state is not None:
                lat = state.attributes.get(ATTR_LATITUDE)
                lon = state.attributes.get(ATTR_LONGITUDE)
                if lat is not None and lon is not None:
                    self._warned_center = False
                    return float(lat), float(lon)
            if not self._warned_center:
                _LOGGER.warning("%s has no position; using the home location", self.area.center)
                self._warned_center = True
        return self.hass.config.latitude, self.hass.config.longitude

    async def _async_update_data(self) -> dict[str, Vehicle]:
        now = dt_util.utcnow()
        first = self.data is None
        try:
            raw = await self.client.fetch_vehicle_positions(self.area.realtime_key)
        except TrafiklabAuthError as err:
            self._failed(err, AUTH_BACKOFF)
            if first:
                raise ConfigEntryAuthFailed(str(err)) from err
            self.config_entry.async_start_reauth(self.hass)
            return self._pruned(now)
        except TrafiklabRateLimitError as err:
            wait = self._backoff()
            if err.retry_after:
                wait = max(wait, timedelta(seconds=err.retry_after))
            self._failed(err, wait)
            if first:
                raise UpdateFailed(str(err)) from err
            return self._pruned(now)
        except TrafiklabError as err:
            self._failed(err, self._backoff())
            if first:
                raise UpdateFailed(str(err)) from err
            return self._pruned(now)

        try:
            vehicles = await self.hass.async_add_executor_job(
                partial(
                    parse_feed,
                    raw,
                    center=self.center(),
                    radius_km=self.area.radius_km,
                    lookup=self.static.lookup,
                    modes=self.area.modes,
                    lines=self.area.lines,
                    now=now,
                    max_age_s=STALE_AFTER.total_seconds(),
                    max_vehicles=MAX_VEHICLES,
                    keep_ids=tuple(self.data or ()),
                )
            )
        except DecodeError as err:
            self._failed(TrafiklabError(f"Bad realtime data: {err}"), self._backoff())
            if first:
                raise UpdateFailed(f"Bad realtime data: {err}") from err
            return self._pruned(now)
        if self.failures:
            _LOGGER.info("Trafiklab realtime feed is back after %d errors", self.failures)
        self.failures = 0
        self.last_error = None
        self.last_feed_success = now
        self.update_interval = self._base_interval
        return {v.vehicle_id: v for v in vehicles}

    def _backoff(self) -> timedelta:
        return min(self._base_interval * (2 ** min(self.failures + 1, 8)), BACKOFF_MAX)

    def _failed(self, err: Exception, wait: timedelta) -> None:
        self.failures += 1
        self.last_error = str(err)
        self.update_interval = max(wait, self._base_interval)
        # Log the first error as a warning, then quietly until it recovers.
        _LOGGER.log(
            logging.WARNING if self.failures == 1 else logging.DEBUG,
            "Trafiklab realtime error for %s: %s; next try in %s",
            self.area.operator,
            err,
            self.update_interval,
        )

    def _pruned(self, now: datetime) -> dict[str, Vehicle]:
        """Keep the last positions until they are too old."""
        return {vid: v for vid, v in (self.data or {}).items() if now - v.timestamp <= STALE_AFTER}
