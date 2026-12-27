"""Config flow for private Joulina release access."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import CONF_REPOSITORY, DEFAULT_REPOSITORY, DOMAIN


class JoulinaAppStoreConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure one App Store entry."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect the private repository and a fine-grained token."""
        if user_input is not None:
            repository = user_input[CONF_REPOSITORY].strip().strip("/")
            invalid_parts = any(
                part in ("", ".", "..") for part in repository.split("/")
            )
            if repository.count("/") != 1 or invalid_parts:
                return self.async_show_form(
                    step_id="user",
                    data_schema=self._schema(repository, user_input[CONF_TOKEN]),
                    errors={CONF_REPOSITORY: "invalid_repository"},
                )
            await self.async_set_unique_id(repository.lower())
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=repository,
                data={
                    CONF_REPOSITORY: repository,
                    CONF_TOKEN: user_input[CONF_TOKEN].strip(),
                },
            )

        return self.async_show_form(
            step_id="user", data_schema=self._schema(DEFAULT_REPOSITORY, "")
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Return the options flow."""
        return JoulinaAppStoreOptionsFlow(config_entry)

    @staticmethod
    def _schema(repository: str, token: str) -> vol.Schema:
        """Build the setup and edit schema."""
        return vol.Schema(
            {
                vol.Required(CONF_REPOSITORY, default=repository): str,
                vol.Required(CONF_TOKEN, default=token): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
            }
        )


class JoulinaAppStoreOptionsFlow(OptionsFlow):
    """Edit private repository credentials."""

    def __init__(self, config_entry) -> None:
        """Initialize options for one App Store entry."""
        self._config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Update repository and token without exposing the token in entity state."""
        if user_input is not None:
            repository = user_input[CONF_REPOSITORY].strip().strip("/")
            if repository.count("/") != 1:
                return self.async_show_form(
                    step_id="init",
                    data_schema=JoulinaAppStoreConfigFlow._schema(
                        repository, user_input[CONF_TOKEN]
                    ),
                    errors={CONF_REPOSITORY: "invalid_repository"},
                )
            self.hass.config_entries.async_update_entry(
                self._config_entry,
                title=repository,
                data={CONF_REPOSITORY: repository, CONF_TOKEN: user_input[CONF_TOKEN].strip()},
            )
            await self.hass.config_entries.async_reload(self._config_entry.entry_id)
            return self.async_create_entry(title="", data={})

        data = self._config_entry.data
        return self.async_show_form(
            step_id="init",
            data_schema=JoulinaAppStoreConfigFlow._schema(
                data.get(CONF_REPOSITORY, DEFAULT_REPOSITORY), data.get(CONF_TOKEN, "")
            ),
        )
