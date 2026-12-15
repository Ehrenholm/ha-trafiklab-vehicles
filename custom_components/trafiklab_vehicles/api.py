"""HTTP client for Trafiklab GTFS Regional (realtime and static)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging

import aiohttp

from .const import REALTIME_URL, STATIC_URL

_LOGGER = logging.getLogger(__name__)

REALTIME_TIMEOUT = aiohttp.ClientTimeout(total=30)
STATIC_TIMEOUT = aiohttp.ClientTimeout(total=600, sock_read=120)
# The realtime endpoint needs gzip; aiohttp decompresses transparently.
HEADERS = {"Accept-Encoding": "gzip, deflate"}


class TrafiklabError(Exception):
    """Base error talking to Trafiklab."""


class TrafiklabAuthError(TrafiklabError):
    """The API key was rejected (401/403)."""


class TrafiklabRateLimitError(TrafiklabError):
    """The quota is used up (429)."""

    def __init__(self, retry_after: float | None) -> None:
        """Initialise with the server's Retry-After, in seconds."""
        super().__init__(f"Rate limited (retry after {retry_after}s)")
        self.retry_after = retry_after


class TrafiklabNotFoundError(TrafiklabError):
    """The operator has no such feed (404)."""


def _retry_after(resp: aiohttp.ClientResponse) -> float | None:
    try:
        return float(resp.headers["Retry-After"])
    except (KeyError, ValueError):
        return None


def _raise_for_status(resp: aiohttp.ClientResponse) -> None:
    if resp.status in (401, 403):
        raise TrafiklabAuthError(f"API key rejected (HTTP {resp.status})")
    if resp.status == 429:
        raise TrafiklabRateLimitError(_retry_after(resp))
    if resp.status == 404:
        raise TrafiklabNotFoundError("Feed not found (HTTP 404): check the operator")
    if resp.status >= 400:
        raise TrafiklabError(f"HTTP {resp.status}")


class TrafiklabClient:
    """Small async client; uses Home Assistant's shared aiohttp session."""

    def __init__(self, session: aiohttp.ClientSession, operator: str) -> None:
        """Initialise the client."""
        self._session = session
        self.operator = operator

    async def fetch_vehicle_positions(self, key: str) -> bytes:
        """Return the raw VehiclePositions protobuf for the operator."""
        url = REALTIME_URL.format(operator=self.operator)
        try:
            async with self._session.get(
                url, params={"key": key}, headers=HEADERS, timeout=REALTIME_TIMEOUT
            ) as resp:
                _raise_for_status(resp)
                return await resp.read()
        except TrafiklabError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TrafiklabError(f"Cannot reach Trafiklab: {err!r}") from err

    async def download_static(
        self, key: str, write_chunk: Callable[[bytes], Awaitable[None]]
    ) -> None:
        """Stream the operator's GTFS static zip to write_chunk.

        write_chunk is awaited for every chunk so the caller can do the file
        I/O in an executor.
        """
        url = STATIC_URL.format(operator=self.operator)
        try:
            async with self._session.get(
                url, params={"key": key}, headers=HEADERS, timeout=STATIC_TIMEOUT
            ) as resp:
                _raise_for_status(resp)
                async for chunk in resp.content.iter_chunked(1 << 20):
                    await write_chunk(chunk)
        except TrafiklabError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise TrafiklabError(f"Cannot download static data: {err!r}") from err
