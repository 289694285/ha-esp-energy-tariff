"""DataUpdateCoordinator for the ESP Energy Tariff integration."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CALC_MODE,
    CONF_NAME,
    CONF_TIER1_LIMIT,
    CONF_TIER1_PRICE,
    CONF_TIER2_LIMIT,
    CONF_TIER2_PRICE,
    CONF_TIER3_PRICE,
    CONF_TODAY_ENTITY,
    CONF_TOTAL_ENTITY,
    CONF_YESTERDAY_ENTITY,
    DEFAULT_CALC_MODE,
    DEFAULT_TIER1_LIMIT,
    DEFAULT_TIER1_PRICE,
    DEFAULT_TIER2_LIMIT,
    DEFAULT_TIER2_PRICE,
    DEFAULT_TIER3_PRICE,
)
from .storage import UsageLedger
from .tariff import TariffConfig, cost_of, tier_breakdown, tier_of, unit_price_of

_LOGGER = logging.getLogger(__name__)

# 30 秒刷新一次读数（今日用电量变化很慢，30s 足够且能稳定捕捉归零前的值）
UPDATE_INTERVAL = timedelta(seconds=30)


def _num(value: Any) -> float | None:
    """把实体状态转成非负浮点数，无效返回 None。"""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v < 0:  # NaN / 负数
        return None
    return v


class EnergyTariffCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """聚合 ESP 电表读数 + 持久化账本 + 阶梯电价计算。"""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, ledger: UsageLedger) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=entry.data.get(CONF_NAME, "ESP 电表换算"),
            update_interval=UPDATE_INTERVAL,
        )
        self.entry = entry
        self.ledger = ledger
        d = entry.data
        self.today_entity: str = d[CONF_TODAY_ENTITY]
        self.total_entity: str | None = d.get(CONF_TOTAL_ENTITY) or None
        self.yesterday_entity: str | None = d.get(CONF_YESTERDAY_ENTITY) or None
        self.tariff = TariffConfig(
            tier1_limit=float(d.get(CONF_TIER1_LIMIT, DEFAULT_TIER1_LIMIT)),
            tier2_limit=float(d.get(CONF_TIER2_LIMIT, DEFAULT_TIER2_LIMIT)),
            tier1_price=float(d.get(CONF_TIER1_PRICE, DEFAULT_TIER1_PRICE)),
            tier2_price=float(d.get(CONF_TIER2_PRICE, DEFAULT_TIER2_PRICE)),
            tier3_price=float(d.get(CONF_TIER3_PRICE, DEFAULT_TIER3_PRICE)),
            calc_mode=d.get(CONF_CALC_MODE, DEFAULT_CALC_MODE),
        )
        self._unsub_midnight: Any = None
        # 今日峰/谷/平用电统计（从 recorder 历史按重庆分时时段累加）
        self._periods_date: date | None = None
        self._periods_last: datetime | None = None
        self._periods: dict[str, float] = {"peak": 0.0, "valley": 0.0, "flat": 0.0}
        self._period_last_state: tuple[datetime, float] | None = None

    async def async_setup(self) -> None:
        """加载账本，并注册零点跨日刷新钩子。"""
        await self.ledger.async_load()
        # 每天 00:00:05 强制刷新一次，确保跨日立刻锁定前一天
        self._unsub_midnight = async_track_time_change(
            self.hass,
            self._async_midnight,
            hour=0, minute=0, second=5,
        )

    @callback
    def _async_midnight(self, now: datetime) -> None:
        """跨日：立即触发一次刷新以锁定昨日数据。"""
        self.hass.async_create_task(self.async_request_refresh())

    @staticmethod
    def _period_of(moment: datetime) -> str:
        """重庆居民分时时段：谷 00-08，峰 11-17/20-22，其余为平。"""
        hour = moment.hour
        if hour < 8:
            return "valley"
        if 11 <= hour < 17 or 20 <= hour < 22:
            return "peak"
        return "flat"

    async def _async_update_periods(
        self, today: date, today_val: float | None
    ) -> dict[str, float]:
        """按 recorder 历史统计今日峰/谷/平用电量，实时读数补当前段。"""
        now = dt_util.now()
        need_full = (
            self._periods_date != today
            or self._periods_last is None
            or now - self._periods_last >= timedelta(minutes=1)
            or self._period_last_state is None
        )
        if need_full:
            try:
                from homeassistant.components.recorder import get_instance
                from homeassistant.components.recorder.history import get_significant_states

                start = dt_util.start_of_local_day()
                states_by_entity = await get_instance(self.hass).async_add_executor_job(
                    get_significant_states, self.hass, start, now, [self.today_entity]
                )
                states = states_by_entity.get(self.today_entity, [])
                periods = {"peak": 0.0, "valley": 0.0, "flat": 0.0}
                last: tuple[datetime, float] | None = None
                local_tz = dt_util.get_time_zone(self.hass.config.time_zone)
                for st in states:
                    val = _num(st.state)
                    if val is None:
                        continue
                    ts = st.last_updated
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=dt_util.UTC)
                    local = ts.astimezone(local_tz)
                    if local.date() != today:
                        continue
                    if last is not None and val >= last[1]:
                        periods[self._period_of(local)] += val - last[1]
                    last = (local, val)
                self._periods = {k: round(v, 4) for k, v in periods.items()}
                self._period_last_state = last
                self._periods_date = today
                self._periods_last = now
            except Exception as exc:  # noqa: BLE001 - 历史读取失败不影响主流程
                _LOGGER.warning("Failed to load peak/valley/flat history: %s", exc)
                self._periods_date = today
                self._periods_last = now
        elif today_val is not None and self._period_last_state is not None:
            # 距上次完整统计不到 1 分钟：用实时读数补当前时段
            _, last_val = self._period_last_state
            if today_val >= last_val:
                delta = today_val - last_val
                if delta > 0:
                    key = self._period_of(now)
                    self._periods[key] = round(self._periods.get(key, 0.0) + delta, 4)
                self._period_last_state = (now, today_val)
            self._periods_last = now
        return dict(self._periods)

    async def _async_update_data(self) -> dict[str, Any]:
        """读取 ESP 读数 → 写入账本 → 计算各周期用电与电费。"""
        now = dt_util.now()  # HA 系统时间（网络校时）
        today = now.date()

        today_state = self.hass.states.get(self.today_entity)
        today_val = _num(today_state.state) if today_state else None

        total_val = None
        if self.total_entity:
            st = self.hass.states.get(self.total_entity)
            total_val = _num(st.state) if st else None

        yesterday_val = None
        if self.yesterday_entity:
            st = self.hass.states.get(self.yesterday_entity)
            yesterday_val = _num(st.state) if st else None

        # 写入账本（含重启漏记补算 + 总电量差/昨日实体校核）
        if today_val is not None or total_val is not None:
            await self.ledger.async_record(today, today_val, total_val, yesterday_val)

        # 账本首次建立时可能漏掉昨天，用 ESP「昨日用电量」补上
        yesterday_date = today - timedelta(days=1)
        if yesterday_val is not None and self.ledger.get_day(yesterday_date) is None:
            await self.ledger.async_set_day(yesterday_date, yesterday_val)

        # 今日峰/谷/平用电量（按重庆分时时段从 recorder 历史统计）
        periods = await self._async_update_periods(today, today_val)
        await self.ledger.async_set_periods(today, periods)

        daily = self.ledger.daily

        # 今日用电量：优先用当日快照（最大读数），否则用实时读数
        today_usage = daily.get(today.isoformat(), today_val or 0.0)

        # 月累计 = 本月 1 号至今日的每日用电之和
        month_start = today.replace(day=1)
        month_usage = sum(
            v for d, v in daily.items()
            if _in_range(d, month_start, today)
        )

        # 本月峰/谷/平 = 账本中本月每日峰谷平之和（不依赖 recorder 保留期）
        periods_by_day = self.ledger.periods
        month_periods = {
            key: round(
                sum(v.get(key, 0.0) for d, v in periods_by_day.items()
                    if _in_range(d, month_start, today)),
                4,
            )
            for key in ("peak", "valley", "flat")
        }

        # 上月累计 = 上月 1 号至上月末的每日用电之和
        last_month_end = month_start - timedelta(days=1)
        last_month_start = last_month_end.replace(day=1)
        last_month_usage = sum(
            v for d, v in daily.items()
            if _in_range(d, last_month_start, last_month_end)
        )

        # 年累计 = 本年 1 月 1 日至今日的每日用电之和
        year_start = today.replace(month=1, day=1)
        year_usage = sum(
            v for d, v in daily.items()
            if _in_range(d, year_start, today)
        )

        # 昨日用电量：账本昨天的值（实时值仅作参考）
        yesterday = today - timedelta(days=1)
        yesterday_usage = daily.get(yesterday.isoformat(), yesterday_val)

        tier = tier_of(year_usage, self.tariff)
        unit_price = unit_price_of(year_usage, self.tariff)

        return {
            "today_usage": round(today_usage, 4),
            "yesterday_usage": round(yesterday_usage, 4) if yesterday_usage is not None else None,
            "month_usage": round(month_usage, 4),
            "last_month_usage": round(last_month_usage, 4),
            "year_usage": round(year_usage, 4),
            "today_cost": cost_of(today_usage, self.tariff),
            "yesterday_cost": cost_of(yesterday_usage, self.tariff) if yesterday_usage is not None else None,
            "month_cost": cost_of(month_usage, self.tariff),
            "last_month_cost": cost_of(last_month_usage, self.tariff),
            "year_cost": cost_of(year_usage, self.tariff),
            "tier": tier,
            "unit_price": unit_price,
            "tier_breakdown": tier_breakdown(year_usage, self.tariff),
            "daily": daily,
            "periods": periods,
            "month_periods": month_periods,
            "last_update": now.isoformat(),
        }

    async def async_shutdown(self) -> None:
        if self._unsub_midnight:
            self._unsub_midnight()
            self._unsub_midnight = None


def _in_range(day_iso: str, start: date, end: date) -> bool:
    """判断 day_iso 是否落在 [start, end] 闭区间。"""
    try:
        d = date.fromisoformat(day_iso)
    except ValueError:
        return False
    return start <= d <= end
