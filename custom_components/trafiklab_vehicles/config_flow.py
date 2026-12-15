"""Config and options flow for Trafiklab Live Vehicles."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    TrafiklabAuthError,
    TrafiklabClient,
    TrafiklabError,
    TrafiklabNotFoundError,
    TrafiklabRateLimitError,
)
from .const import (
    ALL_MODES,
    CONF_CENTER,
    CONF_LINES,
    CONF_MODES,
    CONF_OPERATOR,
    CONF_RADIUS,
    CONF_REALTIME_KEY,
    CONF_SCAN_INTERVAL,
    CONF_STATIC_KEY,
    DEFAULT_CENTER,
    DEFAULT_OPERATOR,
    DEFAULT_RADIUS_KM,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    KNOWN_OPERATORS,
    MAX_RADIUS_KM,
    MAX_SCAN_INTERVAL,
    MIN_RADIUS_KM,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _keys_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_REALTIME_KEY, default=defaults.get(CONF_REALTIME_KEY, "")): PASSWORD,
            vol.Required(CONF_STATIC_KEY, default=defaults.get(CONF_STATIC_KEY, "")): PASSWORD,
        }
    )


def _user_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return _keys_schema(defaults).extend(
        {
            vol.Required(
                CONF_OPERATOR, default=defaults.get(CONF_OPERATOR, DEFAULT_OPERATOR)
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(value=k, label=f"{v} ({k})")
                        for k, v in KNOWN_OPERATORS.items()
                    ],
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


def _area_schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_CENTER, default=defaults.get(CONF_CENTER, DEFAULT_CENTER)
            ): EntitySelector(EntitySelectorConfig(domain="zone")),
            vol.Required(
                CONF_RADIUS, default=defaults.get(CONF_RADIUS, DEFAULT_RADIUS_KM)
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_RADIUS_KM,
                    max=MAX_RADIUS_KM,
                    step=0.1,
                    unit_of_measurement="km",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MODES, default=list(defaults.get(CONF_MODES, ALL_MODES))
            ): SelectSelector(
                SelectSelectorConfig(
                    options=list(ALL_MODES),
                    multiple=True,
                    translation_key="modes",
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Optional(CONF_LINES, default=list(defaults.get(CONF_LINES, []))): SelectSelector(
                SelectSelectorConfig(
                    options=[],
                    multiple=True,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    step=1,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _clean_area(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_CENTER: user_input[CONF_CENTER],
        CONF_RADIUS: float(user_input[CONF_RADIUS]),
        CONF_MODES: list(user_input[CONF_MODES]),
        CONF_LINES: [str(x).strip() for x in user_input.get(CONF_LINES, []) if str(x).strip()],
        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
    }


async def _validate_realtime(hass: HomeAssistant, operator: str, key: str) -> str | None:
    """Fetch the feed once; return an error key or None."""
    client = TrafiklabClient(async_get_clientsession(hass), operator)
    try:
        await client.fetch_vehicle_positions(key)
    except TrafiklabAuthError:
        return "invalid_auth"
    except TrafiklabNotFoundError:
        return "unknown_operator"
    except TrafiklabRateLimitError:
        return "rate_limited"
    except TrafiklabError:
        return "cannot_connect"
    except Exception:
        _LOGGER.exception("Unexpected error validating the realtime key")
        return "unknown"
    return None


class TrafiklabVehiclesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up an area."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise the flow."""
        self._data: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the keys and the operator."""
        errors: dict[str, str] = {}
        if user_input is not None:
            operator = str(user_input[CONF_OPERATOR]).strip().lower()
            realtime = user_input[CONF_REALTIME_KEY].strip()
            if not (error := await _validate_realtime(self.hass, operator, realtime)):
                self._data = {
                    CONF_REALTIME_KEY: realtime,
                    CONF_STATIC_KEY: user_input[CONF_STATIC_KEY].strip(),
                    CONF_OPERATOR: operator,
                }
                return await self.async_step_area()
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=_user_schema(user_input or {}),
            errors=errors,
        )

    async def async_step_area(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the centre, radius and filters."""
        if user_input is not None:
            options = _clean_area(user_input)
            operator = self._data[CONF_OPERATOR]
            await self.async_set_unique_id(f"{operator}_{options[CONF_CENTER]}")
            self._abort_if_unique_id_configured()
            center_state = self.hass.states.get(options[CONF_CENTER])
            if center_state is not None:
                place = center_state.name
            elif options[CONF_CENTER] == DEFAULT_CENTER:
                place = self.hass.config.location_name
            else:
                place = options[CONF_CENTER]
            title = f"{KNOWN_OPERATORS.get(operator, operator.upper())} near {place}"
            return self.async_create_entry(title=title, data=self._data, options=options)
        return self.async_show_form(step_id="area", data_schema=_area_schema({}))

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start reauth when a key is rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new keys."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            realtime = user_input[CONF_REALTIME_KEY].strip()
            error = await _validate_realtime(self.hass, entry.data[CONF_OPERATOR], realtime)
            if not error:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_REALTIME_KEY: realtime,
                        CONF_STATIC_KEY: user_input[CONF_STATIC_KEY].strip(),
                    },
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_keys_schema(user_input or {}),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return TrafiklabVehiclesOptionsFlow()


class TrafiklabVehiclesOptionsFlow(OptionsFlow):
    """Change the area and filters."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the area form."""
        if user_input is not None:
            return self.async_create_entry(data=_clean_area(user_input))
        return self.async_show_form(
            step_id="init", data_schema=_area_schema(self.config_entry.options)
        )
