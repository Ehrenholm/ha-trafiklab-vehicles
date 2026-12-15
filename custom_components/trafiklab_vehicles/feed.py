"""One realtime download shared by all areas of the same operator and key.

The VehiclePositions feed always covers the whole operator, so two areas
(for example home and work, both SL) need the same file. Each area still polls
on its own schedule, but when another area fetched the feed recently enough,
it reuses that response instead of making a call of its own. Errors are shared
the same way, so a broken key is not tried once per area.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .api import TrafiklabClient, TrafiklabError
from .const import DOMAIN

# A response is reused while it is younger than this share of the caller's
# own scan interval. Below 1, so an area never reuses its own last response:
# its next poll is always about one interval later.
REUSE_FRACTION = 0.75


class SharedFeed:
    """The last VehiclePositions response for one operator and key."""

    def __init__(self, hass: HomeAssistant, operator: str, key: str) -> None:
        """Initialise the feed."""
        self.operator = operator
        self.key = key
        self._client = TrafiklabClient(async_get_clientsession(hass), operator)
        self._lock = asyncio.Lock()
        self._fetched_at: datetime | None = None
        self._data: bytes | None = None
        self._error: TrafiklabError | None = None
        self.users = 0

    async def async_fetch(self, interval: timedelta) -> bytes:
        """Return the feed, reusing a response younger than part of interval.

        Raises the TrafiklabError of the call it reuses.
        """
        async with self._lock:
            now = dt_util.utcnow()
            if self._fetched_at is not None and now - self._fetched_at < interval * REUSE_FRACTION:
                if self._error is not None:
                    raise self._error
                assert self._data is not None
                return self._data
            # Time the call from its start: the age then never grows by how
            # long the download took.
            self._fetched_at = now
            try:
                self._data = await self._client.fetch_vehicle_positions(self.key)
            except TrafiklabError as err:
                self._data = None
                self._error = err
                raise
            self._error = None
            return self._data


def async_get_feed(hass: HomeAssistant, operator: str, key: str) -> SharedFeed:
    """Return the shared feed for an operator and key."""
    feeds: dict[tuple[str, str], SharedFeed] = hass.data.setdefault(DOMAIN, {}).setdefault(
        "feeds", {}
    )
    feed = feeds.get((operator, key))
    if feed is None:
        feed = feeds[(operator, key)] = SharedFeed(hass, operator, key)
    feed.users += 1
    return feed


@callback
def async_release_feed(hass: HomeAssistant, feed: SharedFeed) -> None:
    """Drop a user of the feed; forget it when nobody uses it."""
    feed.users -= 1
    if feed.users <= 0:
        hass.data.get(DOMAIN, {}).get("feeds", {}).pop((feed.operator, feed.key), None)
