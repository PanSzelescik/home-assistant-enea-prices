---
name: podpowiedzi-z-licznika
description: Podpowiedzi ustawień instalacji z licznika integracji enea w config flow enea_prices (meter.py, MeterHint, details_from_meter, reconfigure_from_meter). Użyj przy zmianie meter.py, kroków szczegółów w config_flow.py albo pól faz, okresu rozliczeniowego, rocznego zużycia i prosumenta.
---

# Podpowiedzi z licznika (`meter.py`)

Integracja `enea` wylicza z danych licznika te same trzy ustawienia (`coordinator.detected_installation`:
`phases`, `billing_months`, `annual_kwh` + `annual_kwh_until` — szczegóły w skillu `instalacja-z-licznika`
repo `enea`), a `coordinator.prosumer` (typ PPE z portalu) podpowiada pole „prosument”.
`meter_hints` czyta je przez duck typing z `entry.runtime_data.coordinator` wpisów `enea` (bez importu,
jak `enea` czyta tę integrację); grupę dopasowuje jak `enea` — `casefold` nazwy z portalu do klucza `TARIFFS`.
Starsza wersja `enea` bez `detected_installation` daje samą grupę.

- Krok `user`: grupa wstępnie wybrana, gdy liczniki zostawiają dokładnie jedną grupę bez wpisu.
- Krok szczegółów: z licznikiem w wybranej grupie formularz ma `step_id="details_from_meter"` — pola
  wypełnione tym, co licznik przesądza (`form_defaults`), opis wylicza wartości z licznika („—” = nieznane).
- Rekonfiguracja (`reconfigure_from_meter`): pola zostają przy obecnych ustawieniach, wartości z licznika
  tylko w opisie — zapis innej zmiany nie może po cichu przejąć wartości licznika. Poprawki rozbieżności
  proponuje `enea` w Naprawach.
- Osobne `step_id` są tylko po to, żeby opis mógł być inny; handlery to aliasy (`async_step_details_from_meter
  = async_step_details`).
- Dwa liczniki w jednej grupie dzielą jeden wpis (unique_id = grupa), a ich wartości mogą się różnić — wtedy
  `meter_hint` nic nie podpowiada.
- `annual_kwh` we wpisie może być zmierzonym zużyciem (np. 3170, ustawionym z Napraw `enea`), nie tylko
  wartością opcji; opłaty liczą się progami, a formularz pokazuje opcję przedziału (`annual_kwh_option`,
  te same granice co `MonthlyFees.get_capacity`).

Po setupie wpisu `enea_prices` przeładowuje wpisy `enea` swojej grupy (`_async_reload_matching_enea_entries`),
więc zgłoszenia instalacji w Naprawach `enea` znikają przy ich kroku statystyk.
