---
name: ceny-z-umowy
description: Ceny z umowy (oferta rynkowa) w enea_prices — historia price_changes we wpisie, cena z faktury z akcyzą, with_price_changes, grupy contract_energy (G12sezON, G13active), menu change_prices w rekonfiguracji. Użyj przy każdej zmianie config_flow.py w części cen, build_tariff albo with_price_changes.
---

# Ceny z umowy

Klient przechodzi w czasie między taryfą a ofertami: oferta jest stała przez swój okres
(np. 36 mies.), potem wg OWU Enea Sprzedaż § 7 sprzedawca może przysłać „Nową Ofertę” z nowym
cennikiem (brak sprzeciwu = nowe ceny), a bez niej / po rezygnacji wraca „Taryfa Sprzedawcy”.
Dlatego `entry.data["price_changes"]` to **historia**: lista posortowana po `valid_from`, każda
zmiana obowiązuje do następnej, przed pierwszą — taryfa. Brak klucza = sama taryfa.
- ceny z umowy: `{"valid_from": ISO, "energy": {strefa: cena}, "trade_fee": zł/mies.}`
- powrót do taryfy: `{"valid_from": ISO}`

Ceny są zapisane **tak, jak na fakturze — z akcyzą** („Cena jedn. netto” w sekcji
„Rozliczenie – sprzedaż energii”: 0,5829 = 0,5779 + 0,005). `build_tariff` w `__init__.py` zamienia
je na `PriceChange` (`invoice_price_to_energy`: −`AKCYZA`, round 4) i woła `with_price_changes`,
który tnie okresy tabeli na granicach zmian i w odcinkach z umową podmienia `energy` każdej strefy
oraz `monthly.trade`. Dystrybucja zostaje z tabeli. `runtime_data.tariff` to już grupa po nałożeniu
cen — `enea` (duck typing) widzi ceny z umowy bez zmian.

Rekonfiguracja **dopisuje** zmianę od daty (menu `change_prices`: bez zmian / nowe ceny od… /
powrót do taryfy od… / usuń wszystko); data nie może być wcześniejsza niż ostatnia zmiana, a ta sama
data zastępuje ostatnią zmianę (poprawka literówki). Nadpisywanie jednego zestawu cen byłoby
błędem: przepisywanie statystyk wstecz zamieniłoby historię poprzedniej oferty na taryfę.

`TariffGroup.contract_energy=True` (G12sezON, G13active): grupa nie ma ceny energii w taryfie URE,
`energy` w tabeli to 0.0. Bez żadnej zmiany z cenami setup rzuca `ConfigEntryError`;
`with_price_changes` odrzuca jej dni poza odcinkami z umową, a menu nie oferuje powrotu do taryfy.
Cen ofert nie hardkodujemy — każda oferta ma inne, zamrożone od podpisania umowy.

`TariffGroup.uniform_energy` (C11): jedno pole `energy_all_day` w formularzu, zapis i tak per strefa.

Ceny z umowy z datą wsteczną, ich zmiana lub usunięcie poprawiają historię statystyk cen
(skill `statystyki-cen`) i kosztów w `enea` (przeliczanie po skrótach cen dni).
