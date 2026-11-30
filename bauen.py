"""Baut das Offline-Paket für die App Peaboo aus dem Export von Open Food Facts.

Quelle: der tägliche Parquet-Export von Open Food Facts auf Hugging Face
(openfoodfacts/product-database, food.parquet). Gefiltert werden Produkte, die in Deutschland,
Österreich oder der Schweiz verkauft werden und eine Zutatenliste oder eine vegan/vegetarisch-Einstufung haben.

Ausgabe (im Ordner `ausgabe/`):
  peaboo-dach.sqlite.zlib  SQLite-Datenbank, Raw-DEFLATE-komprimiert (in iOS mit Compression/.zlib entpackbar)
  stand.json             Stand, Anzahl Produkte, Größen

Jedes Produkt wird als JSON im Format der Open-Food-Facts-API gespeichert ({"status":1,"product":{…}}),
gekürzt auf die Felder, die Peaboo für die Prüfung braucht, und einzeln Raw-DEFLATE-komprimiert
(Spalte `daten`, BLOB). So bleibt die Datenbank auf dem iPhone klein, und die App liest Paket und API gleich.

Eindeutig pflanzliche Zutaten (Open Food Facts: vegan und vegetarisch „yes“) werden weggelassen – sie ändern
nie ein Urteil. Ausnahmen: E-Nummern und Alkohol-Hinweise, für die Peaboo eigene Regeln hat. Bleibt keine
Zutat übrig, steht ein Platzhalter `peaboo:rest-pflanzlich` drin (wie in der App beim Foto-Lesen).

Aufruf:  python bauen.py --quelle food.parquet   (lokale Kopie, so macht es der automatische Lauf)
         python bauen.py               (liest direkt von Hugging Face – nur für kleine Proben,
                                        bei vollen Läufen drosselt Hugging Face die vielen Teilabfragen)
         python bauen.py --probe 3000  (nur die ersten 3000 passenden Produkte, zum Testen)
"""

import argparse
import datetime as dt
import json
import os
import sqlite3
import zlib

import duckdb

QUELLE = "https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet"
LAENDER = ["en:germany", "en:austria", "en:switzerland"]
AUSGABE = "ausgabe"
DATENBANK = os.path.join(AUSGABE, "peaboo-dach.sqlite")
PAKET = DATENBANK + ".zlib"

# Nur Siegel, die für die Prüfung zählen (vegan/vegetarisch/laktosefrei).
SIEGEL_BEGRIFFE = ("vegan", "vegetarian", "lactose")

# Muss zu Allergiepruefung.alkoholBegriffe in der App passen.
ALKOHOL_BEGRIFFE = ("alcohol", "ethanol", "wine", "rum", "liqueur", "spirit", "brandy", "beer", "whisky",
                    "vodka", "cognac", "sherry", "port-wine", "sake")
PLATZHALTER = {"id": "peaboo:rest-pflanzlich", "vegan": "yes", "vegetarian": "yes"}


def text_in_sprache(eintraege, bevorzugt=("de", "main")):
    """product_name / ingredients_text sind Listen von {lang, text}; deutsch bevorzugen."""
    if not eintraege:
        return None
    nach_sprache = {e["lang"]: e["text"] for e in eintraege if e.get("text")}
    for sprache in bevorzugt:
        if nach_sprache.get(sprache):
            return nach_sprache[sprache].strip()
    return next(iter(nach_sprache.values()), None)


def relevant(z):
    """Kann diese Zutat ein Urteil beeinflussen?"""
    if z.get("vegan") != "yes" or z.get("vegetarian") != "yes" or z.get("ingredients"):
        return True
    schluessel = (z.get("id") or "").split(":", 1)[-1]
    if len(schluessel) > 1 and schluessel[0] == "e" and schluessel[1].isdigit():
        return True
    return any(b in schluessel for b in ALKOHOL_BEGRIFFE)


def zutaten_kuerzen(zutaten):
    """Nur, was die Prüfung braucht. Den Text behalten wir nur bei Zutaten, die nicht sicher vegan sind
    (die können in der Begründung auftauchen) – das spart viel Platz."""
    ergebnis = []
    for z in zutaten or []:
        if not relevant(z):
            continue
        k = {"id": z.get("id")}
        for feld in ("vegan", "vegetarian"):
            if z.get(feld):
                k[feld] = z[feld]
        if z.get("vegan") != "yes" and z.get("text"):
            k["text"] = z["text"].replace("_", "")  # Allergen-Markierung von Open Food Facts
        if z.get("ingredients"):
            k["ingredients"] = zutaten_kuerzen(z["ingredients"])
        ergebnis.append(k)
    return ergebnis


def produkt_json(zeile):
    code, namen, marken, zutaten_json, zutatentexte, analyse, siegel, spuren, allergene = zeile
    try:
        zutaten = json.loads(zutaten_json) if zutaten_json else []
    except json.JSONDecodeError:
        zutaten = []
    gekuerzt = zutaten_kuerzen(zutaten)
    if zutaten and not gekuerzt:
        gekuerzt = [PLATZHALTER]
    produkt = {
        "product_name": text_in_sprache(namen),
        "brands": marken,
        "ingredients": gekuerzt,
        "ingredients_text": text_in_sprache(zutatentexte),
        "ingredients_analysis_tags": analyse or [],
        "labels_tags": [s for s in (siegel or []) if any(b in s for b in SIEGEL_BEGRIFFE)],
        "traces_tags": spuren or [],
        "allergens_tags": allergene or [],
    }
    # Leere Felder weglassen
    produkt = {k: v for k, v in produkt.items() if v not in (None, [], "")}
    roh = json.dumps({"status": 1, "product": produkt}, ensure_ascii=False, separators=(",", ":")).encode()
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    return code, packer.compress(roh) + packer.flush()


def suchen(quelle, codes):
    """Fehlersuche: Warum ist ein Produkt (nicht) im Paket?"""
    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs;")
    zeilen = con.execute(f"""
        SELECT code, countries_tags, length(ingredients) AS zutaten_laenge, ingredients_analysis_tags,
               last_modified_t, list_has_any(countries_tags, {LAENDER!r}) AS land_passt
        FROM read_parquet('{quelle}') WHERE code IN ({",".join("?" * len(codes))})
    """, codes).fetchall()
    gefunden = {z[0] for z in zeilen}
    for z in zeilen:
        print(f"{z[0]}: Länder={z[1]} | Zutaten-JSON={z[2]} Zeichen | Analyse={z[3]} | geändert={z[4]} | Land passt={z[5]}")
    for code in codes:
        if code not in gefunden:
            print(f"{code}: nicht im Export")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", type=int, help="nur so viele Produkte (zum Testen)")
    parser.add_argument("--quelle", default=QUELLE, help="Pfad oder URL der food.parquet")
    parser.add_argument("--suche", help="Barcodes (kommagetrennt): zeigen, wie sie im Export stehen, kein Paket bauen")
    args = parser.parse_args()

    if args.suche:
        suchen(args.quelle, [c.strip() for c in args.suche.split(",") if c.strip()])
        return

    os.makedirs(AUSGABE, exist_ok=True)
    for datei in (DATENBANK, PAKET):
        if os.path.exists(datei):
            os.remove(datei)

    con = duckdb.connect()
    con.sql("INSTALL httpfs; LOAD httpfs;")
    abfrage = f"""
        SELECT code, product_name, brands, ingredients, ingredients_text,
               ingredients_analysis_tags, labels_tags, traces_tags, allergens_tags
        FROM read_parquet('{args.quelle}')
        WHERE list_has_any(countries_tags, {LAENDER!r})
          AND code IS NOT NULL
          AND ((ingredients IS NOT NULL AND ingredients <> '[]') OR len(ingredients_analysis_tags) > 0)
    """
    if args.probe:
        abfrage += f" LIMIT {args.probe}"

    db = sqlite3.connect(DATENBANK)
    db.execute("CREATE TABLE produkte (code TEXT PRIMARY KEY, daten BLOB NOT NULL) WITHOUT ROWID")
    db.execute("CREATE TABLE stand (schluessel TEXT PRIMARY KEY, wert TEXT)")

    anzahl = 0
    ergebnis = con.execute(abfrage)
    while True:
        zeilen = ergebnis.fetchmany(5000)
        if not zeilen:
            break
        db.executemany("INSERT OR REPLACE INTO produkte VALUES (?, ?)", (produkt_json(z) for z in zeilen))
        anzahl += len(zeilen)
        print(f"{anzahl} Produkte …", flush=True)

    stand = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.executemany("INSERT INTO stand VALUES (?, ?)", [("stand", stand), ("anzahl", str(anzahl)), ("laender", ",".join(LAENDER))])
    db.commit()
    db.execute("VACUUM")
    db.close()

    # Raw DEFLATE (wbits=-15): genau das Format, das Apples Compression-Framework als „zlib“ entpackt.
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    with open(DATENBANK, "rb") as ein, open(PAKET, "wb") as aus:
        while block := ein.read(1 << 20):
            aus.write(packer.compress(block))
        aus.write(packer.flush())

    info = {
        "stand": stand,
        "anzahl": anzahl,
        "laender": LAENDER,
        "groesse": os.path.getsize(PAKET),
        "groesseEntpackt": os.path.getsize(DATENBANK),
        "datei": os.path.basename(PAKET),
        "quelle": "Open Food Facts (ODbL), https://world.openfoodfacts.org",
    }
    with open(os.path.join(AUSGABE, "stand.json"), "w") as f:
        json.dump(info, f, indent=2)
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
