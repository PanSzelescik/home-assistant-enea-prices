---
name: statystyki-cen
description: Wstrzykiwanie godzinowych statystyk cen w enea_prices (statistics.py, async_import_statistics, VerifiedHours) i odświeżanie sensorów bez odpytywania. Użyj przy zmianie statistics.py, sensor.py, state_class sensorów, ZONE_PRICE_ATTRS albo przy problemach z Energy Dashboard i rekorderem.
---

# Statystyki cen i odświeżanie sensorów

## Statystyki

Statyczne sensory cenowe mają `state_class=MEASUREMENT` — wymagane przez `async_import_statistics`
z `source="recorder"` (bez tego HA odrzuca import statystyk).

`statistics.py` wstrzykuje statystyki godzinowe (mean = stała wartość ceny) przez
`async_import_statistics` (source=`"recorder"`) dla każdego statycznego sensora cenowego per strefa.
Statystyki obejmują **każdy** okres w `group.periods` — od `valid_from` najstarszego (1.07.2024)
do wczoraj, więc dopisanie okresu wstecz backfilluje go przy najbliższym starcie.
Rząd wielkości jednorazowego backfillu roku: 8760 h × `len(ZONE_PRICE_ATTRS)` × liczba stref
(dla G12/G12w ≈ 35 tys. wierszy).
Wywołanie następuje automatycznie przy starcie integracji (`sensor.py:async_setup_entry`).

Przy każdym uruchomieniu zapisywane są godziny brakujące w oknie okresu albo zapisane z inną
ceną (`statistics_during_period` z `mean`, porównanie po `round(…, 4)` — rekorder trzyma
zaokrągloną wartość stanu) — dzięki temu ceny z umowy z datą wsteczną, ich zmiana lub usunięcie
poprawiają historię. Zapisywane są wyłącznie godziny sprzed najnowszej zapisanej statystyki
(`get_last_statistics`) — godziny na końcu i za nią należą do rekordera, który sam
kompiluje statystyki tych sensorów; import tej samej godziny ścigałby się z jego
ślepym INSERT-em i wycofywał całą paczkę nadrabianych statystyk.

Pierwszy przebieg po starcie HA czyta i przechodzi całe okno sensora (lata godzin), więc samo
porównywanie (`_hours_to_write`) biegnie w executorze rekordera, nie w pętli zdarzeń. Dokąd
przebieg doszedł i przy jakich cenach, pamięta `VerifiedHours` w `hass.data[DATA_VERIFIED_STATISTICS]`
(`sensor.py`) — kolejny przebieg z tymi samymi cenami (po pierwszej godzinie skompilowanej przez
rekorder, po przeładowaniu wpisu) czyta i sprawdza tylko godziny od tego miejsca. Znacznik kończy
się na najnowszej godzinie rekordera, więc luka po przestoju jest sprawdzana. Celowo tylko w
pamięci: zapisy są tu jedynie kolejkowane, a znacznik na dysku przeżyłby zapis, którego rekorder
nie wykonał, i schował dziurę na stałe. Zmiana cen (inna sygnatura `(cena, pierwszy dzień)` okresów)
sprawdza wszystko od nowa.

Energy dashboard — opcja „Użyj encji z bieżącą ceną”: wybierz statyczny sensor per strefa
(np. `day_price_total`, `night_price_total`). HA pobierze historyczne mean-statystyki z recordera
i policzy koszty retroaktywnie od `valid_from`.

Sensory brutto są lustrzane do netto: dynamiczny `current_price_total_brutto` (cena płacona za 1 kWh
w bieżącej strefie — dla aplikacji liczących koszt z sensora HA, np. rejestratorów ładowania) oraz
statyczne `{zone}_price_total_brutto`. Wyjątek: wstrzykiwane statystyki pozostają netto
(`ZONE_PRICE_ATTRS` nie zawiera `total_brutto`) — koszty brutto oblicza `costs.py` w integracji `enea`,
a drugi komplet ~35 tys. wierszy na grupę niczego by tam nie dodał.

## Sensory bez odpytywania

Wszystkie klasy sensorów mają `_attr_should_poll = False`, a platforma `PARALLEL_UPDATES = 0`.
Stan liczy się z tabeli taryf przy każdym zapisie, a zapisuje go platforma: na granicach stref
(`async_track_time_change` dla godzin zmiany strefy **wszystkich** okresów grupy, nie tylko
bieżącego — okres z innym harmonogramem zaczynający się później też musi mieć swoje godziny)
i o północy (wszystkie sensory — zmiana strefy przy Sob/Nd, świętach i zmianie miesiąca).
Bez `should_poll = False` HA przeliczał i zapisywał każdy sensor co 30 s.
