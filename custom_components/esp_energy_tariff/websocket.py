"""WebSocket API：向看板卡片提供统一口径的 ESP 电表换算数据。"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN
from .dashboard import async_build_dashboard


@callback
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard"})
@websocket_api.async_response
async def websocket_dashboard(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """返回账本 + 重庆阶梯电价计算的看板全部统计。"""
    entries = hass.data.get(DOMAIN, {})
    for entry_data in entries.values():
        coordinator = entry_data.get("coordinator")
        ledger = entry_data.get("ledger")
        if coordinator and ledger:
            payload = await async_build_dashboard(hass, coordinator, ledger)
            connection.send_result(msg["id"], payload)
            return
    connection.send_error(msg["id"], "not_found", "No ESP Energy Tariff entry loaded")
