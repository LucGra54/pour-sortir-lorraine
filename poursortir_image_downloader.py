import csv
import os
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

# -------------------------------------------------------------------
# CONFIG
# -------------------------------------------------------------------

# Ton fichier CSV actuel (celui que tu utilises pour l'appli)
INPUT_CSV = "evenements_poursortir_meurthe_et_moselle.csv"

# Fichier de sortie (tu peux mettre le même nom si tu veux écraser)
OUTPUT_CSV = "evenements_poursortir_meurthe_et_moselle.csv"

# Dossier où seront stockées les images (dans static pour Flask)
IMAGE_DIR = os.path.join("static", "event_images")

# Encodage de ton CSV (Excel FR)
CSV_ENCODING = "cp1252"
CSV_DELIMITER = ";"  # très important pour ton fichier

# User-Agent pour ne pas être pris pour un bot agressif
USER_AGENT = (
    "AppliTourismeLuc/1.0 (+https://poursortir.com/; script local pour projet pilote)"
)

HTTP_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9",
    "Referer": "https://poursortir.com/"
}

# Pause entre deux pages pour ne pas matraquer le site
SLEEP_BETWEEN_CALLS = 1.0  # secondes

# -------------------------------------------------------------------
# UTILITAIRES
# -------------------------------------------------------------------


def ensure_image_dir():
    if not os.path.isdir(IMAGE_DIR):
        os.makedirs(IMAGE_DIR, exist_ok=True)
        print(f"[*] Dossier images créé : {IMAGE_DIR}")


def get_extension_from_url(url: str) -> str:
    """
    Essaye de deviner l'extension (.jpg, .png, ...) à partir de l'URL.
    Par défaut, retourne '.jpg'.
    """
    path = urlparse(url).path
    _, ext = os.path.splitext(path)
    ext = ext.lower()
    if ext in [".jpg", ".jpeg", ".png", ".gif", ".webp"]:
        return ext
    return ".jpg"


def find_image_url_in_html(html: str, base_url: str) -> str | None:
    """
    Cherche l'URL d'image de l'événement dans le HTML.
    1) priorité à <meta property="og:image">
    2) sinon, premier <meta property="twitter:image">
    3) sinon, premier <img> plausiblement lié au contenu
    """
    soup = BeautifulSoup(html, "html.parser")

    # 1) og:image
    og = soup.find("meta", attrs={"property": "og:image"})
    if og and og.get("content"):
        return urljoin(base_url, og["content"].strip())

    # 2) twitter:image
    tw = soup.find("meta", attrs={"name": "twitter:image"})
    if tw and tw.get("content"):
        return urljoin(base_url, tw["content"].strip())

    # 3) fallback : premier <img> "raisonnable" dans le contenu
    candidates = []
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if not src:
            continue
        # on évite les pixels de tracking et les petits logos
        lower = src.lower()
        if any(x in lower for x in ["logo", "icon", "pixel", "sprite"]):
            continue
        candidates.append(src)

    if candidates:
        return urljoin(base_url, candidates[0])

    return None


def download_image(img_url: str, dest_path: str) -> bool:
    """
    Télécharge l'image à partir de img_url et la sauvegarde dans dest_path.
    Retourne True si OK, False sinon.
    """
    try:
        resp = requests.get(img_url, headers=HTTP_HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"   [ERREUR] échec download image {img_url} : {e}")
        return False

    try:
        with open(dest_path, "wb") as f:
            f.write(resp.content)
        return True
    except OSError as e:
        print(f"   [ERREUR] écriture fichier {dest_path} : {e}")
        return False


# -------------------------------------------------------------------
# MAIN
# -------------------------------------------------------------------


def main():
    ensure_image_dir()

    # Lecture du CSV
    print(f"[*] Ouverture du CSV source : {INPUT_CSV}")
    with open(INPUT_CSV, "r", encoding=CSV_ENCODING, newline="") as fin:
        reader = csv.DictReader(fin, delimiter=CSV_DELIMITER)
        rows = []
        fieldnames = reader.fieldnames or []

        for idx, row in enumerate(reader, start=1):
            # Si une colonne anonyme apparaît (clé None), on la supprime
            if None in row:
                # print(f"[WARN] Ligne {idx} : colonnes supplémentaires ignorées")
                row.pop(None, None)
            rows.append(row)

    # On ajoute une colonne image_file si elle n'existe pas encore
    if "image_file" not in fieldnames:
        fieldnames.append("image_file")

    total = len(rows)
    print(f"[*] Nombre de lignes : {total}")

    session = requests.Session()
    session.headers.update(HTTP_HEADERS)

    for idx, row in enumerate(rows, start=1):
        id_local = (row.get("id_local") or "").strip()
        url = (row.get("url_officielle") or "").strip()
        current_image = (row.get("image_file") or "").strip()

        print(f"\n=== Ligne {idx}/{total} : id_local={id_local or '(sans id)'}")

        if not url:
            print("   [SKIP] Pas d'URL officielle -> aucune image.")
            continue

        # Si une image existe déjà pour cet event, on peut sauter (script relançable)
        if current_image:
            img_path = os.path.join(IMAGE_DIR, current_image)
            if os.path.isfile(img_path):
                print(f"   [SKIP] image déjà présente : {current_image}")
                continue

        # Récupération de la page HTML
        try:
            resp = session.get(url, timeout=20)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"   [ERREUR] échec HTTP sur {url} : {e}")
            continue

        html = resp.text
        img_url = find_image_url_in_html(html, url)

        if not img_url:
            print("   [INFO] Aucune image trouvée dans la page.")
            continue

        print(f"   [OK] Image trouvée : {img_url}")

        # Nom de fichier local
        ext = get_extension_from_url(img_url)
        base_name = id_local if id_local else f"event_{idx}"
        filename = base_name + ext
        dest_path = os.path.join(IMAGE_DIR, filename)

        # Si un fichier avec ce nom existe déjà, on ne re-télécharge pas
        if os.path.isfile(dest_path):
            print(f"   [SKIP] fichier déjà présent : {filename}")
        else:
            ok = download_image(img_url, dest_path)
            if not ok:
                print("   [ERREUR] téléchargement image échoué.")
                continue
            print(f"   [OK] Image sauvegardée : {dest_path}")

        # On renseigne la colonne image_file
        row["image_file"] = filename

        # Respecter un délai pour ne pas spammer le site
        time.sleep(SLEEP_BETWEEN_CALLS)

    # Écriture du nouveau CSV (ici on écrase INPUT_CSV)
    print(f"\n[*] Écriture du CSV avec images : {OUTPUT_CSV}")
    with open(OUTPUT_CSV, "w", encoding=CSV_ENCODING, newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fieldnames, delimiter=CSV_DELIMITER)
        writer.writeheader()
        writer.writerows(rows)

    print("[*] Terminé.")


if __name__ == "__main__":
    main()
