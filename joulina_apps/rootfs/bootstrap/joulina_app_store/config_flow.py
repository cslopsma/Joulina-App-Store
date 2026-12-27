"""Config flow for private Joulina release access."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import CONF_TOKEN, CONF_TOKEN_EXPIRES_AT, DOMAIN


class JoulinaAppStoreConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure one App Store entry."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect one global GitHub access key for the Joulina catalog."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            if not token:
                return self.async_show_form(
                    step_id="user",
                    data_schema=self._schema(""),
                    errors={CONF_TOKEN: "token_required"},
                )
            data = {CONF_TOKEN: token}
            if expires_at := user_input.get(CONF_TOKEN_EXPIRES_AT, "").strip():
                data[CONF_TOKEN_EXPIRES_AT] = expires_at
            await self.async_set_unique_id(DOMAIN)
            return self.async_create_entry(title="Joulina Apps", data=data)

        return self.async_show_form(step_id="user", data_schema=self._schema(""))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return JoulinaAppStoreOptionsFlow(config_entry)

    @staticmethod
    def _schema(token: str, expires_at: str = "") -> vol.Schema:
        """Build the setup and edit schema."""
        return vol.Schema(
            {
                vol.Required(CONF_TOKEN, default=token): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Optional(
                    CONF_TOKEN_EXPIRES_AT, default=expires_at
                ): selector.DateSelector(),
            }
        )


class JoulinaAppStoreOptionsFlow(OptionsFlow):
    """Edit private repository credentials."""

    def __init__(self, config_entry) -> None:
        """Initialize options for one App Store entry."""
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update the global GitHub access key."""
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            if not token:
                return self.async_show_form(
                    step_id="init",
                    data_schema=JoulinaAppStoreConfigFlow._schema(""),
                    errors={CONF_TOKEN: "token_required"},
                )
            data = {**self._config_entry.data, CONF_TOKEN: token}
            expires_at = user_input.get(CONF_TOKEN_EXPIRES_AT, "").strip()
            if expires_at:
                data[CONF_TOKEN_EXPIRES_AT] = expires_at
            self.hass.config_entries.async_update_entry(
                self._config_entry,
                title="Joulina Apps",
                data=data,
            )
            await self.hass.config_entries.async_reload(self._config_entry.entry_id)
            return self.async_create_entry(title="", data={})

        return self.async_show_form(
            step_id="init",
            data_schema=JoulinaAppStoreConfigFlow._schema(
                self._config_entry.data.get(CONF_TOKEN, ""),
                self._config_entry.data.get(CONF_TOKEN_EXPIRES_AT, ""),
            ),
        )
