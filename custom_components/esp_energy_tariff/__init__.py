"""The ESP Energy Tariff integration."""

from __future__ import annotations

import logging

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PLATFORMS
from .coordinator import EnergyTariffCoordinator
from .dashboard_setup import async_setup_dashboard
from .storage import UsageLedger
from .websocket import websocket_dashboard

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ESP Energy Tariff from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    websocket_api.async_register_command(hass, websocket_dashboard)

    ledger = UsageLedger(hass)
    coordinator = EnergyTariffCoordinator(hass, entry, ledger)
    await coordinator.async_setup()

    # 首次刷新：加载账本 + 计算初始数据
    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = {
        "coordinator": coordinator,
        "ledger": ledger,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # 安装后自动在侧边栏建立「用电看板」（幂等，不覆盖已有配置）
    await async_setup_dashboard(hass, entry, coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """配置变更时重载。"""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data = hass.data[DOMAIN].pop(entry.entry_id, {})
        coordinator = data.get("coordinator")
        if coordinator:
            await coordinator.async_shutdown()
    return unload_ok
