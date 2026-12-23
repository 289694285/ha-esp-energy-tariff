"""重庆居民阶梯电价计算（分段累进 / 整体单价两种模式）。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TariffConfig:
    tier1_limit: float   # 一档年电量上限
    tier2_limit: float   # 二档年电量上限
    tier1_price: float   # 一档单价
    tier2_price: float   # 二档单价
    tier3_price: float   # 三档单价
    calc_mode: str = "progressive"  # progressive=分段累进, flat=整体单价


def tier_of(kwh: float, cfg: TariffConfig) -> int:
    """返回当前年累计电量所处档位 1/2/3。"""
    if kwh <= cfg.tier1_limit:
        return 1
    if kwh <= cfg.tier2_limit:
        return 2
    return 3


def unit_price_of(kwh: float, cfg: TariffConfig) -> float:
    """返回当前所处档位的单价（用于展示"动态电价"）。"""
    return {
        1: cfg.tier1_price,
        2: cfg.tier2_price,
        3: cfg.tier3_price,
    }[tier_of(kwh, cfg)]


def cost_of(kwh: float, cfg: TariffConfig) -> float:
    """按年累计电量计算电费（元）。

    分段累进：各档电量分别乘各档单价后相加（与供电局账单一致）。
    整体单价：全部电量按当前所处档位单价计算。
    """
    if kwh <= 0:
        return 0.0

    if cfg.calc_mode == "flat":
        return round(kwh * unit_price_of(kwh, cfg), 4)

    # 分段累进
    t1 = min(kwh, cfg.tier1_limit)
    t2 = min(max(kwh - cfg.tier1_limit, 0.0), cfg.tier2_limit - cfg.tier1_limit)
    t3 = max(kwh - cfg.tier2_limit, 0.0)
    total = t1 * cfg.tier1_price + t2 * cfg.tier2_price + t3 * cfg.tier3_price
    return round(total, 4)


def tier_breakdown(kwh: float, cfg: TariffConfig) -> dict[str, float]:
    """返回各档电量，供实体属性展示。"""
    t1 = min(kwh, cfg.tier1_limit)
    t2 = min(max(kwh - cfg.tier1_limit, 0.0), cfg.tier2_limit - cfg.tier1_limit)
    t3 = max(kwh - cfg.tier2_limit, 0.0)
    return {"tier1_kwh": round(t1, 4), "tier2_kwh": round(t2, 4), "tier3_kwh": round(t3, 4)}
