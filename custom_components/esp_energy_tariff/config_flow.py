"""Config flow for the ESP Energy Tariff integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_MODE
from homeassistant.helpers import selector

from .const import (
    CONF_CALC_MODE,
    CONF_NAME,
    CONF_TARIFF_MODE,
    CONF_TIER1_LIMIT,
    CONF_TIER1_PRICE,
    CONF_TIER2_LIMIT,
    CONF_TIER2_PRICE,
    CONF_TIER3_PRICE,
    CONF_TODAY_ENTITY,
    CONF_TOTAL_ENTITY,
    CONF_YESTERDAY_ENTITY,
    DEFAULT_CALC_MODE,
    DEFAULT_NAME,
    DEFAULT_TARIFF_MODE,
    DEFAULT_TIER1_LIMIT,
    DEFAULT_TIER1_PRICE,
    DEFAULT_TIER2_LIMIT,
    DEFAULT_TIER2_PRICE,
    DEFAULT_TIER3_PRICE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
        vol.Required(CONF_TODAY_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor")
        ),
        vol.Optional(CONF_TOTAL_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor")
        ),
        vol.Optional(CONF_YESTERDAY_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor")
        ),
        vol.Required(CONF_TARIFF_MODE, default=DEFAULT_TARIFF_MODE): vol.In(
            {"official": "重庆官方阶梯（2400/4800）", "custom": "自定义阶梯"}
        ),
        vol.Required(CONF_CALC_MODE, default=DEFAULT_CALC_MODE): vol.In(
            {"progressive": "分段累进（推荐）", "flat": "整体单价"}
        ),
    }
)

STEP_PRICE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_TIER1_LIMIT, default=DEFAULT_TIER1_LIMIT): vol.Coerce(float),
        vol.Required(CONF_TIER2_LIMIT, default=DEFAULT_TIER2_LIMIT): vol.Coerce(float),
        vol.Required(CONF_TIER1_PRICE, default=DEFAULT_TIER1_PRICE): vol.Coerce(float),
        vol.Required(CONF_TIER2_PRICE, default=DEFAULT_TIER2_PRICE): vol.Coerce(float),
        vol.Required(CONF_TIER3_PRICE, default=DEFAULT_TIER3_PRICE): vol.Coerce(float),
    }
)


class ESPEnergyTariffConfigFlow(ConfigFlow, domain=DOMAIN):
    """配置流程。"""

    VERSION = 1
    _data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=STEP_USER_SCHEMA)

        self._data = dict(user_input)
        if self._data.get(CONF_TARIFF_MODE) == "custom":
            return await self.async_step_price()
        return self._create_entry()

    async def async_step_price(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="price", data_schema=STEP_PRICE_SCHEMA)
        self._data.update(user_input)
        return self._create_entry()

    def _create_entry(self) -> ConfigFlowResult:
        # 官方方案：写入官方参数（即使用户在 custom 步没填，也用默认）
        if self._data.get(CONF_TARIFF_MODE) != "custom":
            self._data[CONF_TIER1_LIMIT] = DEFAULT_TIER1_LIMIT
            self._data[CONF_TIER2_LIMIT] = DEFAULT_TIER2_LIMIT
            self._data[CONF_TIER1_PRICE] = DEFAULT_TIER1_PRICE
            self._data[CONF_TIER2_PRICE] = DEFAULT_TIER2_PRICE
            self._data[CONF_TIER3_PRICE] = DEFAULT_TIER3_PRICE
        title = self._data.get(CONF_NAME, DEFAULT_NAME)
        return self.async_create_entry(title=title, data=self._data)
