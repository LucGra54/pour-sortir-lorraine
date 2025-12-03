import csv
import os
import re
import time
from datetime import datetime
from urllib.parse import urlparse, urljoin, parse_qs

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------
# CONFIG
# ---------------------------------------------------------

INPUT_CSV = "evenements_poursortir_meurthe_et_moselle.csv"
OUTPUT_CSV = "evenements_poursortir_meurthe_et_moselle_clean_v2.csv"

CSV_ENCODING = "cp1252"
CSV_DELIMITER = ";"

USER_AGENT = (
    "AppliTourismeLuc/1.0 (+https://poursortir.com/ ; script local projet pilote)"
)

HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9",
    "Referer": "https://poursortir.com/"
}

SLEEP_BETWEEN_CALLS = 0.8  # éviter de marteler le site


# ---------------------------------------------------------
# OUTILS DATES
# ---------------------------------------------------------

DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")

def parse_date_fr(s: str) -> str | None:
    """
    Parse une date au format jj/mm/aaaa et renvoie 'aaaa-mm-jj'.
    """
    m = DATE_RE.search(s)
    if not m:
        return None
    j, mth, an = m.groups()
    try:
        d = datetime(int(an), int(mth), int(j))
        return d.strftime("%Y-%m-%d")
    except ValueError:
        return None


def parse_date_range(text: str) -> tuple[str | None, str | None]:
    """
    Parse les textes de type :
      - 'Du 06/12/2025 au 07/12/2025'
      - 'le 30/11/2025'
      - 'jusqu'au 03/01/2026' etc.
    Renvoie (date_debut, date_fin) au format ISO 'aaaa-mm-jj'.
    """
    if not text:
        return (None, None)

    t = text.strip().lower()

    # 'du xx/xx/xxxx au yy/yy/yyyy'
    m = re.search(r"du\s+(\d{1,2}/\d{1,2}/\d{4}).*?au\s+(\d{1,2}/\d{1,2}/\d{4})", t)
    if m:
        d1 = parse_date_fr(m.group(1))
        d2 = parse_date_fr(m.group(2))
        return (d1, d2)

    # 'le xx/xx/xxxx'
    m = re.search(r"le\s+(\d{1,2}/\d{1,2}/\d{4})", t)
    if m:
        d = parse_date_fr(m.group(1))
        return (d, d)

    # 'jusqu'au xx/xx/xxxx'
    m = re.search(r"jusqu[’']au\s+(\d{1,2}/\d{1,2}/\d{4})", t)
    if m:
        d2 = parse_date_fr(m.group(1))
        # début inconnu -> None
        return (None, d2)

    # sinon : prend la première date trouvée
    d1 = parse_date_fr(t)
    return (d1, d1)


# ---------------------------------------------------------
# SCRAP HTML
# ---------------------------------------------------------

def fetch_html(url: str) -> str | None:
    try:
        resp = requests.get(url, headers=HTTP_HEADERS, timeout=20)
        resp.raise_for_status()
        return resp.text
    except requests.RequestException as e:
        print(f"   [HTTP ERREUR] {url} : {e}")
        return None


def extract_full_description(soup: BeautifulSoup) -> str | None:
    """
    Essaie de retrouver le texte complet de description de l'événement.
    On teste plusieurs sélecteurs possibles.
    """
    candidates = [
        ".event-description",
        ".event__description",
        ".fiche__description",
        ".article__body",
        ".article-body",
        ".description",
    ]

    for sel in candidates:
        node = soup.select_one(sel)
        if node:
            txt = " ".join(node.stripped_strings)
            if txt:
                return txt

    # fallback : chercher un bloc où il y a 'Description' en titre
    for h in soup.find_all(["h2", "h3"]):
        if "description" in (h.get_text(strip=True).lower()):
            # prendre les paragraphes suivants
            parts = []
            sib = h.find_next_sibling()
            while sib and sib.name in ["p", "div"]:
                parts.extend(list(sib.stripped_strings))
                sib = sib.find_next_sibling()
            if parts:
                return " ".join(parts)

    return None


COORD_RE = re.compile(r"(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)")


def extract_lat_lon_from_plan_link(soup: BeautifulSoup) -> tuple[float | None, float | None]:
    """
    Cherche un lien 'Voir le plan d'accès' pointant vers Google Maps
    et tente d'en extraire (lat, lon).
    """
    # 1) Lien dont le texte contient 'plan d'accès'
    link = None
    for a in soup.find_all("a"):
        txt = (a.get_text() or "").lower()
        if "plan d'accès" in txt or "plan d’accès" in txt or "plan d'acces" in txt:
            link = a
            break

    if not link or not link.get("href"):
        return (None, None)

    href = link["href"]

    # Si le href est relatif, on le laissait traiter plus tôt via urljoin si besoin,
    # mais en général c'est un lien absolu Google Maps.
    # On cherche "lat,lon" dans l'URL complète
    m = COORD_RE.search(href)
    if m:
        try:
            lat = float(m.group(1))
            lon = float(m.group(2))
            return (lat, lon)
        except ValueError:
            pass

    # Sinon on tente via les paramètres ?q=lat,lon ou &q=
    parsed = urlparse(href)
    q = parse_qs(parsed.query)
    if "q" in q:
        for v in q["q"]:
            m2 = COORD_RE.search(v)
            if m2:
                try:
                    lat = float(m2.group(1))
                    lon = float(m2.group(2))
                    return (lat, lon)
                except ValueError:
                    continue

    return (None, None)


# ---------------------------------------------------------
# MAIN
# ---------------------------------------------------------

def main():
    print(f"[*] Ouverture du CSV source : {INPUT_CSV}")
    with open(INPUT_CSV, "r", encoding=CSV_ENCODING, newline="") as fin:
        reader = csv.DictReader(fin, delimiter=CSV_DELIMITER)
        rows = []
        fieldnames = reader.fieldnames or []

        for idx, row in enumerate(reader, start=1):
            # Supprime les colonnes 'anonymes' éventuelles (clé None)
            if None in row:
                row.pop(None, None)
            rows.append(row)

    # Ajout des nouvelles colonnes si elles n'existent pas
    for col in ["date_debut", "date_fin"]:
        if col not in fieldnames:
            fieldnames.append(col)

    total = len(rows)
    print(f"[*] Nombre d'événements : {total}")

    for idx, row in enumerate(rows, start=1):
        id_local = (row.get("id_local") or "").strip()
        url = (row.get("url_officielle") or "").strip()
        date_quand_ou = (row.get("date_quand_ou") or "").strip()

        print(f"\n=== Événement {idx}/{total} : {id_local or '(sans id)'}")

        # 1) DATES
        d_start, d_end = parse_date_range(date_quand_ou)
        row["date_debut"] = d_start or ""
        row["date_fin"] = d_end or ""

        # 2) SCRAP PAGE DETAIL
        if not url:
            print("   [INFO] pas d'URL, impossible de nettoyer description/coords.")
            continue

        html = fetch_html(url)
        if not html:
            continue

        soup = BeautifulSoup(html, "html.parser")

        # 2a) description complète
        full_desc = extract_full_description(soup)
        if full_desc:
            print("   [OK] Description complète récupérée.")
            # on remplace description_detail, et éventuellement description_listing si très courte
            row["description_detail"] = full_desc
            short = (row.get("description_listing") or "").strip()
            if len(short) < 40:  # heuristique : trop court => remplacer
                row["description_listing"] = full_desc[:250] + "…" if len(full_desc) > 250 else full_desc
        else:
            print("   [INFO] Impossible de récupérer une description détaillée.")

        # 2b) coordonnées depuis "Voir le plan d'accès"
        lat_new, lon_new = extract_lat_lon_from_plan_link(soup)
        if lat_new is not None and lon_new is not None:
            print(f"   [OK] Coordonnées trouvées : {lat_new}, {lon_new}")
            row["lat"] = str(lat_new)
            row["lon"] = str(lon_new)
        else:
            print("   [INFO] Pas de coordonnées trouvées dans le 'plan d'accès'.")

        time.sleep(SLEEP_BETWEEN_CALLS)

    # Écriture du fichier nettoyé
    print(f"\n[*] Écriture du CSV nettoyé : {OUTPUT_CSV}")
    with open(OUTPUT_CSV, "w", encoding=CSV_ENCODING, newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames, delimiter=CSV_DELIMITER)
        writer.writeheader()
        writer.writerows(rows)

    print("[*] Terminé. Nouveau fichier prêt :", OUTPUT_CSV)


if __name__ == "__main__":
    main()
