"""The subscription fee moving from the operator to the seller, Q4 2026.

From 1 October 2026 Enea Operator no longer charges it (tariff extract for
1.10–31.12.2026, after the Minister of Energy's tariff regulation of
3.09.2026).  Enea Sprzedaż's URE tariff charges it from 2 December 2026
(decision DRE.WRE.4211.40.2026.TG of 17.11.2026): 5,30 zł a month, a
prosumer 7,94, whatever the billing period.  A customer on an offer with a
trade fee pays that fee instead.  October and November had no subscription
at all — confirmed on a real G12 invoice for a period ending 11.10.2026.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from homeassistant.data_entry_flow import FlowResultType

from custom_components.enea_prices import build_tariff
from custom_components.enea_prices.tariffs import TARIFFS, Zone
from ha_instance import (  # noqa: F401 - clock, database, triggers and hass are fixtures
    at_local,
    clock,
    database,
    hass,
    state,
    triggers,
)

SEPTEMBER_30 = date(2026, 9, 30)
OCTOBER_1 = date(2026, 10, 1)
NOVEMBER_30 = date(2026, 11, 30)
DECEMBER_1 = date(2026, 12, 1)
DECEMBER_2 = date(2026, 12, 2)
DECEMBER_31 = date(2026, 12, 31)

URE_TARIFF_GROUPS = ["G11", "G12", "G12w"]


def _monthly(group, day: date):
    return group.get_period_for_date(day).monthly


@pytest.mark.parametrize("tariff", [*URE_TARIFF_GROUPS, "G12sezON", "G13active", "C11"])
def test_the_operator_stops_charging_the_subscription_on_1_october(tariff: str) -> None:
    group = TARIFFS[tariff]

    assert _monthly(group, SEPTEMBER_30).get_subscription(1) == 3.84
    assert _monthly(group, SEPTEMBER_30).get_subscription(12) == 0.32
    for billing_months in (1, 2, 6, 12):
        assert _monthly(group, OCTOBER_1).get_subscription(billing_months) == 0.0
        assert _monthly(group, DECEMBER_31).get_subscription(billing_months) == 0.0


@pytest.mark.parametrize("tariff", URE_TARIFF_GROUPS)
def test_the_seller_charges_it_from_2_december(tariff: str) -> None:
    group = TARIFFS[tariff]

    assert _monthly(group, SEPTEMBER_30).trade == 0.0
    assert _monthly(group, DECEMBER_1).trade == 0.0
    assert _monthly(group, DECEMBER_2).trade == 5.30
    assert _monthly(group, DECEMBER_31).trade == 5.30


@pytest.mark.parametrize("tariff", URE_TARIFF_GROUPS)
def test_a_prosumer_pays_the_higher_rate(tariff: str) -> None:
    group = build_tariff(tariff, None, prosumer=True)

    assert _monthly(group, DECEMBER_1).trade == 0.0
    assert _monthly(group, DECEMBER_2).trade == 7.94


def test_only_the_ure_tariff_groups_charge_prosumers_apart() -> None:
    """G12sezON and G13active are priced by offers only; C11 keeps its trade fee."""
    assert [name for name, group in TARIFFS.items() if group.prices_prosumers_apart] == URE_TARIFF_GROUPS
    assert _monthly(TARIFFS["C11"], NOVEMBER_30).trade == 35.00
    assert _monthly(build_tariff("C11", None, 12.0, prosumer=True), NOVEMBER_30).trade == 35.00
    assert _monthly(build_tariff("C11", None, 12.0, prosumer=True), DECEMBER_31).trade == 40.00


@pytest.mark.parametrize("tariff", [*URE_TARIFF_GROUPS, "G12sezON", "G13active", "C11"])
def test_only_the_monthly_fees_change_at_the_splits(tariff: str) -> None:
    """Prices, schedule and the other fees run on unchanged across 1.10 and 2.12.

    C11 only up to 30.11: Enea Sprzedaż's tariff for the C groups changed its
    prices on 1.12.2026 (test_tariffs_2027.py).
    """
    group = TARIFFS[tariff]
    last_day = NOVEMBER_30 if tariff == "C11" else DECEMBER_31
    before, october, december = (
        group.get_period_for_date(day) for day in (SEPTEMBER_30, OCTOBER_1, last_day)
    )
    assert before is not None and october is not None and december is not None

    for period in (october, december):
        assert period.zones == before.zones
        assert period.schedule == before.schedule
        assert period.monthly.network_fixed_per_kw == before.monthly.network_fixed_per_kw
        assert period.monthly.get_network_fixed(3) == before.monthly.get_network_fixed(3)
        assert period.monthly.get_capacity(2000) == before.monthly.get_capacity(2000)


@pytest.mark.parametrize("tariff", [*URE_TARIFF_GROUPS, "G12sezON", "G13active", "C11"])
def test_the_table_stays_gapless(tariff: str) -> None:
    group = TARIFFS[tariff]
    for earlier, later in zip(group.periods, group.periods[1:]):
        assert later.valid_from == earlier.valid_until + timedelta(days=1)


@pytest.mark.parametrize("prosumer", [False, True])
def test_an_offers_trade_fee_replaces_the_subscription(prosumer: bool) -> None:
    """Enea does not charge the subscription to a customer whose offer has a trade fee."""
    offer = {"valid_from": "2026-11-01", "energy": {"day": 0.65, "night": 0.35}, "trade_fee": 9.82}

    group = build_tariff("G12", [offer], prosumer=prosumer)

    assert _monthly(group, DECEMBER_31).trade == 9.82
    assert _monthly(group, DECEMBER_31).trade_prosumer is None


def test_back_to_the_tariff_brings_the_subscription_back() -> None:
    offer = {"valid_from": "2026-03-01", "energy": {"day": 0.65, "night": 0.35}, "trade_fee": 9.82}
    back = {"valid_from": "2026-12-10"}

    group = build_tariff("G12", [offer, back], prosumer=True)

    assert _monthly(group, date(2026, 12, 9)).trade == 9.82
    assert _monthly(group, date(2026, 12, 10)).trade == 7.94
    assert group.get_period_for_date(date(2026, 12, 10)).zones[Zone.DAY].energy == 0.5779


async def test_a_prosumer_through_the_config_flow(hass, clock):
    """The field is saved, and in December the seller's fee is the prosumer's."""
    clock.now = at_local(date(2026, 12, 10), 10)
    flow = await hass.config_entries.flow.async_init("enea_prices", context={"source": "user"})
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"tariff": "G12"})
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {"phases": "3", "annual_kwh": "2000", "billing_months": "1", "prosumer": True},
    )
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"next_step_id": "tariff_prices"})
    assert flow["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    [entry] = hass.config_entries.async_entries("enea_prices")

    assert entry.data["prosumer"] is True
    assert entry.runtime_data.prosumer is True
    assert state(hass, "G12", "monthly_trade_fee") == "7.94"
    assert state(hass, "G12", "monthly_subscription") == "0.0"
    assert state(hass, "G12", "valid_from") == "2026-12-02"
