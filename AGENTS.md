# Enea Ceny – kontekst dla Claude

Integracja Home Assistant (custom component, domena `enea_prices`) podająca ceny energii elektrycznej
ENEA w Polsce. Brak zewnętrznego API — dane są hardkodowane z decyzji URE i taryf Enea, z jednym wyjątkiem:
cenę energii z umowy (oferta rynkowa) wpisuje użytkownik z faktury.

Powiązany projekt: `C:\Git\home-assistant-enea` (integracja licznika — odczyty zużycia, koszty, rachunek).
Czyta tę integrację przez duck typing — patrz „Kontrakt z `enea`”.

## Skille — załaduj przed zmianą w danym obszarze

| Zmieniasz | Skill |
|---|---|
| `tariffs.py`: okresy (np. 2027), grupy, stawki, strefy, święta, opłaty miesięczne, abonament; źródła cen | `okres-taryfowy` |
| ceny z umowy: `price_changes`, `build_tariff`, `with_price_changes`, menu `change_prices` | `ceny-z-umowy` |
| `statistics.py`, odświeżanie i `state_class` sensorów, Energy Dashboard | `statystyki-cen` |
| `meter.py`, kroki szczegółów instalacji w config flow | `podpowiedzi-z-licznika` |
| wydanie wersji | `wydanie-wersji` |

## Konwencje

- **„Teraz” i „dziś” wyłącznie z zegara HA:** `dt_util.now()` / `dt_util.now().date()`, nigdy `date.today()`, `datetime.now()`, `datetime.today()` ani `datetime.utcnow()`. HA trzyma swoją strefę w `dt_util` i nie ustawia strefy procesu — instalacja Container/Core bez `TZ` działa w UTC, więc przez pierwsze godziny po polskiej północy zegar procesu wskazuje wczoraj. Ta sama zasada obowiązuje w `enea`, żeby obie integracje widziały ten sam dzień; pilnuje jej `tests/test_clock.py` (AST) w obu repo. Do pomiaru odstępów czasu wolno `time.monotonic()`.
- **Sensory nie są odpytywane:** `_attr_should_poll = False`, `PARALLEL_UPDATES = 0`; stan zapisuje platforma na granicach stref i o północy.
- **README jest dla użytkownika**: po polsku, zwięźle — co integracja daje i co ma zrobić użytkownik. Szczegóły działania trafiają do `AGENTS.md` i skilli, instrukcje dla współtwórców do `CONTRIBUTING.md`. Sekcja instalacji jest między znacznikami `<!-- ha-marketplace:exclude-start/end -->` — Marketplace ma własny przycisk instalacji.

## Architektura

```
custom_components/enea_prices/
  __init__.py       # setup/unload, EneaPricesRuntimeData, build_tariff (nakłada ceny z umowy), przeładowanie wpisów enea grupy
  config_flow.py    # 3 kroki: taryfa → szczegóły instalacji → ceny (taryfa URE / z umowy); to samo w reconfigure
  meter.py          # podpowiedzi z licznika integracji enea (MeterHint, duck typing)
  issues.py         # Naprawy: tabela taryf kończy się / skończyła się
  const.py          # DOMAIN, PLATFORMS, klucze konfiguracji, re-eksport AKCYZA/VAT_RATE
  tariffs.py        # TARIFFS: TariffGroup > TariffPeriod > ZonePricing + MonthlyFees
  statistics.py     # godzinowe statystyki cen per strefa (backfill od 1.07.2024)
  sensor.py         # ~25 sensorów (G12): dynamiczne, per strefa, diagnostyczne, miesięczne, datowe
  translations/     # pl.json, en.json
```

Niezmienniki, które łatwo złamać (szczegóły w skillach):
- `ZonePricing.total_brutto` = `(energy + AKCYZA + total_distribution) × (1 + VAT_RATE)` **w tej kolejności dodawania** — `costs.py` w `enea` liczy to samo inline i wynik musi być identyczny co do bitu.
- `energy` w okresach 2024–2025 to cena efektywna po mrożeniu (0,50 zł/kWh), od 2026 — cena taryfowa.
- Ceny z umowy we wpisie są **z akcyzą** (jak na fakturze) i są **historią** zmian, nie jednym zestawem.
- Statystyki cen importujemy tylko dla godzin sprzed najnowszej statystyki rekordera — resztę kompiluje on sam.

**Naprawy (`issues.py`):** tabela kończy się na ostatnim `valid_until` grupy; `async_update_table_issue`
(setup i północ) zakłada `tariff_table_ending` (`TARIFF_TABLE_WARNING_DAYS` przed końcem) albo
`tariff_table_ended`. ID `{klucz}_{entry_id}`, nienaprawialne, nietrwałe; unload kasuje. Po dopisaniu
okresu znika samo.

## Obsługiwane taryfy

| Taryfa | Strefy | Uwagi |
|--------|--------|-------|
| G11 | 1 (całodobowa) | |
| G12 | 2 (dzień/noc) | |
| G12w | 2 (szczyt/poza szczytem) | Tygodniowy harmonogram; dni ustawowo wolne (pakiet `holidays`) |
| G12sezON | 2 (zalecany pobór/pozostałe) | Od 2026; harmonogram sezonowy, od 2027 weekendy i święta w zalecanym poborze; cena energii tylko z umowy |
| G13active | 3 (zalecany pobór/pozostałe/zalecane ograniczenie) | Od 2026; harmonogram co miesiąc, od 2027 co kwartał + weekendy i święta w zalecanym poborze; cena energii tylko z umowy |
| C11 | 2 (godziny opłaty mocowej/pozostałe) | Od 1.02.2026; taryfa Enea dla firm (nie URE) albo umowa; moc umowna zamiast faz i zużycia; mocowa od 2027 kwartalnie |

Tabela zaczyna się 1.07.2024 (wcześniejszych mrożeń cen nie da się zamodelować). G11pewna i G12as celowo
nieobsługiwane — stawka sieciowa zależy od zużycia w okresie.

## Kontrakt z `enea`

`enea` czyta po nazwach, bez importu: `entry.data` (`tariff`; Naprawy zapisują `phases`, `billing_months`,
`annual_kwh`), `entry.runtime_data` (`tariff` — już z cenami z umowy, `phases`, `billing_months`, `annual_kwh`,
`contract_power`, `akcyza`), moduły `const` (`AKCYZA`) i `tariffs` (`TARIFFS`) przez `sys.modules`, pola grupy,
okresu, strefy i `MonthlyFees` (`trade`, `capacity`, `get_*`), nazwy stref (`COST_ZONE_DISPLAY` w `enea`).
Zmiana którejkolwiek nazwy wymaga zmiany w `enea` — uruchom wtedy testy obu repo.
`enea_prices` czyta `enea` tak samo (`runtime_data.coordinator`, `detected_installation`, `prosumer`, `tariff_name`).

## Testy

- **Bez HA** (`conftest.py`): tabele taryf, platforma sensorów i statystyki na atrapach (`FakeHass`, `_Recorder`).
- **Działający HA** (`tests/ha_instance.py`, `test_setup_entry.py`, `test_scenarios.py`): prawdziwy `HomeAssistant` zbudowany jak w bootstrapie, bez pakietu testowego HA. Podmienione: statystyki recordera (`StatisticsDatabase`, w pamięci), zegar (`Clock`: `dt_util.now` w Europe/Warsaw, `date.today()` w UTC — jak kontener bez `TZ`) i wywołania o porze dnia (`TimeTriggers`, test sam „odpala” godzinę).
- **Kontrakt z prawdziwą `enea`** (`tests/test_enea_contract.py`): fixture `real_enea` ładuje jej kod z checkoutu (`ENEA_PATH` albo katalog obok; bez checkoutu pomijane, błędna `ENEA_PATH` oblewa; CI pobiera repo drugim `actions/checkout`). Lustrzany test: `test_enea_prices_contract.py` w `enea`.
- Uruchamianie: `uv run --locked pytest -q`. **Zmiana tabel lub modelu → także testy `enea`** — ich CI bierze `enea_prices` z master i pada dopiero po scaleniu.
- **Pokrycie**: `coverage` z rozgałęzieniami; CI wkleja raport do podsumowania i zapisuje XML/HTML jako artefakt.
