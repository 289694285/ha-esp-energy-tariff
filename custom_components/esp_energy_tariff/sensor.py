"""Sensor platform for the ESP Energy Tariff integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTR_DAILY, ATTR_LAST_UPDATE, ATTR_TIER, ATTR_UNIT_PRICE, CONF_NAME, DOMAIN
from .coordinator import EnergyTariffCoordinator


@dataclass(frozen=True, kw_only=True)
class TariffSensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict[str, Any]], Any] | None = None
    extra_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


SENSORS: tuple[TariffSensorDescription, ...] = (
    TariffSensorDescription(
        key="today_usage",
        translation_key="today_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:calendar-today",
        value_fn=lambda d: d.get("today_usage"),
        extra_fn=lambda d: {
            ATTR_DAILY: d.get("daily", {}),
            ATTR_LAST_UPDATE: d.get("last_update"),
        },
    ),
    TariffSensorDescription(
        key="yesterday_usage",
        translation_key="yesterday_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:calendar-arrow-left",
        value_fn=lambda d: d.get("yesterday_usage"),
    ),
    TariffSensorDescription(
        key="yesterday_cost",
        translation_key="yesterday_cost",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-refund",
        value_fn=lambda d: d.get("yesterday_cost"),
        extra_fn=lambda d: {ATTR_UNIT_PRICE: d.get("unit_price"), ATTR_TIER: d.get("tier")},
    ),
    TariffSensorDescription(
        key="month_usage",
        translation_key="month_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:calendar-month",
        value_fn=lambda d: d.get("month_usage"),
    ),
    TariffSensorDescription(
        key="last_month_usage",
        translation_key="last_month_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:calendar-month-outline",
        value_fn=lambda d: d.get("last_month_usage"),
    ),
    TariffSensorDescription(
        key="year_usage",
        translation_key="year_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:calendar-range",
        value_fn=lambda d: d.get("year_usage"),
        extra_fn=lambda d: d.get("tier_breakdown", {}),
    ),
    TariffSensorDescription(
        key="today_cost",
        translation_key="today_cost",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash",
        value_fn=lambda d: d.get("today_cost"),
        extra_fn=lambda d: {ATTR_UNIT_PRICE: d.get("unit_price"), ATTR_TIER: d.get("tier")},
    ),
    TariffSensorDescription(
        key="month_cost",
        translation_key="month_cost",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-clock",
        value_fn=lambda d: d.get("month_cost"),
        extra_fn=lambda d: {ATTR_UNIT_PRICE: d.get("unit_price"), ATTR_TIER: d.get("tier")},
    ),
    TariffSensorDescription(
        key="last_month_cost",
        translation_key="last_month_cost",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-clock",
        value_fn=lambda d: d.get("last_month_cost"),
        extra_fn=lambda d: {ATTR_UNIT_PRICE: d.get("unit_price"), ATTR_TIER: d.get("tier")},
    ),
    TariffSensorDescription(
        key="year_cost",
        translation_key="year_cost",
        native_unit_of_measurement="CNY",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-multiple",
        value_fn=lambda d: d.get("year_cost"),
        extra_fn=lambda d: {ATTR_UNIT_PRICE: d.get("unit_price"), ATTR_TIER: d.get("tier")},
    ),
    TariffSensorDescription(
        key="unit_price",
        translation_key="unit_price",
        native_unit_of_measurement="CNY/kWh",
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:currency-cny",
        value_fn=lambda d: d.get("unit_price"),
        extra_fn=lambda d: {ATTR_TIER: d.get("tier")},
    ),
    TariffSensorDescription(
        key="tier",
        translation_key="tier",
        icon="mdi:stairs",
        value_fn=lambda d: d.get("tier"),
        extra_fn=lambda d: {
            ATTR_UNIT_PRICE: d.get("unit_price"),
            "year_usage": d.get("year_usage"),
        },
    ),
)

# 今日峰/谷/平用电量（重庆居民分时时段，仅统计不叠加分时价差）
PERIOD_SENSORS: tuple[TariffSensorDescription, ...] = (
    TariffSensorDescription(
        key="peak_usage",
        translation_key="peak_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:weather-sunny",
        value_fn=lambda d: (d.get("periods") or {}).get("peak"),
    ),
    TariffSensorDescription(
        key="valley_usage",
        translation_key="valley_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:weather-night",
        value_fn=lambda d: (d.get("periods") or {}).get("valley"),
    ),
    TariffSensorDescription(
        key="flat_usage",
        translation_key="flat_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:weather-cloudy",
        value_fn=lambda d: (d.get("periods") or {}).get("flat"),
    ),
)

# 本月峰/谷/平用电量（账本逐日累加，不受 recorder 保留期限制）
MONTH_PERIOD_SENSORS: tuple[TariffSensorDescription, ...] = (
    TariffSensorDescription(
        key="month_peak_usage",
        translation_key="month_peak_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:weather-sunny",
        value_fn=lambda d: (d.get("month_periods") or {}).get("peak"),
    ),
    TariffSensorDescription(
        key="month_valley_usage",
        translation_key="month_valley_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:weather-night",
        value_fn=lambda d: (d.get("month_periods") or {}).get("valley"),
    ),
    TariffSensorDescription(
        key="month_flat_usage",
        translation_key="month_flat_usage",
        native_unit_of_measurement="kWh",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:weather-cloudy",
        value_fn=lambda d: (d.get("month_periods") or {}).get("flat"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: EnergyTariffCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    name = entry.data.get(CONF_NAME, "电表换算")
    async_add_entities(
        TariffSensor(coordinator, entry, desc, name)
        for desc in (*SENSORS, *PERIOD_SENSORS, *MONTH_PERIOD_SENSORS)
    )


class TariffSensor(CoordinatorEntity[EnergyTariffCoordinator], SensorEntity):
    """ESP 电表换算传感器。"""

    entity_description: TariffSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: EnergyTariffCoordinator,
        entry: ConfigEntry,
        description: TariffSensorDescription,
        name: str,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": name,
            "manufacturer": "ESP Energy Tariff",
            "model": "重庆居民阶梯电价换算",
        }

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data or not self.entity_description.value_fn:
            return None
        return self.entity_description.value_fn(data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if not data or not self.entity_description.extra_fn:
            return {}
        return self.entity_description.extra_fn(data)
