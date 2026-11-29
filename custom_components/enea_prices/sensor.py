"""Sensor entities for Enea Ceny integration."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EVENT_RECORDER_HOURLY_STATISTICS_GENERATED, EntityCategory
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from . import EneaPricesConfigEntry
from .const import CHANGE_ENERGY, CONF_PRICE_CHANGES, DOMAIN, UNIT_MONTHLY, UNIT_PRICE
from .issues import async_update_table_issue
from .statistics import VerifiedHours, async_inject_price_statistics
from .tariffs import MonthlyFees, TariffGroup, TariffPeriod, Zone

# Home Assistant reads this from the platform module.  The sensors compute their
# state from the tariff table and are never polled, so nothing has to be throttled.
PARALLEL_UPDATES = 0

# hass.data key of what the price statistics runs have already checked, by sensor.
DATA_VERIFIED_STATISTICS = f"{DOMAIN}_verified_statistics"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EneaPricesConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Enea Ceny sensors."""
    group = entry.runtime_data.tariff
    phases = entry.runtime_data.phases
    annual_kwh = entry.runtime_data.annual_kwh
    billing_months = entry.runtime_data.billing_months
    period = group.get_current_period()

    # --- Dynamic sensors (change with zone / period) ---

    dynamic_sensors: list[EneaPricesDynamicSensor] = [
        EneaPricesDynamicSensor(
            group=group,
            key="current_zone",
            translation_key="current_zone",
            unit=None,
            value_fn=lambda p, z: z.value,
        ),
        EneaPricesDynamicSensor(
            group=group,
            key="current_price_energy",
            translation_key="current_price_energy",
            unit=UNIT_PRICE,
            value_fn=lambda p, z: round(p.zones[z].energy, 4),
        ),
        EneaPricesDynamicSensor(
            group=group,
            key="current_price_total",
            translation_key="current_price_total",
            unit=UNIT_PRICE,
            value_fn=lambda p, z: round(p.zones[z].total, 4),
        ),
        EneaPricesDynamicSensor(
            group=group,
            key="current_price_total_brutto",
            translation_key="current_price_total_brutto",
            unit=UNIT_PRICE,
            value_fn=lambda p, z: round(p.zones[z].total_brutto, 4),
        ),
        EneaPricesDynamicSensor(
            group=group,
            key="current_distribution",
            translation_key="current_distribution",
            unit=UNIT_PRICE,
            value_fn=lambda p, z: round(p.zones[z].total_distribution, 4),
        ),
        EneaPricesDynamicSensor(
            group=group,
            key="current_network_fee",
            translation_key="current_network_fee",
            unit=UNIT_PRICE,
            value_fn=lambda p, z: round(p.zones[z].variable_network, 4),
        ),
    ]

    # --- Static sensors (one rate each, read from the period in force) ---

    def _s(key: str, zone: Zone, attr: str, *, category: EntityCategory | None = None) -> EneaPricesStaticSensor:
        """Build a rate sensor for one zone attribute, with an optional category."""
        return EneaPricesStaticSensor(
            group=group, key=key, translation_key=key,
            unit=UNIT_PRICE, zone=zone, attr=attr, entity_category=category,
        )

    # Per-zone static sensors – data-driven (każda grupa, 1–3 strefy)
    active_zones = list(period.zones.keys()) if period else []
    first_zone = active_zones[0] if active_zones else Zone.DAY

    per_zone: list[EneaPricesStaticSensor] = []
    for zone in active_zones:
        per_zone += [
            _s(f"{zone}_price_energy",   zone, "energy"),
            _s(f"{zone}_price_total",    zone, "total"),
            _s(f"{zone}_price_total_brutto", zone, "total_brutto"),
            _s(f"{zone}_distribution",   zone, "total_distribution",  category=EntityCategory.DIAGNOSTIC),
            _s(f"{zone}_network_fee",    zone, "variable_network",    category=EntityCategory.DIAGNOSTIC),
        ]

    static_sensors: list[EneaPricesStaticSensor | EneaPricesDateSensor | EneaPricesMonthlyFeeSensor] = [
        *per_zone,
        # Stawki jednakowe we wszystkich strefach (diagnostic)
        _s("quality_fee",      first_zone, "quality",      category=EntityCategory.DIAGNOSTIC),
        _s("oze_fee",          first_zone, "oze",          category=EntityCategory.DIAGNOSTIC),
        _s("cogeneration_fee", first_zone, "cogeneration", category=EntityCategory.DIAGNOSTIC),
        # Opłaty miesięczne (personalised, in zł/miesiąc)
        EneaPricesMonthlyFeeSensor(group=group, key="monthly_network_fixed", translation_key="monthly_network_fixed",
                                   value_fn=lambda m: m.get_network_fixed(phases)),
        EneaPricesMonthlyFeeSensor(group=group, key="monthly_subscription", translation_key="monthly_subscription",
                                   value_fn=lambda m: m.get_subscription(billing_months)),
        # Daty obowiązywania taryfy
        EneaPricesDateSensor(group=group, key="valid_from",  translation_key="valid_from"),
        EneaPricesDateSensor(group=group, key="valid_until", translation_key="valid_until"),
    ]
    # Opłata mocowa od kWh (grupy C) – stawka strefy wybranych godzin doby.
    capacity_zone = next(
        (zone for zone in active_zones if period is not None and period.zones[zone].capacity), None
    )
    if capacity_zone is not None:
        static_sensors.append(_s("capacity_fee", capacity_zone, "capacity", category=EntityCategory.DIAGNOSTIC))
    if not group.contract_power:
        # Ryczałt mocowy i opłata przejściowa – tylko gospodarstwa domowe (grupy G).
        static_sensors += [
            EneaPricesMonthlyFeeSensor(group=group, key="monthly_capacity", translation_key="monthly_capacity",
                                       value_fn=lambda m: m.get_capacity(annual_kwh)),
            EneaPricesMonthlyFeeSensor(group=group, key="monthly_transition", translation_key="monthly_transition",
                                       value_fn=lambda m: m.get_transition(annual_kwh),
                                       entity_category=EntityCategory.DIAGNOSTIC),
        ]
    if any(change.get(CHANGE_ENERGY) is not None for change in entry.data.get(CONF_PRICE_CHANGES, [])) or any(
        p.monthly.trade for p in group.periods
    ):
        # Miesięczna opłata sprzedawcy: opłata handlowa oferty albo taryfy (grupy C),
        # a od 2.12.2026 abonament z taryfy URE (grupy G).  Tylko gdy gdzieś jest różna
        # od zera – tabela bez opłaty sprzedawcy dałaby sensor samych zer.
        static_sensors.append(
            EneaPricesMonthlyFeeSensor(group=group, key="monthly_trade_fee", translation_key="monthly_trade_fee",
                                       value_fn=lambda m: m.trade)
        )

    async_add_entities(dynamic_sensors + static_sensors)
    # Kept for as long as Home Assistant runs, across reloads of the entry: a
    # later run only looks at the hours since the last one.
    verified: VerifiedHours = hass.data.setdefault(DATA_VERIFIED_STATISTICS, {})
    hass.async_create_task(async_inject_price_statistics(hass, group, verified))

    # The injection above writes nothing past the newest stored statistic, so
    # the hours an installation was down for are skipped: right after a start
    # that boundary still sits before the downtime, leaving the whole gap on
    # the far side of it.  One hour compiled by the recorder moves the boundary
    # to now and turns those hours into interior gaps, which the same code
    # already fills — so give it a second chance as soon as that happens.
    gap_fill_pending = True

    @callback
    def _fill_gaps_once_the_recorder_moves(_event: Event) -> None:
        """Inject again now that the recorder has closed a full hour."""
        nonlocal gap_fill_pending
        gap_fill_pending = False  # async_listen_once unsubscribed itself
        hass.async_create_task(async_inject_price_statistics(hass, group, verified))

    unsub_gap_fill = hass.bus.async_listen_once(
        EVENT_RECORDER_HOURLY_STATISTICS_GENERATED, _fill_gaps_once_the_recorder_moves
    )

    @callback
    def _drop_gap_fill_listener() -> None:
        """Unsubscribe the one-shot listener, unless it has already fired.

        Removing a listener that is no longer registered logs an exception, and
        the event arrives within the hour, so an entry unloaded any later would
        report an error for a listener that had already done its job.
        """
        if gap_fill_pending:
            unsub_gap_fill()

    entry.runtime_data.unsub_listeners.append(_drop_gap_fill_listener)

    # Refresh dynamic sensors at zone boundaries.  Those of every period, not
    # only of the one in force at setup: nothing polls the sensors, so a period
    # with another schedule starting later has to find its hours covered.
    zone_change_hours = sorted(
        {hour for any_period in group.periods for hour in any_period.get_zone_change_hours()}
    )

    @callback
    def _on_zone_change(_now: object) -> None:
        """Push updated state to all dynamic sensors on a zone boundary."""
        for sensor in dynamic_sensors:
            sensor.async_write_ha_state()

    for hour in zone_change_hours:
        unsub = async_track_time_change(
            hass, _on_zone_change, hour=hour, minute=0, second=0
        )
        entry.runtime_data.unsub_listeners.append(unsub)

    @callback
    def _on_midnight(_now: object) -> None:
        """Push every sensor's state, in case a new tariff period starts today.

        Each sensor reads the period in force whenever its state is written, so
        without this the rates, the monthly fees and the validity dates would
        all keep reporting the period that happened to be current at setup —
        including after the table has run out (e.g. the Feb 1 quality fee).
        """
        for sensor in (*dynamic_sensors, *static_sensors):
            sensor.async_write_ha_state()
        # The table may have run out today, or be about to.
        async_update_table_issue(hass, entry.entry_id, group)

    unsub = async_track_time_change(hass, _on_midnight, hour=0, minute=0, second=0)
    entry.runtime_data.unsub_listeners.append(unsub)


def _build_device_info(group: TariffGroup) -> DeviceInfo:
    """Return DeviceInfo for the given tariff group."""
    return DeviceInfo(
        identifiers={(DOMAIN, group.name)},
        name=f"Enea Ceny {group.name}",
        manufacturer="Enea",
    )


class EneaPricesDynamicSensor(SensorEntity):
    """Sensor whose value depends on the current time zone and active tariff period."""

    _attr_has_entity_name = True
    # The state changes at zone boundaries and at midnight, when the platform
    # writes it; polling would recompute and write it every 30 seconds for nothing.
    _attr_should_poll = False
    _attr_suggested_display_precision = 4

    def __init__(
        self,
        group: TariffGroup,
        key: str,
        translation_key: str,
        unit: str | None,
        value_fn: Callable[[TariffPeriod, Zone], Any],
    ) -> None:
        self._group = group
        self._value_fn = value_fn
        self._attr_unique_id = f"enea_prices-{group.name}-{key}"
        self._attr_translation_key = translation_key
        self._attr_native_unit_of_measurement = unit
        self._attr_device_info = _build_device_info(group)

        if unit is None:
            self._attr_suggested_display_precision = None

    @property
    def native_value(self) -> Any:
        """Return current price or zone value based on active tariff zone."""
        now = dt_util.now()
        today = now.date()
        period = self._group.get_period_for_date(today)
        if period is None:
            return None
        zone = period.get_zone_at_hour(now.hour, day=today)
        return self._value_fn(period, zone)


class EneaPricesStaticSensor(SensorEntity):
    """Sensor showing one per-kWh rate of the tariff period in force today.

    The rate is read on every state write rather than captured at setup.  It
    used to be captured, which froze the value for the lifetime of the config
    entry: a period boundary changed the rates without the sensors noticing,
    and once the table ran out they kept reporting the last year they knew
    instead of nothing at all.
    """

    _attr_has_entity_name = True
    # The state changes at zone boundaries and at midnight, when the platform
    # writes it; polling would recompute and write it every 30 seconds for nothing.
    _attr_should_poll = False
    _attr_suggested_display_precision = 4
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        group: TariffGroup,
        key: str,
        translation_key: str,
        unit: str,
        zone: Zone,
        attr: str,
        entity_category: EntityCategory | None = None,
    ) -> None:
        self._group = group
        self._zone = zone
        self._rate_attr = attr
        self._attr_unique_id = f"enea_prices-{group.name}-{key}"
        self._attr_translation_key = translation_key
        self._attr_native_unit_of_measurement = unit
        self._attr_entity_category = entity_category
        self._attr_device_info = _build_device_info(group)

    @property
    def native_value(self) -> float | None:
        """Return this zone's rate today, or None outside the tariff table."""
        period = self._group.get_current_period()
        if period is None or self._zone not in period.zones:
            return None
        value = getattr(period.zones[self._zone], self._rate_attr)
        return round(value, 4) if isinstance(value, float) else value


class EneaPricesMonthlyFeeSensor(SensorEntity):
    """Sensor showing a personalised monthly fee in zł."""

    _attr_has_entity_name = True
    # The state changes at zone boundaries and at midnight, when the platform
    # writes it; polling would recompute and write it every 30 seconds for nothing.
    _attr_should_poll = False
    _attr_suggested_display_precision = 2
    _attr_native_unit_of_measurement = UNIT_MONTHLY

    def __init__(
        self,
        group: TariffGroup,
        key: str,
        translation_key: str,
        value_fn: Callable[[MonthlyFees], float],
        entity_category: EntityCategory | None = None,
    ) -> None:
        self._group = group
        self._value_fn = value_fn
        self._attr_unique_id = f"enea_prices-{group.name}-{key}"
        self._attr_translation_key = translation_key
        self._attr_entity_category = entity_category
        self._attr_device_info = _build_device_info(group)

    @property
    def native_value(self) -> float | None:
        """Return the monthly fee in zł rounded to 2 decimal places."""
        period = self._group.get_current_period()
        if period is None:
            return None
        return round(self._value_fn(period.monthly), 2)


class EneaPricesDateSensor(SensorEntity):
    """Sensor showing valid_from or valid_until of the current tariff period."""

    _attr_has_entity_name = True
    # The state changes at zone boundaries and at midnight, when the platform
    # writes it; polling would recompute and write it every 30 seconds for nothing.
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.DATE

    def __init__(
        self,
        group: TariffGroup,
        key: str,
        translation_key: str,
    ) -> None:
        self._group = group
        self._key = key
        self._attr_unique_id = f"enea_prices-{group.name}-{key}"
        self._attr_translation_key = translation_key
        self._attr_device_info = _build_device_info(group)

    @property
    def native_value(self) -> date | None:
        """Return valid_from or valid_until of the currently active tariff period."""
        return getattr(self._group, f"current_{self._key}", None)
