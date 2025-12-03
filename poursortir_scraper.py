#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Scraper PourSortir (Meurthe-et-Moselle) pour projet pilote carte interactive.
À utiliser uniquement dans le cadre de ton partenariat / accord avec L'Est Républicain.
"""

import csv
import re
import time
from dataclasses import dataclass, asdict
from typing import List, Optional, Dict, Any

import requests
from bs4 import BeautifulSoup, Tag
from urllib.parse import urljoin

# ------------ CONFIG GLOBALE ------------

BASE_DOMAIN = "https://www.estrepublicain.fr"
LIST_URL = BASE_DOMAIN + "/pour-sortir/Loisir/Lorraine/Meurthe-et-moselle"

HEADERS = {
    "User-Agent": "PourSortir-Lorraine-pilot/1.0 (contact: ton_email@exemple.fr)"
}

REQUEST_DELAY = 0.7         # pause entre requêtes liste/détail
ENABLE_GEOCODING = True     # géocodage activé
NOMINATIM_EMAIL = "ton_email@exemple.fr"  # ⚠️ remplace par ton mail réel

# ------------ DATACLASS ÉVÈNEMENT ------------

@dataclass
class Event:
    id_local: str
    url_officielle: str

    # Liste
    titre: Optional[str] = None
    categorie: Optional[str] = None        # texte de catégorie (liste)
    categorie_type: Optional[str] = None   # type d’évènement (Fêtes, carnaval, kermesse, etc.)
    date_texte_listing: Optional[str] = None
    ville_listing: Optional[str] = None
    description_listing: Optional[str] = None

    # Détail - Quand, Où ?
    date_quand_ou: Optional[str] = None
    lieu: Optional[str] = None
    adresse: Optional[str] = None
    ville_detail: Optional[str] = None

    # Détail – description, organisateur, tarifs
    description_detail: Optional[str] = None
    organisateur_nom: Optional[str] = None
    organisateur_contact: Optional[str] = None
    tarifs: Optional[str] = None

    # Géocodage
    lat: Optional[float] = None
    lon: Optional[float] = None

# ------------ OUTILS GÉNÉRAUX ------------

def fetch_html(url: str, params: Dict[str, Any] = None, max_retries: int = 3) -> str:
    """Télécharge une page HTML avec quelques retries sur erreurs 5xx."""
    for attempt in range(1, max_retries + 1):
        try:
            time.sleep(REQUEST_DELAY)
            r = requests.get(url, params=params, headers=HEADERS, timeout=15)

            if 500 <= r.status_code < 600:
                print(f"[!] Erreur serveur {r.status_code} sur {url} (tentative {attempt}/{max_retries})")
                time.sleep(2 * attempt)
                continue

            r.raise_for_status()
            return r.text

        except requests.RequestException as e:
            print(f"[!] Problème réseau sur {url} (tentative {attempt}/{max_retries}) : {e}")
            time.sleep(2 * attempt)

    print(f"[X] Échec définitif pour {url} après {max_retries} tentatives. Page ignorée.")
    return ""


def get_soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")

# ------------ LISTE : NB PAGES & PARSING ------------

def detect_max_pages(html: str) -> int:
    """Repère 'Page 1 sur XX' dans la page."""
    soup = get_soup(html)
    text = soup.get_text(" ", strip=True)
    m = re.search(r"Page\s+\d+\s+sur\s+(\d+)", text)
    return int(m.group(1)) if m else 1


def parse_listing_page(html: str) -> List[Event]:
    """Récupère les évènements d’UNE page liste."""
    if not html:
        return []

    soup = get_soup(html)
    events: List[Event] = []

    for idx, h2 in enumerate(soup.find_all("h2")):
        a_tag = h2.find("a", href=True)
        if not a_tag:
            continue

        titre = a_tag.get_text(strip=True)
        url_officielle = urljoin(BASE_DOMAIN, a_tag["href"])

        # ignorer blocs pub "Votre événement..."
        if "Votre événement" in titre:
            continue

        # catégorie + date au-dessus
        prev_texts: List[str] = []
        sibling = h2.previous_sibling
        while sibling and len(prev_texts) < 5:
            if isinstance(sibling, Tag):
                txt = sibling.get_text(strip=True)
                if txt:
                    prev_texts.insert(0, txt)
            sibling = sibling.previous_sibling

        categorie = None
        date_listing = None
        for t in prev_texts:
            if t.startswith(("Le ", "Du ", "du ", "Jusqu", "jusqu")):
                date_listing = t
            else:
                if not categorie:
                    categorie = t

        # description + ville en dessous
        texts_after: List[str] = []
        sibling = h2.next_sibling
        while sibling and len(texts_after) < 4:
            if isinstance(sibling, Tag):
                txt = sibling.get_text(strip=True)
                if txt:
                    texts_after.append(txt)
            sibling = sibling.next_sibling

        description = texts_after[0] if texts_after else None
        ville = texts_after[1] if len(texts_after) >= 2 else None

        evt = Event(
            id_local=f"PS54_{idx + 1}",
            url_officielle=url_officielle,
            titre=titre,
            categorie=categorie,
            categorie_type=categorie,   # on duplique dans un champ dédié
            date_texte_listing=date_listing,
            ville_listing=ville,
            description_listing=description,
        )
        events.append(evt)

    return events


def scrape_all_listing_pages() -> List[Event]:
    """Boucle sur toutes les pages Meurthe-et-Moselle."""
    print("[*] Téléchargement de la page 1...")
    html_first = fetch_html(LIST_URL)
    if not html_first:
        print("[X] Impossible de récupérer la page 1.")
        return []

    max_pages = detect_max_pages(html_first)
    print(f"[*] Nombre de pages détecté : {max_pages}")

    all_events: List[Event] = []

    print("[*] Parsing page 1...")
    page_events = parse_listing_page(html_first)
    print(f"    -> {len(page_events)} évènements")
    all_events.extend(page_events)

    for page in range(2, max_pages + 1):
        print(f"[*] Téléchargement et parsing page {page}...")
        html = fetch_html(LIST_URL, params={"page": page})
        if not html:
            print(f"[!] Page {page} ignorée.")
            continue
        page_events = parse_listing_page(html)
        print(f"    -> {len(page_events)} évènements")
        all_events.extend(page_events)

    print(f"[*] Total brut (avec doublons possibles) : {len(all_events)}")
    return all_events

# ------------ DÉDOUBLONNAGE ------------

def deduplicate_events(events: List[Event]) -> List[Event]:
    """Supprime les doublons (même URL)."""
    seen = set()
    unique: List[Event] = []
    for e in events:
        key = e.url_officielle
        if key in seen:
            continue
        seen.add(key)
        unique.append(e)
    print(f"[*] Après dédoublonnage : {len(unique)} évènements uniques")
    return unique

# ------------ DÉTAIL : QUAND/OÙ, ORGA, TARIFS, DESCRIPTION ------------

def parse_quand_ou_block(soup: BeautifulSoup) -> Dict[str, Optional[str]]:
    """Extrait date / lieu / adresse / ville depuis 'Quand, Où ?'."""
    res = {"date_quand_ou": None, "lieu": None, "adresse": None, "ville": None}

    header = soup.find(
        lambda tag: tag.name in ("h3", "h4", "h5") and "Quand, Où" in tag.get_text()
    )
    if not header:
        return res

    texts: List[str] = []
    for sibling in header.next_siblings:
        if isinstance(sibling, Tag):
            if sibling.name in ("h3", "h4", "h5"):
                break
            block_txt = sibling.get_text("\n", strip=True)
            if block_txt:
                for line in block_txt.split("\n"):
                    line = line.strip()
                    if line:
                        texts.append(line)

    if not texts:
        return res

    # Première ligne = date/horaires, les suivantes = lieu, adresse, ville...
    res["date_quand_ou"] = texts[0]
    if len(texts) >= 2:
        res["lieu"] = texts[1]
    if len(texts) >= 3:
        res["adresse"] = texts[2]
    if len(texts) >= 4:
        res["ville"] = texts[3]

    return res


def parse_organisateur_block(soup: BeautifulSoup) -> Dict[str, Optional[str]]:
    """Extrait organisateur + contact."""
    out = {"nom": None, "contact": None}

    header = soup.find(
        lambda tag: tag.name in ("h3", "h4", "h5") and "Organisateur" in tag.get_text()
    )
    if not header:
        return out

    texts: List[str] = []
    for sibling in header.next_siblings:
        if isinstance(sibling, Tag):
            if sibling.name in ("h3", "h4", "h5"):
                break
            block_txt = sibling.get_text("\n", strip=True)
            if block_txt:
                for line in block_txt.split("\n"):
                    line = line.strip()
                    if line:
                        texts.append(line)

    if texts:
        out["nom"] = texts[0]
    if len(texts) >= 2:
        out["contact"] = " | ".join(texts[1:])

    return out


def parse_tarifs_block(soup: BeautifulSoup) -> Optional[str]:
    """Extrait tous les tarifs sous 'Tarifs'."""
    header = soup.find(
        lambda tag: tag.name in ("h3", "h4", "h5") and "Tarifs" in tag.get_text()
    )
    if not header:
        return None

    lignes: List[str] = []
    for sibling in header.next_siblings:
        if isinstance(sibling, Tag):
            if sibling.name in ("h3", "h4", "h5"):
                break
            txt = sibling.get_text("\n", strip=True)
            if txt:
                for line in txt.split("\n"):
                    line = line.strip()
                    if line:
                        lignes.append(line)

    return " | ".join(lignes) if lignes else None


def parse_description_block(soup: BeautifulSoup) -> Optional[str]:
    """
    Récupère la description longue dans le bloc 'Informations complémentaires'.
    Ex : Père Fouett'art, Yèfira, etc.
    """
    header = soup.find(
        lambda tag: tag.name in ("h3", "h4", "h5")
        and "Informations compl" in tag.get_text()
    )
    if not header:
        return None

    desc_parts: List[str] = []

    for sibling in header.next_siblings:
        if isinstance(sibling, Tag):
            # nouvelle section = on s'arrête
            if sibling.name in ("h3", "h4", "h5"):
                break

            txt = sibling.get_text("\n", strip=True)
            if not txt:
                continue

            if "Lieu de départ" in txt or "PourSortir près de" in txt:
                break

            desc_parts.append(txt)

    return " ".join(desc_parts) if desc_parts else None


def enrich_event_with_detail(event: Event) -> None:
    """Récupère toutes les infos détaillées pour un évènement."""
    html = fetch_html(event.url_officielle)
    if not html:
        print(f"[!] Pas de HTML pour {event.url_officielle}")
        return

    soup = get_soup(html)

    h1 = soup.find("h1")
    if h1:
        event.titre = h1.get_text(strip=True) or event.titre

    quand_ou = parse_quand_ou_block(soup)
    event.date_quand_ou = quand_ou.get("date_quand_ou")
    event.lieu = quand_ou.get("lieu")
    event.adresse = quand_ou.get("adresse")
    event.ville_detail = quand_ou.get("ville")

    orga = parse_organisateur_block(soup)
    event.organisateur_nom = orga.get("nom")
    event.organisateur_contact = orga.get("contact")

    event.tarifs = parse_tarifs_block(soup)
    event.description_detail = parse_description_block(soup)

# ------------ NETTOYAGE D’ADRESSE & GÉOCODAGE ------------

def clean_address_text(text: str) -> str:
    """
    Nettoie les bouts parasites des adresses :
    - 'jusqu'au 6 décembre 2025, ...'
    - 'du 5 au 7 déc. 2025, ...'
    - 'Voir le plan d'accès', etc.
    """
    if not text:
        return ""

    # enlever les dates au début : "jusqu'au ... ,", "du ... ,", "le ... ,"
    text = re.sub(r"^(jusqu'?au[^,]*,\s*)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(du[^,]*,\s*)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(le[^,]*,\s*)", "", text, flags=re.IGNORECASE)

    # enlever les mentions parasites
    text = re.sub(r"Voir le plan d'accès.*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"Voir les autres événements.*", "", text, flags=re.IGNORECASE)
    text = re.sub(r":?\s*Voir.*événement[s]?.*", "", text, flags=re.IGNORECASE)

    # espaces propres
    text = text.replace("  ", " ").strip(" ,;")
    return text


def geocode_address(address: str) -> Optional[Dict[str, float]]:
    """
    Géocode une adresse en utilisant d'abord la BAN (api-adresse.data.gouv.fr),
    puis Nominatim (OpenStreetMap) en secours.
    Retourne {"lat": float, "lon": float} ou None.
    """
    if not address:
        return None

    address = clean_address_text(address)

    # 1) BAN (Base Adresse Nationale)
    try:
        time.sleep(1.0)
        url_ban = "https://api-adresse.data.gouv.fr/search/"
        params_ban = {"q": address, "limit": 1}
        r_ban = requests.get(url_ban, params=params_ban, timeout=15)
        r_ban.raise_for_status()
        data_ban = r_ban.json()
        features = data_ban.get("features", [])
        if features:
            coords = features[0]["geometry"]["coordinates"]  # [lon, lat]
            lon, lat = float(coords[0]), float(coords[1])
            return {"lat": lat, "lon": lon}
    except Exception as e:
        print(f"[!] Erreur BAN '{address}': {e}")

    # 2) Nominatim
    try:
        time.sleep(1.0)
        url_nom = "https://nominatim.openstreetmap.org/search"
        params_nom = {
            "q": address,
            "format": "json",
            "addressdetails": 0,
            "limit": 1,
            "email": NOMINATIM_EMAIL,
        }
        r_nom = requests.get(
            url_nom,
            params=params_nom,
            headers={"User-Agent": HEADERS["User-Agent"]},
            timeout=20,
        )
        r_nom.raise_for_status()
        data_nom = r_nom.json()
        if data_nom:
            lat = float(data_nom[0]["lat"])
            lon = float(data_nom[0]["lon"])
            return {"lat": lat, "lon": lon}
    except Exception as e:
        print(f"[!] Erreur Nominatim '{address}': {e}")

    return None


def geocode_events(events: List[Event]) -> None:
    """
    Remplit lat/lon pour chaque évènement.
    On essaie plusieurs variantes :
      1) lieu + adresse + ville
      2) adresse + ville
      3) lieu + ville
      4) ville seule
    """
    for event in events:
        if event.lat is not None and event.lon is not None:
            continue

        ville = clean_address_text(event.ville_detail or event.ville_listing or "")
        addr_clean = clean_address_text(event.adresse or "")
        lieu_clean = clean_address_text(event.lieu or "")

        candidates = []

        if lieu_clean and addr_clean and ville:
            candidates.append(f"{lieu_clean}, {addr_clean}, {ville}, France")
        if addr_clean and ville:
            candidates.append(f"{addr_clean}, {ville}, France")
        if lieu_clean and ville:
            candidates.append(f"{lieu_clean}, {ville}, France")
        if ville:
            candidates.append(f"{ville}, France")

        found = False
        for addr in candidates:
            geo = geocode_address(addr)
            if geo:
                event.lat = geo["lat"]
                event.lon = geo["lon"]
                print(f"[GEO] {event.titre} -> {event.lat}, {event.lon} ({addr})")
                found = True
                break

        if not found:
            print(f"[GEO] Pas de résultat pour: {event.titre} (ville={ville}, adresse={event.adresse})")

# ------------ EXPORT CSV (ENCODAGE EXCEL) ------------

def export_events_to_csv(events: List[Event], filename: str) -> None:
    if not events:
        print("[!] Aucun évènement à exporter.")
        return

    fieldnames = list(asdict(events[0]).keys())

    # encodage Windows-1252 (= encodage “classique” d’Excel FR)
    with open(filename, "w", newline="", encoding="cp1252", errors="replace") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for evt in events:
            writer.writerow(asdict(evt))

    print(f"[*] CSV écrit dans : {filename}")

# ------------ MAIN ------------

def main():
    events = scrape_all_listing_pages()
    events = deduplicate_events(events)

    print("[*] Enrichissement avec les pages de détail...")
    for i, evt in enumerate(events, start=1):
        print(f"    - Détail {i}/{len(events)} : {evt.titre}")
        enrich_event_with_detail(evt)

    if ENABLE_GEOCODING:
        print("[*] Géocodage des évènements...")
        geocode_events(events)
    else:
        print("[*] Géocodage désactivé.")

    export_events_to_csv(events, "evenements_poursortir_meurthe_et_moselle.csv")


if __name__ == "__main__":
    main()
