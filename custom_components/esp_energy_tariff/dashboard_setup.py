"""安装 ESP 电表换算集成时，自动在侧边栏建立「用电看板」并注册卡片资源。

设计原则：
- 幂等：看板/资源/卡片 JS 已存在时只做必要同步，绝不覆盖用户已编辑的看板配置。
- 自包含：卡片 JS 随集成打包（www/espower-card.js），安装后自动复制到 <config>/www
  并注册为 Lovelace 资源；看板默认配置中的实体 ID 从实体注册表动态解析。
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

from homeassistant.components import frontend, lovelace
from homeassistant.components.lovelace import dashboard as ll_dashboard
from homeassistant.components.lovelace.const import (
    CONF_ICON,
    CONF_REQUIRE_ADMIN,
    CONF_SHOW_IN_SIDEBAR,
    CONF_TITLE,
    CONF_URL_PATH,
    DEFAULT_ICON,
    LOVELACE_DATA,
    MODE_STORAGE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .coordinator import EnergyTariffCoordinator

_LOGGER = logging.getLogger(__name__)

DASHBOARD_ID = "power"
DASHBOARD_URL_PATH = "power"
DASHBOARD_TITLE = "用电看板"
DASHBOARD_ICON = "mdi:flash"
CARD_URL = "/local/community/espower-card/espower-card.js?v=20261224_0140"
CARD_REL_PATH = Path("www") / "community" / "espower-card" / "espower-card.js"
DASHBOARDS_STORAGE_KEY = "lovelace_dashboards"
DASHBOARDS_STORAGE_VERSION = 1

# 集成传感器 key -> 卡片/趋势图用途
_ENTITY_KEYS = (
    "today_usage", "today_cost", "yesterday_usage", "yesterday_cost",
    "last_month_usage", "last_month_cost", "month_usage", "month_cost",
    "year_usage", "year_cost", "unit_price", "tier",
)

# ESP 源实体后缀（从「今日用电量」实体 ID 推断同设备前缀）
_ESP_SUFFIX = "_jin_ri_yong_dian_liang"
_ESP_SENSORS = {
    "e_voltage": "_dian_ya",
    "e_current": "_dian_liu",
    "e_power": "_gong_lu",
    "e_pf": "_gong_lu_yin_shu",
    "e_freq": "_pin_lu",
}


def _sync_card_js(src: Path, dst: Path) -> bool:
    """把集成内置的卡片 JS 同步到 <config>/www，内容不同才覆盖。"""
    if dst.exists() and dst.read_bytes() == src.read_bytes():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


async def _async_ensure_resource(hass: HomeAssistant) -> None:
    """确保 espower-card 已注册为 Lovelace 模块资源。"""
    ll_data = hass.data.get(LOVELACE_DATA)
    if ll_data is None:
        _LOGGER.warning("Lovelace not loaded; skip card resource registration")
        return
    resources = ll_data.resources
    for item in resources.async_items():
        if "espower-card" in item.get("url", ""):
            return  # 已注册，保留用户当前版本号
    try:
        await resources.async_create_item({"url": CARD_URL, "res_type": "module"})
        _LOGGER.info("Registered Lovelace resource %s", CARD_URL)
    except Exception:  # noqa: BLE001 - 资源注册失败不影响集成主流程
        _LOGGER.exception("Failed to register espower-card resource")


async def _async_build_dashboard_config(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: EnergyTariffCoordinator
) -> dict[str, Any]:
    """按当前集成的实际实体 ID 构造默认看板配置。"""
    reg = er.async_get(hass)
    by_key: dict[str, str] = {}
    for entity in reg.entities.values():
        if entity.config_entry_id != entry.entry_id or entity.platform != DOMAIN:
            continue
        if "_" not in entity.unique_id:
            continue
        key = entity.unique_id.split("_", 1)[1]
        if key in _ENTITY_KEYS:
            by_key[key] = entity.entity_id

    def eid(key: str) -> str:
        return by_key.get(key, f"sensor.{DOMAIN}_{key}")

    # 从 ESP「今日用电量」实体推断同设备实时遥测实体
    esp_mapping: dict[str, str] = {}
    today_entity = coordinator.today_entity or ""
    if today_entity.endswith(_ESP_SUFFIX):
        base = today_entity[: -len(_ESP_SUFFIX)]
        for field, suffix in _ESP_SENSORS.items():
            candidate = base + suffix
            if hass.states.get(candidate) is not None:
                esp_mapping[field] = candidate

    weather_ids = hass.states.async_entity_ids("weather")
    weather_entity = weather_ids[0] if weather_ids else "weather.jiang_bei"

    # 面板视图（panel: True）只渲染第一张卡片；espower-card 已内置
    # 今日 24 小时 / 近 10 个月 / 近 10 天三张柱状图，无需再叠加 history-graph。
    cards: list[dict[str, Any]] = [
        {
            "type": "custom:espower-card",
            "title": "⚡ 用电看板",
            "meter_name": "ESP 电表 · 重庆居民阶梯电价",
            "badge_text": "ESP 电表",
            "weather_entity": weather_entity,
            "e_today_kwh": eid("today_usage"),
            "e_today_fee": eid("today_cost"),
            "e_yesterday_kwh": eid("yesterday_usage"),
            "e_total_kwh": eid("year_usage"),
            "e_total_fee": eid("year_cost"),
            **esp_mapping,
        },
    ]
    return {
        "title": DASHBOARD_TITLE,
        "views": [
            {
                "title": DASHBOARD_TITLE,
                "path": DASHBOARD_URL_PATH,
                "icon": DASHBOARD_ICON,
                "cards": cards,
                "panel": True,
            }
        ],
    }


# 早期默认配置里附带的两张被面板视图隐藏的重复趋势图
_LEGACY_GRAPH_TITLES = (
    "📈 用电量趋势（今日 / 昨日 / 上月 / 本月 / 本年）",
    "💰 电费趋势（今日 / 昨日 / 上月 / 本月 / 本年）",
)


async def _async_cleanup_legacy_panel_graphs(config_obj: Any) -> None:
    """升级时清理面板视图里被隐藏且与卡片内置图表重复的历史趋势图。

    只删除标题完全匹配的默认 history-graph，不动用户自行添加/编辑的卡片。
    """
    try:
        conf = await config_obj.async_load(False)
    except Exception:  # noqa: BLE001 - 尚无配置
        return
    if not isinstance(conf, dict):
        return
    changed = False
    for view in conf.get("views") or []:
        if not isinstance(view, dict) or view.get("panel") is not True:
            continue
        cards = view.get("cards") or []
        kept = [
            c for c in cards
            if not (
                isinstance(c, dict)
                and c.get("type") == "history-graph"
                and c.get("title") in _LEGACY_GRAPH_TITLES
            )
        ]
        if len(kept) != len(cards):
            view["cards"] = kept
            changed = True
    if changed:
        await config_obj.async_save(conf)
        _LOGGER.info("Cleaned legacy hidden history-graph cards from panel view")


async def async_setup_dashboard(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: EnergyTariffCoordinator
) -> None:
    """确保侧边栏「用电看板」存在，并同步卡片 JS 与资源。"""
    # 1) 同步内置卡片 JS 到 <config>/www
    src = Path(__file__).parent / "www" / "espower-card.js"
    if src.exists():
        dst = Path(hass.config.path(str(CARD_REL_PATH)))
        try:
            if await hass.async_add_executor_job(_sync_card_js, src, dst):
                _LOGGER.info("Synced espower-card.js to %s", dst)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Failed to sync espower-card.js")
    else:
        _LOGGER.warning("Bundled card JS missing: %s", src)

    # 2) 注册卡片资源
    await _async_ensure_resource(hass)

    ll_data = hass.data.get(LOVELACE_DATA)
    if ll_data is None:
        return

    # 3) 读取 dashboards 存储，检查侧边栏项是否已存在
    store = Store(hass, DASHBOARDS_STORAGE_VERSION, DASHBOARDS_STORAGE_KEY)
    stored = await store.async_load()
    if not isinstance(stored, dict):
        stored = {"items": []}
    items = stored.setdefault("items", [])
    existing = next(
        (i for i in items if i.get("url_path") == DASHBOARD_URL_PATH), None
    )
    created = False
    if existing is None:
        existing = {
            "id": DASHBOARD_ID,
            CONF_ICON: DASHBOARD_ICON,
            CONF_TITLE: DASHBOARD_TITLE,
            CONF_URL_PATH: DASHBOARD_URL_PATH,
            CONF_REQUIRE_ADMIN: False,
            "mode": MODE_STORAGE,
            CONF_SHOW_IN_SIDEBAR: True,
        }
        items.append(existing)
        await store.async_save(stored)
        created = True
        _LOGGER.info("Created sidebar dashboard %s", DASHBOARD_URL_PATH)

    # 4) 让运行中的 HA 立刻识别该看板（无需重启）
    config_obj = ll_data.dashboards.get(DASHBOARD_URL_PATH)
    if config_obj is None:
        config_obj = ll_dashboard.LovelaceStorage(hass, existing)
        ll_data.dashboards[DASHBOARD_URL_PATH] = config_obj
        try:
            frontend.async_register_built_in_panel(
                hass,
                lovelace.DOMAIN,
                frontend_url_path=DASHBOARD_URL_PATH,
                require_admin=existing.get(CONF_REQUIRE_ADMIN, False),
                show_in_sidebar=existing.get(CONF_SHOW_IN_SIDEBAR, True),
                sidebar_title=existing.get(CONF_TITLE, DASHBOARD_TITLE),
                sidebar_icon=existing.get(CONF_ICON, DEFAULT_ICON),
                config={"mode": MODE_STORAGE},
                update=False,
            )
        except ValueError:
            _LOGGER.warning("Panel %s already registered", DASHBOARD_URL_PATH)

    # 5) 首次创建（或尚无配置）时写入默认配置；已有用户配置绝不覆盖
    has_config = False
    if not created:
        try:
            await config_obj.async_load(False)
            has_config = True
        except Exception:  # noqa: BLE001 - ConfigNotFound
            pass
    if not has_config:
        conf = await _async_build_dashboard_config(hass, entry, coordinator)
        await config_obj.async_save(conf)
        _LOGGER.info("Saved default dashboard config for %s", DASHBOARD_URL_PATH)
    else:
        await _async_cleanup_legacy_panel_graphs(config_obj)
