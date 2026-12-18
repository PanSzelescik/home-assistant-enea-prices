"""The 2027 tables, and the change of Enea's tariff for the C groups on 1.12.2026.

Distribution: Enea Operator's tariff for 2027, approved by the URE President's
decision DRE.WRE.4211.34.2026.TG of 17.12.2026 (points 7.1–7.9, zones in 2.2.1).
Energy of G11/G12/G12w: the proceedings on Enea Sprzedaż's 2027 tariff were still
open on 17.12.2026, and until they close the current tariff applies — the 2026
prices and the seller's subscription.  C11: Enea Sprzedaż's tariff for the A, B,
C and R groups in force from 1.12.2026.
"""
from __future__ import annotations

import datetime

import pytest

from custom_components.enea_prices import build_tariff
from custom_components.enea_prices.tariffs import TARIFFS, TariffPeriod, Zone, polish_holidays

USE, REST, LIMIT = Zone.RECOMMENDED_USE, Zone.REMAINING, Zone.RECOMMENDED_LIMIT

IN_2027 = datetime.date(2027, 6, 15)
LAST_DAY_OF_2026 = datetime.date(2026, 12, 31)

# Variable network rate per zone and the fixed fee for 1 and 3 phases (pkt 7.2, 7.4, 7.5).
_DISTRIBUTION_2027 = [
    ("G11", {Zone.DAY: 0.2406}, (9.06, 11.96)),
    ("G12", {Zone.DAY: 0.2723, Zone.NIGHT: 0.0895}, (11.16, 16.03)),
    ("G12w", {Zone.PEAK: 0.2647, Zone.OFF_PEAK: 0.0797}, (18.28, 27.48)),
    ("G12sezON", {USE: 0.0895, REST: 0.3570}, (11.16, 16.03)),
    ("G13active", {USE: 0.0730, REST: 0.2406, LIMIT: 0.4567}, (11.16, 16.03)),
]

HOUSEHOLD_GROUPS = [name for name, _, _ in _DISTRIBUTION_2027]
URE_TARIFF_GROUPS = ["G11", "G12", "G12w"]


def _period(name: str, day: datetime.date) -> TariffPeriod:
    period = TARIFFS[name].get_period_for_date(day)
    assert period is not None, (name, day)
    return period


@pytest.mark.parametrize("name", sorted(TARIFFS))
def test_every_group_covers_2027(name: str) -> None:
    group = TARIFFS[name]

    assert group.get_period_for_date(datetime.date(2027, 1, 1)) is not None
    assert max(period.valid_until for period in group.periods) == datetime.date(2027, 12, 31)


@pytest.mark.parametrize(("name", "network", "fixed"), _DISTRIBUTION_2027)
def test_distribution_2027(name: str, network: dict, fixed: tuple[float, float]) -> None:
    period = _period(name, IN_2027)

    assert {zone: pricing.variable_network for zone, pricing in period.zones.items()} == network
    assert (period.monthly.network_fixed_1phase, period.monthly.network_fixed_3phase) == fixed


@pytest.mark.parametrize("name", sorted(TARIFFS))
def test_the_levies_of_2027(name: str) -> None:
    """Quality 35,24 zł/MWh from PSE × 1,01625; OZE 6,40 and cogeneration 3,41 zł/MWh."""
    for pricing in _period(name, IN_2027).zones.values():
        assert (pricing.quality, pricing.oze, pricing.cogeneration) == (0.0358, 0.0064, 0.00341)


@pytest.mark.parametrize("name", HOUSEHOLD_GROUPS)
def test_household_monthly_fees_2027(name: str) -> None:
    """The operator charges no subscription; the capacity flat rates are those of 2026."""
    monthly = _period(name, IN_2027).monthly

    for billing_months in (1, 2, 6, 12):
        assert monthly.get_subscription(billing_months) == 0.0
    assert [monthly.get_capacity(kwh) for kwh in (400, 1000, 2000, 3000)] == [4.29, 10.31, 17.18, 24.05]
    assert monthly.get_transition(3000) == 0.0


@pytest.mark.parametrize("name", URE_TARIFF_GROUPS)
def test_the_current_sales_tariff_carries_on(name: str) -> None:
    """Energy and the seller's subscription as on 31.12.2026, a prosumer's too."""
    before = _period(name, LAST_DAY_OF_2026)
    after = _period(name, IN_2027)

    assert {z: p.energy for z, p in after.zones.items()} == {z: p.energy for z, p in before.zones.items()}
    assert (after.monthly.trade, after.monthly.trade_prosumer) == (5.30, 7.94)
    prosumer = build_tariff(name, None, prosumer=True).get_period_for_date(IN_2027)
    assert prosumer is not None and prosumer.monthly.trade == 7.94


@pytest.mark.parametrize("name", ["G12sezON", "G13active"])
def test_contract_groups_still_have_no_energy_price_nor_seller_fee(name: str) -> None:
    period = _period(name, IN_2027)

    assert {pricing.energy for pricing in period.zones.values()} == {0.0}
    assert (period.monthly.trade, period.monthly.trade_prosumer) == (0.0, None)


# --- C11 ---------------------------------------------------------------------


def test_c11_prices_change_on_1_december_2026() -> None:
    """Enea Sprzedaż's tariff for the C groups: 1,0590 zł/kWh with excise, 40 zł a month."""
    november = _period("C11", datetime.date(2026, 11, 30))
    december = _period("C11", datetime.date(2026, 12, 1))

    assert {p.energy for p in november.zones.values()} == {0.8880}
    assert november.monthly.trade == 35.00
    assert {p.energy for p in december.zones.values()} == {1.0540}
    assert december.monthly.trade == 40.00
    # Distribution and the capacity fee stay as in the rest of 2026.
    assert december.zones[Zone.CAPACITY_HOURS].capacity == 0.2194
    assert december.zones[Zone.REMAINING].variable_network == 0.2304
    assert december.monthly.network_fixed_per_kw == 7.41
    assert december.monthly.get_subscription(1) == 0.0


@pytest.mark.parametrize(
    ("day", "capacity"),
    [
        (datetime.date(2027, 1, 1), 0.1925),
        (datetime.date(2027, 3, 31), 0.1925),
        (datetime.date(2027, 4, 1), 0.2141),
        (datetime.date(2027, 7, 1), 0.1984),
        (datetime.date(2027, 10, 1), 0.1950),
        (datetime.date(2027, 12, 31), 0.1950),
    ],
)
def test_c11_capacity_fee_changes_every_quarter_of_2027(day: datetime.date, capacity: float) -> None:
    period = _period("C11", day)

    assert period.zones[Zone.CAPACITY_HOURS].capacity == capacity
    assert period.zones[Zone.REMAINING].capacity == 0.0
    assert {p.energy for p in period.zones.values()} == {1.0540}
    assert {p.variable_network for p in period.zones.values()} == {0.2302}
    assert period.monthly.network_fixed_per_kw == 7.58
    assert period.monthly.trade == 40.00


def test_c11_contract_power_prices_the_2027_fixed_fee() -> None:
    period = build_tariff("C11", None, 10.0).get_period_for_date(IN_2027)

    assert period is not None
    assert round(period.monthly.get_network_fixed(1), 2) == 75.80


# --- Zones of G12sezON and G13active -------------------------------------------


def _workday(year: int, month: int) -> datetime.date:
    """A Monday-to-Friday of that month that is not a public holiday."""
    day = datetime.date(year, month, 10)
    while day.weekday() >= 5 or day in polish_holidays(year):
        day += datetime.timedelta(days=1)
    return day


@pytest.mark.parametrize("month", range(1, 13))
def test_g12sezon_keeps_its_2026_hours_on_working_days(month: int) -> None:
    in_2026 = _period("G12sezON", datetime.date(2026, 6, 1))
    in_2027 = _period("G12sezON", IN_2027)
    day_2026, day_2027 = _workday(2026, month), _workday(2027, month)

    assert [in_2027.get_zone_at_hour(h, day=day_2027) for h in range(24)] == [
        in_2026.get_zone_at_hour(h, day=day_2026) for h in range(24)
    ]


@pytest.mark.parametrize(
    ("day", "hour", "expected"),
    [
        # I kwartał, środa: zalecany pobór 22–6, ograniczenie 6–10 i 15–22, pozostałe 10–15
        (datetime.date(2027, 1, 13), 5, USE),
        (datetime.date(2027, 1, 13), 6, LIMIT),
        (datetime.date(2027, 1, 13), 9, LIMIT),
        (datetime.date(2027, 1, 13), 10, REST),
        (datetime.date(2027, 1, 13), 14, REST),
        (datetime.date(2027, 1, 13), 15, LIMIT),
        (datetime.date(2027, 1, 13), 21, LIMIT),
        (datetime.date(2027, 1, 13), 22, USE),
        # III kwartał, środa: zalecany pobór 9–17, ograniczenie 6–9 i 17–22, pozostałe 22–6
        (datetime.date(2027, 7, 14), 5, REST),
        (datetime.date(2027, 7, 14), 6, LIMIT),
        (datetime.date(2027, 7, 14), 8, LIMIT),
        (datetime.date(2027, 7, 14), 9, USE),
        (datetime.date(2027, 7, 14), 16, USE),
        (datetime.date(2027, 7, 14), 17, LIMIT),
        (datetime.date(2027, 7, 14), 21, LIMIT),
        (datetime.date(2027, 7, 14), 22, REST),
        # The quarter turns on the first day of the month
        (datetime.date(2027, 3, 31), 12, REST),
        (datetime.date(2027, 4, 1), 12, USE),
        (datetime.date(2027, 9, 30), 12, USE),
        (datetime.date(2027, 10, 1), 12, REST),
    ],
)
def test_g13active_quarterly_zones_2027(day: datetime.date, hour: int, expected: Zone) -> None:
    assert _period("G13active", day).get_zone_at_hour(hour, day=day) is expected


@pytest.mark.parametrize("name", ["G12sezON", "G13active"])
@pytest.mark.parametrize(
    "day",
    [
        datetime.date(2027, 1, 16),  # sobota
        datetime.date(2027, 7, 18),  # niedziela
        datetime.date(2027, 5, 3),  # poniedziałek, Święto Konstytucji 3 Maja
        datetime.date(2027, 11, 11),  # czwartek, Święto Niepodległości
    ],
    ids=str,
)
def test_free_days_of_2027_are_recommended_use_all_day(name: str, day: datetime.date) -> None:
    """From 2027 a weekend or public holiday counts whole into the recommended-use zone."""
    period = _period(name, day)

    assert {period.get_zone_at_hour(hour, day=day) for hour in range(24)} == {USE}


@pytest.mark.parametrize("name", ["G12sezON", "G13active"])
@pytest.mark.parametrize("month", range(1, 13))
def test_every_working_hour_of_2027_has_exactly_one_zone(name: str, month: int) -> None:
    """A gap would fall back to Zone.DAY, which these groups do not have."""
    period = _period(name, IN_2027)

    for hour in range(24):
        matching = [
            entry
            for entry in period.schedule
            if entry.start_hour <= hour < entry.end_hour
            and (entry.months is None or month in entry.months)
            and (entry.weekdays is None or 2 in entry.weekdays)
        ]
        assert len(matching) == 1, (month, hour, matching)
