"""Diagnostics download: what to attach to a bug report.

The API keys are redacted. Positions are left out too: the vehicles around
the centre would show where the user lives.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from homeassistant.components.diagnostics import async_redact_data

from .const import CONF_REALTIME_KEY, CONF_STATIC_KEY

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from . import TrafiklabConfigEntry

TO_REDACT = {CONF_REALTIME_KEY, CONF_STATIC_KEY}


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TrafiklabConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data.coordinator
    static = entry.runtime_data.static
    vehicles = list((coordinator.data or {}).values())
    lookup = static.lookup
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "realtime": {
            "scan_interval_s": coordinator.area.scan_interval,
            "current_interval_s": (
                coordinator.update_interval.total_seconds() if coordinator.update_interval else None
            ),
            "feed_ok": coordinator.feed_ok,
            "failures": coordinator.failures,
            "last_error": coordinator.last_error,
            "last_feed_success": _iso(coordinator.last_feed_success),
            "areas_sharing_feed": entry.runtime_data.feed.users,
        },
        "static": {
            "trips": len(lookup) if lookup is not None else None,
            "routes": len(lookup.routes) if lookup is not None else None,
            "built": _iso(lookup.built) if lookup is not None else None,
            "downloaded_at": _iso(static.downloaded_at),
            "last_error": static.last_error,
        },
        "vehicles": {
            "count": len(vehicles),
            "by_mode": dict(Counter(v.mode for v in vehicles)),
            "without_line": sum(1 for v in vehicles if v.line is None),
            "with_occupancy": sum(1 for v in vehicles if v.occupancy is not None),
            # No positions: they would show where the user lives.
            "sample": [
                {
                    "vehicle_id": v.vehicle_id,
                    "trip_id": v.trip_id,
                    "route_id": v.route_id,
                    "line": v.line,
                    "mode": v.mode,
                    "destination": v.destination,
                    "train_number": v.train_number,
                    "occupancy": v.occupancy,
                    "age_s": round((coordinator.last_feed_success - v.timestamp).total_seconds())
                    if coordinator.last_feed_success
                    else None,
                }
                for v in vehicles[:10]
            ],
        },
    }
