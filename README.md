# Enea Ceny

Nieoficjalna integracja Home Assistant z cenami energii elektrycznej Enea dla Twojej grupy
taryfowej — ze wszystkimi składnikami rachunku:

- **aktualna cena** energii i dystrybucji, netto i brutto — np. do automatyzacji albo
  rejestratora ładowania auta,
- **ceny w panelu Energia** — także wstecz, od 1 lipca 2024,
- **opłaty miesięczne**: sieciowa stała, mocowa, abonament, opłata handlowa,
- razem z [Enea Licznik](https://github.com/PanSzelescik/home-assistant-enea): **koszty brutto**
  z każdej godziny i **szacowany rachunek**.

Ceny są wpisane w integrację z taryf Enea S.A. i Enea Operator. Jeśli masz ofertę rynkową,
wpiszesz ceny z faktury.

<!-- ha-marketplace:exclude-start -->
## Instalacja

### Przez Marketplace (zalecane)

[![Otwórz w Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PanSzelescik&repository=home-assistant-enea-prices&category=integration)

Marketplace jest wbudowany w Home Assistant od wersji 2026.11. Integracja jest w jego domyślnym katalogu — nie trzeba dodawać własnego repozytorium:

1. Kliknij przycisk powyżej lub otwórz **Ustawienia → Marketplace** i wyszukaj **Enea Ceny**
2. Kliknij **Zainstaluj** — Home Assistant od razu przejdzie do konfiguracji

Starszy Home Assistant (przed 2026.11) ma w tym miejscu HACS: [otwórz integrację w HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=PanSzelescik&repository=home-assistant-enea-prices&category=integration), kliknij **Pobierz** i uruchom ponownie Home Assistant.

### Ręczna instalacja

1. Pobierz zawartość folderu `custom_components/enea_prices/` z tego repozytorium
2. Skopiuj go do `<config_dir>/custom_components/enea_prices/`
3. Uruchom ponownie Home Assistant
<!-- ha-marketplace:exclude-end -->

## Obsługiwane grupy taryfowe

| Grupa | Strefy | Cena energii |
|-------|--------|--------------|
| G11 | całodobowa | z taryfy albo z umowy |
| G12 | dzień / noc | z taryfy albo z umowy |
| G12w | szczyt / poza szczytem (weekendy i święta tańsze) | z taryfy albo z umowy |
| G12sezON | zalecany pobór / pozostałe godziny, od 2026 | tylko z umowy |
| G13active | zalecany pobór / pozostałe / zalecane ograniczenie, od 2026 | tylko z umowy |
| C11 | jedna cena, osobno godziny opłaty mocowej, od 1.02.2026 | z taryfy albo z umowy |

G11pewna i G12as nie są obsługiwane — ich stawka dystrybucyjna zależy od zużycia w okresie.
Godziny stref — [niżej](#strefy).

## Konfiguracja

[![Otwórz Home Assistant i zacznij konfigurację integracji.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=enea_prices)

Kliknij przycisk powyżej lub przejdź do **Ustawienia → Urządzenia i usługi → Dodaj integrację**
i wyszukaj **Enea Ceny**. Masz Enea Licznik? Formularz sam wypełni to, co wie z licznika.

1. **Grupa taryfowa** — jak na fakturze, np. G12.
2. **Szczegóły instalacji** — od nich zależą opłaty miesięczne:
   - typ instalacji: 1- albo 3-fazowa (na fakturze: „Opłata stała sieciowa – układ …”),
   - roczne zużycie energii (przedział opłaty mocowej),
   - okres rozliczeniowy,
   - w G11, G12 i G12w: czy jesteś prosumentem (płaci wyższy abonament sprzedawcy),
   - w C11 zamiast typu instalacji i zużycia: moc umowna w kW.
3. **Ceny energii** — **z taryfy Enea** albo **z umowy**, jeśli masz ofertę rynkową
   (np. EneoPewność, EKO Oferta) lub na fakturze widzisz inne ceny.

Wszystko zmienisz później przez **Skonfiguruj ponownie**.

### Ceny z umowy

Przepisz je z faktury, z sekcji **Rozliczenie – sprzedaż energii**:

| Pole | Skąd na fakturze |
|------|------------------|
| Cena każdej strefy | kolumna **Cena jedn. netto** przy strefie (np. „dzienna” 0,5829) |
| Opłata handlowa | pozycja „Opłata handlowa” w zł/mies. (0, jeśli jej nie ma) |
| Ceny obowiązują od | dzień, od którego płacisz te ceny — zwykle początek umowy |

Cena z faktury zawiera akcyzę (0,005 zł/kWh), więc sensor „Cena energii (netto)” pokaże
o 0,005 mniej (0,5829 → 0,5779). Dystrybucję i strefy integracja bierze z taryfy Enea Operator
— są takie same u każdego sprzedawcy. Przed datą „obowiązują od” liczą się ceny z taryfy.

**Gdy ceny się zmienią** (np. po końcu oferty), w **Skonfiguruj ponownie** wybierz **Nowe ceny
z umowy od…** albo **Powrót do taryfy Enea od…**. Zmiana dopisuje się do historii, więc
wcześniejsze miesiące zachowują swoje ceny. Literówkę poprawisz, wpisując ceny jeszcze raz
z tą samą datą.

### Gdy kończy się tabela cen

Ceny obowiązują do końca zatwierdzonej taryfy, zwykle do 31 grudnia. Dwa tygodnie wcześniej
**Ustawienia → System → Naprawy** przypomną o aktualizacji. Po tym dniu sensory cen są puste,
a koszty w Enea Licznik przestają rosnąć — zaktualizuj integrację do wydania z nową taryfą,
a brakujące dni uzupełnią się same.

## Sensory

- **Aktualne** — strefa, cena energii, opłata dystrybucyjna, składnik sieciowy, cena całkowita
  netto i brutto. Zmieniają się na granicy stref.
- **Dla każdej strefy** — cena energii i cena całkowita, netto i brutto. Tych używasz w panelu
  Energia.
- **Miesięczne** — opłata stała sieciowa, abonamentowa, mocowa, przejściowa oraz opłata handlowa
  / abonament sprzedawcy.
- **Diagnostyczne** — składniki dystrybucji (sieciowy, jakościowa, OZE, kogeneracyjna) i daty
  obowiązywania tabeli.

Ceny są netto, chyba że nazwa sensora mówi „brutto” (z akcyzą i VAT).

**Abonament** pobierała do 30.09.2026 Enea Operator. Od 2.12.2026 w G11, G12 i G12w pobiera
go sprzedawca (5,30 zł/mies., prosument 7,94 zł/mies.) — pokazuje go sensor „Opłata handlowa /
abonament sprzedawcy”. Przy cenach z umowy zastępuje go opłata handlowa z umowy.
W październiku i listopadzie 2026 nie pobierał go nikt.

## Panel Energia

**Z Enea Licznik** (zalecane) — przy zużyciu każdej strefy wybierz koszt z Enea Licznik
(`enea:…_koszt_…`). To koszt brutto z każdej godziny, z historią. Szczegóły w
[README Enea Licznik](https://github.com/PanSzelescik/home-assistant-enea#panel-energia).

**Bez Enea Licznik** — przy źródle energii wybierz **Użyj encji z bieżącą ceną** i wskaż cenę
całkowitą netto strefy, np. `sensor.enea_ceny_g12_cena_calkowita_dzien_netto`. Integracja
zapisuje historię cen netto od 1 lipca 2024, więc koszty policzą się też wstecz. Sensory
brutto historii nie mają — wybrane liczą koszt od tej chwili.

## Strefy

**G12**

| Noc (tańsza) | Dzień |
|--------------|-------|
| 00:00–06:00 i 13:00–15:00 | 06:00–13:00 i 15:00–22:00 |

**G12w** — szczyt w dni robocze 06:00–21:00; reszta, weekendy i święta to strefa poza szczytem.

**G12sezON**

| Miesiące | Zalecany pobór (tańsza) | Pozostałe godziny |
|----------|-------------------------|-------------------|
| kwiecień–wrzesień | 04:00–06:00 i 09:00–17:00 | reszta doby |
| październik–marzec | 22:00–06:00 i 11:00–13:00 | reszta doby |

Od 2027 soboty, niedziele i święta są w całości w strefie zalecanego poboru.

**G13active** — poza podanymi godzinami są pozostałe godziny doby. Od 2027 harmonogram zmienia
się co kwartał, a soboty, niedziele i święta są w całości w strefie zalecanego poboru:

| Miesiące | Zalecany pobór (najtańsza) | Zalecane ograniczenie (najdroższa) |
|----------|----------------------------|------------------------------------|
| styczeń–marzec, październik–grudzień | 22–6 | 6–10, 15–22 |
| kwiecień–wrzesień | 9–17 | 6–9, 17–22 |

W 2026 harmonogram zmieniał się co miesiąc, a weekendy i święta nie miały znaczenia:

| Miesiąc | Zalecany pobór (najtańsza) | Zalecane ograniczenie (najdroższa) |
|---------|----------------------------|------------------------------------|
| styczeń | 23–6 | 7–10, 15–20 |
| luty | 23–6 | 7–9, 16–21 |
| marzec | 10–16 | 6–9, 16–23 |
| kwiecień | 10–16 | 6–9, 18–23 |
| maj–sierpień | 9–17 | 6–9, 18–23 |
| wrzesień | 10–16 | 6–9, 17–23 |
| październik | 10–16 | 7–9, 16–23 |
| listopad | 23–6 | 7–9, 14–21 |
| grudzień | 23–6 | 7–10, 13–20 |

**C11** — energia kosztuje tyle samo całą dobę, ale w dni robocze 7:00–22:00 dochodzi opłata
mocowa od kWh (0,2194 zł/kWh netto w 2026, w 2027 inna w każdym kwartale: 0,1925–0,2141).
Dlatego C11 ma dwie strefy: **godziny opłaty mocowej** i **pozostałe godziny**. Opłata stała
sieciowa to 7,41 zł (od 2027 7,58 zł) × moc umowna miesięcznie. Integracja nie liczy opłat za
energię bierną ani za przekroczenie mocy umownej.

## Ceny na 2027

Dystrybucja według taryfy Enea Operator na 2027. Nowej taryfy sprzedaży Enea Sprzedaż URE
jeszcze nie zatwierdził (stan na 18.12.2026) — do tego czasu obowiązuje dotychczasowa, więc
w G11, G12 i G12w cena energii i abonament sprzedawcy są takie jak w grudniu 2026. Gdy nowa
taryfa wejdzie w życie, wyjdzie aktualizacja integracji.

C11 liczy energię z taryfy Enea Sprzedaż dla firm, obowiązującej od 1.12.2026
(1,0590 zł/kWh z akcyzą, obsługa handlowa 40 zł/mies.).

## Ceny z lat 2024–2025

Od 1 lipca 2024 do końca 2025 obowiązywała cena maksymalna **0,5000 zł/kWh netto**, bez limitu
zużycia. Integracja ma dla tych miesięcy cenę po jej zastosowaniu: 0,5000 tam, gdzie cena
z taryfy była wyższa (G11, dzień w G12, szczyt w G12w), a taryfową w tańszych strefach.

W G12 i G12w Enea stosowała cenę maksymalną w skali miesiąca: gdy średnia cena z taryfy
w miesiącu była niższa niż 0,5000, płaciło się ceny z taryfy we wszystkich strefach. Integracja
nie zna Twojego zużycia, więc w takich miesiącach — gdy w tańszej strefie zużyłeś zdecydowaną
większość energii, np. grzejąc nocą — **zaniża** koszt.

Ceny sprzed lipca 2024 nie są obsługiwane: wcześniejsze mrożenia zależały od rocznych limitów
zużycia i uprawnień odbiorcy. Więcej w [`docs/decyzje-ure/`](docs/decyzje-ure/README.md),
razem z tekstami decyzji Prezesa URE.

## Współtworzenie

Jak uruchomić testy, dodać nowe ceny i przygotować pull request — zob.
[CONTRIBUTING.md](CONTRIBUTING.md).

## Podziękowania

Napisane przy pomocy [Claude Code](https://claude.com/product/claude-code).

## Prawa autorskie

Logo Enea pochodzi z oficjalnej teczki prasowej Enea S.A.: [media.enea.pl/teczka-prasowa/logotypy](https://media.enea.pl/teczka-prasowa/logotypy). Wszelkie prawa do logotypu należą do Enea S.A.
