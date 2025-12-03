#!/usr/bin/env python
# -*- coding: cp1252 -*-

"""
Nettoyage du CSV PourSortir :
- Recalcule lat/lon à partir de l'adresse + ville via Nominatim (OSM),
  en forçant Meurthe-et-Moselle, Grand Est, France dans la requête.
- Remplit / corrige date_debut et date_fin à partir des textes de date.
- Récupère la description complète depuis la page détaillée (url_officielle)
  et remplace description_listing par ce texte complet.

Entrée :  evenements_poursortir_meurthe_et_moselle.csv
Sortie :  evenements_poursortir_meurthe_et_moselle_clean.csv
"""

import csv
import re
import time
from datetime import datetime
from typing import Optional, Tuple, List

import requests
from bs4 import BeautifulSoup

# ========= PARAMÈTRES GÉNÉRAUX =========

INPUT_CSV = "evenements_poursortir_meurthe_et_moselle.csv"
OUTPUT_CSV = "evenements_poursortir_meurthe_et_moselle.csv"

CSV_ENCODING = "cp1252"
CSV_DELIMITER = ";"  # si ton fichier est séparé par des ';'

# Si True : on recalcule lat/lon même si elles sont déjà remplies
REGEOCODE_IF_ALREADY_PRESENT = True

# Nominatim (OpenStreetMap)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "PourSortirLorraine/0.1 (contact: grandcolasl@gmail.com)"

HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Referer": "https://poursortir.com/",
}

# En-têtes pour les requêtes vers les pages PourSortir (HTML)
POURSORTIR_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://poursortir.com/",
}

SLEEP_BETWEEN_CALLS = 1.1  # secondes entre requêtes (respect Nominatim)


# ========= OUTILS DATES =========

FRENCH_MONTHS = {
    "janvier": 1,
    "janv.": 1,
    "janv": 1,
    "février": 2,
    "fevrier": 2,
    "févr.": 2,
    "fevr.": 2,
    "févr": 2,
    "mars": 3,
    "avril": 4,
    "avr.": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "juil.": 7,
    "juil": 7,
    "août": 8,
    "aout": 8,
    "septembre": 9,
    "sept.": 9,
    "sept": 9,
    "octobre": 10,
    "oct.": 10,
    "oct": 10,
    "novembre": 11,
    "nov.": 11,
    "nov": 11,
    "décembre": 12,
    "decembre": 12,
    "déc.": 12,
    "dec.": 12,
    "déc": 12,
    "dec": 12,
}


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_french_date_numeric(date_str: str) -> Optional[datetime]:
    """Parser dd/mm/yyyy ou dd/mm/yy (10/12/2025, 10/12/25)."""
    date_str = date_str.strip()
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", date_str)
    if not m:
        return None
    d, mth, y = m.groups()
    d = int(d)
    mth = int(mth)
    y = int(y)
    if y < 100:  # 25 -> 2025
        y += 2000
    try:
        return datetime(y, mth, d)
    except ValueError:
        return None


def parse_french_date_text(date_str: str) -> Optional[datetime]:
    """Parser les dates écrites en toutes lettres : '10 déc. 2025', etc."""
    date_str = normalize_whitespace(date_str.lower())
    m = re.search(
        r"(?:(?:le|du)\s+)?(\d{1,2})\s+([a-zéû\.]+)\s+(\d{4})", date_str
    )
    if not m:
        return None
    d, month_str, y = m.groups()
    d = int(d)
    y = int(y)
    month_str = month_str.strip(" .")
    mth = FRENCH_MONTHS.get(month_str)
    if not mth:
        return None
    try:
        return datetime(y, mth, d)
    except ValueError:
        return None


def parse_date_range_from_text(text: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Extrait (date_debut, date_fin) au format YYYY-MM-DD
    à partir d'un texte de date PourSortir :
    - 'Le 10 déc. 2025'
    - 'Du 23 au 27 nov. 2025'
    - '10/12/2025', 'du 10/12/2025 au 12/12/2025'
    """
    if not text:
        return None, None

    txt = normalize_whitespace(text.lower())

    # 1) Chercher tous les formats numériques dd/mm/yyyy
    numeric_dates = re.findall(r"\d{1,2}/\d{1,2}/\d{2,4}", txt)
    parsed_numeric = [parse_french_date_numeric(d) for d in numeric_dates]
    parsed_numeric = [d for d in parsed_numeric if d is not None]

    if parsed_numeric:
        parsed_numeric.sort()
        start = parsed_numeric[0].strftime("%Y-%m-%d")
        end = parsed_numeric[-1].strftime("%Y-%m-%d")
        return start, end

    # 2) "du 10 au 12 décembre 2025"
    m = re.search(
        r"du\s+(\d{1,2})\s+au\s+(\d{1,2})\s+([a-zéû\.]+)\s+(\d{4})", txt
    )
    if m:
        d1, d2, month_str, year_str = m.groups()
        d1 = int(d1)
        d2 = int(d2)
        y = int(year_str)
        month_str = month_str.strip(" .")
        mth = FRENCH_MONTHS.get(month_str)
        if mth:
            try:
                start = datetime(y, mth, d1).strftime("%Y-%m-%d")
                end = datetime(y, mth, d2).strftime("%Y-%m-%d")
                return start, end
            except ValueError:
                pass

    # 3) "le 10 décembre 2025"
    d = parse_french_date_text(txt)
    if d:
        iso = d.strftime("%Y-%m-%d")
        return iso, iso

    # 4) Rien compris
    return None, None


# ========= EXTRACTION DESCRIPTION DÉTAILLÉE =========

def extract_long_description_from_soup(soup: BeautifulSoup) -> Optional[str]:
    """
    Essaie d'extraire la description complète depuis la page détail PourSortir.
    Heuristique :
      1. Chercher un bloc avec itemprop="description"
      2. Chercher une div/section dont la classe contient 'description'
      3. À défaut, prendre les <p> principaux de l'article
    """
    # 1) itemprop="description"
    tag = soup.find(attrs={"itemprop": "description"})
    if tag:
        text = normalize_whitespace(tag.get_text(" ", strip=True))
        if text:
            return text

    # 2) Classe contenant 'description'
    for cls_hint in ["description", "event-description", "article-body", "texte"]:
        tag = soup.find(lambda t: t.has_attr("class") and any(cls_hint in c for c in t.get("class", [])))
        if tag:
            text = normalize_whitespace(tag.get_text(" ", strip=True))
            if text and len(text) > 30:  # on évite les mini blocs non descriptifs
                return text

    # 3) Fallback : prendre les <p> du coeur de page
    main = soup.find("article") or soup.find("main") or soup.body
    if not main:
        return None

    paragraphs = main.find_all("p")
    # on garde seulement les <p> pas trop courts pour éviter les bricoles genre "© DR"
    good_ps = [
        normalize_whitespace(p.get_text(" ", strip=True))
        for p in paragraphs
        if len(normalize_whitespace(p.get_text(" ", strip=True))) > 40
    ]
    if not good_ps:
        return None

    # On concatène de manière raisonnable (éviter de faire 10 000 caractères)
    text = " ".join(good_ps)
    return text[:4000]  # large mais safe pour un CSV


# ========= OUTILS GÉOCODAGE =========

def is_probable_street(adresse: str) -> bool:
    """Heuristique simple pour décider si 'adresse' ressemble à une vraie adresse postale."""
    if not adresse:
        return False
    a = adresse.lower()
    street_words = [
        "rue", "avenue", "av.", "boulevard", "bd", "place",
        "chemin", "route", "impasse", "quai", "esplanade",
        "allée", "allee", "cours", "faubourg", "square"
    ]
    if any(w in a for w in street_words):
        return True
    if re.search(r"\d", a):  # présence de chiffres
        return True
    return False


def build_address_candidates(row: dict) -> List[str]:
    """
    Construit plusieurs variantes d'adresse pour Nominatim, dans l'ordre :
      1. adresse + ville + 'Meurthe-et-Moselle, Grand Est, France'
      2. lieu + ville + ...
      3. ville + ...
      4. fallback : 'Meurthe-et-Moselle, Grand Est, France'
    """
    adresse_raw = (row.get("adresse") or "").strip()
    lieu = (row.get("lieu") or "").strip()
    ville_detail = (row.get("ville_detail") or "").strip()
    ville_listing = (row.get("ville_listing") or "").strip()
    ville = ville_detail or ville_listing

    candidates = []

    adresse = adresse_raw if is_probable_street(adresse_raw) else ""

    if adresse and ville:
        candidates.append(f"{adresse}, {ville}, Meurthe-et-Moselle, Grand Est, France")

    if lieu and ville:
        candidates.append(f"{lieu}, {ville}, Meurthe-et-Moselle, Grand Est, France")

    if ville:
        candidates.append(f"{ville}, Meurthe-et-Moselle, Grand Est, France")

    candidates.append("Meurthe-et-Moselle, Grand Est, France")

    # on enlève les doublons en gardant l'ordre
    seen = set()
    unique = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            unique.append(c)

    return unique


def geocode_nominatim(candidates: List[str]) -> Optional[Tuple[float, float]]:
    """
    Essaie plusieurs chaînes d'adresse successivement.
    Retourne (lat, lon) au premier succès, sinon None.
    """
    for full_address in candidates:
        if not full_address:
            continue

        params = {
            "q": full_address,
            "format": "jsonv2",
            "limit": 1,
            "countrycodes": "fr",
            "addressdetails": 1,
        }

        print(f"   → Essai Nominatim : {full_address}")
        try:
            resp = requests.get(
                NOMINATIM_URL, params=params, headers=HTTP_HEADERS, timeout=10
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            print(f"      [ERREUR Nominatim] {e}")
            continue

        if not data:
            print(f"      [Aucun résultat] pour '{full_address}'")
            continue

        best = data[0]
        try:
            lat = float(best["lat"])
            lon = float(best["lon"])
        except (KeyError, ValueError):
            print(f"      [Résultat incomplet] pour '{full_address}' → {best}")
            continue

        print(f"      [OK] coords trouvées : {lat:.6f}, {lon:.6f}")
        return lat, lon

    # aucun des candidats n'a fonctionné
    return None


# ========= NETTOYAGE D’UNE LIGNE =========

def clean_row(row: dict, index: int, fieldnames) -> dict:
    """
    Nettoie / enrichit une ligne du CSV :
    - parse date_debut / date_fin à partir des textes de date
    - récupère la description longue depuis url_officielle
    - géocode lat/lon via Nominatim
    """
    id_local = row.get("id_local", f"ligne_{index}")
    titre = row.get("titre", "")

    print(f"\n=== Ligne {index} : id_local={id_local} titre={titre!r}")

    # 1) DATES
    date_text_candidates = [
        row.get("date_texte_listing", ""),
        row.get("date_quand_ou", ""),
        row.get("Quand", ""),
    ]
    combined_date_text = " ; ".join(t for t in date_text_candidates if t)

    if combined_date_text:
        start_iso, end_iso = parse_date_range_from_text(combined_date_text)
    else:
        start_iso, end_iso = None, None

    if "date_debut" in fieldnames and start_iso:
        row["date_debut"] = start_iso
    if "date_fin" in fieldnames and end_iso:
        row["date_fin"] = end_iso

    if start_iso or end_iso:
        print(f"   Dates : start={start_iso} end={end_iso}")

    # 2) DESCRIPTION COMPLÈTE VIA url_officielle
    url = (row.get("url_officielle") or "").strip()
    if url:
        try:
            resp = requests.get(url, headers=POURSORTIR_HEADERS, timeout=10)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")
            desc_longue = extract_long_description_from_soup(soup)
            if desc_longue:
                print(f"   Description longue trouvée ({len(desc_longue)} caractères)")
                # On remplace description_listing par ce texte complet
                if "description_listing" in fieldnames:
                    row["description_listing"] = desc_longue
                # Et éventuellement on alimente description_detail si tu l'as
                if "description_detail" in fieldnames:
                    row["description_detail"] = desc_longue
        except Exception as e:
            print(f"   [ERREUR récupération description] {e}")

    # 3) GÉOCODAGE
    lat_str = (row.get("lat") or "").strip()
    lon_str = (row.get("lon") or "").strip()

    if lat_str and lon_str and not REGEOCODE_IF_ALREADY_PRESENT:
        print("   lat/lon déjà présentes, on ne recalcule pas.")
        return row

    candidates = build_address_candidates(row)
    coords = geocode_nominatim(candidates)

    if coords is None:
        print("   → ÉCHEC géocodage : lat/lon inchangées")
        return row

    lat, lon = coords
    print(f"   → OK coords retenues : {lat:.6f}, {lon:.6f}")

    if "lat" in fieldnames:
        row["lat"] = f"{lat:.6f}"
    if "lon" in fieldnames:
        row["lon"] = f"{lon:.6f}"

    return row


# ========= BOUCLE PRINCIPALE =========

def main():
    print("[*] Ouverture du CSV source :", INPUT_CSV)

    with open(INPUT_CSV, "r", encoding=CSV_ENCODING, newline="") as fin:
        reader = csv.DictReader(fin, delimiter=CSV_DELIMITER)
        fieldnames = reader.fieldnames
        if not fieldnames:
            raise RuntimeError("Impossible de lire les en-têtes du CSV.")

        print("[*] Colonnes détectées :", ", ".join(fieldnames))

        rows_out = []

        for idx, row in enumerate(reader, start=1):
            try:
                new_row = clean_row(row, idx, fieldnames)
            except Exception as e:
                print(f"   [ERREUR pendant le nettoyage] {e}")
                new_row = row
            rows_out.append(new_row)
            time.sleep(SLEEP_BETWEEN_CALLS)

    print("\n[*] Écriture du CSV nettoyé :", OUTPUT_CSV)
    with open(OUTPUT_CSV, "w", encoding=CSV_ENCODING, newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames, delimiter=CSV_DELIMITER)
        writer.writeheader()
        writer.writerows(rows_out)

    print("[*] Terminé. Nouveau fichier :", OUTPUT_CSV)


if __name__ == "__main__":
    main()
