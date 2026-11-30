# Peaboo-Daten

Offline-Paket für die iOS-App **Peaboo**: alle in Deutschland, Österreich und der Schweiz verkauften Produkte aus
[Open Food Facts](https://world.openfoodfacts.org), die eine Zutatenliste oder eine
vegan/vegetarisch-Einstufung haben – gekürzt auf das, was Peaboo zum Prüfen braucht.

Download (immer der neueste Stand):

- Paket: `https://github.com/binaryscream/peaboo-daten/releases/download/aktuell/peaboo-dach.sqlite.zlib`
- Stand und Größe: `https://github.com/binaryscream/peaboo-daten/releases/download/aktuell/stand.json`

## Wie es gebaut wird

`bauen.py` liest den täglichen Parquet-Export von Open Food Facts (der Job lädt ihn vorher am Stück herunter,
weil Hugging Face viele Teilabfragen drosselt)
([Hugging Face: openfoodfacts/product-database](https://huggingface.co/datasets/openfoodfacts/product-database))
mit DuckDB, filtert nach `en:germany`, `en:austria` und `en:switzerland` und schreibt eine SQLite-Datenbank:

- Tabelle `produkte(code, daten)`: `daten` ist das Produkt als JSON im Format der Open-Food-Facts-API
  (`{"status":1,"product":{…}}`), einzeln Raw-DEFLATE-komprimiert.
- Eindeutig pflanzliche Zutaten werden weggelassen (ändern nie ein Urteil); E-Nummern und Alkohol-Hinweise bleiben.
- Tabelle `stand`: Datum, Anzahl, Länder.

Die ganze Datei ist zusätzlich Raw-DEFLATE-komprimiert (`.zlib`, in iOS mit dem Compression-Framework entpackbar).

Der GitHub-Actions-Job `.github/workflows/paket.yml` läuft jeden Montag und ersetzt die Dateien im Release
`aktuell`. Manuell starten: Actions → „Paket bauen“ → „Run workflow“.

Hinweis: GitHub pausiert zeitgesteuerte Jobs, wenn ein Repo 60 Tage lang keine Commits bekommt. Dann den Job
einmal manuell starten oder einen Commit machen.

Lokal testen:

```bash
pip install duckdb
python bauen.py --probe 3000                          # Probe direkt von Hugging Face
python bauen.py --quelle food.parquet                 # komplett aus einer lokalen Kopie
```

## Lizenz

- **Daten:** © Open Food Facts-Mitwirkende, [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
  Einzelne Inhalte: [Database Contents License](https://opendatacommons.org/licenses/dbcl/1-0/).
  Das Paket ist eine abgeleitete Datenbank und steht ebenfalls unter ODbL.
- **Skript und Job:** MIT, siehe `LICENSE`.
