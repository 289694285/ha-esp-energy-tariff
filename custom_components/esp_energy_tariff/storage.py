"""Persistent daily-usage ledger for the ESP Energy Tariff integration.

解决"HA 重启漏记电量"的核心：

问题：ESP 的「今日用电量」是 total_increasing，设备每天 00:00 归零。
      若 HA 在零点附近重启/关机，漏采归零前那一刻的读数，那一天就永远丢失。

方案：
1. 每日快照：每次读数把「今日用电量」按日期写入 daily[date]，
   当天内取最大值（total_increasing 当天单调增，最大即最新）。
2. 真相源校核：「总用电量」是单调累计、设备重启也不归零。
   用 total 的日增量作为每日用电的权威值；快照缺失/偏小时用总电量差补算。
3. 跨日锁定 & 重启恢复：跨日时把前一天定稿；HA 重启后从 Store 恢复，
   对断开期间缺失的日期用「总用电量」差分补齐 —— 即使 HA 关机数天也不丢。
4. 兜底：若配置了「昨日用电量」实体，缺日时还可交叉校验补算。
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DAILY_RETENTION_DAYS, STORAGE_KEY, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


class UsageLedger:
    """按日期持久化每日用电量，并用总电量差补算漏记的日期。"""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._data: dict[str, Any] = {
            "daily": {},          # {"2026-12-21": 3.954, ...}
            "total_by_date": {},  # {"2026-12-21": 5.516, ...} 每日最后一次总电量读数
            "periods": {},        # {"2026-12-22": {"peak": 0.946, ...}} 每日峰/谷/平用电
            "last_date": None,    # 最近一次记录的日期
            "last_total": None,   # 最近一次总电量
        }
        self._loaded = False

    async def async_load(self) -> None:
        """从磁盘加载账本。"""
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self._data.update(stored)
            # 兼容旧数据缺键
            self._data.setdefault("daily", {})
            self._data.setdefault("total_by_date", {})
            self._data.setdefault("periods", {})
        self._loaded = True
        _LOGGER.debug("UsageLedger loaded: %d days", len(self._data["daily"]))

    @property
    def daily(self) -> dict[str, float]:
        return dict(self._data["daily"])

    def get_day(self, day: date) -> float | None:
        return self._data["daily"].get(day.isoformat())

    @property
    def periods(self) -> dict[str, dict[str, float]]:
        """返回按日期组织的峰/谷/平用电量。"""
        return self._data.get("periods", {})

    def get_periods(self, day: date) -> dict[str, float]:
        """返回某天的峰/谷/平用电量 {"peak": ..., "valley": ..., "flat": ...}。"""
        return dict(self.periods.get(day.isoformat(), {}))

    async def async_set_periods(self, day: date, periods: dict[str, float]) -> bool:
        """覆盖写入某天的峰/谷/平用电量，返回是否有变化。"""
        iso = day.isoformat()
        new = {k: round(float(v), 4) for k, v in periods.items() if v is not None}
        old = self._data["periods"].get(iso, {})
        if new == old:
            return False
        self._data["periods"][iso] = new
        await self._store.async_save(self._data)
        return True

    async def async_set_day(self, day: date, value: float) -> None:
        """补写某日用电量（用于账本建立前，用 ESP「昨日用电量」补漏）。"""
        if value is None or value < 0:
            return
        iso = day.isoformat()
        self._data["daily"][iso] = round(float(value), 4)
        _LOGGER.info("Set day %s = %.4f kWh (backfill from yesterday entity)", iso, value)
        await self._store.async_save(self._data)

    async def async_record(
        self,
        day: date,
        today_value: float | None,
        total_value: float | None,
        yesterday_value: float | None = None,
    ) -> None:
        """记录某日的读数。

        - today_value: ESP「今日用电量」当日读数（取当日最大值）
        - total_value: ESP「总用电量」累计读数（用于补算/校核）
        - yesterday_value: ESP「昨日用电量」（校核已完成日期）
        """
        iso = day.isoformat()
        daily = self._data["daily"]
        totals = self._data["total_by_date"]

        # 1) 今日用电量快照：当天取最大值
        if today_value is not None and today_value >= 0:
            prev = daily.get(iso, 0.0)
            if today_value > prev:
                daily[iso] = round(today_value, 4)

        # 2) 记录当日总电量（取最新）
        if total_value is not None and total_value >= 0:
            totals[iso] = round(total_value, 4)

        self._data["last_date"] = iso
        if total_value is not None:
            self._data["last_total"] = round(total_value, 4)

        # 3) 用总电量差补算缺失/偏小的日期（覆盖 HA 重启期间）
        if total_value is not None:
            await self._async_backfill_from_total(day, total_value)
            # 4) 用总电量差 + 昨日实体校核已完成日期，防止跨日归零竞态误记
            await self._async_reconcile_completed_days(day, yesterday_value)

        # 5) 裁剪过老数据
        self._trim(day)

        await self._store.async_save(self._data)

    async def _async_reconcile_completed_days(
        self, today: date, yesterday_value: float | None
    ) -> None:
        """用权威读数校核已完成日期的每日用电量。

        实测 ESP 在 00:00:02 才把「今日用电量」归零，若集成在 00:00:00.9 刷新，
        会把前一日读数误写为当日快照；且 daily 只取最大值，错误会持续一整天。
        「总用电量」单调累计、不受归零影响，相邻两日总电量差即后一天的真实用电。
        """
        totals = self._data["total_by_date"]
        daily = self._data["daily"]
        changed = False
        try:
            anchors = sorted((date.fromisoformat(d), v) for d, v in totals.items())
        except ValueError:
            return
        for i in range(1, len(anchors)):
            d0, t0 = anchors[i - 1]
            d1, t1 = anchors[i]
            if (d1 - d0).days != 1 or d1 >= today or t1 < t0:
                continue
            expected = round(t1 - t0, 4)
            old = daily.get(d1.isoformat())
            if old is None or abs(old - expected) > 0.01:
                daily[d1.isoformat()] = expected
                _LOGGER.info(
                    "Reconcile %s: %s -> %.4f kWh (total delta)",
                    d1, old, expected,
                )
                changed = True
        yesterday = today - timedelta(days=1)
        if yesterday_value is not None and yesterday < today:
            iso = yesterday.isoformat()
            old = daily.get(iso)
            if old is None or abs(old - yesterday_value) > 0.01:
                daily[iso] = round(yesterday_value, 4)
                _LOGGER.info(
                    "Reconcile %s: %s -> %.4f kWh (yesterday entity)",
                    iso, old, yesterday_value,
                )
                changed = True
        if changed:
            await self._store.async_save(self._data)

    async def _async_backfill_from_total(self, today: date, total_value: float) -> None:
        """用「总用电量」差补算 HA 关机/重启期间漏记的日期。

        总用电量是单调累计、设备重启也不归零，是唯一可靠的真相源。
        把有总电量读数的日期当作锚点，相邻两个锚点之间的总电量差
        就是这段时间的用电量，按天数均摊填入区间内缺失的日期。

        这样即使 HA 连续关机好几天、中间一天读数都没有，也能把
        关机期间的用电量补回来（按天均摊），不会整段丢失。
        已有可靠当日快照的日期不被覆盖。
        """
        totals = self._data["total_by_date"]
        daily = self._data["daily"]

        if not totals:
            return
        # 锚点：(日期, 总电量读数)，按日期升序
        anchors = sorted(
            (date.fromisoformat(d), v) for d, v in totals.items()
        )
        changed = 0
        for i in range(1, len(anchors)):
            (d0, t0) = anchors[i - 1]
            (d1, t1) = anchors[i]
            span = (d1 - d0).days
            if span <= 0 or t1 < t0:
                continue
            per_day = (t1 - t0) / span
            cur = d0 + timedelta(days=1)
            while cur <= d1:
                iso = cur.isoformat()
                # 只填补缺失日期；已有快照（更准确）不覆盖
                if iso not in daily:
                    daily[iso] = round(per_day, 4)
                    changed += 1
                cur += timedelta(days=1)
        if changed:
            _LOGGER.info("Backfilled %d missing day(s) from total counter", changed)

    def _trim(self, today: date) -> None:
        """裁掉超过保留期的日期。"""
        cutoff = today - timedelta(days=DAILY_RETENTION_DAYS)
        for key in list(self._data["daily"]):
            try:
                if date.fromisoformat(key) < cutoff:
                    del self._data["daily"][key]
            except ValueError:
                del self._data["daily"][key]
        for key in list(self._data["total_by_date"]):
            try:
                if date.fromisoformat(key) < cutoff:
                    del self._data["total_by_date"][key]
            except ValueError:
                del self._data["total_by_date"][key]
        for key in list(self._data.get("periods", {})):
            try:
                if date.fromisoformat(key) < cutoff:
                    del self._data["periods"][key]
            except ValueError:
                del self._data["periods"][key]
