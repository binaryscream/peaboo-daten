"""Baut das Offline-Paket für die App Peaboo aus dem offiziellen Export von Open Food Facts.

Quelle: der nächtliche Gesamtexport https://static.openfoodfacts.org/data/openfoodfacts-products.jsonl.gz
(eine Zeile JSON je Produkt, gleiches Format wie die API). Das Skript liest ihn als Datenstrom von stdin,
damit die ~14 GB (gepackt) nie auf der Platte landen:

    curl -L https://static.openfoodfacts.org/data/openfoodfacts-products.jsonl.gz | gzip -dc | python bauen.py

Aufgenommen werden alle Produkte, die in Deutschland, Österreich oder der Schweiz verkauft werden – auch solche
ohne Zutatenliste (dann nur Name, Marke, Siegel, Allergene). So kann die App offline wenigstens sagen,
um welches Produkt es geht, und das Fotografieren der Zutatenliste anbieten.

(Früher kam die Quelle von Hugging Face; dieser Parquet-Export war aber unvollständig – von 9 Stichproben
mit Zutatenliste fehlten 5.)

Ausgabe (im Ordner `ausgabe/`):
  peaboo-dach.sqlite.zlib  SQLite-Datenbank, Raw-DEFLATE-komprimiert (in iOS mit Compression/.zlib entpackbar)
  stand.json               Stand, Anzahl Produkte, Größen

Jedes Produkt wird als JSON im Format der Open-Food-Facts-API gespeichert ({"status":1,"product":{…}}),
gekürzt auf die Felder, die Peaboo für die Prüfung braucht, und einzeln Raw-DEFLATE-komprimiert
(Spalte `daten`, BLOB). So bleibt die Datenbank auf dem iPhone klein, und die App liest Paket und API gleich.

Eindeutig pflanzliche Zutaten (Open Food Facts: vegan und vegetarisch „yes“) werden weggelassen – sie ändern
nie ein Urteil. Ausnahmen: E-Nummern und Alkohol-Hinweise, für die Peaboo eigene Regeln hat. Bleibt keine
Zutat übrig, steht ein Platzhalter `peaboo:rest-pflanzlich` drin (wie in der App beim Foto-Lesen).

Weitere Aufrufe:
  … | python bauen.py --probe 3000          nur die ersten 3000 passenden Produkte (zum Testen)
  … | python bauen.py --suche 4066600204404  Fehlersuche: wie steht ein Barcode im Export? (kein Paket)
"""

import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
import zlib

LAENDER = ["en:germany", "en:austria", "en:switzerland"]
LAENDER_BYTES = tuple(f'"{land}"'.encode() for land in LAENDER)
AUSGABE = "ausgabe"
DATENBANK = os.path.join(AUSGABE, "peaboo-dach.sqlite")
PAKET = DATENBANK + ".zlib"

# Nur Siegel, die für die Prüfung zählen (vegan/vegetarisch/laktosefrei).
SIEGEL_BEGRIFFE = ("vegan", "vegetarian", "lactose")

# Muss zu Allergiepruefung.alkoholBegriffe in der App passen.
ALKOHOL_BEGRIFFE = ("alcohol", "ethanol", "wine", "rum", "liqueur", "spirit", "brandy", "beer", "whisky",
                    "vodka", "cognac", "sherry", "port-wine", "sake")
PLATZHALTER = {"id": "peaboo:rest-pflanzlich", "vegan": "yes", "vegetarian": "yes"}


def erster_text(*werte):
    for wert in werte:
        if isinstance(wert, str) and wert.strip():
            return wert.strip()
    return None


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
        if not isinstance(z, dict) or not relevant(z):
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


GETRAENKE_KATEGORIEN = {"en:wines", "en:beers", "en:ciders"}


def liste(wert):
    return [w for w in wert if isinstance(w, str)] if isinstance(wert, list) else []


def produkt_eintrag(p):
    """Gekürztes, komprimiertes Produkt – oder None, wenn es nichts Brauchbares enthält."""
    zutaten = p.get("ingredients") if isinstance(p.get("ingredients"), list) else []
    gekuerzt = zutaten_kuerzen(zutaten)
    if zutaten and not gekuerzt:
        gekuerzt = [PLATZHALTER]
    produkt = {
        "product_name": erster_text(p.get("product_name_de"), p.get("product_name")),
        "brands": erster_text(p.get("brands")),
        "ingredients": gekuerzt,
        "ingredients_text": erster_text(p.get("ingredients_text_de"), p.get("ingredients_text")),
        "ingredients_analysis_tags": liste(p.get("ingredients_analysis_tags")),
        "labels_tags": [s for s in liste(p.get("labels_tags")) if any(b in s for b in SIEGEL_BEGRIFFE)],
        "traces_tags": liste(p.get("traces_tags")),
        "allergens_tags": liste(p.get("allergens_tags")),
        # Nur die Getränkearten, für die die App einen Hinweis zeigt (Klärung mit Gelatine/Fischblase).
        "categories_tags": [k for k in liste(p.get("categories_tags")) if k in GETRAENKE_KATEGORIEN],
    }
    produkt = {k: v for k, v in produkt.items() if v not in (None, [], "")}
    if not produkt:
        return None
    roh = json.dumps({"status": 1, "product": produkt}, ensure_ascii=False, separators=(",", ":")).encode()
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    return packer.compress(roh) + packer.flush()


def produkte_aus_stdin():
    """Passende Produkte aus dem JSONL-Datenstrom. Zeilen ohne einen der Ländernamen werden ohne JSON-Parsing
    übersprungen – das macht den Lauf schnell genug."""
    for zeile in sys.stdin.buffer:
        if not any(land in zeile for land in LAENDER_BYTES):
            continue
        try:
            p = json.loads(zeile)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue  # z. B. abgeschnittene letzte Zeile bei Proben
        if not isinstance(p, dict) or not p.get("code"):
            continue
        if set(liste(p.get("countries_tags"))) & set(LAENDER):
            yield p


def suchen(codes):
    """Fehlersuche: Wie steht ein Barcode im Export?"""
    gesucht = set(codes)
    for zeile in sys.stdin.buffer:
        if not any(c.encode() in zeile for c in gesucht):
            continue
        try:
            p = json.loads(zeile)
        except json.JSONDecodeError:
            continue
        if p.get("code") in gesucht:
            print(f"{p['code']}: Länder={p.get('countries_tags')} | Zutaten={len(p.get('ingredients') or [])} | "
                  f"Analyse={p.get('ingredients_analysis_tags')} | geändert={p.get('last_modified_t')}", flush=True)
            gesucht.discard(p["code"])
            if not gesucht:
                return
    for code in sorted(gesucht):
        print(f"{code}: nicht im Export")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", type=int, help="nur so viele Produkte (zum Testen)")
    parser.add_argument("--suche", help="Barcodes (kommagetrennt): zeigen, wie sie im Export stehen, kein Paket bauen")
    args = parser.parse_args()

    if args.suche:
        suchen([c.strip() for c in args.suche.split(",") if c.strip()])
        return

    os.makedirs(AUSGABE, exist_ok=True)
    for datei in (DATENBANK, PAKET):
        if os.path.exists(datei):
            os.remove(datei)

    db = sqlite3.connect(DATENBANK)
    db.execute("CREATE TABLE produkte (code TEXT PRIMARY KEY, daten BLOB NOT NULL) WITHOUT ROWID")
    db.execute("CREATE TABLE stand (schluessel TEXT PRIMARY KEY, wert TEXT)")

    anzahl = mit_zutaten = 0
    stapel = []
    for p in produkte_aus_stdin():
        eintrag = produkt_eintrag(p)
        if eintrag is None:
            continue
        stapel.append((p["code"], eintrag))
        anzahl += 1
        if p.get("ingredients"):
            mit_zutaten += 1
        if len(stapel) >= 5000:
            db.executemany("INSERT OR REPLACE INTO produkte VALUES (?, ?)", stapel)
            stapel.clear()
            if anzahl % 50000 == 0:
                print(f"{anzahl} Produkte …", flush=True)
        if args.probe and anzahl >= args.probe:
            break
    db.executemany("INSERT OR REPLACE INTO produkte VALUES (?, ?)", stapel)

    anzahl = db.execute("SELECT count(*) FROM produkte").fetchone()[0]  # ohne doppelte Barcodes
    if not args.probe and anzahl < 50000:
        sys.exit(f"Nur {anzahl} Produkte – der Export ist vermutlich unvollständig. Paket wird nicht veröffentlicht.")

    stand = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.executemany("INSERT INTO stand VALUES (?, ?)",
                   [("stand", stand), ("anzahl", str(anzahl)), ("laender", ",".join(LAENDER))])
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
        "mitZutaten": mit_zutaten,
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
