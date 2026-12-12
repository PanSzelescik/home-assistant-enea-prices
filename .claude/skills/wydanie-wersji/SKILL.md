---
name: wydanie-wersji
description: Wydanie nowej wersji enea_prices — podbicie wersji (manifest.json, pyproject.toml, uv.lock), testy przed commitem, gh release, notatki po polsku, zip dla Marketplace. Użyj, gdy użytkownik prosi o release, wydanie albo tag vX.Y.Z.
---

# Wydanie wersji enea_prices

1. Podbij `version` w `custom_components/enea_prices/manifest.json`, `pyproject.toml` **i `uv.lock`**
   (wpis `home-assistant-enea-prices`). W locku edytuj tę jedną linię — `uv lock` dorzuca niezwiązane wheele.
   CI używa `uv run --locked` i pada przy nieaktualnym locku (v0.5.5 wyszło z lockiem na 0.5.4).
2. Sprawdź lokalnie: `uv lock --check` i `uv run --locked pytest -q`. Zmiana tabel taryf lub modelu →
   także testy repo `enea` (`cd ../home-assistant-enea && uv run --locked pytest -q`).
   `.venv` jest zbudowany na interpreterze z repo `enea`; gdy się zepsuje, odtwórz bez pytania:
   `uv venv --clear --python /c/Git/home-assistant-enea/.venv/Scripts/python.exe .venv && uv sync --locked --group dev`.
3. `git commit -m "Release vX.Y.Z"` i `git push`.
4. `gh release create vX.Y.Z --title "vX.Y.Z" --generate-notes`.
5. Notatki wydania **po polsku**, dla użytkownika: `## Nowości` (albo `## Poprawki`) z podsekcjami
   `### Funkcja (#issue)`, `## Co warto wiedzieć`, opcjonalnie `## Dla współtwórców`, na końcu
   wygenerowane `## What's Changed` i `**Full Changelog**`. Usuń sekcję `## New Contributors`
   (fałszywie przypisuje autorowi „pierwszy wkład”). Bez podziękowań, chyba że użytkownik poprosi.
   Ton — jak w poprzednim wydaniu (`gh release view`). Popraw przez `gh release edit --notes-file`.
6. Workflow `release.yaml` dołącza do wydania `enea_prices.zip` (zawartość `custom_components/enea_prices/`).
   Marketplace (przed HA 2026.11 HACS) instaluje z niego integrację (`zip_release` w `hacs.json`) i liczy
   jego pobrania. Workflow kończy się błędem, gdy `version` w `manifest.json` nie odpowiada tagowi — wtedy
   popraw wersję i uruchom go ręcznie (`gh workflow run release.yaml -f tag=vX.Y.Z`).
