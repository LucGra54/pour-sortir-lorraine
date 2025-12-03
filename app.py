from flask import Flask, render_template, jsonify
import csv
import re
from pathlib import Path

app = Flask(__name__)

# CSV dans le même dossier que app.py
DATA_FILE = Path(__file__).with_name("evenements_poursortir_meurthe_et_moselle.csv")

# Pour extraire des dates du type 04/12/2025
DATE_RE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")


def extract_dates(row):
    """
    Essaie de trouver une date de début et une date de fin dans les champs
    'date_quand_ou' et 'date_texte_listing'.

    Principe :
      - on cherche tous les motifs dd/mm/yyyy
      - s'il n'y en a qu'un -> début = fin = cette date
      - s'il y en a plusieurs -> début = 1ère, fin = dernière
      - on renvoie des dates au format ISO 'YYYY-MM-DD' pour que le JS puisse comparer.
    """
    txt_parts = []
    for key in ("date_quand_ou", "date_texte_listing"):
        val = row.get(key)
        if val:
            txt_parts.append(str(val))

    text = " ".join(txt_parts)
    matches = DATE_RE.findall(text)
    if not matches:
        return None, None

    def to_iso(triple):
        dd, mm, yyyy = triple
        return f"{yyyy}-{mm}-{dd}"

    if len(matches) == 1:
        iso = to_iso(matches[0])
        return iso, iso

    start_iso = to_iso(matches[0])
    end_iso = to_iso(matches[-1])
    return start_iso, end_iso


def load_events():
    """Charge les événements depuis le CSV en une liste de dicts."""
    events = []

    if not DATA_FILE.exists():
        raise FileNotFoundError(f"CSV introuvable : {DATA_FILE}")

    with DATA_FILE.open(encoding="cp1252", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        for row in reader:
            # lat / lon -> float ou None
            try:
                lat = float(row.get("lat") or "")
            except ValueError:
                lat = None
            try:
                lon = float(row.get("lon") or "")
            except ValueError:
                lon = None
            row["lat"] = lat
            row["lon"] = lon

            # Identifiant local
            row["id_local"] = row.get("id_local", "")

            # Catégories (déjà dans le CSV normalement)
            row["categorie"] = row.get("categorie", "") or ""
            row["categorie_type"] = row.get("categorie_type", "") or row["categorie"]

            # Ville "unifiée"
            row["ville"] = (
                row.get("ville_detail")
                or row.get("ville_listing")
                or ""
            )

            # Dates normalisées
            date_debut, date_fin = extract_dates(row)
            row["date_debut"] = date_debut
            row["date_fin"] = date_fin

            events.append(row)

    return events


@app.route("/")
def index():
    """Page principale avec la carte."""
    return render_template("index.html")


@app.route("/api/events")
def api_events():
    """Retourne tous les événements au format JSON pour le front."""
    events = load_events()
    return jsonify(events)


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)