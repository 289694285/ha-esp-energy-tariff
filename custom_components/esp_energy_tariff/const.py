"""Constants for the ESP Energy Tariff integration."""

from __future__ import annotations

DOMAIN = "esp_energy_tariff"
PLATFORMS = ["sensor"]

# 配置项
CONF_NAME = "name"
CONF_TODAY_ENTITY = "today_entity"        # ESP "今日用电量" (total_increasing, 每日归零)
CONF_TOTAL_ENTITY = "total_entity"        # ESP "总用电量" (单调累计) —— 用于漏记补算
CONF_YESTERDAY_ENTITY = "yesterday_entity"  # ESP "昨日用电量" (可选, 交叉校验)
CONF_TARIFF_MODE = "tariff_mode"          # 电价方案: official / custom
CONF_TIER1_LIMIT = "tier1_limit"          # 一档年电量上限 (默认 2400)
CONF_TIER2_LIMIT = "tier2_limit"          # 二档年电量上限 (默认 4800)
CONF_TIER1_PRICE = "tier1_price"          # 一档电价 (默认 0.52)
CONF_TIER2_PRICE = "tier2_price"          # 二档电价 (默认 0.57)
CONF_TIER3_PRICE = "tier3_price"          # 三档电价 (默认 0.82)
CONF_CALC_MODE = "calc_mode"              # 计价方式: progressive(分段累进) / flat(整体单价)

DEFAULT_NAME = "电表换算"
DEFAULT_TARIFF_MODE = "official"
DEFAULT_TIER1_LIMIT = 2400.0
DEFAULT_TIER2_LIMIT = 4800.0
DEFAULT_TIER1_PRICE = 0.52
DEFAULT_TIER2_PRICE = 0.57
DEFAULT_TIER3_PRICE = 0.82
DEFAULT_CALC_MODE = "progressive"

# 存储
STORAGE_KEY = f"{DOMAIN}.data"
STORAGE_VERSION = 1
# 每日快照保留天数 (足够跨月/跨年复核, 但避免无限增长)
DAILY_RETENTION_DAYS = 400

# 属性键
ATTR_TIER = "tier"
ATTR_UNIT_PRICE = "unit_price"
ATTR_DAILY = "daily_usage"
ATTR_LAST_UPDATE = "last_update"
