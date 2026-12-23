"""统一看板数据：全部由换算集成账本 + 重庆阶梯电价计算。

卡片不再自己从 recorder 历史累加/估算，所有电量、电费、阶梯、24 小时、
近 10 天电费、近 12 个月用电都来自本集成，口径与实体完全一致。
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .tariff import cost_of, tier_of, unit_price_of

_LOGGER = logging.getLogger(__name__)


def _month_start(today: date, offset: int = 0) -> date:
    """返回距 today 所在月 offset 个月前的 1 号（offset=0 为本月）。"""
    y, m = today.year, today.month - offset
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


def _next_month_start(month_first: date) -> date:
    y, m = month_first.year, month_first.month + 1
    if m > 12:
        m = 1
        y += 1
    return date(y, m, 1)


def _in_range(iso: str, start: date, end: date) -> bool:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return False
    return start <= d <= end


async def _async_hourly(
    hass: HomeAssistant, entity_id: str, today: date, now: datetime
) -> list[float]:
    """从 ESP「今日用电量」今日历史按小时取最后读数差分，得到 24 小时用电。"""
    out = [0.0] * 24
    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.history import get_significant_states

        start = dt_util.start_of_local_day()
        states_by_entity = await get_instance(hass).async_add_executor_job(
            get_significant_states, hass, start, now, [entity_id]
        )
        states = states_by_entity.get(entity_id, [])
        local_tz = dt_util.get_time_zone(hass.config.time_zone)
        hour_end: dict[int, tuple[datetime, float]] = {}
        for st in states:
            try:
                v = float(st.state)
            except (TypeError, ValueError):
                continue
            if v != v or v < 0:
                continue
            ts = st.last_updated
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt_util.UTC)
            local = ts.astimezone(local_tz)
            if local.date() != today:
                continue
            hour_end[local.hour] = (local, v)
        prev = 0.0
        for h in range(24):
            if h not in hour_end:
                continue
            _, v = hour_end[h]
            if v >= prev:
                out[h] = round(v - prev, 4)
                prev = v
    except Exception as exc:  # noqa: BLE001 - 历史读取失败不应影响主看板
        _LOGGER.warning("Failed to compute hourly usage: %s", exc)
    return out


async def async_build_dashboard(
    hass: HomeAssistant,
    coordinator: Any,
    ledger: Any,
) -> dict[str, Any]:
    """构建看板所需的全部数据（统一口径）。"""
    now = dt_util.now()
    today = now.date()
    daily = ledger.daily
    tariff = coordinator.tariff

    # 按年累计分段累进计算每日电费（消耗本年累计逐日推进，跨档也准确）
    year_cum: dict[int, float] = {}
    day_costs: dict[str, float] = {}
    for iso in sorted(daily):
        y = date.fromisoformat(iso).year
        v = daily[iso]
        prev = year_cum.get(y, 0.0)
        year_cum[y] = prev + v
        day_costs[iso] = round(cost_of(prev + v, tariff) - cost_of(prev, tariff), 4)

    month_start = today.replace(day=1)
    year_start = today.replace(month=1, day=1)
    yesterday = today - timedelta(days=1)

    month_kwh = round(sum(v for iso, v in daily.items() if _in_range(iso, month_start, today)), 4)
    month_fee = round(sum(v for iso, v in day_costs.items() if _in_range(iso, month_start, today)), 2)
    year_kwh = round(sum(v for iso, v in daily.items() if _in_range(iso, year_start, today)), 4)
    year_fee = round(sum(v for iso, v in day_costs.items() if _in_range(iso, year_start, today)), 2)

    today_kwh = round(daily.get(today.isoformat(), 0.0), 4)
    today_fee = round(day_costs.get(today.isoformat(), 0.0), 2)
    yesterday_kwh = round(daily.get(yesterday.isoformat(), 0.0), 4)
    yesterday_fee = round(day_costs.get(yesterday.isoformat(), 0.0), 2)

    # 近 10 天每日电费（由账本计算，不依赖 recorder 保留期）
    fee10 = [
        round(day_costs.get((today - timedelta(days=i)).isoformat(), 0.0), 2)
        for i in range(9, -1, -1)
    ]
    # 近 12 个月每月用电（由账本按月汇总）
    monthly_kwh = []
    for offset in range(11, -1, -1):
        m0 = _month_start(today, offset)
        m1 = _next_month_start(m0)
        end = min(m1 - timedelta(days=1), today)
        monthly_kwh.append(
            round(sum(v for iso, v in daily.items() if _in_range(iso, m0, end)), 2)
            if m0 <= today else 0.0
        )

    hourly = await _async_hourly(hass, coordinator.today_entity, today, now)

    return {
        "today_kwh": today_kwh,
        "today_fee": today_fee,
        "yesterday_kwh": yesterday_kwh,
        "yesterday_fee": yesterday_fee,
        "month_kwh": month_kwh,
        "month_fee": month_fee,
        "year_kwh": year_kwh,
        "year_fee": year_fee,
        "tier": tier_of(year_kwh, tariff),
        "unit_price": unit_price_of(year_kwh, tariff),
        "tier1_max": tariff.tier1_limit,
        "tier2_max": tariff.tier2_limit,
        "tier1_price": tariff.tier1_price,
        "tier2_price": tariff.tier2_price,
        "tier3_price": tariff.tier3_price,
        "hourly": hourly,
        "fee10": fee10,
        "monthly_kwh": monthly_kwh,
        "daily": daily,
        "day_costs": day_costs,
        "source": "esp_energy_tariff",
        "updated": now.isoformat(),
    }
