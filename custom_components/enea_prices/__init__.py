"""Enea Ceny – integracja cen energii elektrycznej."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.util import dt as dt_util

from .const import (
    AKCYZA,
    CONF_ANNUAL_KWH,
    CHANGE_ENERGY,
    CHANGE_TRADE_FEE,
    CHANGE_VALID_FROM,
    CONF_BILLING_MONTHS,
    CONF_CONTRACT_POWER,
    CONF_PHASES,
    CONF_PRICE_CHANGES,
    CONF_PROSUMER,
    CONF_TARIFF,
    CONTRACT_POWER_ANNUAL_KWH,
    CONTRACT_POWER_PHASES,
    DOMAIN,
    PLATFORMS,
)
from .issues import async_delete_table_issues, async_update_table_issue
from .tariffs import (
    TARIFFS,
    PriceChange,
    TariffGroup,
    Zone,
    for_prosumer,
    invoice_price_to_energy,
    polish_holidays,
    with_contract_power,
    with_price_changes,
)


@dataclass
class EneaPricesRuntimeData:
    """Runtime data for the Enea Ceny integration."""

    tariff: TariffGroup
    phases: int
    annual_kwh: int
    billing_months: int
    contract_power: float | None = None
    """Contracted power in kW of a contract_power group (C11); None for the G groups."""
    prosumer: bool = False
    """True when the tariff's seller fee is a prosumer's (already applied to tariff)."""
    akcyza: float = AKCYZA
    """Excise duty per kWh, netto.  Here for the enea integration, which adds it
    to the energy price; it used to dig the constant out of sys.modules."""
    unsub_listeners: list[Callable[[], None]] = field(default_factory=list)


type EneaPricesConfigEntry = ConfigEntry[EneaPricesRuntimeData]


def _async_reload_matching_enea_entries(hass: HomeAssistant, tariff_name: str) -> None:
    """Schedule a reload for enea meter entries whose tariff matches tariff_name.

    Called after enea_prices finishes setup so that enea can discover the
    newly available tariff and create cost sensor entities.  Uses
    async_create_task to avoid blocking the current setup coroutine.
    """
    for enea_entry in hass.config_entries.async_entries("enea"):
        coordinator = getattr(getattr(enea_entry, "runtime_data", None), "coordinator", None)
        if coordinator is None:
            continue
        # The public name, as meter.py reads it; older enea versions only had the private one.
        reported = (
            getattr(coordinator, "tariff_name", None)
            or getattr(coordinator, "_tariff_name", None)
            or ""
        )
        if reported.casefold() == tariff_name.casefold():
            hass.async_create_task(
                hass.config_entries.async_reload(enea_entry.entry_id)
            )


def price_change_from_data(data: Mapping[str, Any]) -> PriceChange:
    """Convert one stored price change into the model.

    Contract prices are stored exactly as typed off the invoice, excise
    included, so the form shows them unchanged when opened again; the excise
    comes off here.
    """
    energy = data.get(CHANGE_ENERGY)
    return PriceChange(
        valid_from=date.fromisoformat(data[CHANGE_VALID_FROM]),
        energy=(
            {Zone(zone): invoice_price_to_energy(price) for zone, price in energy.items()}
            if energy is not None
            else None
        ),
        trade_fee=data.get(CHANGE_TRADE_FEE, 0.0),
    )


def build_tariff(
    tariff_name: str,
    price_changes: list[Mapping[str, Any]] | None,
    contract_power: float | None = None,
    prosumer: bool = False,
) -> TariffGroup:
    """Return the tariff group of an entry, priced by its history of price changes.

    A contract_power group also gets its fixed network fee for the entry's
    contracted power, and a prosumer the tariff's monthly seller fee for
    prosumers – before the price changes, whose offers replace that fee.
    """
    group = TARIFFS[tariff_name]
    changes = [price_change_from_data(change) for change in price_changes or []]
    if group.contract_energy and not any(c.energy is not None for c in changes):
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="contract_required",
            translation_placeholders={"tariff": tariff_name},
        )
    if group.contract_power and contract_power is not None:
        group = with_contract_power(group, contract_power)
    if prosumer:
        group = for_prosumer(group)
    return with_price_changes(group, changes) if changes else group


async def async_setup_entry(hass: HomeAssistant, entry: EneaPricesConfigEntry) -> bool:
    """Set up Enea Ceny from a config entry."""
    tariff_name: str = entry.data[CONF_TARIFF]
    contract_power: float | None = entry.data.get(CONF_CONTRACT_POWER)
    prosumer: bool = entry.data.get(CONF_PROSUMER, False)
    group = build_tariff(
        tariff_name, entry.data.get(CONF_PRICE_CHANGES), contract_power, prosumer
    )
    # The sensors look holidays up on the event loop; the first lookup imports.
    await hass.async_add_executor_job(polish_holidays, dt_util.now().year)

    entry.runtime_data = EneaPricesRuntimeData(
        tariff=group,
        phases=entry.data.get(CONF_PHASES, CONTRACT_POWER_PHASES),
        annual_kwh=entry.data.get(CONF_ANNUAL_KWH, CONTRACT_POWER_ANNUAL_KWH),
        billing_months=entry.data[CONF_BILLING_MONTHS],
        contract_power=contract_power,
        prosumer=prosumer,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Checked again every midnight by the sensor platform.
    async_update_table_issue(hass, entry.entry_id, group)

    # Reload any enea (meter) entries that share this tariff so they can
    # create cost sensors now that enea_prices runtime data is available.
    _async_reload_matching_enea_entries(hass, tariff_name)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: EneaPricesConfigEntry) -> bool:
    """Unload a config entry."""
    for unsub in entry.runtime_data.unsub_listeners:
        unsub()
    entry.runtime_data.unsub_listeners.clear()
    async_delete_table_issues(hass, entry.entry_id)

    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
