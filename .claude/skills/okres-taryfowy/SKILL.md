---
name: okres-taryfowy
description: Model tabel taryf enea_prices (tariffs.py) i źródła cen. Użyj przy dopisywaniu okresu taryfowego (np. 2027), nowej grupy, zmianie stawek, stref, opłat miesięcznych, abonamentu, świąt G12w albo przy pytaniu, skąd pochodzi dana cena.
---

# Tabele taryf (`tariffs.py`)

## Model danych

```
TariffGroup (np. "G12")
  └── periods: list[TariffPeriod]     # posortowane wg valid_from, bez nakładania
        ├── valid_from / valid_until
        ├── schedule: list[ZoneScheduleEntry]   # harmonogram stref (godziny + opcjonalnie dni tygodnia)
        ├── zones: dict[Zone, ZonePricing]      # ceny per strefa (netto, zł/kWh)
        └── monthly: MonthlyFees               # opłaty stałe (zł/miesiąc)
```

`ZonePricing` ma właściwości netto: `energy`, `variable_network`, `quality`, `oze`, `cogeneration`,
`capacity` (opłata mocowa od kWh, tylko grupy C; domyślnie 0.0), `total_distribution` (suma pięciu
składników, `capacity` na końcu — dla grup G to `+ 0.0`), `total` — oraz jedną brutto: `total_brutto`
= `(energy + AKCYZA + total_distribution) × (1 + VAT_RATE)`, w tej kolejności dodawania,
bo `costs.py` w integracji `enea` liczy to samo inline i oba wyniki muszą być identyczne co do bitu.
`AKCYZA` (0.005 zł/kWh) i `VAT_RATE` (0.23) są zdefiniowane w `tariffs.py` i re-eksportowane
z `const.py`, skąd importuje je `enea`.

`ZoneScheduleEntry` ma opcjonalne `weekdays: frozenset[int] | None` (0=Pon, 6=Nd; None=każdy dzień)
i `months: frozenset[int] | None` (1–12; None=każdy miesiąc). Oba filtry działają tylko, gdy
`get_zone_at_hour` dostanie `day`.
`Zone` enum: `DAY`, `NIGHT`, `PEAK`, `OFF_PEAK`, `RECOMMENDED_USE` (zalecany pobór),
`REMAINING` (pozostałe godziny doby), `RECOMMENDED_LIMIT` (zalecane ograniczenie),
`CAPACITY_HOURS` (godziny opłaty mocowej, C11).
`get_zone_change_hours` zbiera początki **i końce** wpisów harmonogramu — w C11 strefa opłaty mocowej
kończy się o 22, a żaden wpis się tam nie zaczyna.

`MonthlyFees.trade` — miesięczna opłata sprzedawcy: opłata handlowa oferty (`with_price_changes`),
obsługa handlowa C11 (35,00 z taryfy Enea S.A., od 1.12.2026 40,00 z taryfy Enea Sprzedaż), a w grupach G11/G12/G12w od 2.12.2026 abonament z taryfy
URE (5,30; prosument 7,94 w `trade_prosumer`, `for_prosumer` przepisuje go do `trade`, gdy wpis ma
`prosumer`). Jedno pole, bo Enea pobiera jedno albo drugie — klient oferty z opłatą handlową abonamentu
nie płaci (komunikat Enei) — a `enea` liczy je w części „sprzedaż energii”, jak faktura.
`MonthlyFees.subscription_*` to abonament **operatora**: od 1.10.2026 0 (patrz „Opłaty miesięczne”).
`MonthlyFees.network_fixed_per_kw` — składnik stały grup C w zł/kW/mies.; `with_contract_power`
(wołane w `build_tariff`) wpisuje iloczyn z mocą umowną do obu pól `network_fixed_*`, więc
`get_network_fixed(phases)` działa w `enea` bez zmian.

Flagi `TariffGroup`: `contract_energy` (cena energii tylko z umowy — skill `ceny-z-umowy`), `contract_power`
(wpis trzyma moc umowną `contract_power` w kW zamiast faz i zużycia; runtime podstawia za nie
`CONTRACT_POWER_PHASES`/`CONTRACT_POWER_ANNUAL_KWH`, które niczego nie wyceniają), `uniform_energy` (jedna
cena energii we wszystkich strefach — formularz umowy ma jedno pole `energy_all_day`, zapis i tak per strefa),
`prices_prosumers_apart` (formularz pokazuje pole „prosument”).

⚠️ **`energy` znaczy co innego w różnych okresach.** W okresach objętych rządowym mrożeniem
(cały 2025) pole zawiera **cenę efektywną po zastosowaniu ceny maksymalnej**, a nie cenę
z cennika Enea S.A.; od 2026 zawiera cenę taryfową. Cena taryfowa danego okresu jest podana
w komentarzu obok wpisu. Szczegóły mechanizmu i progi dokładności — w komentarzu nad `TARIFF_G12W`.

## Strefy taryf

**G11** – jedna strefa całodobowa (Zone.DAY 00:00–24:00)

**G12** – dwustrefowa:
- **Noc** (Zone.NIGHT): 00:00–06:00 i 13:00–15:00
- **Dzień** (Zone.DAY): 06:00–13:00 i 15:00–22:00

**G12w** – weekendowa:
- **Szczyt** (Zone.PEAK): Pon–Pt 06:00–21:00, z wyłączeniem dni ustawowo wolnych od pracy
- **Poza szczytem** (Zone.OFF_PEAK): Pon–Pt poza szczytem + cała Sob–Nd + dni ustawowo wolne

**G12sezON** – sezonowa, strefy z taryfy Enea Operator 2026 (pkt 2.2.10):
- **Zalecany pobór** (Zone.RECOMMENDED_USE): IV–IX 04–06 i 09–17; X–III 22–06 i 11–13
- **Pozostałe godziny** (Zone.REMAINING): reszta doby
- Od 2027 (pkt 2.2.1.10): te same godziny w dni robocze, a soboty, niedziele i dni ustawowo wolne
  w całości w zalecanym poborze

**G13active** – trzy strefy. W 2026 harmonogram inny w każdym miesiącu (pkt 2.2.11, tabela
w `tariffs.py`; październik ma pozostałe godziny 23–07, nie 23–06). Od 2027 kwartalny (pkt 2.2.1.1,
ten sam co strefy stawki jakościowej z pkt 2.2.2): I i IV kw. pobór 22–6, ograniczenie 6–10 i 15–22,
pozostałe 10–15; II i III kw. pobór 9–17, ograniczenie 6–9 i 17–22, pozostałe 22–6; weekendy i święta
jak w G12sezON.

**C11** – energia jedna całą dobę; strefy rozdzielają tylko opłatę mocową od kWh
(0,2194 zł/kWh w 2026, Informacja Prezesa URE nr 58/2025; 2027 kwartalnie 0,1925 / 0,2141 /
0,1984 / 0,1950, nr 51/2026 — osobny `TariffPeriod` na każdy kwartał):
- **Godziny opłaty mocowej** (Zone.CAPACITY_HOURS): Pon–Pt 07:00–22:00, bez dni ustawowo wolnych
  (Informacja nr 57/2025; na 2027 te same godziny, nr 50/2026)
- **Pozostałe godziny** (Zone.REMAINING): reszta doby, weekendy i święta

W 2026 G12sezON i G13active nie rozróżniały dni roboczych — święta nie miały znaczenia. Od 2027
wpisy harmonogramu mają `weekdays=_WORKDAYS`, a na końcu stoi `_FREE_DAYS_RECOMMENDED_USE`
(cała doba Sob–Nd) — święto w dzień roboczy trafia do niego przez `has_weekday_schedule`. Kolejność
ma znaczenie: wywołanie bez `day` trafia w pierwszy pasujący wpis, czyli godziny dnia roboczego.
Taryfa zalicza weekendy do poboru „o ile urządzenia pomiarowo-rozliczeniowe na to pozwalają” —
tabela zakłada licznik zdalnego odczytu.
G11pewna i G12as **celowo nieobsługiwane**: ich stawka sieciowa zależy od zużycia w okresie
(próg 250 kWh / zużycie sprzed roku), czego `enea_prices` nie zna.

## Święta (G12w, C11, od 2027 G12sezON i G13active)

Pakiet `holidays` w wersji z `manifest.json`. Święta pobiera `polish_holidays(year)`
w `tariffs.py` — `country_holidays("PL", years=[year])` pod `@lru_cache`, wołane
synchronicznie z `get_zone_at_hour`. Pierwsze wywołanie importuje moduł kraju
(`holidays` ładuje kraje leniwie przez `importlib`), czyli blokuje pętlę zdarzeń, więc
`async_setup_entry` woła je dla bieżącego roku w executorze — sensory trafiają już w cache.
Kolejny rok (1 stycznia) liczy się w pętli, ale bez importu. `country_holidays` importujemy
na poziomie modułu (wymóg recenzji katalogu `hacs/default`, z którego korzysta Marketplace).
Dzień świąteczny Pon–Pt jest traktowany jak sobota przy wyborze strefy (`weekday = 5`).
Dla taryf bez harmonogramu tygodniowego (G11, G12) sprawdzenie świąt jest pomijane —
parametr `day` nie wpływa na wynik.

## Opłaty miesięczne

Personalizowane przez config_flow (fazy instalacji, roczne zużycie, okres rozliczeniowy, prosument).
Wpływają na sensory: `monthly_network_fixed`, `monthly_subscription`, `monthly_capacity`, `monthly_transition`,
`monthly_trade_fee`.

**Abonament przeszedł od operatora do sprzedawcy** (rozporządzenie ME z 3.09.2026, Dz.U. 2026 poz. 1182):
Enea Operator nie pobiera go od 1.10.2026 (wyciąg z taryfy 1.10–31.12.2026, przypis „**”), Enea Sprzedaż
od 2.12.2026 (decyzja URE DRE.WRE.4211.40.2026.TG z 17.11.2026, pkt 5.2: 5,30 / prosument 7,94 zł/mies.
netto, niezależnie od okresu rozliczeniowego). W październiku i listopadzie nie pobierał go nikt
(potwierdzone fakturą). Okresy 2026 dzielą na tych datach `_operator_drops_subscription` (C11, G12sezON,
G13active) i `_subscription_moves_to_seller` (G11, G12, G12w) — strefy i ceny bez zmian, więc sensory
„Taryfa obowiązuje od/do” pokazują 1.10 i 2.12. Pole „prosument” (`CONF_PROSUMER`, brak klucza = nie)
formularz pokazuje tylko grupom z `TariffGroup.prices_prosumers_apart`. W 2027 abonament sprzedawcy
5,30 / 7,94 trwa do zatwierdzenia nowej taryfy Enea Sprzedaż (`_household_monthly_2027`:
`seller_subscription=True` dla G11/G12/G12w, `False` dla grup z umowy — inaczej formularz
G12sezON pokazałby pole „prosument”).

## Dodawanie okresu albo grupy

**Nowy okres istniejącej grupy (np. 2027):** dopisz `TariffPeriod` do listy `periods` w odpowiednim
`TariffGroup`. Sensory dynamiczne przejdą na nowe ceny automatycznie o północy w dniu `valid_from`,
statystyki dopiszą się przy najbliższym starcie, a zgłoszenie „tabela taryf kończy się” w Naprawach zniknie samo.
Zaktualizuj sekcję „Źródła danych” niżej i indeks `docs/decyzje-ure/README.md`.

**Nowa grupa:** zdefiniuj `TariffPeriod`(y) ze strefami i `MonthlyFees`, owiń w `TariffGroup`, dodaj do
`TARIFFS` w `tariffs.py` — config flow pokaże ją sam. Nazwy stref muszą być w `COST_ZONE_DISPLAY` integracji
`enea` (sprawdza to test kontraktu). Dopisz wiersz do tabeli obsługiwanych taryf w `AGENTS.md` i README.

**Po każdej zmianie tabel lub modelu uruchom też testy repo `enea`** (`cd ../home-assistant-enea && uv run --locked pytest -q`)
— ich CI bierze `enea_prices` z master, więc pada dopiero po scaleniu u nas.

## Weryfikacja cen

- **Energia (sprzedaż):** dokumenty „Dodatkowa informacja ENEA S.A. o cenach BRUTTO” (enea.pl/media/…)
  podają brutto per grupa/strefa. `energy` w tabeli = `brutto/1.23 - 0.005`; trafia co do 4. miejsca,
  więc działa też jako kontrola całej tabeli. Plik decyzji URE z BIP zawiera tylko sentencję — cennik jest
  w załączniku publikowanym osobno przez Eneę.
- **Dystrybucja:** „wyciąg z taryfy” na operator.enea.pl — ma też OZE, kogenerację, mocową i przejściową,
  więc jeden dokument wystarcza na `MonthlyFees` + `ZonePricing`. Stawka jakościowa i abonament podawane
  brutto → dzielić przez 1,23 (bez odejmowania akcyzy).
- ⚠️ OZE, kogeneracyjna i mocowa są w **zł/MWh**, tabela trzyma **zł/kWh** — dziel przez 1000
  (6,18 zł/MWh = 0.00618). Kontrola: przelicz tabelę na brutto i porównaj z brutto z wyciągu.
- **Pełna taryfa Enea Operator** jest w Biuletynie Branżowym URE (bip.ure.gov.pl, „Taryfy opublikowane
  w RRRR r.”) już w dniu decyzji, zanim operator.enea.pl wystawi wyciąg — to skan z uszkodzoną warstwą
  tekstu. Renderować strony `uv run --with pymupdf` i czytać jako obraz (2027: strona taryfy N = strona
  PDF N+2; spis treści na PDF 4, stawki w rozdz. 7, strefy w pkt 2.2).
- **Stawka jakościowa** operatora = stawka PSE dla odbiorców ryczałtowych × współczynnik k_ok z taryfy
  PSE (2027: 35,24 × 1,01625 = 35,8 zł/MWh → 0,0358). Komunikat URE podaje stawkę PSE, nie operatora.
- PDF-y: Read na całym pliku działa (bez `pages`), alternatywnie `uv run --with pypdf`.
- G12sezON, G13active, G11pewna, G12as są **tylko** w taryfie dystrybucyjnej Enea Operator; taryfa sprzedaży URE ich nie obejmuje.

## Mrożenie cen 2024–2025

Cena maksymalna **0,5000 zł/kWh netto** (bez VAT i akcyzy) obowiązywała **1.07.2024–31.12.2025**,
bez limitów zużycia, wyłącznie dla energii czynnej — dystrybucja naliczana normalnie.
Ceny taryfowe Enea S.A. były wyższe, więc tabela zawiera cenę efektywną.

**Dolna granica tabeli to 1.07.2024** i nie da się jej obniżyć bez zmiany modelu: mrożenia
z 2023 i I poł. 2024 opierały się na rocznych limitach zużycia zależnych od oświadczeń odbiorcy
(niepełnosprawność, KDR, rolnik), a cena zmieniała się w momencie przekroczenia limitu.
W 2022 doszłaby jeszcze tarcza antyinflacyjna — obniżony VAT i zerowa akcyza, podczas gdy
`const.py` trzyma `VAT_RATE` i `AKCYZA` jako stałe. Szczegóły: `docs/decyzje-ure/README.md`.

Dla G12 i G12w Enea stosowała cap **dwustopniowo, w skali miesiąca**: (1) gdy średnia cena
taryfowa ważona zużyciem we wszystkich strefach < 0,500 → ceny taryfowe w każdej strefie;
(2) w przeciwnym razie każda strefa dostaje `min(cena_taryfowa, 0,500)`. Tabela koduje tylko
stopień 2, bo nie zna zużycia — jest dokładna powyżej progów udziału droższej strefy:
G12w 19,6 % / 28,4 %, G12 27,4 % / 39,0 % (odpowiednio do 30.09 i od 1.10.2025).
Poniżej progu zaniża koszt. Pełny wywód w komentarzu nad `TARIFF_G12W`.

Opłata mocowa zawieszona 1.01–30.06.2025; opłata przejściowa jeszcze obowiązywała.

## Źródła danych

Decyzje Prezesa URE dla taryf sprzedaży Enea S.A. (PDF) — `docs/decyzje-ure/`, indeks w `README.md`
tego katalogu.

**2027, wszystkie grupy — dystrybucja**: taryfa Enea Operator, decyzja DRE.WRE.4211.34.2026.TG
z 17.12.2026 (Biuletyn Branżowy URE nr 223/2026, https://bip.ure.gov.pl/download/3/21395/EneaOperator.pdf).
Pkt 7.1 C11 7,58 zł/kW/mies. / 0,2302; pkt 7.2 G11 9,06/11,96 / 0,2406, G12 11,16/16,03 /
0,2723·0,0895, G12w 18,28/27,48 / 0,2647·0,0797; pkt 7.4 G12sezON 11,16/16,03 / pozostałe 0,3570,
pobór 0,0895; pkt 7.5 G13active 11,16/16,03 / ograniczenie 0,4567, pozostałe 0,2406, pobór 0,0730;
pkt 7.6 jakościowa 0,0358 (G na nN, C do 16 kW; C powyżej 16 kW ma od 2027 trzy strefy — nie
modelujemy); pkt 7.7 OZE 6,40 zł/MWh; pkt 7.8 kogeneracyjna 3,41 zł/MWh; pkt 7.9 mocowa (ryczałty G
jak 2026, C kwartalnie). Bez abonamentu i bez opłaty przejściowej.

**2027, G11/G12/G12w — sprzedaż**: taryfy Enea Sprzedaż na 2027 URE nie zatwierdził 17.12.2026
(postępowanie w toku, jak Energa-Obrót); do jego zakończenia obowiązuje dotychczasowa taryfa
(komunikat URE z 17.12.2026), więc okres 2027 ma ceny energii z 2026 i abonament 5,30 / 7,94.
**Po zatwierdzeniu nowej taryfy podzielić okresy 2027 w dniu jej wejścia w życie.**

**Od 1.12.2026, C11 — sprzedaż**: „Taryfa dla energii elektrycznej dla Klientów z grup taryfowych
A, B, C, R” Enea Sprzedaż sp. z o.o. (uchwała Zarządu nr 50/2026 z 5.11.2026), pkt 5.1: 1,0590 zł/kWh
z akcyzą, obsługa handlowa 40,00 zł/mies.; z dodatkową informacją o cenach brutto —
https://www.enea.pl/media/10917/taryfa-abcrod-0112-2026-z-info-dodatkpdf.pdf (lista na
enea.pl/biznes/pliki-do-pobrania). Bez daty końca — obowiązuje też w 2027.

**2026, G12sezON/G13active** — tylko dystrybucja: wyciąg z taryfy Enea Operator (decyzja
DRE.WRE.4211.52.11.2025.TG z 17.12.2025), strefy pkt 2.2.10–2.2.11, stawki pkt 7.5–7.6
(stawki zmienne w `tariffs.py`, opłata stała 9,59/14,56 jak G12). Taryfa sprzedaży
Enea S.A. (DRE.WRE.4211.51.8.2025.TG) obejmuje wyłącznie G11/G12/G12w/G11p/G12p.

**2026, C11** — sprzedaż: „Taryfa dla energii elektrycznej dla Klientów z grup taryfowych A, B, C, R”
Enea S.A. od 1.02.2026 (uchwała Zarządu nr 367/2025 — nie zatwierdzana przez URE), pkt 5.1: 0,8930 zł/kWh
z akcyzą, obsługa handlowa 35,00 zł/mies.; wersja na styczeń 2026 nieznana, stąd początek tabeli 1.02.
Dystrybucja: **pełna** taryfa Enea Operator (załącznik do decyzji DRE.WRE.4211.52.11.2025.TG — skan bez
warstwy tekstu, wyciąg dla domu nie ma stawek C): pkt 7.1 stały 7,41 zł/kW/mies., zmienny 0,2304 zł/kWh;
pkt 7.3 abonament jak G. Nie modelujemy: energii biernej, przekroczenia mocy umownej, współczynnika A_K
dla mocy umownej > 16 kW.

**2026, G11/G12/G12w**

- **Dystrybucja**: Decyzja Prezesa URE z dnia 17.12.2025 (ENEA Operator)
- **Stawka jakościowa od 1.02.2026**: 0.0332 zł/kWh (poprzednio 0.0331)
- **Sprzedaż energii**: Taryfa Enea S.A. dla grup G, od 01.01.2026
- **Opłata przejściowa**: zniesiona od 1.01.2026
- **Abonament**: operator do 30.09.2026 (3,84 / 1,92 / 0,64 / 0,32), sprzedawca od 2.12.2026 (5,30 / 7,94
  prosument) — patrz „Opłaty miesięczne”

**2025, G11/G12/G12w**

- **Dystrybucja**: Decyzja Prezesa URE nr DRE.WRE.4211.46.9.2024.MKa4 z 16.12.2024 (ENEA Operator)
- **Sprzedaż energii**: decyzja DRE.WRE.4211.31.11.2024.JTr z 28.06.2024; od 1.10.2025
  decyzja DRE.WRE.4211.38.12.2025.MKa4/AKr3 z 30.09.2025
- **Stawka jakościowa**: 0.0321 zł/kWh · **OZE**: 0.0035 · **kogeneracyjna**: 0.0030
- **Opłata mocowa od 1.07.2025**: Informacja Prezesa URE nr 56/2024 (2.86 / 6.86 / 11.44 / 16.01)

**II połowa 2024, G11/G12/G12w**

- **Dystrybucja**: Wyciąg z taryfy ENEA Operator od 1.07.2024 — zmienne 0.2486 (G11),
  0.2817/0.0927 (G12), 0.2736/0.0825 (G12w); **jakościowa 0.0314**
- **Sprzedaż energii**: ta sama zmiana taryfy z 28.06.2024 co w 2025 (ceny taryfowe niezmienne
  do 30.09.2025)
- **OZE 0.0000** i **kogeneracyjna 0.00618** (6,18 zł/MWh) — inaczej niż w 2025 (0.0035 / 0.0030)
- **Opłata mocowa 0.00 zł/mies.** przez cały okres — art. 28 ustawy z 23.05.2024 o bonie
  energetycznym
- **Opłata przejściowa**: 0.02 / 0.10 / 0.33, jak w 2025

**Cena maksymalna 2024–2025**: ustawa z 27.10.2022 o środkach nadzwyczajnych mających na celu
ograniczenie wysokości cen energii elektrycznej, od 1.07.2024 w brzmieniu ustawy z 23.05.2024
o bonie energetycznym (500 zł/MWh bez względu na zużycie); sposób stosowania w taryfach strefowych —
„Dodatkowa informacja ENEA S.A. o cenach BRUTTO” z 1.10.2025.
