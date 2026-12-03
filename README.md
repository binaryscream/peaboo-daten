# Peaboo-Daten

Offline-Paket für die iOS-App **Peaboo**: alle in Deutschland, Österreich und der Schweiz verkauften Produkte aus
[Open Food Facts](https://world.openfoodfacts.org), die eine Zutatenliste oder eine
vegan/vegetarisch-Einstufung haben – gekürzt auf das, was Peaboo zum Prüfen braucht.

Download (immer der neueste Stand):

- Paket: `https://github.com/binaryscream/peaboo-daten/releases/download/aktuell/peaboo-dach.sqlite.zlib`
- Stand und Größe: `https://github.com/binaryscream/peaboo-daten/releases/download/aktuell/stand.json`

## Wie es gebaut wird

`bauen.py` liest den nächtlichen Gesamtexport von Open Food Facts
(`https://static.openfoodfacts.org/data/openfoodfacts-products.jsonl.gz`, ~14 GB gepackt) als Datenstrom
von stdin, nimmt alle Produkte mit `en:germany`, `en:austria` oder `en:switzerland` und schreibt eine
SQLite-Datenbank:

- Tabelle `produkte(code, daten)`: `daten` ist das Produkt als JSON im Format der Open-Food-Facts-API
  (`{"status":1,"product":{…}}`), einzeln Raw-DEFLATE-komprimiert.
- Auch Produkte ohne Zutatenliste (dann nur Name, Marke, Siegel, Allergene).
- Eindeutig pflanzliche Zutaten werden weggelassen (ändern nie ein Urteil); E-Nummern und Alkohol-Hinweise bleiben.
- Tabelle `stand`: Datum, Anzahl, Länder.

Die ganze Datei ist zusätzlich Raw-DEFLATE-komprimiert (`.zlib`, in iOS mit dem Compression-Framework entpackbar).
Bei weniger als 50.000 Produkten bricht das Skript ab, statt ein unvollständiges Paket zu veröffentlichen.

Früher kam die Quelle aus dem Parquet-Export auf Hugging Face – der war aber unvollständig
(von 9 Stichproben mit Zutatenliste fehlten 5).

Der GitHub-Actions-Job `.github/workflows/paket.yml` läuft jeden Montag und ersetzt die Dateien im Release
`aktuell`. Manuell starten: Actions → „Paket bauen“ → „Run workflow“. Mit der Eingabe „suche“ (Barcodes,
kommagetrennt) zeigt er stattdessen nur, wie diese Produkte im Export stehen.

Hinweis: GitHub pausiert zeitgesteuerte Jobs, wenn ein Repo 60 Tage lang keine Commits bekommt. Dann den Job
einmal manuell starten oder einen Commit machen.

Lokal testen (nur der Anfang des Exports):

```bash
curl -sL -r 0-120000000 https://static.openfoodfacts.org/data/openfoodfacts-products.jsonl.gz \
  | gzip -dc 2>/dev/null | python bauen.py --probe 3000
```

## Lizenz

- **Daten:** © Open Food Facts-Mitwirkende, [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
  Einzelne Inhalte: [Database Contents License](https://opendatacommons.org/licenses/dbcl/1-0/).
  Das Paket ist eine abgeleitete Datenbank und steht ebenfalls unter ODbL.
- **Skript und Job:** MIT, siehe `LICENSE`.

## Roadmap

`docs/roadmap.json` ist die Roadmap der App: Die App lädt sie (Einstellungen → Community → Roadmap) und
`docs/roadmap.html` zeigt sie im Web an (https://binaryscream.github.io/peaboo-daten/roadmap.html).
Ändern = diese Datei bearbeiten und committen, kein App-Update nötig. Aufbau: `stand` (Datum), `einleitung`,
`abschnitte` mit `titel`, `symbol` (SF-Symbol-Name für die App) und `eintraege` (`titel`, `text`).
