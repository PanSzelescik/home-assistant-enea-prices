"""Tariff definitions for Enea Ceny integration."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import StrEnum
from functools import lru_cache

from holidays import country_holidays
from homeassistant.util import dt as dt_util

# --- Stawki podatkowe ---
VAT_RATE = 0.23
"""Stawka podstawowa VAT na energię elektryczną (art. 41 ust. 1 ustawy o VAT)."""

AKCYZA = 0.005
"""Podatek akcyzowy od energii elektrycznej, zł/kWh (5 zł/MWh, art. 89 ust. 3 ustawy o podatku akcyzowym)."""


class Zone(StrEnum):
    """Tariff zone names."""

    DAY = "day"
    NIGHT = "night"
    PEAK = "peak"
    OFF_PEAK = "off_peak"
    RECOMMENDED_USE = "recommended_use"
    """Strefa zalecanego poboru (G12sezON, G13active)."""
    REMAINING = "remaining"
    """Pozostałe godziny doby (G12sezON, G13active)."""
    RECOMMENDED_LIMIT = "recommended_limit"
    """Strefa zalecanego ograniczenia (G13active)."""
    CAPACITY_HOURS = "capacity_hours"
    """Godziny, w których naliczana jest opłata mocowa od kWh (C11; reszta doby to REMAINING)."""


@dataclass(frozen=True)
class ZonePricing:
    """Per-kWh prices for a single zone (all netto, zł/kWh)."""

    energy: float
    """Cena energii elektrycznej netto, bez akcyzy (taryfa Enea S.A. albo cena z umowy)."""

    variable_network: float
    """Składnik zmienny stawki sieciowej (Enea Operator)."""

    quality: float
    """Stawka jakościowa (Enea Operator)."""

    oze: float
    """Opłata OZE (Enea Operator), w zł/kWh."""

    cogeneration: float
    """Opłata kogeneracyjna (Enea Operator), w zł/kWh."""

    capacity: float = 0.0
    """Opłata mocowa od kWh, w zł/kWh – tylko odbiorcy inni niż gospodarstwa domowe (grupy C),
    i tylko w strefie wybranych godzin doby.  Gospodarstwa płacą ryczałt (MonthlyFees)."""

    @property
    def total_distribution(self) -> float:
        """Suma wszystkich zmiennych opłat dystrybucyjnych netto (z opłatą mocową od kWh)."""
        # capacity na końcu: dla grup G to + 0.0, co nie zmienia wyniku ani o bit.
        return self.variable_network + self.quality + self.oze + self.cogeneration + self.capacity

    @property
    def total(self) -> float:
        """Cena energii + wszystkie zmienne opłaty dystrybucyjne (netto)."""
        return self.energy + self.total_distribution

    @property
    def total_brutto(self) -> float:
        """Cena całkowita z akcyzą i VAT – to, co odbiorca płaci za 1 kWh."""
        # Kolejność dodawania jak w costs.py integracji enea – oba wyniki muszą
        # być identyczne co do bitu, inaczej po zaokrągleniu rozjadą się na 4. miejscu.
        return (self.energy + AKCYZA + self.total_distribution) * (1 + VAT_RATE)



@dataclass(frozen=True)
class MonthlyFees:
    """Fixed monthly fees (netto, zł/miesiąc)."""

    # Składnik stały stawki sieciowej
    network_fixed_1phase: float
    network_fixed_3phase: float

    # Opłata abonamentowa
    subscription_1m: float
    subscription_2m: float
    subscription_6m: float
    subscription_12m: float

    # Opłata mocowa
    capacity_lt500: float
    capacity_500_1200: float
    capacity_1200_2800: float
    capacity_gt2800: float

    # Opłata przejściowa (0.0 jeśli zniesiona)
    transition_lt500: float = 0.0
    transition_500_1200: float = 0.0
    transition_gt1200: float = 0.0

    # Miesięczna opłata sprzedawcy: opłata handlowa oferty (ustawia ją with_price_changes),
    # obsługa handlowa taryfy Enea dla grup C (35 zł/mies., od 1.12.2026 40), a od 2.12.2026 abonament
    # z taryfy URE dla grup G.  Jedno pole, bo Enea pobiera jedno albo drugie: klient
    # oferty z opłatą handlową abonamentu nie płaci.  Na fakturze oba są w części
    # „sprzedaż energii”, tak jak liczy je integracja enea.
    trade: float = 0.0
    # Abonament prosumenta, gdy taryfa go wyróżnia (od 2.12.2026: 7,94 zamiast 5,30).
    # for_prosumer przepisuje go do trade; None – ta sama stawka dla wszystkich.
    trade_prosumer: float | None = None

    # Składnik stały stawki sieciowej grup C, zł/kW/mies.: mnożony przez moc umowną
    # (taryfa Enea Operator pkt 3.1.5).  with_contract_power wpisuje iloczyn do
    # network_fixed_*, więc get_network_fixed działa tak samo jak w grupach G.
    network_fixed_per_kw: float = 0.0

    def get_network_fixed(self, phases: int) -> float:
        """Składnik stały dla instalacji 1- lub 3-fazowej."""
        return self.network_fixed_1phase if phases == 1 else self.network_fixed_3phase

    def get_subscription(self, billing_months: int) -> float:
        """Opłata abonamentowa dla danego okresu rozliczeniowego."""
        return {1: self.subscription_1m, 2: self.subscription_2m,
                6: self.subscription_6m, 12: self.subscription_12m}[billing_months]

    def get_capacity(self, annual_kwh: int) -> float:
        """Opłata mocowa dla danego rocznego zużycia (kWh)."""
        if annual_kwh < 500:
            return self.capacity_lt500
        if annual_kwh <= 1200:
            return self.capacity_500_1200
        if annual_kwh <= 2800:
            return self.capacity_1200_2800
        return self.capacity_gt2800

    def get_transition(self, annual_kwh: int) -> float:
        """Opłata przejściowa dla danego rocznego zużycia (kWh)."""
        if annual_kwh < 500:
            return self.transition_lt500
        if annual_kwh <= 1200:
            return self.transition_500_1200
        return self.transition_gt1200


@dataclass(frozen=True)
class ZoneScheduleEntry:
    """A contiguous time range belonging to a zone."""

    zone: Zone
    start_hour: int
    """Start hour (0-23), inclusive."""
    end_hour: int
    """End hour (1-24), exclusive. 24 means midnight next day."""
    weekdays: frozenset[int] | None = None
    """Days-of-week this entry applies to (0=Mon, 6=Sun). None means every day."""
    months: frozenset[int] | None = None
    """Months this entry applies to (1=Jan, 12=Dec). None means every month."""


@lru_cache(maxsize=10)
def polish_holidays(year: int) -> frozenset[date]:
    """Return Polish public holidays for the given year (cached per year).

    The first call imports the package's Polish module (holidays loads its
    countries lazily, through importlib) — a blocking call on the event loop.
    Setup makes it from the executor, so the sensors only hit the cache.
    """
    return frozenset(country_holidays("PL", years=[year]).keys())


@dataclass(frozen=True)
class TariffPeriod:
    """Prices and schedule valid for a specific date range."""

    valid_from: date
    valid_until: date
    """Inclusive."""

    zones: dict[Zone, ZonePricing]
    schedule: list[ZoneScheduleEntry]
    monthly: MonthlyFees
    has_weekday_schedule: bool = field(init=False, repr=False, compare=False)
    """True when any schedule entry has weekday constraints (e.g. G12w). Precomputed."""

    def __post_init__(self) -> None:
        """Precompute has_weekday_schedule once on construction."""
        object.__setattr__(
            self,
            "has_weekday_schedule",
            any(e.weekdays is not None for e in self.schedule),
        )

    def get_zone_at_hour(self, hour: int, day: date | None = None) -> Zone:
        """Return which zone is active at the given hour (0-23).

        day: when provided, weekday and month constraints are evaluated and
             Polish public holidays are automatically treated as non-workdays
             (Saturday).  When None, both constraints are ignored.
        """
        weekday: int | None = None
        month = day.month if day is not None else None
        if day is not None:
            weekday = day.weekday()
            if (
                weekday < 5
                and self.has_weekday_schedule
                and day in polish_holidays(day.year)
            ):
                weekday = 5  # treat public holiday as Saturday
        for entry in self.schedule:
            if entry.start_hour <= hour < entry.end_hour:
                if entry.weekdays is not None and weekday is not None and weekday not in entry.weekdays:
                    continue
                if entry.months is not None and month is not None and month not in entry.months:
                    continue
                return entry.zone
        return Zone.DAY

    def get_zone_change_hours(self) -> list[int]:
        """Return sorted list of hours when zone transitions happen.

        End hours count too: C11's capacity hours end at 22 in a schedule whose
        other entry covers the whole day from 0, so no entry starts there.
        """
        bounds = {entry.start_hour for entry in self.schedule} | {
            entry.end_hour for entry in self.schedule
        }
        return sorted(hour for hour in bounds if 0 < hour < 24)


@dataclass(frozen=True)
class TariffGroup:
    """A named tariff group (e.g. G12) with one or more time-bounded periods."""

    name: str
    periods: list[TariffPeriod]
    """Must be sorted by valid_from ascending, must not overlap."""
    contract_energy: bool = False
    """True when no URE-approved tariff prices this group's energy.

    Only the distribution side of such a group is regulated; the energy price
    comes from the customer's contract, so every `energy` in its table is a
    0.0 placeholder and the group is usable only through with_price_changes.
    """
    contract_power: bool = False
    """True when the fixed network fee is charged per kW of contracted power (groups C).

    Such an entry stores its contracted power instead of phases and yearly
    consumption: the capacity fee is charged per kWh, not as a monthly flat rate.
    """
    uniform_energy: bool = False
    """True when every zone has the same energy price (C11).

    Its zones only split the day for the capacity fee, so a contract has one
    energy price, entered once and applied to every zone.
    """

    @property
    def prices_prosumers_apart(self) -> bool:
        """True when some period charges a prosumer another monthly fee (see for_prosumer)."""
        return any(period.monthly.trade_prosumer is not None for period in self.periods)

    def get_period_for_date(self, d: date) -> TariffPeriod | None:
        """Return the period active on the given date, or None."""
        for period in self.periods:
            if period.valid_from <= d <= period.valid_until:
                return period
        return None

    def get_current_period(self) -> TariffPeriod | None:
        """Return the period active today, in Home Assistant's time zone.

        Not date.today(): Home Assistant never sets the process's time zone, so
        a Container or Core installation without TZ runs in UTC, and the first
        hours after Polish midnight would still belong to yesterday — on the day
        a period starts, its sensors would keep the old one until the next
        midnight.
        """
        return self.get_period_for_date(dt_util.now().date())

    @property
    def earliest_date(self) -> date:
        """Earliest date covered by any period."""
        return self.periods[0].valid_from

    @property
    def current_valid_from(self) -> date | None:
        """valid_from of the currently active period."""
        p = self.get_current_period()
        return p.valid_from if p else None

    @property
    def current_valid_until(self) -> date | None:
        """valid_until of the currently active period."""
        p = self.get_current_period()
        return p.valid_until if p else None


def invoice_price_to_energy(price: float) -> float:
    """Convert an energy price copied from an invoice into `ZonePricing.energy`.

    Invoices and offer price lists show the unit price "netto" with the excise
    already in it (0,5829 on an invoice is the 0,5779 tariff price + 0,005), while
    the table keeps energy without excise and total_brutto adds AKCYZA back.
    Rounded to 4 places, the precision prices are published with, so a typed
    0.35 becomes exactly 0.345 rather than 0.34499999999999997.
    """
    return round(price - AKCYZA, 4)


@dataclass(frozen=True)
class PriceChange:
    """From valid_from on, the energy is priced this way – until the next change.

    energy None means back to the URE tariff; otherwise the customer's contract
    prices per zone, excise-free as in ZonePricing (see invoice_price_to_energy),
    with the seller's monthly trade fee.
    """

    valid_from: date
    energy: dict[Zone, float] | None = None
    trade_fee: float = 0.0


def with_price_changes(group: TariffGroup, changes: list[PriceChange]) -> TariffGroup:
    """Return a copy of group priced by the customer's history of energy prices.

    A customer moves between the tariff and market offers over time: an offer
    is fixed for its term, then renewed with a new price list or replaced by
    the tariff.  Each change applies from its valid_from to the next one's, so
    a table period straddling a change is split there.  Inside a contract
    stretch every zone's energy is replaced and the monthly fees gain the trade
    fee; distribution stays as the table has it, since the operator bills it
    the same whatever the customer pays for energy.

    Before the first change the tariff applies.  A contract_energy group has no
    tariff price, so its days outside a contract stretch are dropped.
    changes must be sorted by valid_from with no two on the same day.
    """
    starts = [change.valid_from for change in changes]
    periods: list[TariffPeriod] = []
    for period in group.periods:
        # Cut the table period at every change that falls inside it.
        cuts = [d for d in starts if period.valid_from < d <= period.valid_until]
        bounds = [period.valid_from, *cuts, period.valid_until + timedelta(days=1)]
        for piece_from, next_from in zip(bounds, bounds[1:]):
            piece = replace(
                period, valid_from=piece_from, valid_until=next_from - timedelta(days=1)
            )
            in_force = [change for change in changes if change.valid_from <= piece_from]
            change = in_force[-1] if in_force else None
            if change is None or change.energy is None:
                if not group.contract_energy:
                    periods.append(piece)
                continue
            periods.append(
                replace(
                    piece,
                    zones={
                        zone: replace(pricing, energy=change.energy[zone])
                        for zone, pricing in piece.zones.items()
                    },
                    # An offer's trade fee stands in for the tariff's subscription,
                    # a prosumer's included.
                    monthly=replace(piece.monthly, trade=change.trade_fee, trade_prosumer=None),
                )
            )
    return replace(group, periods=periods, contract_energy=False)


def for_prosumer(group: TariffGroup) -> TariffGroup:
    """Return a copy of group with a prosumer's monthly seller fee wherever the tariff has one.

    Applied before with_price_changes, whose contract stretches then replace it
    with the offer's trade fee.
    """
    return replace(
        group,
        periods=[
            period
            if period.monthly.trade_prosumer is None
            else replace(
                period,
                monthly=replace(
                    period.monthly, trade=period.monthly.trade_prosumer, trade_prosumer=None
                ),
            )
            for period in group.periods
        ],
    )


def with_contract_power(group: TariffGroup, contract_power_kw: float) -> TariffGroup:
    """Return a copy of a contract_power group with its fixed network fee for this power.

    The fee is the per-kW rate times the contracted power; it is written into
    both network_fixed fields, so MonthlyFees.get_network_fixed gives it for
    any phases – the enea integration reads it that way, as for the G groups.
    """
    return replace(
        group,
        periods=[
            replace(
                period,
                monthly=replace(
                    period.monthly,
                    network_fixed_1phase=period.monthly.network_fixed_per_kw * contract_power_kw,
                    network_fixed_3phase=period.monthly.network_fixed_per_kw * contract_power_kw,
                ),
            )
            for period in group.periods
        ],
    )


# ---------------------------------------------------------------------------
# Opłata abonamentowa przechodzi od operatora do sprzedawcy (IV kwartał 2026)
#
# Rozporządzenie Ministra Energii z 3.09.2026 w sprawie sposobu kształtowania
# i kalkulacji taryf oraz sposobu rozliczeń w obrocie energią elektryczną
# (Dz.U. 2026 poz. 1182):
#   - od 1.10.2026 Enea Operator nie nalicza abonamentu – wyciąg z taryfy
#     1.10–31.12.2026, przypis „**” (pozostałe stawki bez zmian);
#   - abonament przechodzi do taryfy sprzedawcy: decyzja Prezesa URE
#     DRE.WRE.4211.40.2026.TG z 17.11.2026 (zmiana taryfy G Enea Sprzedaż sp. z o.o.,
#     pkt 5.2): 5,30 zł/mies. netto, prosument 7,94 – za układ pomiarowy,
#     niezależnie od okresu rozliczeniowego (pkt 3.3.13); ceny energii bez zmian.
#     Stosowana od 2.12.2026 (komunikat Enei, enea.pl/100-na-prad), która nie pobiera
#     abonamentu od klientów ofert z opłatą handlową.
# Przez październik i listopad abonamentu nie pobierał nikt.
# ---------------------------------------------------------------------------

_OPERATOR_SUBSCRIPTION_ENDS = date(2026, 10, 1)
_SELLER_SUBSCRIPTION_STARTS = date(2026, 12, 2)
_SELLER_SUBSCRIPTION_2026 = 5.30
_SELLER_SUBSCRIPTION_2026_PROSUMER = 7.94


def _without_operator_subscription(monthly: MonthlyFees) -> MonthlyFees:
    """The operator's monthly fees once it stopped charging the subscription."""
    return replace(
        monthly, subscription_1m=0.0, subscription_2m=0.0, subscription_6m=0.0, subscription_12m=0.0
    )


def _split_monthly(period: TariffPeriod, *changes: tuple[date, MonthlyFees]) -> list[TariffPeriod]:
    """Split a table period where its monthly fees change; prices and schedule stay.

    changes: (first day, fees from that day on), in date order, inside the period.
    """
    starts = [period.valid_from, *(day for day, _ in changes)]
    ends = [*(day - timedelta(days=1) for day, _ in changes), period.valid_until]
    fees = [period.monthly, *(monthly for _, monthly in changes)]
    return [
        replace(period, valid_from=start, valid_until=end, monthly=monthly)
        for start, end, monthly in zip(starts, ends, fees, strict=True)
    ]


def _operator_drops_subscription(period: TariffPeriod) -> list[TariffPeriod]:
    """Split a 2026 period of a group without a URE energy tariff (C11, contract-only G)."""
    return _split_monthly(
        period, (_OPERATOR_SUBSCRIPTION_ENDS, _without_operator_subscription(period.monthly))
    )


def _subscription_moves_to_seller(period: TariffPeriod) -> list[TariffPeriod]:
    """Split a 2026 period of a group the URE tariff of Enea Sprzedaż prices (G11, G12, G12w)."""
    without = _without_operator_subscription(period.monthly)
    return _split_monthly(
        period,
        (_OPERATOR_SUBSCRIPTION_ENDS, without),
        (
            _SELLER_SUBSCRIPTION_STARTS,
            replace(
                without,
                trade=_SELLER_SUBSCRIPTION_2026,
                trade_prosumer=_SELLER_SUBSCRIPTION_2026_PROSUMER,
            ),
        ),
    )


# ---------------------------------------------------------------------------
# 2027 – wspólne dla wszystkich grup
#
# Dystrybucja: taryfa Enea Operator na 2027 r. – decyzja Prezesa URE
#   DRE.WRE.4211.34.2026.TG z 17.12.2026 (Biuletyn Branżowy URE nr 223/2026;
#   pełna taryfa, skan):
#     pkt 7.1–7.5  stawki sieciowe (przy grupach niżej);
#     pkt 7.6      stawka jakościowa 0,0358 zł/kWh dla G na nN i C do 16 kW
#                  (35,24 zł/MWh z taryfy PSE na 2027 × współczynnik 1,01625);
#     pkt 7.7–7.8  OZE 6,40 zł/MWh, kogeneracyjna 3,41 zł/MWh;
#     pkt 7.9      mocowa: ryczałty G bez zmian, C od kWh kwartalnie.
#   Abonamentu operator nie pobiera (rozporządzenie taryfowe, patrz wyżej).
# Sprzedaż G11/G12/G12w: postępowanie w sprawie taryfy Enea Sprzedaż na 2027 r.
#   jest w toku, a do jego zakończenia stosuje się dotychczasową taryfę (komunikat
#   Prezesa URE z 17.12.2026) – ceny energii z 2026 r. i abonament 5,30 / 7,94.
#   Po zatwierdzeniu nowej taryfy okresy 2027 trzeba podzielić w dniu jej wejścia.
# ---------------------------------------------------------------------------

_QUALITY_2027 = 0.0358
_OZE_2027 = 0.0064
_COGENERATION_2027 = 0.00341


def _zone_2027(energy: float, variable_network: float, capacity: float = 0.0) -> ZonePricing:
    """Price of one zone in 2027: the levies are the same in every group."""
    return ZonePricing(
        energy=energy,
        variable_network=variable_network,
        quality=_QUALITY_2027,
        oze=_OZE_2027,
        cogeneration=_COGENERATION_2027,
        capacity=capacity,
    )


def _household_monthly_2027(
    network_fixed_1phase: float, network_fixed_3phase: float, *, seller_subscription: bool
) -> MonthlyFees:
    """Monthly fees of a G group in 2027: no operator subscription, the capacity flat rates of 2026.

    seller_subscription: the group is priced by the Enea Sprzedaż tariff, which
    charges its subscription; contract groups get the offer's trade fee instead.
    """
    return MonthlyFees(
        network_fixed_1phase=network_fixed_1phase,
        network_fixed_3phase=network_fixed_3phase,
        subscription_1m=0.0,
        subscription_2m=0.0,
        subscription_6m=0.0,
        subscription_12m=0.0,
        capacity_lt500=4.29,
        capacity_500_1200=10.31,
        capacity_1200_2800=17.18,
        capacity_gt2800=24.05,
        trade=_SELLER_SUBSCRIPTION_2026 if seller_subscription else 0.0,
        trade_prosumer=_SELLER_SUBSCRIPTION_2026_PROSUMER if seller_subscription else None,
    )


# ---------------------------------------------------------------------------
# G12 – taryfa dwustrefowa
#
# Godziny stref:
#   Noc:   00:00–06:00 i 13:00–15:00
#   Dzień: 06:00–13:00 i 15:00–22:00
#
# Źródła:
#   2027:
#     Dystrybucja: taryfa Enea Operator na 2027 (patrz „2027” wyżej), pkt 7.2:
#                  stały 11,16 / 16,03, zmienny 0,2723 / 0,0895
#     Sprzedaż:    dotychczasowa taryfa Enea Sprzedaż (nowa w toku)
#   2026:
#     Dystrybucja: Decyzja Prezesa URE z dnia 17.12.2025, ENEA Operator
#     Sprzedaż:    Taryfa Enea S.A. dla grup taryfowych G
#   2024 (od 1.07) i 2025: jak dla G12w poniżej – te same decyzje URE i ta sama
#         cena maksymalna; zasada strefa-po-strefie wprost w informacji
#         Enea S.A. z 1.10.2025.
# ---------------------------------------------------------------------------

_G12_SCHEDULE = [
    ZoneScheduleEntry(Zone.NIGHT, 0, 6),
    ZoneScheduleEntry(Zone.DAY, 6, 13),
    ZoneScheduleEntry(Zone.NIGHT, 13, 15),
    ZoneScheduleEntry(Zone.DAY, 15, 22),
    ZoneScheduleEntry(Zone.NIGHT, 22, 24),
]

_G12_MONTHLY_2024_H2 = MonthlyFees(
    network_fixed_1phase=9.34,
    network_fixed_3phase=14.18,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G12_MONTHLY_2025_H1 = MonthlyFees(
    network_fixed_1phase=9.34,
    network_fixed_3phase=14.18,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G12_MONTHLY_2025_H2 = MonthlyFees(
    network_fixed_1phase=9.34,
    network_fixed_3phase=14.18,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=2.86,
    capacity_500_1200=6.86,
    capacity_1200_2800=11.44,
    capacity_gt2800=16.01,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G12_MONTHLY_2026 = MonthlyFees(
    network_fixed_1phase=9.59,
    network_fixed_3phase=14.56,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=4.29,
    capacity_500_1200=10.31,
    capacity_1200_2800=17.18,
    capacity_gt2800=24.05,
    # Opłata przejściowa zniesiona od 1.01.2026
    transition_lt500=0.0,
    transition_500_1200=0.0,
    transition_gt1200=0.0,
)

TARIFF_G12 = TariffGroup(
    name="G12",
    periods=[
        # 1.07–31.12.2024: cena maksymalna w dzień (taryfowa 0,7506), opłata mocowa zawieszona,
        # opłata OZE zerowa, kogeneracyjna 6,18 zł/MWh
        TariffPeriod(
            valid_from=date(2024, 7, 1),
            valid_until=date(2024, 12, 31),
            monthly=_G12_MONTHLY_2024_H2,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2817,
                    quality=0.0314,
                    oze=0.0000,
                    cogeneration=0.00618,
                ),
                Zone.NIGHT: ZonePricing(
                    energy=0.4056,
                    variable_network=0.0927,
                    quality=0.0314,
                    oze=0.0000,
                    cogeneration=0.00618,
                ),
            },
            schedule=_G12_SCHEDULE,
        ),
        # 1.01–30.06.2025: cena maksymalna w dzień (taryfowa 0,7506), opłata mocowa zawieszona
        TariffPeriod(
            valid_from=date(2025, 1, 1),
            valid_until=date(2025, 6, 30),
            monthly=_G12_MONTHLY_2025_H1,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2779,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
                Zone.NIGHT: ZonePricing(
                    energy=0.4056,
                    variable_network=0.0913,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12_SCHEDULE,
        ),
        # 1.07–30.09.2025: powrót opłaty mocowej
        TariffPeriod(
            valid_from=date(2025, 7, 1),
            valid_until=date(2025, 9, 30),
            monthly=_G12_MONTHLY_2025_H2,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2779,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
                Zone.NIGHT: ZonePricing(
                    energy=0.4056,
                    variable_network=0.0913,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12_SCHEDULE,
        ),
        # 1.10–31.12.2025: niższa cena nocna (dzienna taryfowa 0,6815, nadal powyżej maksymalnej)
        TariffPeriod(
            valid_from=date(2025, 10, 1),
            valid_until=date(2025, 12, 31),
            monthly=_G12_MONTHLY_2025_H2,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2779,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
                Zone.NIGHT: ZonePricing(
                    energy=0.3840,
                    variable_network=0.0913,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12_SCHEDULE,
        ),
        # Styczeń 2026: stawka jakościowa 0.0331
        TariffPeriod(
            valid_from=date(2026, 1, 1),
            valid_until=date(2026, 1, 31),
            monthly=_G12_MONTHLY_2026,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5779,
                    variable_network=0.2779,
                    quality=0.0331,
                    oze=0.0073,
                    cogeneration=0.0030,
                ),
                Zone.NIGHT: ZonePricing(
                    energy=0.3369,
                    variable_network=0.0913,
                    quality=0.0331,
                    oze=0.0073,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12_SCHEDULE,
        ),
        # Luty–Grudzień 2026: stawka jakościowa 0.0332 (zmiana od 1.02.2026);
        # od 1.10 bez abonamentu operatora, od 2.12 abonament sprzedawcy
        *_subscription_moves_to_seller(
            TariffPeriod(
                valid_from=date(2026, 2, 1),
                valid_until=date(2026, 12, 31),
                monthly=_G12_MONTHLY_2026,
                zones={
                    Zone.DAY: ZonePricing(
                        energy=0.5779,
                        variable_network=0.2779,
                        quality=0.0332,
                        oze=0.0073,
                        cogeneration=0.0030,
                    ),
                    Zone.NIGHT: ZonePricing(
                        energy=0.3369,
                        variable_network=0.0913,
                        quality=0.0332,
                        oze=0.0073,
                        cogeneration=0.0030,
                    ),
                },
                schedule=_G12_SCHEDULE,
            )
        ),
        # 2027: nowa taryfa dystrybucyjna; energia i abonament z dotychczasowej taryfy sprzedaży
        TariffPeriod(
            valid_from=date(2027, 1, 1),
            valid_until=date(2027, 12, 31),
            monthly=_household_monthly_2027(11.16, 16.03, seller_subscription=True),
            zones={
                Zone.DAY: _zone_2027(energy=0.5779, variable_network=0.2723),
                Zone.NIGHT: _zone_2027(energy=0.3369, variable_network=0.0895),
            },
            schedule=_G12_SCHEDULE,
        ),
    ],
)

# ---------------------------------------------------------------------------
# G11 – taryfa jednostrefowa
#
# Jedna strefa całodobowa.
#
# Źródła:
#   2027:
#     Dystrybucja: taryfa Enea Operator na 2027 (patrz „2027” wyżej), pkt 7.2:
#                  stały 9,06 / 11,96, zmienny 0,2406
#     Sprzedaż:    dotychczasowa taryfa Enea Sprzedaż (nowa w toku)
#   2026:
#     Dystrybucja: Decyzja Prezesa URE z dnia 17.12.2025, ENEA Operator
#     Sprzedaż:    Taryfa Enea S.A. dla grup taryfowych G
#   2024 (od 1.07) i 2025: jak dla G12w poniżej – te same decyzje URE i ta sama
#         cena maksymalna; zasada strefa-po-strefie wprost w informacji
#         Enea S.A. z 1.10.2025.
# ---------------------------------------------------------------------------

_G11_SCHEDULE = [
    ZoneScheduleEntry(Zone.DAY, 0, 24),
]

_G11_MONTHLY_2024_H2 = MonthlyFees(
    network_fixed_1phase=7.25,
    network_fixed_3phase=10.14,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G11_MONTHLY_2025_H1 = MonthlyFees(
    network_fixed_1phase=7.25,
    network_fixed_3phase=10.14,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G11_MONTHLY_2025_H2 = MonthlyFees(
    network_fixed_1phase=7.25,
    network_fixed_3phase=10.14,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=2.86,
    capacity_500_1200=6.86,
    capacity_1200_2800=11.44,
    capacity_gt2800=16.01,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G11_MONTHLY_2026 = MonthlyFees(
    network_fixed_1phase=7.45,
    network_fixed_3phase=10.41,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=4.29,
    capacity_500_1200=10.31,
    capacity_1200_2800=17.18,
    capacity_gt2800=24.05,
    transition_lt500=0.0,
    transition_500_1200=0.0,
    transition_gt1200=0.0,
)

TARIFF_G11 = TariffGroup(
    name="G11",
    periods=[
        # 1.07–31.12.2024: cena maksymalna (taryfowa 0,6265), opłata mocowa zawieszona,
        # opłata OZE zerowa, kogeneracyjna 6,18 zł/MWh
        TariffPeriod(
            valid_from=date(2024, 7, 1),
            valid_until=date(2024, 12, 31),
            monthly=_G11_MONTHLY_2024_H2,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2486,
                    quality=0.0314,
                    oze=0.0000,
                    cogeneration=0.00618,
                ),
            },
            schedule=_G11_SCHEDULE,
        ),
        # 1.01–30.06.2025: cena maksymalna (taryfowa 0,6265), opłata mocowa zawieszona
        TariffPeriod(
            valid_from=date(2025, 1, 1),
            valid_until=date(2025, 6, 30),
            monthly=_G11_MONTHLY_2025_H1,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2456,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G11_SCHEDULE,
        ),
        # 1.07–30.09.2025: powrót opłaty mocowej (taryfowa 0,6265, powyżej maksymalnej)
        TariffPeriod(
            valid_from=date(2025, 7, 1),
            valid_until=date(2025, 9, 30),
            monthly=_G11_MONTHLY_2025_H2,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2456,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G11_SCHEDULE,
        ),
        # 1.10–31.12.2025: niższa cena taryfowa 0,5760 (decyzja URE z 30.09.2025),
        # nadal powyżej maksymalnej, więc cena efektywna bez zmian
        TariffPeriod(
            valid_from=date(2025, 10, 1),
            valid_until=date(2025, 12, 31),
            monthly=_G11_MONTHLY_2025_H2,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2456,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G11_SCHEDULE,
        ),
        # Styczeń 2026: stawka jakościowa 0.0331
        TariffPeriod(
            valid_from=date(2026, 1, 1),
            valid_until=date(2026, 1, 31),
            monthly=_G11_MONTHLY_2026,
            zones={
                Zone.DAY: ZonePricing(
                    energy=0.4980,
                    variable_network=0.2456,
                    quality=0.0331,
                    oze=0.0073,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G11_SCHEDULE,
        ),
        # Luty–Grudzień 2026: stawka jakościowa 0.0332;
        # od 1.10 bez abonamentu operatora, od 2.12 abonament sprzedawcy
        *_subscription_moves_to_seller(
            TariffPeriod(
                valid_from=date(2026, 2, 1),
                valid_until=date(2026, 12, 31),
                monthly=_G11_MONTHLY_2026,
                zones={
                    Zone.DAY: ZonePricing(
                        energy=0.4980,
                        variable_network=0.2456,
                        quality=0.0332,
                        oze=0.0073,
                        cogeneration=0.0030,
                    ),
                },
                schedule=_G11_SCHEDULE,
            )
        ),
        # 2027: nowa taryfa dystrybucyjna; energia i abonament z dotychczasowej taryfy sprzedaży
        TariffPeriod(
            valid_from=date(2027, 1, 1),
            valid_until=date(2027, 12, 31),
            monthly=_household_monthly_2027(9.06, 11.96, seller_subscription=True),
            zones={
                Zone.DAY: _zone_2027(energy=0.4980, variable_network=0.2406),
            },
            schedule=_G11_SCHEDULE,
        ),
    ],
)


# ---------------------------------------------------------------------------
# G12w – taryfa dwustrefowa weekendowa
#
# Godziny stref:
#   Szczyt (Peak):        Pon–Pt 06:00–21:00
#   Poza szczytem:        Pon–Pt 21:00–06:00 oraz cała sobota, niedziela
#                         i inne dni ustawowo wolne od pracy
#
# Źródła:
#   2027:
#     Dystrybucja: taryfa Enea Operator na 2027 (patrz „2027” wyżej), pkt 7.2:
#                  stały 18,28 / 27,48, zmienny 0,2647 / 0,0797
#     Sprzedaż:    dotychczasowa taryfa Enea Sprzedaż (nowa w toku)
#   2026:
#     Dystrybucja: Decyzja Prezesa URE z dnia 17.12.2025, ENEA Operator
#     Sprzedaż:    Taryfa Enea S.A. dla grup taryfowych G
#   2025:
#     Dystrybucja: Decyzja Prezesa URE nr DRE.WRE.4211.46.9.2024.MKa4
#                  z dnia 16.12.2024, ENEA Operator
#     Sprzedaż:    Taryfa Enea S.A. dla grup taryfowych G – ceny taryfowe
#                  0,8404 / 0,4171 zł/kWh (decyzja DRE.WRE.4211.31.11.2024.JTr
#                  z 28.06.2024), od 1.10.2025 0,7676 / 0,3940 zł/kWh (decyzja
#                  DRE.WRE.4211.38.12.2025.MKa4/AKr3 z 30.09.2025).
#                  Cena maksymalna 0,500 zł/kWh netto (bez akcyzy) za okres
#                  1.07.2024–31.12.2025 – Taryfa Enea S.A., pkt 5.2 w brzmieniu
#                  z 30.09.2025.
#     Opłata mocowa zawieszona 1.01–30.06.2025.
#   2024 (od 1.07):
#     Dystrybucja: Wyciąg z taryfy ENEA Operator obowiązującej od 1.07.2024 –
#                  stawki sieciowe 0,2736 / 0,0825, jakościowa 0,0314,
#                  opłata OZE 0,00 zł/MWh, kogeneracyjna 6,18 zł/MWh.
#     Sprzedaż:    ceny taryfowe 0,8404 / 0,4171 zł/kWh (ta sama zmiana taryfy
#                  z 28.06.2024 obowiązywała do 31.12.2025).
#     Opłata mocowa 0,00 zł/miesiąc 1.07–31.12.2024 – art. 28 ustawy z dnia
#     23.05.2024 o bonie energetycznym, przypis w wyciągu z taryfy.
#
#   Tabela nie obejmuje okresów sprzed 1.07.2024: wcześniejsze mrożenia były
#   oparte na rocznych limitach zużycia zależnych od uprawnień odbiorcy, czego
#   ZonePricing (jedna cena na strefę w okresie) nie wyraża. Szczegóły
#   w docs/decyzje-ure/README.md.
#
#   Cena maksymalna w taryfach dwustrefowych (informacje Enei z 1.01.2025
#   i 1.10.2025) działa dwustopniowo, w skali miesiąca:
#     1. jeżeli średnia cena taryfowa ważona zużyciem we wszystkich strefach
#        jest niższa od 0,500 – obowiązują ceny taryfowe w każdej strefie;
#     2. w przeciwnym razie w każdej strefie obowiązuje niższa z dwóch:
#        cena taryfowa albo 0,500.
#   Tabela nie zna miesięcznego zużycia, więc koduje wyłącznie stopień 2:
#   cenę efektywną, nie cenę z cennika Enea S.A. Jest dokładna dla odbiorcy,
#   u którego udział strefy droższej w miesiącu wynosi co najmniej:
#     G12w  19,6 % (do 30.09.2025), 28,4 % (od 1.10.2025),
#     G12   27,4 % (do 30.09.2025), 39,0 % (od 1.10.2025).
#   Poniżej tych progów rzeczywista cena w strefie droższej to cena taryfowa
#   (podana obok), a tabela zaniża koszt. G11 ma jedną strefę, więc próg
#   nie występuje.
#
#   Oba stopnie są wprost zapisane w dodatkowej informacji Enea S.A. z dnia
#   1.10.2025 o cenach brutto, w jednym punkcie obejmującym G12 i G12w razem –
#   nie jest to analogia z jednej grupy na drugą. Stopień 2 oraz zawieszenie
#   opłaty mocowej potwierdzone dodatkowo fakturami Enei dla G12w za 2025 r.
# ---------------------------------------------------------------------------

_WORKDAYS = frozenset({0, 1, 2, 3, 4})   # Pon–Pt
_WEEKEND = frozenset({5, 6})              # Sob–Nd

_G12W_SCHEDULE = [
    ZoneScheduleEntry(Zone.PEAK,     6, 21, _WORKDAYS),
    ZoneScheduleEntry(Zone.OFF_PEAK, 0,  6, _WORKDAYS),
    ZoneScheduleEntry(Zone.OFF_PEAK, 21, 24, _WORKDAYS),
    ZoneScheduleEntry(Zone.OFF_PEAK, 0, 24, _WEEKEND),
]

_G12W_MONTHLY_2024_H2 = MonthlyFees(
    network_fixed_1phase=16.41,
    network_fixed_3phase=24.54,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G12W_MONTHLY_2025_H1 = MonthlyFees(
    network_fixed_1phase=16.41,
    network_fixed_3phase=24.54,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G12W_MONTHLY_2025_H2 = MonthlyFees(
    network_fixed_1phase=16.41,
    network_fixed_3phase=24.54,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=2.86,
    capacity_500_1200=6.86,
    capacity_1200_2800=11.44,
    capacity_gt2800=16.01,
    transition_lt500=0.02,
    transition_500_1200=0.10,
    transition_gt1200=0.33,
)

_G12W_MONTHLY_2026 = MonthlyFees(
    network_fixed_1phase=16.85,
    network_fixed_3phase=26.23,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=4.29,
    capacity_500_1200=10.31,
    capacity_1200_2800=17.18,
    capacity_gt2800=24.05,
    transition_lt500=0.0,
    transition_500_1200=0.0,
    transition_gt1200=0.0,
)

TARIFF_G12W = TariffGroup(
    name="G12w",
    periods=[
        # 1.07–31.12.2024: cena maksymalna w szczycie (taryfowa 0,8404), opłata mocowa zawieszona,
        # opłata OZE zerowa, kogeneracyjna 6,18 zł/MWh
        TariffPeriod(
            valid_from=date(2024, 7, 1),
            valid_until=date(2024, 12, 31),
            monthly=_G12W_MONTHLY_2024_H2,
            zones={
                Zone.PEAK: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2736,
                    quality=0.0314,
                    oze=0.0000,
                    cogeneration=0.00618,
                ),
                Zone.OFF_PEAK: ZonePricing(
                    energy=0.4171,
                    variable_network=0.0825,
                    quality=0.0314,
                    oze=0.0000,
                    cogeneration=0.00618,
                ),
            },
            schedule=_G12W_SCHEDULE,
        ),
        # 1.01–30.06.2025: cena maksymalna w szczycie, opłata mocowa zawieszona
        TariffPeriod(
            valid_from=date(2025, 1, 1),
            valid_until=date(2025, 6, 30),
            monthly=_G12W_MONTHLY_2025_H1,
            zones={
                Zone.PEAK: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2702,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
                Zone.OFF_PEAK: ZonePricing(
                    energy=0.4171,
                    variable_network=0.0813,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12W_SCHEDULE,
        ),
        # 1.07–30.09.2025: powrót opłaty mocowej
        TariffPeriod(
            valid_from=date(2025, 7, 1),
            valid_until=date(2025, 9, 30),
            monthly=_G12W_MONTHLY_2025_H2,
            zones={
                Zone.PEAK: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2702,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
                Zone.OFF_PEAK: ZonePricing(
                    energy=0.4171,
                    variable_network=0.0813,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12W_SCHEDULE,
        ),
        # 1.10–31.12.2025: niższa cena pozaszczytowa (decyzja URE z 30.09.2025)
        TariffPeriod(
            valid_from=date(2025, 10, 1),
            valid_until=date(2025, 12, 31),
            monthly=_G12W_MONTHLY_2025_H2,
            zones={
                Zone.PEAK: ZonePricing(
                    energy=0.5000,
                    variable_network=0.2702,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
                Zone.OFF_PEAK: ZonePricing(
                    energy=0.3940,
                    variable_network=0.0813,
                    quality=0.0321,
                    oze=0.0035,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12W_SCHEDULE,
        ),
        # Styczeń 2026: stawka jakościowa 0.0331
        TariffPeriod(
            valid_from=date(2026, 1, 1),
            valid_until=date(2026, 1, 31),
            monthly=_G12W_MONTHLY_2026,
            zones={
                Zone.PEAK: ZonePricing(
                    energy=0.6518,
                    variable_network=0.2702,
                    quality=0.0331,
                    oze=0.0073,
                    cogeneration=0.0030,
                ),
                Zone.OFF_PEAK: ZonePricing(
                    energy=0.3465,
                    variable_network=0.0813,
                    quality=0.0331,
                    oze=0.0073,
                    cogeneration=0.0030,
                ),
            },
            schedule=_G12W_SCHEDULE,
        ),
        # Luty–Grudzień 2026: stawka jakościowa 0.0332;
        # od 1.10 bez abonamentu operatora, od 2.12 abonament sprzedawcy
        *_subscription_moves_to_seller(
            TariffPeriod(
                valid_from=date(2026, 2, 1),
                valid_until=date(2026, 12, 31),
                monthly=_G12W_MONTHLY_2026,
                zones={
                    Zone.PEAK: ZonePricing(
                        energy=0.6518,
                        variable_network=0.2702,
                        quality=0.0332,
                        oze=0.0073,
                        cogeneration=0.0030,
                    ),
                    Zone.OFF_PEAK: ZonePricing(
                        energy=0.3465,
                        variable_network=0.0813,
                        quality=0.0332,
                        oze=0.0073,
                        cogeneration=0.0030,
                    ),
                },
                schedule=_G12W_SCHEDULE,
            )
        ),
        # 2027: nowa taryfa dystrybucyjna; energia i abonament z dotychczasowej taryfy sprzedaży
        TariffPeriod(
            valid_from=date(2027, 1, 1),
            valid_until=date(2027, 12, 31),
            monthly=_household_monthly_2027(18.28, 27.48, seller_subscription=True),
            zones={
                Zone.PEAK: _zone_2027(energy=0.6518, variable_network=0.2647),
                Zone.OFF_PEAK: _zone_2027(energy=0.3465, variable_network=0.0797),
            },
            schedule=_G12W_SCHEDULE,
        ),
    ],
)


# ---------------------------------------------------------------------------
# G12sezON i G13active – grupy z miesięcznym harmonogramem stref (od 2026)
#
# Obie istnieją tylko w taryfie dystrybucyjnej Enea Operator (decyzja Prezesa URE
# DRE.WRE.4211.52.11.2025.TG z 17.12.2025, wyciąg pkt 2.2.10–2.2.11 i 7.5–7.6).
# Taryfa sprzedaży Enea S.A. zatwierdzana przez URE ich nie obejmuje – cenę energii
# podają wyłącznie oferty rynkowe (np. EKO Oferta, EneoPewność), różne dla każdej
# oferty i stałe przez 36 miesięcy od podpisania umowy.  Dlatego contract_energy:
# energy w tabeli to 0.0, a cenę wpisuje użytkownik z faktury.
#
# Strefy wyznacza Operator, więc obowiązują każdego klienta danej grupy na jego
# sieci, niezależnie od oferty i sprzedawcy.  Stawki stałe, abonament, jakościowa,
# OZE, kogeneracyjna i mocowa – jak dla G12 w 2026 (wyciąg pkt 7.3, 7.7–7.10).
#
# 2027 (taryfa Enea Operator, decyzja DRE.WRE.4211.34.2026.TG): stałe jak G12
# (11,16 / 16,03), zmienne w pkt 7.4–7.5.  Strefy w pkt 2.2.1.1 i 2.2.1.10 – w obu
# grupach soboty, niedziele i dni ustawowo wolne zalicza się w całości do strefy
# zalecanego poboru, „o ile urządzenia pomiarowo-rozliczeniowe na to pozwalają”;
# tabela zakłada, że pozwalają (licznik zdalnego odczytu).  G12sezON zachowuje
# godziny z 2026, a G13active przechodzi z harmonogramu miesięcznego na kwartalny,
# taki sam jak strefy stawki jakościowej dla dużych odbiorców (pkt 2.2.2).
# ---------------------------------------------------------------------------

def _monthly_schedule(
    table: list[tuple[frozenset[int], list[tuple[Zone, int, int]]]],
    weekdays: frozenset[int] | None = None,
) -> list[ZoneScheduleEntry]:
    """Flatten a per-month zone table into schedule entries.

    Ranges are (zone, start, end) on a 0–24 clock; a range through midnight is
    written as two, e.g. 22–6 as (zone, 22, 24) and (zone, 0, 6).  weekdays
    limits every entry to those days (None – every day).
    """
    return [
        ZoneScheduleEntry(zone, start, end, weekdays=weekdays, months=months)
        for months, ranges in table
        for zone, start, end in ranges
    ]


_USE, _REST, _LIMIT = Zone.RECOMMENDED_USE, Zone.REMAINING, Zone.RECOMMENDED_LIMIT

_FREE_DAYS_RECOMMENDED_USE = ZoneScheduleEntry(_USE, 0, 24, weekdays=_WEEKEND)
"""Od 2027: weekendy i dni ustawowo wolne w całości w strefie zalecanego poboru.

Na końcu harmonogramu, po wpisach ograniczonych do dni roboczych – wywołanie
bez dnia trafia wtedy w godziny dnia roboczego, nie w całą dobę poboru."""

_G12SEZON_ZONES = [
    # Kwiecień–wrzesień: zalecany pobór 4–6 i 9–17
    (frozenset(range(4, 10)), [
        (_REST, 0, 4), (_USE, 4, 6), (_REST, 6, 9), (_USE, 9, 17), (_REST, 17, 24),
    ]),
    # Październik–marzec: zalecany pobór 22–6 i 11–13
    (frozenset({10, 11, 12, 1, 2, 3}), [
        (_USE, 0, 6), (_REST, 6, 11), (_USE, 11, 13), (_REST, 13, 22), (_USE, 22, 24),
    ]),
]

_G12SEZON_SCHEDULE = _monthly_schedule(_G12SEZON_ZONES)

_G12SEZON_SCHEDULE_2027 = [
    *_monthly_schedule(_G12SEZON_ZONES, weekdays=_WORKDAYS),
    _FREE_DAYS_RECOMMENDED_USE,
]

_G13ACTIVE_SCHEDULE = _monthly_schedule([
    (frozenset({1}), [
        (_USE, 0, 6), (_REST, 6, 7), (_LIMIT, 7, 10), (_REST, 10, 15),
        (_LIMIT, 15, 20), (_REST, 20, 23), (_USE, 23, 24),
    ]),
    (frozenset({2}), [
        (_USE, 0, 6), (_REST, 6, 7), (_LIMIT, 7, 9), (_REST, 9, 16),
        (_LIMIT, 16, 21), (_REST, 21, 23), (_USE, 23, 24),
    ]),
    (frozenset({3}), [
        (_REST, 0, 6), (_LIMIT, 6, 9), (_REST, 9, 10), (_USE, 10, 16),
        (_LIMIT, 16, 23), (_REST, 23, 24),
    ]),
    (frozenset({4}), [
        (_REST, 0, 6), (_LIMIT, 6, 9), (_REST, 9, 10), (_USE, 10, 16),
        (_REST, 16, 18), (_LIMIT, 18, 23), (_REST, 23, 24),
    ]),
    (frozenset({5, 6, 7, 8}), [
        (_REST, 0, 6), (_LIMIT, 6, 9), (_USE, 9, 17), (_REST, 17, 18),
        (_LIMIT, 18, 23), (_REST, 23, 24),
    ]),
    (frozenset({9}), [
        (_REST, 0, 6), (_LIMIT, 6, 9), (_REST, 9, 10), (_USE, 10, 16),
        (_REST, 16, 17), (_LIMIT, 17, 23), (_REST, 23, 24),
    ]),
    # Październik: pozostałe godziny 23–7, nie 23–6 jak w marcu i kwietniu
    (frozenset({10}), [
        (_REST, 0, 7), (_LIMIT, 7, 9), (_REST, 9, 10), (_USE, 10, 16),
        (_LIMIT, 16, 23), (_REST, 23, 24),
    ]),
    (frozenset({11}), [
        (_USE, 0, 6), (_REST, 6, 7), (_LIMIT, 7, 9), (_REST, 9, 14),
        (_LIMIT, 14, 21), (_REST, 21, 23), (_USE, 23, 24),
    ]),
    (frozenset({12}), [
        (_USE, 0, 6), (_REST, 6, 7), (_LIMIT, 7, 10), (_REST, 10, 13),
        (_LIMIT, 13, 20), (_REST, 20, 23), (_USE, 23, 24),
    ]),
])

_G13ACTIVE_SCHEDULE_2027 = [
    *_monthly_schedule(
        [
            # I i IV kwartał: zalecany pobór 22–6, ograniczenie 6–10 i 15–22
            (frozenset({1, 2, 3, 10, 11, 12}), [
                (_USE, 0, 6), (_LIMIT, 6, 10), (_REST, 10, 15), (_LIMIT, 15, 22), (_USE, 22, 24),
            ]),
            # II i III kwartał: zalecany pobór 9–17, ograniczenie 6–9 i 17–22
            (frozenset(range(4, 10)), [
                (_REST, 0, 6), (_LIMIT, 6, 9), (_USE, 9, 17), (_LIMIT, 17, 22), (_REST, 22, 24),
            ]),
        ],
        weekdays=_WORKDAYS,
    ),
    _FREE_DAYS_RECOMMENDED_USE,
]

_SEZON_ACTIVE_MONTHLY_2026 = MonthlyFees(
    network_fixed_1phase=9.59,
    network_fixed_3phase=14.56,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    capacity_lt500=4.29,
    capacity_500_1200=10.31,
    capacity_1200_2800=17.18,
    capacity_gt2800=24.05,
)


def _contract_zones_2026(variable_network: dict[Zone, float], quality: float) -> dict[Zone, ZonePricing]:
    """Zone prices of a contract_energy group in 2026: distribution only, energy left at 0.0."""
    return {
        zone: ZonePricing(
            energy=0.0,
            variable_network=network,
            quality=quality,
            oze=0.0073,
            cogeneration=0.0030,
        )
        for zone, network in variable_network.items()
    }


def _contract_group(
    name: str,
    network_2026: dict[Zone, float],
    schedule_2026: list[ZoneScheduleEntry],
    network_2027: dict[Zone, float],
    schedule_2027: list[ZoneScheduleEntry],
) -> TariffGroup:
    """A contract_energy group from 2026 on.

    2026 is split where the quality rate and the subscription change; energy
    is a 0.0 placeholder throughout.
    """
    return TariffGroup(
        name=name,
        contract_energy=True,
        periods=[
            # Styczeń 2026: stawka jakościowa 0.0331
            TariffPeriod(
                valid_from=date(2026, 1, 1),
                valid_until=date(2026, 1, 31),
                monthly=_SEZON_ACTIVE_MONTHLY_2026,
                zones=_contract_zones_2026(network_2026, 0.0331),
                schedule=schedule_2026,
            ),
            # Luty–Grudzień 2026: stawka jakościowa 0.0332; od 1.10 bez abonamentu operatora
            *_operator_drops_subscription(
                TariffPeriod(
                    valid_from=date(2026, 2, 1),
                    valid_until=date(2026, 12, 31),
                    monthly=_SEZON_ACTIVE_MONTHLY_2026,
                    zones=_contract_zones_2026(network_2026, 0.0332),
                    schedule=schedule_2026,
                )
            ),
            # 2027: nowa taryfa dystrybucyjna i strefy z weekendami w zalecanym poborze
            TariffPeriod(
                valid_from=date(2027, 1, 1),
                valid_until=date(2027, 12, 31),
                monthly=_household_monthly_2027(11.16, 16.03, seller_subscription=False),
                zones={
                    zone: _zone_2027(energy=0.0, variable_network=network)
                    for zone, network in network_2027.items()
                },
                schedule=schedule_2027,
            ),
        ],
    )


TARIFF_G12SEZON = _contract_group(
    "G12sezON",
    {_USE: 0.0913, _REST: 0.2779},
    _G12SEZON_SCHEDULE,
    {_USE: 0.0895, _REST: 0.3570},
    _G12SEZON_SCHEDULE_2027,
)

TARIFF_G13ACTIVE = _contract_group(
    "G13active",
    {_USE: 0.0730, _REST: 0.2456, _LIMIT: 0.3032},
    _G13ACTIVE_SCHEDULE,
    {_USE: 0.0730, _REST: 0.2406, _LIMIT: 0.4567},
    _G13ACTIVE_SCHEDULE_2027,
)


# ---------------------------------------------------------------------------
# C11 – grupa całodobowa dla firm (nN, moc umowna do 40 kW), od 1.02.2026
#
# Energia jest jedna przez całą dobę; dwie strefy rozdzielają tylko opłatę mocową,
# którą odbiorca inny niż gospodarstwo domowe płaci od kWh pobranej w wybranych
# godzinach doby (art. 89a ust. 1 pkt 2 ustawy o rynku mocy), a nie ryczałtem.
#
# Źródła:
#   Sprzedaż:    „Taryfa dla energii elektrycznej dla Klientów z grup taryfowych
#                A, B, C, R” Enea S.A. od 1.02.2026 (uchwała Zarządu nr 367/2025
#                z 22.12.2025 – NIE zatwierdzana przez URE), pkt 5.1:
#                C11 0,8930 zł/kWh z akcyzą, obsługa handlowa 35,00 zł/mies.
#                Wersja na styczeń 2026 nieznana, stąd początek tabeli 1.02.2026.
#                Od 1.12.2026 taryfa Enea Sprzedaż sp. z o.o. (uchwała Zarządu
#                nr 50/2026 z 5.11.2026), pkt 5.1: C11 1,0590 zł/kWh z akcyzą,
#                obsługa handlowa 40,00 zł/mies.; obowiązuje też w 2027.
#   Dystrybucja: pełna taryfa Enea Operator 2026 (załącznik do decyzji
#                DRE.WRE.4211.52.11.2025.TG, skan): pkt 7.1 – stały 7,41 zł/kW/mies.,
#                zmienny 0,2304 zł/kWh; pkt 7.3 – abonament jak G; jakościowa od
#                1.02.2026 0,0332; OZE i kogeneracyjna jak G.  Od 1.10.2026 bez
#                abonamentu (patrz wyżej); obsługa handlowa sprzedawcy zostaje.
#                2027: taryfa Enea Operator (patrz „2027” wyżej), pkt 7.1 – stały
#                7,58 zł/kW/mies., zmienny 0,2302 zł/kWh; jakościowa 0,0358 do 16 kW.
#   Opłata mocowa: Informacja Prezesa URE nr 58/2025 – 0,2194 zł/kWh w 2026;
#                nr 57/2025 – godziny 7:00–22:00 w dni robocze (Pn–Pt bez dni
#                ustawowo wolnych).  AK = 1 dla nN do 16 kW; powyżej 16 kW
#                współczynnik zależy od profilu poboru – tego tabela nie zna.
#                2027 (nr 51/2026, taryfa Enea Operator pkt 7.9): stawki kwartalne
#                0,1925 / 0,2141 / 0,1984 / 0,1950, te same godziny (nr 50/2026).
#   Nie modelujemy też stref stawki jakościowej, które od 2027 dotyczą C powyżej
#   16 kW (taryfa Enea Operator pkt 2.2.2) – tabela ma jednostrefową.
# ---------------------------------------------------------------------------

_C11_SCHEDULE = [
    ZoneScheduleEntry(Zone.CAPACITY_HOURS, 7, 22, weekdays=frozenset(range(5))),
    ZoneScheduleEntry(Zone.REMAINING, 0, 24),
]

_C11_MONTHLY_2026 = MonthlyFees(
    network_fixed_1phase=0.0,
    network_fixed_3phase=0.0,
    network_fixed_per_kw=7.41,
    subscription_1m=3.84,
    subscription_2m=1.92,
    subscription_6m=0.64,
    subscription_12m=0.32,
    # Mocowa od kWh (ZonePricing.capacity), nie ryczałt.
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    trade=35.00,
)


_C11_ENERGY_FROM_DECEMBER_2026 = 1.0540  # 1,0590 z akcyzą
_C11_TRADE_FROM_DECEMBER_2026 = 40.00

_C11_MONTHLY_2027 = MonthlyFees(
    network_fixed_1phase=0.0,
    network_fixed_3phase=0.0,
    network_fixed_per_kw=7.58,
    subscription_1m=0.0,
    subscription_2m=0.0,
    subscription_6m=0.0,
    subscription_12m=0.0,
    capacity_lt500=0.0,
    capacity_500_1200=0.0,
    capacity_1200_2800=0.0,
    capacity_gt2800=0.0,
    trade=_C11_TRADE_FROM_DECEMBER_2026,
)


def _c11_zone(capacity: float, energy: float = 0.8880) -> ZonePricing:
    """C11 price of one zone in 2026; the zones differ only by the capacity fee.

    energy: 0,8930 z akcyzą do 30.11.2026.
    """
    return ZonePricing(
        energy=energy,
        variable_network=0.2304,
        quality=0.0332,
        oze=0.0073,
        cogeneration=0.0030,
        capacity=capacity,
    )


def _c11_quarter_2027(valid_from: date, valid_until: date, capacity: float) -> TariffPeriod:
    """C11 in one quarter of 2027: the capacity fee per kWh changes every quarter."""
    return TariffPeriod(
        valid_from=valid_from,
        valid_until=valid_until,
        monthly=_C11_MONTHLY_2027,
        zones={
            Zone.CAPACITY_HOURS: _zone_2027(
                _C11_ENERGY_FROM_DECEMBER_2026, variable_network=0.2302, capacity=capacity
            ),
            Zone.REMAINING: _zone_2027(_C11_ENERGY_FROM_DECEMBER_2026, variable_network=0.2302),
        },
        schedule=_C11_SCHEDULE,
    )


TARIFF_C11 = TariffGroup(
    name="C11",
    contract_power=True,
    uniform_energy=True,
    periods=[
        *_operator_drops_subscription(
            TariffPeriod(
                valid_from=date(2026, 2, 1),
                valid_until=date(2026, 11, 30),
                monthly=_C11_MONTHLY_2026,
                zones={
                    Zone.CAPACITY_HOURS: _c11_zone(0.2194),
                    Zone.REMAINING: _c11_zone(0.0),
                },
                schedule=_C11_SCHEDULE,
            )
        ),
        # Grudzień 2026: nowa taryfa Enea Sprzedaż – droższa energia i obsługa handlowa
        TariffPeriod(
            valid_from=date(2026, 12, 1),
            valid_until=date(2026, 12, 31),
            monthly=replace(
                _without_operator_subscription(_C11_MONTHLY_2026),
                trade=_C11_TRADE_FROM_DECEMBER_2026,
            ),
            zones={
                Zone.CAPACITY_HOURS: _c11_zone(0.2194, energy=_C11_ENERGY_FROM_DECEMBER_2026),
                Zone.REMAINING: _c11_zone(0.0, energy=_C11_ENERGY_FROM_DECEMBER_2026),
            },
            schedule=_C11_SCHEDULE,
        ),
        _c11_quarter_2027(date(2027, 1, 1), date(2027, 3, 31), 0.1925),
        _c11_quarter_2027(date(2027, 4, 1), date(2027, 6, 30), 0.2141),
        _c11_quarter_2027(date(2027, 7, 1), date(2027, 9, 30), 0.1984),
        _c11_quarter_2027(date(2027, 10, 1), date(2027, 12, 31), 0.1950),
    ],
)


TARIFFS: dict[str, TariffGroup] = {
    "G11": TARIFF_G11,
    "G12": TARIFF_G12,
    "G12w": TARIFF_G12W,
    "G12sezON": TARIFF_G12SEZON,
    "G13active": TARIFF_G13ACTIVE,
    "C11": TARIFF_C11,
}
