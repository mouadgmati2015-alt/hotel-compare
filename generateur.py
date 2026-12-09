import json
import os
import re
import unicodedata
import base64
import hashlib
import shutil
import sys
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from data.airlines_data import AIRLINES_DATA
from itineraire import generate_itineraire_page
from trajets import generate_trajets_pages, bouton_accueil, bloc_accueil
from carte_itineraire import generer_carte_itineraire
def nettoyer_liens_et_images(data):
    """
    Nettoie automatiquement les URL qui contiendraient par erreur 
    des balises Markdown du type [texte](url) ou des paramètres superflus.
    """
    for hotel_nom, details in data.items():
        # 1. Nettoyage de l'image si elle contient du format [url](url) ou des parenthèses trainantes
        if "image" in details and details["image"]:
            img = details["image"].strip()
            # Si le texte commence par [ et contient des parenthèses
            if img.startswith("[") and "](" in img:
                # Extrait l'URL entre les parenthèses
                img = img.split("](")[1].rstrip(")")
            details["image"] = img

        # 2. Nettoyage du lien booking
        if "lien_booking" in details and details["lien_booking"]:
            bk = details["lien_booking"].strip()
            if bk.startswith("[") and "](" in bk:
                bk = bk.split("](")[1].rstrip(")")
            details["lien_booking"] = bk

        # 3. Nettoyage du lien expedia
        if "lien_expedia" in details and details["lien_expedia"]:
            ex = details["lien_expedia"].strip()
            if ex.startswith("[") and "](" in ex:
                ex = ex.split("](")[1].rstrip(")")
            details["lien_expedia"] = ex

    return data

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "mon_site_final"
RESET_OUTPUT = "--reset" in sys.argv[1:]
WATCH_MODE = "--watch" in sys.argv[1:]
SITE_URL = os.environ.get("SITE_URL", "https://myhotelcompare.com").rstrip("/")
LIEN_VOLS_AVIASALES = "https://aviasales.tpx.li/ftGfE8bH"

def escape_html(value):
    if value is None:
        return ""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def generer_avis_hotel(nom_hotel, donnees):
    """Crée des avis de démonstration stables et différents pour chaque hôtel."""
    profils = [
        ("Camille", 5, "Voyage en couple"),
        ("Yanis", 4, "Voyage en famille"),
        ("Inès", 5, "Séjour détente"),
        ("Thomas", 4, "Voyageur régulier"),
        ("Léa", 5, "Escapade entre amis"),
        ("Mehdi", 4, "Voyage solo"),
        ("Clara", 5, "Séjour romantique"),
        ("Adam", 4, "Voyage professionnel"),
    ]
    textes = [
        "L'emplacement à {ville} est très pratique et l'équipe a été particulièrement accueillante.",
        "Une belle expérience à {nom}. La chambre était agréable et le séjour correspondait bien à nos attentes.",
        "Nous avons apprécié le calme, la propreté et le bon rapport qualité-prix de cet établissement.",
        "Le séjour était réussi, avec un personnel disponible et des prestations conformes à la présentation.",
        "Une adresse que je retiens pour {ville}, notamment pour son confort et son atmosphère agréable.",
        "Très bon séjour : les services essentiels sont au rendez-vous et l'accueil est chaleureux.",
        "Un choix adapté pour découvrir {ville} dans de bonnes conditions, avec une équipe attentive.",
        "L'hôtel offre une expérience conviviale et reposante. Nous reviendrons avec plaisir.",
    ]
    cle = int(hashlib.sha256(nom_hotel.encode("utf-8")).hexdigest(), 16)
    ville = str(donnees.get("ville") or "la destination")
    avis = []
    for index in range(3):
        profil = profils[(cle + index * 3) % len(profils)]
        texte = textes[(cle + index * 5) % len(textes)].format(nom=nom_hotel, ville=ville)
        avis.append({"nom": profil[0], "note": profil[1], "role": profil[2], "texte": texte})
    return avis


def generer_meta_description(nom_hotel, donnees, description):
    """Construit une meta description unique et pertinente (~155 caractères) pour chaque fiche hôtel."""
    ville = str(donnees.get("ville") or "").strip()
    pays = str(donnees.get("pays") or "").strip()
    etoiles = donnees.get("etoiles", "")
    prix = donnees.get("prix_moyen", "")
    lieu = ", ".join(part for part in [ville, pays] if part)
    base = f"{nom_hotel}"
    if lieu:
        base += f" à {lieu}"
    if etoiles and str(etoiles) != "N/C":
        base += f" ({etoiles}★)"
    extrait = re.sub(r"\s+", " ", str(description or "")).strip()
    meta = base
    if prix:
        meta += f" — à partir de {prix}."
    if extrait:
        meta += f" {extrait}"
    meta = meta.strip()
    if len(meta) > 155:
        meta = meta[:152].rsplit(" ", 1)[0] + "..."
    return meta


def generer_og_tags(titre, description, url, image=""):
    """Construit les balises Open Graph / Twitter Card réutilisables pour n'importe quelle page."""
    image_abs = image if str(image).startswith(("http://", "https://")) else (f"{SITE_URL}/{image}" if image else "")
    tags = f"""<meta property="og:type" content="website">
    <meta property="og:title" content="{escape_html(titre)}">
    <meta property="og:description" content="{escape_html(str(description))[:200]}">
    <meta property="og:url" content="{url}">
    <meta name="twitter:card" content="summary_large_image">"""
    if image_abs:
        tags += f'\n    <meta property="og:image" content="{image_abs}">'
    return tags


def generer_schema_hotel(nom_hotel, donnees, description, avis_clients, url_page, schema_type="Hotel", avis_reels=None):
    """Construit un objet JSON-LD schema.org Hotel/LodgingBusiness.
    L'aggregateRating n'est généré qu'à partir de vrais avis (avis_reels),
    jamais à partir des avis de secours générés automatiquement."""
    ville = str(donnees.get("ville") or "").strip()
    pays = str(donnees.get("pays") or "").strip()
    schema = {
        "@context": "https://schema.org",
        "@type": schema_type,
        "name": nom_hotel,
        "description": re.sub(r"\s+", " ", str(description or "")).strip()[:500],
        "url": url_page,
    }
    if donnees.get("image"):
        schema["image"] = donnees.get("image")
    if ville or pays:
        schema["address"] = {
            "@type": "PostalAddress",
            "addressLocality": ville or None,
            "addressCountry": pays or None,
        }
        schema["address"] = {k: v for k, v in schema["address"].items() if v}
    etoiles = donnees.get("etoiles")
    if etoiles and str(etoiles) not in ("N/C", ""):
        try:
            schema["starRating"] = {"@type": "Rating", "ratingValue": float(str(etoiles).split()[0])}
        except (ValueError, IndexError):
            pass
    if avis_reels:
        notes = [int(a.get("note", 5)) for a in avis_reels if a.get("note")]
        if notes:
            schema["aggregateRating"] = {
                "@type": "AggregateRating",
                "ratingValue": round(sum(notes) / len(notes), 1),
                "reviewCount": len(notes),
                "bestRating": 5,
                "worstRating": 1,
            }
    return json.dumps(schema, ensure_ascii=False)


def nettoyer_avis(texte):
    """Retire les faux chiffres/notes générés par IA, qu'ils soient en fin de phrase (avec source nommée)
    ou insérés au milieu du texte (ex: 'noté 8,0/10', 'confort de 9,2')."""
    texte = str(texte)
    texte = re.sub(r'\s*\((Booking\.com|Expedia|TripAdvisor)\)', '', texte)
    texte = re.sub(r'\bplus de \d+ (voyageurs|clients|avis)\b', 'de nombreux voyageurs', texte)
    texte = re.sub(r'\bpar \d+ (voyageurs|clients|avis)\b', 'par les voyageurs', texte)
    texte = re.sub(r"d'après \d+ (voyageurs|clients|avis)\b", "d'après les voyageurs", texte)
    texte = re.sub(r'\bselon \d+ (voyageurs|clients|avis)\b', 'selon les voyageurs', texte)
    texte = re.sub(r'\bnoté par \d+ avis\b', 'salué par les voyageurs', texte)
    texte = re.sub(r"\b(?:une\s+)?(?:superbe\s+|belle\s+|excellente\s+|magnifique\s+)?note\s+(?:fabuleuse\s+|exceptionnelle\s+|globale\s+|remarquable\s+)?de\s+\d+[.,]\d+(?:/10)?\b", "", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\bconfort((?:\s+[^\s,;.()]+){0,3})\s+de\s+\d+[.,]\d+(?:/10)?\b", r"confort\1", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\bnoté[e]?\s*(à\s*)?\d+[.,]\d+(/10)?\b", "", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\s*\(\d+[.,]\d+(/10)?\)", "", texte)
    texte = re.sub(r"\b\d+[.,]\d+/10\b", "", texte)
    texte = re.sub(r"\b(affiche|propose|offre)\s+avec\b", r"\1", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\b(affiche|propose|offre)\s+et\b", r"\1", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\bavec\s+et\b", "avec", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\bcouronné par\s*([.,;:])", r"\1", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\bnoté[e]?\s*([.,;:])", r"\1", texte, flags=re.IGNORECASE)
    texte = re.sub(r"\s{2,}", " ", texte)
    texte = re.sub(r"\(\s*\)", "", texte)
    texte = re.sub(r":\s*,\s*", ": ", texte)
    texte = re.sub(r",\s*,\s*", ", ", texte)
    texte = re.sub(r"\s+([,.;!?])", r"\1", texte)
    return texte.strip()

_NATIONALITES_CACHE = None
 
def charger_nationalites():
    global _NATIONALITES_CACHE
    if _NATIONALITES_CACHE is not None:
        return _NATIONALITES_CACHE
 
    chemin_json = "nationalites.json"
    if os.path.exists(chemin_json):
        with open(chemin_json, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {}
 
    # Corrections manuelles appliquées par-dessus le dataset brut,
    # pour les erreurs repérées (le dataset open-source n'est pas infaillible).
    chemin_corrections = "corrections_visas.json"
    if os.path.exists(chemin_corrections):
        with open(chemin_corrections, "r", encoding="utf-8") as f:
            corrections = json.load(f)
        for code, destinations in corrections.items():
            if code not in data or not isinstance(data.get(code), dict):
                data[code] = {"nom": code, "regles_destinations": {}}
            if "regles_destinations" not in data[code] or not isinstance(data[code]["regles_destinations"], dict):
                data[code]["regles_destinations"] = {}
            data[code]["regles_destinations"].update(destinations)
 
    _NATIONALITES_CACHE = data
    return _NATIONALITES_CACHE
 
ALIAS_PAYS = {
    "republique tcheque": "tchequie",
    "vietnam": "viet nam",
    "montenegro": "montenegro",  # déjà avec accent côté Babel : "Monténégro"
    "hong kong": "r.a.s. chinoise de hong kong",
    "macao": "r.a.s. chinoise de macao",
    "coree du sud": "coree du sud",
    "emirats arabes unis": "emirats arabes unis",
}
 
def normaliser_nom_pays(nom):
    """Enlève accents, espaces et casse pour comparer deux noms de pays
    malgré des formulations légèrement différentes."""
    nom = unicodedata.normalize('NFKD', str(nom)).encode('ascii', 'ignore').decode('ascii')
    nom = nom.strip().lower().replace(" ", "").replace("-", "").replace("'", "")
    return nom
 
def normaliser_avec_alias(nom):
    brut = str(nom).strip().lower()
    brut_sans_accent = unicodedata.normalize('NFKD', brut).encode('ascii', 'ignore').decode('ascii')
    if brut_sans_accent in ALIAS_PAYS:
        brut_sans_accent = ALIAS_PAYS[brut_sans_accent]
    return brut_sans_accent.replace(" ", "").replace("-", "").replace("'", "")

def generer_widget_visa(pays_destination):
    nationalites_dict = charger_nationalites()
    dest_normalise = normaliser_avec_alias(pays_destination)

    dict_allege = {}
    for code, info in nationalites_dict.items():
        if code.startswith("_") or not isinstance(info, dict):
            continue
        regles = info.get("regles_destinations", {}) or {}
        regle_trouvee = None
        for nom_dest, texte in regles.items():
            if normaliser_avec_alias(nom_dest) == dest_normalise:
                regle_trouvee = texte
                break
        dict_allege[code] = {
            "nom": info.get("nom", code),
            "regle": regle_trouvee or info.get("regle_generale") or "Règle standard applicable. Veuillez vérifier les exigences locales auprès du consulat compétent."
        }

    options_html = "".join(
        f'<option value="{code}">{escape_html(info["nom"])}</option>'
        for code, info in sorted(dict_allege.items(), key=lambda x: x[1]["nom"])
    )
    dict_js = json.dumps(dict_allege, ensure_ascii=False)
    dest_echap = escape_html(pays_destination)

    return f"""
    <div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--secondary);">
        <h3 style="margin-top:0;">🛂 Formalités & Visa pour {dest_echap}</h3>
        <p style="font-size: 0.9rem; color: var(--muted);">Sélectionnez votre nationalité (passeport) :</p>

        <select id="select-nationalite" onchange="verifierVisa()" style="width:100%; max-width:350px; padding:10px; border-radius:10px; border:1px solid var(--line); margin-bottom:12px;">
            <option value="">-- Choisir votre passeport --</option>
            {options_html}
        </select>

        <div id="resultat-visa" style="font-weight: 600; padding: 12px; background: var(--panel); border-radius: 8px; display: none; font-size: 0.95rem; line-height: 1.5;">
        </div>
    </div>

    <script>
    const baseVisas = {dict_js};

    function verifierVisa() {{
        const codePays = document.getElementById('select-nationalite').value;
        const zoneResultat = document.getElementById('resultat-visa');

        if (!codePays) {{
            zoneResultat.style.display = 'none';
            return;
        }}

        const infoPasseport = baseVisas[codePays];
        zoneResultat.style.display = 'block';

        if (infoPasseport) {{
            zoneResultat.innerHTML = "✈️ Pour un voyage vers <strong>{dest_echap}</strong> avec un passeport <strong>" + infoPasseport.nom + "</strong> :<br>" +
                "<span style='color:var(--text); font-weight:normal;'>" + infoPasseport.regle + "</span><br>" +
                "<small style='color:var(--muted); margin-top:8px; display:block;'>💡 <em>Conseil Nomad :</em> Confirmez toujours vos formalités sur l'outil officiel <a href='https://www.iatatravelcentre.com' target='_blank' rel='noopener'>IATA Travel Centre</a>.</small>";
        }} else {{
            zoneResultat.innerHTML = "✈️ Veuillez consulter les services consulaires officiels pour votre destination.";
        }}
    }}
    </script>
    """


LIEN_VOLS_TEMPLATE = "https://www.aviasales.com/?marker=751055.Zzd6becc67db124a428030974-751055&params={params}"

_CODES_PAYS = {
    "Hongrie": "HU", "Tunisie": "TN", "Égypte": "EG", "Maroc": "MA",
    "Turquie": "TR", "Espagne": "ES", "Portugal": "PT", "Italie": "IT",
    "Grèce": "GR", "Croatie": "HR", "Indonésie": "ID", "Thaïlande": "TH",
    "Albanie": "AL", "Allemagne": "DE", "Arabie saoudite": "SA", "Australie": "AU",
    "Autriche": "AT", "Canada": "CA", "Chine": "CN", "France": "FR",
    "Hong Kong": "HK", "Inde": "IN", "Japon": "JP", "Macao": "MO",
    "Malaisie": "MY", "Mexique": "MX", "Monténégro": "ME", "Pays-Bas": "NL",
    "Pologne": "PL", "Royaume-Uni": "GB", "République tchèque": "CZ", "Sri Lanka": "LK",
    "Vietnam": "VN", "Émirats arabes unis": "AE", "États-Unis": "US",
    "Corée du Sud": "KR", "Suisse": "CH", "Belgique": "BE", "Chypre": "CY",
    "Brésil": "BR","Bolivie": "BO", "Chili": "CL", "Costa Rica": "CR", "Finlande": "FI",
    "Kenya": "KE", "Pérou": "PE", "Suède": "SE", "Tanzanie": "TZ",
    # complète avec tes autres pays
}
CODES_PAYS = {normaliser_avec_alias(k): v for k, v in _CODES_PAYS.items()}

def code_iata_destination(d):
    """Priorité à l'aéroport précis déjà calculé dans acces_info (ex: 'DJE'),
    sinon repli sur le code pays entier (ex: 'SA')."""
    acces = d.get("acces") or {}
    m = re.search(r"\(([A-Z]{3})\)", str(acces.get("aeroport_le_plus_proche", "")))
    if m:
        return m.group(1)
    return d.get("aeroport_iata") or CODES_PAYS.get(normaliser_avec_alias(d.get("pays", "")), "")

def lien_vols(d):
    destination = code_iata_destination(d)
    if not destination:
        return LIEN_VOLS_AVIASALES
    return LIEN_VOLS_TEMPLATE.format(params=f"PAR{destination}1")

    
GEOCODE_CACHE_PATH = BASE_DIR / "data_logements" / "_geocode_cache.json"

def charger_cache_geocodage():
    if GEOCODE_CACHE_PATH.exists():
        with open(GEOCODE_CACHE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def sauvegarder_cache_geocodage(cache):
    GEOCODE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(GEOCODE_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)

def geocoder_lieu(ville, pays, cache):
    """Trouve les coordonnées GPS d'une ville via Nominatim (OpenStreetMap, gratuit).
    Résultat mis en cache dans data_logements/_geocode_cache.json pour ne pas refaire l'appel à chaque build."""
    cle = f"{ville}, {pays}".strip(", ").lower()
    if not cle:
        return None
    if cle in cache:
        return cache[cle]
    try:
        requete = urllib.parse.quote(f"{ville}, {pays}")
        url = f"https://nominatim.openstreetmap.org/search?format=json&q={requete}&limit=1"
        req = urllib.request.Request(url, headers={"User-Agent": "MyHotelCompare/1.0 (contact: myhotelcompare@gmail.com)"})
        with urllib.request.urlopen(req, timeout=10) as response:
            resultats = json.loads(response.read().decode("utf-8"))
        if resultats:
            coords = {"lat": float(resultats[0]["lat"]), "lng": float(resultats[0]["lon"])}
            cache[cle] = coords
            time.sleep(1)  # Nominatim impose max 1 requête/seconde
            return coords
    except Exception as e:
        print(f"Erreur de géocodage pour '{cle}': {e}")
    cache[cle] = None
    return None

def write_html(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)

def generate_seo_files():
    html_pages = sorted(OUTPUT_DIR.glob("*.html"))
    urls = []
    for page in html_pages:
        if page.name.lower() == "404.html":
            continue
        suffix = "" if page.name.lower() == "index.html" else page.name
        urls.append(f"{SITE_URL}/{suffix}")

    sitemap_urls = "\n".join(
        f"    <url><loc>{escape_html(url)}</loc><changefreq>weekly</changefreq><priority>{'1.0' if url == SITE_URL + '/' else '0.7'}</priority></url>"
        for url in urls
    )
    sitemap = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{sitemap_urls}\n"
        "</urlset>\n"
    )
    write_html(OUTPUT_DIR / "sitemap.xml", sitemap)
    write_html(OUTPUT_DIR / "robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n")


# --- FONCTIONS D'AFFILIATION AUTOMATIQUES ---
def update_booking_aid(url, nom_hotel="", ville="", pays="", new_aid="8012379"):
    if not url or url == "#" or url.strip() == "":
        query = f"{nom_hotel} {ville} {pays}".strip()
        encoded_query = urllib.parse.quote(query)
        return f"https://www.booking.com/searchresults.fr.html?ss={encoded_query}&aid={new_aid}"
    
    url = url.rstrip('?')
    clean_url = url.replace("??", "?")
    parsed = urllib.parse.urlparse(clean_url)
    query_params = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    query_params["aid"] = new_aid
    new_query = urllib.parse.urlencode(query_params)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))

def update_expedia_link(url, nom_hotel="", ville="", pays=""):
    query = f"{nom_hotel} {ville} {pays}".strip()
    direct_search = "https://www.expedia.fr/Hotel-Search?destination=" + urllib.parse.quote(query)
    if not url or url == "#" or url.strip() == "":
        return direct_search
        
    url = url.rstrip('?')
    if "tkqlhce.com" in url or "anrdoezrs.net" in url:
        return url
    return url

# Render publie mon_site_final. --reset supprime ce dossier de sortie avant de tout régénérer,
# ce qui évite l'accumulation de fichiers obsolètes (anciens slugs, articles renommés, etc.)
if RESET_OUTPUT and OUTPUT_DIR.exists():
    shutil.rmtree(OUTPUT_DIR)
output_dir = str(OUTPUT_DIR)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
images_source = BASE_DIR / "images"
if images_source.exists():
    shutil.copytree(images_source, OUTPUT_DIR / "images", dirs_exist_ok=True)
js_source = BASE_DIR / "villes-aeroports.js"
if js_source.exists():
    shutil.copy(js_source, OUTPUT_DIR / "villes-aeroports.js")
    moteur_source = BASE_DIR / "recherche-nomad.js"
if moteur_source.exists():
    shutil.copy(moteur_source, OUTPUT_DIR / "recherche-nomad.js")
else:
    print("ATTENTION : recherche-nomad.js est introuvable à côté du script.")

    page_badge = BASE_DIR / "stop-the-war.html"
if page_badge.exists():
    shutil.copy(page_badge, OUTPUT_DIR / "stop-the-war.html")

def nettoyer_slug(texte):
    texte = texte.lower().strip()
    # Transforme les accents en leur équivalent simple : "ô" → "o", "é" → "e", etc.
    # avant de retirer ce qui n'est pas alphanumérique — sinon "Hôtel" devient "h-tel"
    # au lieu de "hotel".
    texte = unicodedata.normalize('NFKD', texte).encode('ascii', 'ignore').decode('ascii')
    texte = re.sub(r'[^a-z0-9]+', '-', texte)
    return texte.strip('-')

def get_img_as_base64(path):
    image_path = BASE_DIR / path
    if image_path.exists():
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode()
    return ""


def get_public_image(path):
    if not path:
        return ""
    if str(path).startswith(("http://", "https://", "data:")):
        return str(path)
    return str(path).replace("\\", "/") if (BASE_DIR / path).exists() else ""

# Éléments partagés (Logo, Menu, Témoignages, Footer)
logo_path = "images/logo_5.svg" # (ou "images/logo_5.png" si tu préfères garder du PNG)
logo_html = f'<img src="{logo_path}" alt="Nomad" class="brand-mark">'

menu_html = f"""
<header class="site-header">
<div class="brand-lockup">
    {logo_html}
    <div><strong>MyHotelCompare</strong><span>Nomad, le comparateur intelligent</span></div>
</div>
<div class="top-nav">
    <a href="index.html">Accueil</a>
    <a href="hotels.html">Hôtels</a>
    <a href="compagnies-aeriennes.html">Compagnies Aériennes</a>
    <a href="loueurs-vehicules.html">Location de Véhicules</a>
    <a href="croisieres.html">Croisières</a>
    <a href="itineraire-decouverte.html">Itinéraires</a>
    <a href="blog.html">Blog</a>
    <a href="vos-desirs-sont-des-ordres.html">Vos désirs sont des ordres</a>
</div>
</header>
"""

global_style = """
<!-- Google Consent Mode v2 : refus par défaut tant que l'utilisateur n'a pas choisi -->
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('consent', 'default', {
    'ad_storage': 'denied',
    'ad_user_data': 'denied',
    'ad_personalization': 'denied',
    'analytics_storage': 'denied'
  });
</script>

<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-RLVNV2211J"></script>
<script>
  gtag('js', new Date());
  gtag('config', 'G-RLVNV2211J');
</script>

<link rel="icon" type="image/svg+xml" href="images/logo_5.svg?v=3">
<link rel="apple-touch-icon" href="images/logo_5.png?v=2">
<style>
:root {
    --bg: #f2fbfd;
    --bg-dark: #063247;
    --panel: #e5f5f8;
    --panel-strong: #c7eaf0;
    --card: #ffffff;
    --line: #b9dfe7;
    --text: #123443;
    --muted: #52717c;
    --primary: #087f9b;
    --primary-dark: #056078;
    --secondary: #075985;
    --success: #16805b;
    --success-soft: #d7f4e7;
    --warning: #e59a21;
    --shadow: 0 18px 38px rgba(5, 96, 120, 0.14);
}

* { box-sizing: border-box; }
body {
    margin: 0;
    background: linear-gradient(180deg, #f4fcfd 0%, #e7f6f8 100%);
    color: var(--text);
    font-family: "Segoe UI", Tahoma, Geneva, Verdana, sans-serif;
    padding: 24px 16px 40px;
}
.container {
    max-width: 1180px;
    margin: 0 auto;
}
.site-header { margin-bottom: 24px; }
.brand-lockup { display: flex; align-items: center; justify-content: center; gap: 14px; margin-bottom: 18px; color: var(--text); }
.brand-mark { width: 64px; height: 64px; object-fit: contain; }
.brand-lockup strong { display: block; color: var(--secondary); font-family: Georgia, "Times New Roman", serif; font-size: 2rem; line-height: 1; }
.brand-lockup span { display: block; color: var(--muted); margin-top: 5px; font-size: 0.88rem; }
h1, h2, h3, h4 { color: var(--text); }
h1, h2 { font-family: Georgia, "Times New Roman", serif; }
a { color: var(--secondary); }
.site-footer { margin-top: 48px; background: linear-gradient(135deg, #063247, #075985); color: #effcff; border-radius: 22px; padding: 30px; box-shadow: var(--shadow); }
.footer-grid { display: grid; grid-template-columns: 1.4fr 1fr 1fr 1.2fr; gap: 28px; }
.site-footer h3, .site-footer h4 { color: #b8f0f6; margin-top: 0; }
.site-footer p, .site-footer li { color: #d6eef2; line-height: 1.6; }
.site-footer a { color: #b8f0f6; text-decoration: none; }
.site-footer a:hover { text-decoration: underline; }
.footer-links { list-style: none; padding: 0; margin: 0; }
.footer-links li { margin-bottom: 8px; }
.footer-bottom { border-top: 1px solid rgba(255,255,255,0.18); margin-top: 24px; padding-top: 18px; display: flex; justify-content: space-between; gap: 15px; flex-wrap: wrap; font-size: 0.85rem; }
.footer-bottom p { margin: 0; }
@media (max-width: 800px) { .footer-grid { grid-template-columns: 1fr 1fr; } }
@media (max-width: 520px) { .footer-grid { grid-template-columns: 1fr; } .brand-lockup { justify-content: flex-start; } }
.top-nav {
    display: flex; gap: 10px; flex-wrap: wrap;
    background: linear-gradient(135deg, var(--secondary), var(--primary-dark));
    padding: 14px 18px; border-radius: 18px; margin: 6px 0 22px;
    box-shadow: var(--shadow); justify-content: center;
}
.top-nav a {
    color: white; background: rgba(255,255,255,0.12);
    padding: 10px 16px; border-radius: 12px; text-decoration: none;
    font-weight: 700; border: 1px solid rgba(255,255,255,0.15);
}
.top-nav a:hover { background: rgba(255,255,255,0.2); }
.card {
    background: linear-gradient(180deg, #fffefb 0%, #fff8ef 100%);
    border: 1px solid var(--line); border-radius: 20px;
    padding: 24px; margin-bottom: 22px; box-shadow: var(--shadow);
}
.btn, .btn-booking, .btn-expedia {
    display: inline-block; text-decoration: none; border-radius: 12px;
    font-weight: 700; transition: transform 0.2s ease; cursor: pointer;
}
.btn:hover, .btn-booking:hover, .btn-expedia:hover { transform: translateY(-1px); }
.btn { background: linear-gradient(135deg, var(--primary), var(--primary-dark)); color: white; padding: 12px 18px; }
.btn-booking { display: block; background: linear-gradient(135deg, #0f3d85, #1d5bbf); color: white; padding: 12px 16px; text-align: center; margin-bottom: 10px; }
.btn-expedia { display: block; background: linear-gradient(135deg, #ffca28, #f59e0b); color: #3f2a00; padding: 12px 16px; text-align: center; }
.btn-site-officiel { display: block; background: linear-gradient(135deg, var(--secondary), var(--primary-dark)); color: white; padding: 12px 16px; text-align: center; }
.hero-banner {
    background: linear-gradient(135deg, #0a7892 0%, #086b8d 45%, #064e72 100%);
    border-radius: 24px; padding: 28px; border: 1px solid rgba(5,78,114,0.22); color: #f2fdff; box-shadow: var(--shadow);
}
.hero-badges { display: flex; flex-wrap: wrap; gap: 10px; margin: 12px 0 18px; }
.hero-badges span {
    background: rgba(255,255,255,0.16); border: 1px solid rgba(255,255,255,0.24); color: #f2fdff; border-radius: 999px; padding: 7px 12px; font-weight: 700; font-size: 0.82rem;
}
.glass-box { background: rgba(255,255,255,0.72); border: 1px solid var(--line); border-radius: 18px; padding: 18px; }
.filters-box {
    background: linear-gradient(180deg, #e3f5f8 0%, #f8fdfe 100%);
    border: 1px solid var(--line); border-radius: 18px; padding: 20px; margin: 24px 0 18px;
    display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; box-shadow: var(--shadow);
}
.filters-box label { color: var(--muted); display: block; margin-bottom: 8px; font-weight: 700; }
.filters-box select {
    width: 100%; padding: 11px 12px; border-radius: 12px; border: 1px solid var(--line); background: #fff; color: var(--text); font-size: 0.97rem;
}
.btn-compare { width: 100%; border: none; background: linear-gradient(135deg, var(--success), #16a34a); color: white; padding: 14px 18px; border-radius: 14px; font-size: 1rem; font-weight: 800; cursor: pointer; box-shadow: var(--shadow); }
.comparison-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.smart-results-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px; }
.smart-results-grid .card { margin-bottom: 0; }
.rental-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.rental-grid .card { padding: 16px; margin-bottom: 0; }
.rental-grid h3 { font-size: 1.05rem; }
.rental-grid p { font-size: 0.86rem; line-height: 1.45; }
.review-card {
    background: linear-gradient(180deg, #fffaf6 0%, #fff1e0 100%);
    border: 1px solid var(--line); border-radius: 16px; padding: 18px; min-height: 170px;
}
.review-card .stars { color: var(--warning); font-size: 1.1rem; letter-spacing: 2px; }
.stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px,1fr)); gap: 16px; margin-top: 18px; }
.stat-item { background: rgba(255,255,255,0.5); border: 1px solid rgba(130,90,20,0.15); border-radius: 16px; padding: 18px; }
.stat-item strong { display: block; font-size: 1.5rem; }
.testimonial-section > h2 { color: var(--text) !important; }
.testimonial-section > div > div { background: linear-gradient(180deg, #fffaf6 0%, #fff1e0 100%) !important; border-color: var(--line) !important; }
.testimonial-section > div > div p { color: var(--muted) !important; }
.testimonial-section > div > div p:first-child { color: var(--warning) !important; }
.testimonial-section > div > div p strong { color: var(--text) !important; }
@media (max-width: 900px) { .rental-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 1000px) { .smart-results-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 768px) { .comparison-grid { grid-template-columns: 1fr; } .smart-results-grid { grid-template-columns: 1fr; } .rental-grid { grid-template-columns: 1fr; } .top-grid { grid-template-columns: 1fr !important; } }
.cookie-banner {
    position: fixed; bottom: 0; left: 0; right: 0; z-index: 9999;
    background: #063247; color: #effcff; padding: 18px 20px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: center;
    gap: 16px; box-shadow: 0 -8px 24px rgba(0,0,0,0.25);
}
.cookie-banner p { margin: 0; max-width: 640px; font-size: 0.92rem; line-height: 1.5; }
.cookie-banner a { color: #b8f0f6; }
.cookie-actions { display: flex; gap: 10px; flex-wrap: wrap; }
.cookie-actions button {
    border: none; border-radius: 10px; padding: 10px 18px; font-weight: 700; cursor: pointer;
}
.cookie-accept { background: var(--primary); color: white; }
.cookie-refuse { background: rgba(255,255,255,0.15); color: white; }
.fiche-photo-carte { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin: 15px 0; align-items: stretch; }
.fiche-photo-carte img, .fiche-photo-carte iframe { width: 100%; height: 260px; object-fit: cover; border-radius: 16px; border: 0; }
@media (max-width: 600px) { .fiche-photo-carte { grid-template-columns: 1fr; } .fiche-photo-carte img, .fiche-photo-carte iframe { height: 220px; } }
.hero-actions { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-top: 20px; }
.btn-itineraire {
    display: inline-block; padding: 14px 24px; border-radius: 14px; font-weight: 800;
    background: rgba(255,255,255,0.14); color: #fff; text-decoration: none;
    border: 1.5px solid rgba(255,255,255,0.6);
}
.btn-itineraire:hover { background: rgba(255,255,255,0.26); }
.btn-itineraire:focus-visible { outline: 3px solid #e59a21; outline-offset: 2px; }
/* ===== myhotelcompare : styles des articles (à ajouter à la feuille de style globale du site) ===== */

/* Texte et espacements de l'article */
.mhc-art{font-size:1.15rem;line-height:1.7}
.mhc-art p,.mhc-art li{font-size:1.15rem!important;line-height:1.7!important;margin:0 0 14px!important}
.mhc-art h2{font-size:1.7rem!important;line-height:1.25!important;margin:32px 0 12px!important}
.mhc-art h3{font-size:1.3rem!important;margin:22px 0 8px!important}
.mhc-art br{display:none!important}

/* Encadrés */
.mhc-note{border-left:5px solid #2dd4bf;background:rgba(45,212,191,.12);padding:14px 18px;border-radius:0 8px 8px 0;margin:16px 0}
.mhc-teaser{background:rgba(232,96,76,.12);padding:12px 16px;border-radius:8px;margin:16px 0}
.mhc-teaser b{color:#e8604c}
.mhc-toc{border:1px solid rgba(128,128,128,.35);border-radius:10px;padding:14px 18px;margin:16px 0}
.mhc-toc ol{margin:6px 0 0;padding-left:20px}

/* Tableaux */
.mhc-wrap{overflow-x:auto;margin:16px 0}
.mhc-table{width:100%;min-width:480px;border-collapse:collapse;box-shadow:0 2px 10px rgba(0,0,0,.08);border-radius:8px;overflow:hidden;font-size:1.05rem;margin:0}
.mhc-table th{background:linear-gradient(90deg,#ff7f6b,#2dd4bf);color:#fff;text-align:left;padding:10px 14px;font-size:1rem}
.mhc-table td{padding:10px 14px;border-bottom:1px solid rgba(128,128,128,.25)}
.mhc-table .n{text-align:right;white-space:nowrap}
.mhc-table tr.t td{font-weight:700;background:rgba(45,212,191,.12)}
.mhc-cap{font-size:.9rem!important;opacity:.75;margin:6px 0 16px!important}
.mhc-big{font-size:2.6rem;font-weight:800;color:#e8604c;line-height:1.1;margin:16px 0 4px}

/* Calculateur */
.mhc-calc{border:2px solid #2dd4bf;border-radius:12px;padding:18px;margin:16px 0}
.mhc-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:12px}
.mhc-calc label{display:block;font-size:.9rem;opacity:.85;margin-top:6px}
.mhc-calc input[type=number]{width:100%;padding:8px 10px;font-size:1rem;border:1px solid rgba(128,128,128,.5);border-radius:6px;background:transparent;color:inherit}
.mhc-check{display:flex;gap:10px;align-items:flex-start;margin:10px 0}
.mhc-check label{margin:0;opacity:1;font-size:.95rem}
.mhc-res{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:16px}
.mhc-box{border:1px solid rgba(128,128,128,.35);border-radius:10px;padding:14px}
.mhc-box.win{border:2px solid #2dd4bf;background:rgba(45,212,191,.12)}
.mhc-tot{font-size:1.6rem;font-weight:800;margin:4px 0 8px}
.mhc-box dl{margin:0;display:grid;grid-template-columns:1fr auto;gap:4px 12px}
.mhc-box dd{margin:0;text-align:right}
.mhc-verdict{margin-top:14px;font-weight:700}

/* FAQ */
.mhc-faq{border-bottom:1px solid rgba(128,128,128,.3);padding:10px 0}
.mhc-faq summary{cursor:pointer;font-weight:700}

@media(max-width:520px){.mhc-res{grid-template-columns:1fr}}

/* Carte 3D en fenêtre dans l'article */
.mhc-lb{position:fixed;inset:0;z-index:9998;background:rgba(5,15,22,.85);padding:14px;flex-direction:column;gap:10px}
.mhc-lb:target{display:flex!important}
.mhc-lbbar{display:flex;justify-content:space-between;gap:10px}
.mhc-lbbar a{background:#fff;color:#13313d;border-radius:99px;padding:8px 16px;text-decoration:none;font-weight:700}
.mhc-lb iframe{flex:1;width:100%;border:0;border-radius:12px;background:#0a1b25}
</style>

<script>
(function(){
  if (window.top !== window) return;
  var CIBLE = 'ou-partir-noel-2026-france-pepites.html';
  var EXCLUS = ['ou-partir-noel-2026-france-pepites', 'confidentialite', 'mentions-legales', 'contact', 'devenir-partenaire', 'apropos'];
  var KEY = 'popup_ski_ferme', JOURS = 7;
  for (var i = 0; i < EXCLUS.length; i++) { if (location.pathname.indexOf(EXCLUS[i]) !== -1) return; }
  try {
    var t = parseInt(localStorage.getItem(KEY) || '0', 10);
    if (t && Date.now() - t < JOURS * 86400000) return;
  } catch (e) {}

  var css = document.createElement('style');
  css.textContent =
    '.pop-ski{position:fixed;right:16px;bottom:16px;z-index:9990;width:300px;max-width:calc(100vw - 32px);background:#fff;border:1px solid #b9dfe7;border-left:5px solid #087f9b;border-radius:14px;padding:16px 18px 14px;box-shadow:0 12px 32px rgba(5,50,71,.25);animation:popski-in .4s ease-out}' +
    '.pop-ski-x{position:absolute;top:2px;right:2px;width:44px;height:44px;border:0;background:none;font-size:1.5rem;line-height:1;color:#52717c;cursor:pointer}' +
    '.pop-ski-t{margin:0 40px 6px 0;font-weight:800;font-size:1.05rem;color:#123443}' +
    '.pop-ski-d{margin:0 0 12px;font-size:.9rem;line-height:1.45;color:#123443}' +
    '.pop-ski-b{display:inline-block;background:linear-gradient(135deg,#087f9b,#056078);color:#fff;text-decoration:none;font-weight:700;padding:10px 16px;border-radius:12px}' +
    '.pop-ski-n{margin:10px 0 0;font-size:.75rem;color:#52717c}' +
    '.pop-ski-x:focus-visible,.pop-ski-b:focus-visible{outline:3px solid #e59a21;outline-offset:2px}' +
    '@keyframes popski-in{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}' +
    '@media (prefers-reduced-motion:reduce){.pop-ski{animation:none}}' +
    '@media (max-width:520px){.pop-ski{left:12px;right:12px;bottom:12px;width:auto;max-width:none}}';
  document.head.appendChild(css);

  var arme = false, affiche = false;
  function memoriser() { try { localStorage.setItem(KEY, String(Date.now())); } catch (e) {} }
  function cookiesEnAttente() {
    var b = document.getElementById('cookie-banner');
    return b && getComputedStyle(b).display !== 'none';
  }
  function afficher() {
    if (affiche) return;
    if (cookiesEnAttente()) { setTimeout(afficher, 2000); return; }
    affiche = true;
    var el = document.createElement('aside');
    el.className = 'pop-ski';
    el.setAttribute('role', 'complementary');
    el.setAttribute('aria-label', 'Bon plan ski');
    el.innerHTML = '<button type="button" class="pop-ski-x" aria-label="Fermer">×</button>' +
      '<p class="pop-ski-t">⛷️ Skier dès 25 € la journée</p>' +
      '<p class="pop-ski-d">Voir les stations les moins chères de France, avec la carte en 3D.</p>' +
      '<a class="pop-ski-b" href="' + CIBLE + '">Voir les stations</a>' +
      '<p class="pop-ski-n">Forfait journée à Schnepfenried, prix indicatif.</p>';
    el.querySelector('.pop-ski-x').addEventListener('click', function () { memoriser(); el.remove(); });
    el.querySelector('.pop-ski-b').addEventListener('click', function () {
      memoriser();
      if (window.gtag) { gtag('event', 'popup_ski_click'); }
    });
    document.body.appendChild(el);
  }
  function declencher() { if (arme) return; arme = true; afficher(); }

  setTimeout(declencher, 12000);
  window.addEventListener('scroll', function () {
    var h = document.documentElement.scrollHeight - window.innerHeight;
    if (h > 0 && window.scrollY / h > 0.4) declencher();
  }, { passive: true });
})();
</script>
<script nowprocket data-noptimize="1" data-cfasync="false" data-wpfc-render="false" seraph-accel-crit="1" data-no-defer="1" data-cmp-ab="2">
  (function () {
      var script = document.createElement("script");
      script.async = 1;
      script.setAttribute("data-cmp-ab","2");
      script.src = 'https://emrld.ltd/NTcxODA1.js?t=571805';
      document.head.appendChild(script);
  })();
</script>
"""

cookie_banner_html = """
<div id="cookie-banner" class="cookie-banner" style="display:none;">
    <p>Nous utilisons des cookies pour mesurer l'audience du site (Google Analytics). Vous pouvez accepter ou refuser ce suivi. Voir notre <a href="confidentialite.html">politique de confidentialité</a>.</p>
    <div class="cookie-actions">
        <button class="cookie-refuse" onclick="setCookieConsent(false)">Refuser</button>
        <button class="cookie-accept" onclick="setCookieConsent(true)">Accepter</button>
    </div>
</div>
<script>
(function() {
    function setCookieConsent(accepted) {
        localStorage.setItem('cookie_consent', accepted ? 'granted' : 'denied');
        gtag('consent', 'update', {
            'analytics_storage': accepted ? 'granted' : 'denied'
        });
        document.getElementById('cookie-banner').style.display = 'none';
    }
    window.setCookieConsent = setCookieConsent;

    document.addEventListener('DOMContentLoaded', function() {
        var saved = localStorage.getItem('cookie_consent');
        if (saved === 'granted') {
            gtag('consent', 'update', { 'analytics_storage': 'granted' });
        } else if (saved === null) {
            document.getElementById('cookie-banner').style.display = 'flex';
        }
        
    });
})();
</script>
"""

temoignages_html = """
<section id="partenaires" style="margin: 50px 0; text-align: center;">
    <p style="font-weight: bold; font-size: 15px; margin-bottom: 14px;">RÉSERVATION VIA NOS PARTENAIRES</p>
    <div style="margin-bottom: 15px; display: flex; justify-content: center; align-items: center; gap: 30px; flex-wrap: wrap;">
        <a href="https://www.booking.com/index.fr.html?aid=8012379" target="_blank" rel="nofollow sponsored noopener" style="background-color: #003580; color: white; width: 190px; min-height: 54px; padding: 8px 20px; border-radius: 6px; font-weight: 900; font-size: 18px; display: inline-flex; align-items: center; justify-content: center; text-decoration: none;">Booking.com</a>
        <a href="https://www.expedia.fr/" target="_blank" rel="nofollow sponsored noopener" style="background-color: #ffca28; color: #111827; width: 190px; min-height: 54px; padding: 8px 20px; border-radius: 6px; font-weight: 900; font-size: 18px; display: inline-flex; align-items: center; justify-content: center; text-decoration: none;">Expedia</a>
    </div>
    <p style="color: #52717c; font-size: 12px;">Liens affiliés : nous pouvons percevoir une commission, sans frais pour vous. <a href="mentions-legales.html">En savoir plus</a></p>
</section>
"""

footer_html = """
""" + cookie_banner_html + """
<footer class="site-footer">
    <div class="footer-grid">
        <div>
            <h3>Nomad</h3>
            <p>Le compagnon de voyage qui vous aide à choisir plus vite et à partir plus serein.</p>
        </div>
        <div>
            <h4>Explorer</h4>
            <ul class="footer-links">
                <li><a href="hotels.html">Hôtels</a></li>
                <li><a href="vos-desirs-sont-des-ordres.html">Recherche intelligente</a></li>
                <li><a href="compagnies-aeriennes.html">Compagnies aériennes</a></li>
                <li><a href="loueurs-vehicules.html">Location de véhicules</a></li>
                <li><a href="croisieres.html">Croisières</a></li>
                <li><a href="itineraire-decouverte.html">Itinéraire découverte</a></li>
                <li><a href="trajets-sans-autoroute.html">Trajets sans autoroute</a></li>
            </ul>
        </div>
        <div>
            <h4>À propos</h4>
            <ul class="footer-links">
                <li><a href="apropos.html">À propos de nous</a></li>
                <li><a href="confidentialite.html">Politique de confidentialité</a></li>
                <li><a href="mentions-legales.html">Mentions légales</a></li>
                <li><a href="contact.html">Contact</a></li>
                <li><a href="blog.html">Conseils de voyage</a></li>
            </ul>
        </div>
        <div>
            <h4>Votre retour compte</h4>
            <p>Une remarque ou une idée ? Contactez-nous directement sur Facebook.</p>
            <a class="btn" href="https://www.facebook.com/profile.php?id=61591545557027" target="_blank" rel="noopener">Nous contacter sur Facebook</a>
            <p style="margin: 18px 0 8px; font-weight: 700; color: #b8f0f6;">Suivez-nous</p>
            <div style="display: flex; gap: 10px; flex-wrap: wrap;">
                <a href="https://www.facebook.com/profile.php?id=61591545557027" target="_blank" rel="noopener" aria-label="Facebook MyHotelCompare" style="display: inline-flex; align-items: center; gap: 8px; padding: 9px 16px; border-radius: 999px; background: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.28); color: #ffffff; font-weight: 700; text-decoration: none;">📘 Facebook</a>
                <a href="https://www.youtube.com/channel/UCpcOrtU1wIQbOS3i2SHH5mQ" target="_blank" rel="noopener" aria-label="Chaîne YouTube MyHotelCompare" style="display: inline-flex; align-items: center; gap: 8px; padding: 9px 16px; border-radius: 999px; background: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.28); color: #ffffff; font-weight: 700; text-decoration: none;">▶️ YouTube</a>
            </div>
        </div>
    <div class="footer-bottom">
        <p>©2026 Myhotelcompare . Tous droits réservés.</p>
        <p><a href="index.html">Accueil</a> · <a href="blog.html">Blog</a> · Propulsé par l'IA</p>
    </div>
</footer>
"""
def _texte(valeur):
    """Met n'importe quelle valeur JSON (texte, liste, dict) à plat dans une phrase lisible."""
    if valeur is None:
        return ""
    if isinstance(valeur, (list, tuple)):
        return " ; ".join(t for t in (_texte(v) for v in valeur) if t)
    if isinstance(valeur, dict):
        return " ; ".join(t for t in (_texte(v) for v in valeur.values()) if t)
    return re.sub(r"\s+", " ", str(valeur)).strip()


def generer_base_connaissances(loueurs, croisieres):
    """Écrit base-connaissances.js (toutes les infos du site : hôtels, FAQ, accès, compagnies,
    loueurs, croisières, blog) et visas-data.js (règles de visa par nationalité et par pays)
    utilisés par la page « Vos désirs sont des ordres »."""
    docs = []      # passages de texte interrogeables
    etabs = []     # établissements + aéroport le plus proche
    villes = {}    # ville -> pays

    def ajouter_etablissement(nom, d, url, genre):
        ville = _texte(d.get("ville"))
        pays = _texte(d.get("pays"))
        lieu = ", ".join(p for p in (ville, pays) if p)
        titre = f"{nom} ({lieu})" if lieu else nom
        if ville:
            villes[ville] = pays
        corps = [_texte(d.get("description_ia") or d.get("description"))[:600]]
        if d.get("prix_moyen"):
            corps.append("Prix : " + _texte(d.get("prix_moyen")))
        if d.get("etoiles") and str(d.get("etoiles")) != "N/C":
            corps.append(f"{d.get('etoiles')} étoiles")
        if d.get("equipements"):
            corps.append("Équipements : " + _texte(d.get("equipements")))
        positifs = [nettoyer_avis(p) for p in (d.get("points_positifs") or [])]
        negatifs = [nettoyer_avis(p) for p in (d.get("points_negatifs") or [])]
        if positifs:
            corps.append("Points positifs : " + _texte(positifs))
        if negatifs:
            corps.append("Points négatifs : " + _texte(negatifs))
        pour_qui = d.get("pour_qui")
        if pour_qui:
            corps.append("Pour qui : " + _texte(pour_qui))
        nomad = d.get("Nomad, vous en dit plus") or d.get("nomad_vous_en_dit_plus")
        if nomad:
            corps.append(_texte(nomad))
        docs.append({"t": titre, "u": url, "k": genre, "x": " ".join(c for c in corps if c)})

        for item in d.get("faq") or []:
            if isinstance(item, dict) and item.get("question"):
                docs.append({"t": f"{nom} : {_texte(item.get('question'))}", "u": url, "k": "faq",
                             "x": _texte(item.get("reponse"))})

        acces = d.get("acces") or {}
        environs = _texte(d.get("environs"))
        if acces or environs:
            docs.append({"t": f"{nom} : accès, aéroport et alentours", "u": url, "k": "acces",
                         "x": " ".join(t for t in (_texte(acces), environs) if t)})

        if d.get("avertissement_visa_sinai"):
            docs.append({"t": f"{nom} : visa et formalités", "u": url, "k": "visa",
                         "x": _texte(d.get("avertissement_visa_sinai"))})

        if isinstance(acces, dict):
            aeroport = _texte(acces.get("aeroport_le_plus_proche"))
            autres = [_texte(v) for k, v in acces.items() if v and k != "aeroport_le_plus_proche"]
        else:
            aeroport, autres = "", [_texte(acces)] if acces else []
        if aeroport or autres:
            etabs.append({"n": nom, "u": url, "v": ville, "p": pays, "a": aeroport, "ac": autres})

    for nom, d in HOTELS_DATA_COMPLET.items():
        slug = nettoyer_slug(nom)
        if slug:
            ajouter_etablissement(nom, d, f"{slug}.html", "hotel")
    for nom, d in LOGEMENTS_DATA_COMPLET.items():
        slug = nettoyer_slug(nom)
        if slug:
            ajouter_etablissement(nom, d, f"atypique-{slug}.html", "logement")

    # Compagnies aériennes
    for nom, a in AIRLINES_DATA.items():
        url = f"{nettoyer_slug(nom)}.html"
        morceaux = []
        for cle, libelle in (("resume", ""), ("categorie", "Catégorie : "), ("alliance", "Alliance : "),
                             ("histoire", "Histoire : "), ("flotte", "Flotte : "), ("securite", "Sécurité : "),
                             ("liaisons", "Liaisons fréquentes : "), ("pour_qui", "Pour qui : "),
                             ("points_positifs", "Points positifs : "), ("points_negatifs", "Points de vigilance : ")):
            if a.get(cle):
                morceaux.append(libelle + _texte(a.get(cle)))
        docs.append({"t": f"{nom} (compagnie aérienne)", "u": url, "k": "compagnie", "x": " ".join(morceaux)})
        if a.get("bagages"):
            docs.append({"t": f"{nom} : bagages", "u": url, "k": "compagnie", "x": _texte(a.get("bagages"))})

    # Loueurs de véhicules
    for nom, info in loueurs.items():
        docs.append({"t": f"{nom} (location de véhicules)", "u": "loueurs-vehicules.html", "k": "loueur",
                     "x": f"{info.get('rang', '')} Note : {info.get('note', '')}. {info.get('resume', '')}"})

    # Croisières
    for nom, c in croisieres.items():
        corps = " ".join([
            _texte(c.get("description")), f"Compagnie : {_texte(c.get('compagnie'))}.",
            f"Région : {_texte(c.get('region'))}.", f"Durée : {_texte(c.get('duree'))}.",
            f"Départ : {_texte(c.get('depart'))}.", f"Prix : {_texte(c.get('prix_moyen'))}.",
            f"Avis : {_texte(c.get('avis'))}.", "Itinéraire : " + _texte(c.get("itineraire")),
        ])
        docs.append({"t": nom, "u": f"{nettoyer_slug(nom)}.html", "k": "croisiere", "x": corps})

    # Articles du blog
    if os.path.exists("blog_data.json"):
        try:
            with open("blog_data.json", "r", encoding="utf-8") as f:
                for art in json.load(f):
                    titre = _texte(art.get("titre"))
                    slug = nettoyer_slug(art.get("slug") or titre)
                    if slug:
                        docs.append({"t": titre, "u": f"{slug}.html", "k": "blog",
                                     "x": (_texte(art.get("resume")) + " " + _texte(art.get("details")))[:1800]})
        except Exception as e:
            print(f"Blog ignoré dans la base de connaissances : {e}")

    # Informations générales sur le site
    docs.extend([
        {"t": "Devenir partenaire", "u": "devenir-partenaire.html", "k": "info",
         "x": "Hôteliers et propriétaires : référencez votre établissement sur MyHotelCompare via le formulaire de partenariat."},
        {"t": "Contact", "u": "contact.html", "k": "info",
         "x": "Pour toute question, remarque ou suggestion, contactez l'équipe MyHotelCompare sur Facebook ou par email."},
        {"t": "Liens affiliés et réservation", "u": "mentions-legales.html", "k": "info",
         "x": "MyHotelCompare est un comparateur : les réservations s'effectuent chez les partenaires (Booking.com, Expedia). Certains liens sont affiliés, sans coût supplémentaire pour vous."},
        {"t": "Vols et billets d'avion", "u": "hotels.html", "k": "info",
         "x": "Chaque fiche d'hôtel propose un comparateur de vols : choisissez votre ville de départ pour comparer les billets vers l'aéroport de destination."},
    ])

    base = {"docs": docs, "etabs": etabs, "villes": [{"v": v, "p": p} for v, p in sorted(villes.items())]}
    write_html(OUTPUT_DIR / "base-connaissances.js",
               "window.NOMAD_KB=" + json.dumps(base, ensure_ascii=False, separators=(",", ":")) + ";")

    # --- Visas : règle par nationalité et par pays de destination ---
    nationalites = charger_nationalites()
    destinations = {}
    for d in list(HOTELS_DATA_COMPLET.values()) + list(LOGEMENTS_DATA_COMPLET.values()):
        pays = _texte(d.get("pays"))
    if pays:
            destinations.setdefault(normaliser_avec_alias(pays), pays)
    # Toutes les destinations du fichier des visas (même sans hôtel sur le site)
    for _code, _info in nationalites.items():
        if _code.startswith("_") or not isinstance(_info, dict):
            continue
        for _nom_dest in (_info.get("regles_destinations") or {}):
            destinations.setdefault(normaliser_avec_alias(_nom_dest), _nom_dest)
    regle_defaut = "Règle standard applicable. Veuillez vérifier les exigences locales auprès du consulat compétent."
    nats, regles, index_regles, regles_par_nat = {}, [], {}, {}
    for code, info in nationalites.items():
        if code.startswith("_") or not isinstance(info, dict):
            continue
        nats[code] = info.get("nom", code)
        regles_par_nat[code] = {
            normaliser_avec_alias(nom_dest): texte
            for nom_dest, texte in (info.get("regles_destinations") or {}).items()
        }
    dest = {}
    for cle, nom_affiche in destinations.items():
        par_nat = {}
        for code, info in nationalites.items():
            if code not in nats:
                continue
            regle = regles_par_nat[code].get(cle) or info.get("regle_generale") or regle_defaut
            if regle not in index_regles:
                index_regles[regle] = len(regles)
                regles.append(regle)
            par_nat[code] = index_regles[regle]
        dest[cle] = {"n": nom_affiche, "r": par_nat}
    visas = {"nats": nats, "regles": regles, "dest": dest}
    write_html(OUTPUT_DIR / "visas-data.js",
               "window.NOMAD_VISAS=" + json.dumps(visas, ensure_ascii=False, separators=(",", ":")) + ";")
    print(f"Base de connaissances : {len(docs)} passages, {len(etabs)} établissements, "
          f"{len(dest)} pays de destination, {len(nats)} nationalités.")



def generate_information_pages():
    pages = {
        "apropos.html": ("À propos de MyHotelCompare", """
            <p>MyHotelCompare, propulsé par Nomad, vous aide à comparer les hébergements et les services de voyage plus simplement.</p>
            <h2>Notre mission</h2>
            <p>Nous rassemblons les informations essentielles pour vous permettre de choisir un séjour adapté à vos envies et à votre budget.</p>
            <h2>Notre approche</h2>
            <p>Notre comparateur met en avant les prix, les équipements, les avis et les points forts des établissements dans une interface claire.</p>
        """),
        "confidentialite.html": ("Politique de confidentialité", """
            <p><strong>Dernière mise à jour : octobre 2026</strong></p>

            <h2>Responsable du traitement</h2>
            <p>Mouad Guemati (Entreprise Individuelle), Fegersheim, 67640, France.<br>
            Contact : <a href="mailto:myhotelcompare@gmail.com">myhotelcompare@gmail.com</a></p>

            <h2>Données collectées</h2>
            <ul>
                <li>Les informations que vous nous transmettez volontairement (formulaire de contact)</li>
                <li>Des données techniques de navigation (adresse IP, appareil, pages visitées) via Google Analytics, uniquement si vous avez donné votre consentement</li>
                <li>Les villes de départ et d'arrivée et les paramètres saisis dans le planificateur d'itinéraires (durée de conduite, consommation, prix du carburant, date de départ facultative)</li>
            </ul>

            <h2>Finalités et base légale</h2>
            <ul>
                <li><strong>Répondre à vos demandes</strong> — intérêt légitime</li>
                <li><strong>Mesure d'audience (Google Analytics)</strong> — votre consentement, recueilli via le bandeau cookies</li>
                <li><strong>Fonctionnement technique du site</strong> — intérêt légitime</li>
                <li><strong>Calculer votre itinéraire et proposer des étapes</strong> — exécution de votre demande</li>
            </ul>

            <h2>Cookies</h2>
            <p>Ce site utilise Google Analytics (identifiant G-RLVNV2211J) pour mesurer l'audience. Ces cookies ne
            sont déposés qu'après votre consentement explicite via le bandeau affiché lors de votre première
            visite. Vous pouvez retirer votre consentement à tout moment en effaçant les cookies de votre
            navigateur.</p>

            <h2>Durée de conservation</h2>
            <p>Les données de mesure d'audience sont conservées 13 mois maximum, conformément aux recommandations
            de la CNIL. Les données transmises via le formulaire de contact sont conservées le temps nécessaire
            au traitement de votre demande. Les villes saisies dans le planificateur ne sont pas enregistrées par MyHotelCompare : seuls les résultats de calcul sont conservés temporairement dans une mémoire technique (de 24 heures à 7 jours), sans lien avec votre identité. Votre adresse IP est utilisée pendant environ une minute pour limiter les abus.</p>

            <h2>Destinataires des données</h2>
            <p>Vos données de navigation (si consentement donné) sont transmises à Google (Google Analytics),
            susceptible de les traiter en dehors de l'Union Européenne (États-Unis), dans le cadre de garanties
            contractuelles types approuvées par la Commission européenne. Notre hébergeur, Render Services, Inc.
            (États-Unis), traite les données techniques nécessaires à la mise à disposition du site. Aucune
            donnée personnelle n'est vendue à des tiers. Le planificateur d'itinéraires transmet les villes saisies et les coordonnées du trajet à des prestataires techniques : Cloudflare, Inc. (États-Unis), qui exécute notre service de calcul et reçoit à cette occasion votre adresse IP, HeiGIT (Allemagne) pour le calcul d'itinéraire (OpenRouteService) et Geoapify pour les suggestions de villes, de lieux et de restaurants. L'affichage de la carte charge par ailleurs des fonds de carte depuis OpenStreetMap et la bibliothèque Leaflet depuis le service unpkg.com, qui reçoivent également votre adresse IP.</p>

            <h2>Vos droits</h2>
            <p>Conformément au RGPD, vous disposez d'un droit d'accès, de rectification, d'effacement, de
            limitation, d'opposition et de portabilité de vos données. Vous pouvez exercer ces droits en nous
            contactant à <a href="mailto:myhotelcompare@gmail.com">myhotelcompare@gmail.com</a>. Vous disposez
            également du droit d'introduire une réclamation auprès de la
            <a href="https://www.cnil.fr" target="_blank" rel="noopener">CNIL</a>.</p>
        """),
        "mentions-legales.html": ("Mentions légales", """
            <h2>Éditeur du site</h2>
            <p>Le site MyHotelCompare est édité par Mouad Guemati, Entreprise Individuelle (EI).<br>
            SIRET : 451 851 198 00029<br>
            Adresse : Fegersheim, 67640, France<br>
            Contact : <a href="mailto:myhotelcompare@gmail.com">myhotelcompare@gmail.com</a></p>

            <h2>Directeur de la publication</h2>
            <p>Mouad Guemati</p>

            <h2>Hébergement</h2>
            <p>Ce site est hébergé par :<br>
            Render Services, Inc.<br>
            525 Brannan St, Suite 300, San Francisco, CA 94107, États-Unis<br>
            <a href="https://render.com" target="_blank" rel="noopener">render.com</a></p>

            <h2>Propriété intellectuelle</h2>
            <p>L'ensemble des contenus présents sur ce site (textes, logo, mise en page) est la propriété de
            MyHotelCompare, sauf mention contraire. Les photographies proviennent de banques d'images libres de
            droits (Unsplash) ou de leurs propriétaires respectifs. Toute reproduction sans autorisation est
            interdite.</p>

            <h2>Liens affiliés et partenariats</h2>
            <p>Certains liens présents sur ce site (notamment vers Booking.com et Expedia) sont des liens
            affiliés ou sponsorisés. MyHotelCompare peut percevoir une commission sur les réservations
            effectuées via ces liens, sans coût supplémentaire pour vous. Cela n'influence pas le classement ou
            la présentation des offres comparées.</p>

            <h2>Limitation de responsabilité</h2>
            <p>MyHotelCompare agit en tant que comparateur et ne vend ni ne réserve directement les prestations
            (hôtels, vols, locations de véhicules, croisières) présentées sur le site. Les réservations
            s'effectuent auprès de partenaires tiers (Booking.com, Expedia, etc.), seuls responsables du bon
            déroulement de la prestation réservée. MyHotelCompare s'efforce d'assurer l'exactitude des
            informations affichées mais ne peut garantir l'absence d'erreur ou de délai de mise à jour des prix
            et disponibilités.</p>

            <h2>Droit applicable</h2>
            <p>Les présentes mentions légales sont soumises au droit français.</p>
        """),
        "contact.html": ("Contactez-nous", """
            <p>Une question, une remarque ou une suggestion ? Notre équipe vous répondra avec plaisir.</p>
            <p><a class="btn" href="https://www.facebook.com/profile.php?id=61591545557027" target="_blank" rel="noopener">Nous contacter sur Facebook</a></p>
            <p>Notre équipe vous répond directement sur Facebook dans les meilleurs délais.</p>
        """),
        "devenir-partenaire.html": ("Devenir partenaire", """
            <p>Vous gérez un hôtel, un gîte ou un logement atypique ? Référencez votre établissement sur MyHotelCompare et gagnez en visibilité auprès de nos visiteurs.</p>
            <form id="form-partenaire" style="display: grid; gap: 16px; max-width: 560px; margin-top: 20px;">
                <div>
                    <label style="font-weight:700; display:block; margin-bottom:6px;">Nom de l'établissement *</label>
                    <input type="text" id="p-nom" required style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line);">
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:16px;">
                    <div>
                        <label style="font-weight:700; display:block; margin-bottom:6px;">Ville *</label>
                        <input type="text" id="p-ville" required style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line);">
                    </div>
                    <div>
                        <label style="font-weight:700; display:block; margin-bottom:6px;">Pays *</label>
                        <input type="text" id="p-pays" required style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line);">
                    </div>
                </div>
                <div>
                    <label style="font-weight:700; display:block; margin-bottom:6px;">Type d'hébergement</label>
                    <select id="p-type" style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line);">
                        <option value="Hôtel">Hôtel</option>
                        <option value="Logement atypique">Logement atypique</option>
                        <option value="Autre">Autre</option>
                    </select>
                </div>
                <div>
                    <label style="font-weight:700; display:block; margin-bottom:6px;">Votre email de contact *</label>
                    <input type="email" id="p-email" required style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line);">
                </div>
                <div>
                    <label style="font-weight:700; display:block; margin-bottom:6px;">Téléphone (facultatif)</label>
                    <input type="tel" id="p-tel" style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line);">
                </div>
                <div>
                    <label style="font-weight:700; display:block; margin-bottom:6px;">Message (facultatif)</label>
                    <textarea id="p-message" rows="4" style="width:100%; padding:11px 12px; border-radius:12px; border:1px solid var(--line); font-family:inherit;"></textarea>
                </div>
                <button type="submit" class="btn-compare" style="width:auto; padding:14px 26px;">Envoyer ma demande par email</button>
            </form>
            <p id="p-confirmation" style="display:none; margin-top:16px; color: var(--success); font-weight:700;">Votre client email va s'ouvrir avec votre demande pré-remplie — il ne reste plus qu'à l'envoyer !</p>
            <script>
            document.getElementById('form-partenaire').addEventListener('submit', function(event) {
                event.preventDefault();
                const nom = document.getElementById('p-nom').value;
                const ville = document.getElementById('p-ville').value;
                const pays = document.getElementById('p-pays').value;
                const type = document.getElementById('p-type').value;
                const email = document.getElementById('p-email').value;
                const tel = document.getElementById('p-tel').value;
                const message = document.getElementById('p-message').value;

                const sujet = `Demande de partenariat - ${nom}`;
                const corps = `Nom de l'établissement : ${nom}\\nVille : ${ville}\\nPays : ${pays}\\nType d'hébergement : ${type}\\nEmail de contact : ${email}\\nTéléphone : ${tel || 'Non renseigné'}\\n\\nMessage :\\n${message || 'Aucun message'}`;

                const lienMailto = `mailto:myhotelcompare@gmail.com?subject=${encodeURIComponent(sujet)}&body=${encodeURIComponent(corps)}`;
                window.location.href = lienMailto;
                document.getElementById('p-confirmation').style.display = 'block';
            });
            </script>
        """),
    }
    for filename, (title, body) in pages.items():
        page = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>{title} | MyHotelCompare</title>{global_style}</head>
<body><div class="container">{menu_html}<main class="card"><h1>{title}</h1>{body}</main>{footer_html}</div></body></html>"""
        write_html(OUTPUT_DIR / filename, page)

# 1. Chargement des données d'hôtels depuis data/
HOTELS_DATA_COMPLET = {}
all_hotels = []
data_dir = "data"

if os.path.exists(data_dir):
    for filename in os.listdir(data_dir):
        if filename.endswith(".json") and filename != "promo_semaine.json":
            chemin_fichier = os.path.join(data_dir, filename)
            with open(chemin_fichier, "r", encoding="utf-8") as f:
                try:
                    data = json.load(f)
                    if isinstance(data, dict):
                        for nom, d in data.items():
                            if not isinstance(d, dict): continue
                            slug = nettoyer_slug(nom)
                            if slug:
                                HOTELS_DATA_COMPLET[nom] = d
                                all_hotels.append({
                                    'nom': nom, 'slug': slug, 'ville': d.get('ville', ''), 'pays': d.get('pays', ''),
                                    'etoiles': d.get('etoiles', 'N/C'), 'prix': d.get('prix_moyen', 'Sur demande'),
                                    'image': d.get('image', ''), 'description': d.get('description_ia') or d.get('description', ''),
                                    'equipements': d.get('equipements') or [],
                                    'lien_booking': update_booking_aid(d.get('lien_booking', '#'), nom, d.get('ville', ''), d.get('pays', '')),
                                    'lien_expedia': update_expedia_link(d.get('lien_expedia', '#'), nom, d.get('ville', ''), d.get('pays', ''))
                                })
                except Exception as e:
                    print(f"Erreur sur {filename}: {e}")

with open(os.path.join(output_dir, "hotels.json"), "w", encoding="utf-8") as f:
    json.dump(all_hotels, f, ensure_ascii=False, indent=4)

# 1bis. Chargement des logements atypiques depuis data_logements/
LOGEMENTS_DATA_COMPLET = {}
all_logements = []
logements_dir = "data_logements"

if os.path.exists(logements_dir):
    for filename in os.listdir(logements_dir):
        if filename.endswith(".json") and filename != "_geocode_cache.json":
            chemin_fichier = os.path.join(logements_dir, filename)
            with open(chemin_fichier, "r", encoding="utf-8") as f:
                try:
                    data = json.load(f)
                    if isinstance(data, dict):
                        for nom, d in data.items():
                            if not isinstance(d, dict): continue
                            slug = nettoyer_slug(nom)
                            if not slug: continue
                            type_val = str(d.get('type') or 'atypique').strip().lower()
                            LOGEMENTS_DATA_COMPLET[nom] = d
                            lat_manuel_brut = d.get('lat')
                            lng_manuel_brut = d.get('lng')
                            all_logements.append({
                                'nom': nom, 'slug': slug, 'type': type_val,
                                'ville': d.get('ville', ''), 'pays': d.get('pays', ''),
                                'prix': d.get('prix_moyen', 'Sur demande'),
                                'image': d.get('image', ''),
                                'lat_manuel': float(lat_manuel_brut) if lat_manuel_brut not in (None, '') else None,
                                'lng_manuel': float(lng_manuel_brut) if lng_manuel_brut not in (None, '') else None,
                                'lien_booking': update_booking_aid(d.get('lien_booking', '#'), nom, d.get('ville', ''), d.get('pays', '')),
                                'lien_expedia': update_expedia_link(d.get('lien_expedia', '#'), nom, d.get('ville', ''), d.get('pays', ''))
                            })
                except Exception as e:
                    print(f"Erreur sur {filename}: {e}")

types_uniques = sorted(set(l['type'] for l in all_logements if l.get('type')))

# Géocodage de chaque logement (mis en cache — rapide dès le 2e build)
# Les coordonnées manuelles (lat/lng dans le JSON) sont toujours prioritaires
geocode_cache = charger_cache_geocodage()
for logement in all_logements:
    if logement.get('lat_manuel') is not None and logement.get('lng_manuel') is not None:
        logement['lat'] = logement['lat_manuel']
        logement['lng'] = logement['lng_manuel']
    else:
        coords = geocoder_lieu(logement.get('ville', ''), logement.get('pays', ''), geocode_cache)
        logement['lat'] = coords['lat'] if coords else None
        logement['lng'] = coords['lng'] if coords else None
sauvegarder_cache_geocodage(geocode_cache)

TYPE_ICONES = {
    'cabane': '🌳', 'yourte': '🏕️', 'bulle': '✨', 'roulotte': '🚐',
    'chateau': '🏰', 'peniche': '🚤', 'tipi': '⛺', 'phare': '🗼', 'atypique': '🏡'
}

def icone_type(type_slug):
    return TYPE_ICONES.get(type_slug, '🏡')

def image_pour_type(type_nom, type_slug):
    """Utilise images/atypique_<type>.jpg si elle existe, sinon la 1ère photo dispo pour ce type."""
    chemin_dedie = f"images/atypique_{type_slug}.jpg"
    if (BASE_DIR / chemin_dedie).exists():
        return chemin_dedie
    for logement in all_logements:
        if logement['type'] == type_nom and logement.get('image'):
            return logement['image']
    return ""

# Mosaïque pour la page d'accueil (limitée à 6 catégories + "Voir tout")
mosaique_items = ""
for type_nom in types_uniques[:6]:
    type_slug = nettoyer_slug(type_nom)
    img = image_pour_type(type_nom, type_slug)
    icone = icone_type(type_slug)
    img_tag = (
        f'<img src="{img}" alt="{escape_html(type_nom)}" style="width:100%; height:100%; object-fit:cover;">'
        if img else
        f'<div style="width:100%; height:100%; display:flex; align-items:center; justify-content:center; font-size:2.2rem; background:var(--panel-strong);">{icone}</div>'
    )
    mosaique_items += f"""
    <a href="logement-{type_slug}.html" style="text-decoration:none; color:var(--text); width:110px;">
        <div style="width:100px; height:100px; border-radius:50%; overflow:hidden; margin:0 auto 8px; border:3px solid var(--primary); box-shadow: var(--shadow);">
            {img_tag}
        </div>
        <span style="font-weight:700; font-size:0.88rem;">{icone} {escape_html(type_nom.capitalize())}</span>
    </a>"""

if types_uniques:
    mosaique_items += """
    <a href="logements-atypiques.html" style="text-decoration:none; color:var(--text); width:110px;">
        <div style="width:100px; height:100px; border-radius:50%; overflow:hidden; margin:0 auto 8px; border:3px dashed var(--secondary); box-shadow: var(--shadow); display:flex; align-items:center; justify-content:center; background:var(--panel);">
            <span style="font-size:1.8rem;">➕</span>
        </div>
        <span style="font-weight:700; font-size:0.88rem;">Voir tout</span>
    </a>"""

mosaique_html = f"""
<div class="glass-box" style="margin: 26px 0 10px; text-align: center;">
    <h2 style="margin-top:0;">🌿 Envie d'un séjour hors du commun ?</h2>
    <p style="color: var(--muted); margin-bottom: 20px;">Cabanes, yourtes, bulles... explorez nos logements les plus insolites.</p>
    <div style="display: flex; justify-content: center; gap: 22px; flex-wrap: wrap;">
        {mosaique_items}
    </div>
</div>
""" if types_uniques else ""

# 2. Recherche intelligente en langage naturel


codes_pays_json = json.dumps(CODES_PAYS, ensure_ascii=False)

base_lien_vol_recherche = LIEN_VOLS_TEMPLATE.split("{params}")[0]
recherche_intelligente_page = f"""<!DOCTYPE html>
<html lang="fr">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Vos désirs sont des ordres | MyHotelCompare</title>{global_style}</head>
<script src="villes-aeroports.js"></script>
<body><div class="container">{menu_html}
<main class="card" style="background: linear-gradient(135deg, #075985 0%, #087f9b 100%); color: white;">
    <p style="margin:0 0 8px; font-weight:700; color:#b8f0f6;">NOMAD SMART SEARCH</p>
    <h1 style="color:white; margin:0 0 12px;">Vos désirs sont des ordres</h1>
    <p style="color:#effcff; max-width:760px; line-height:1.7;">Posez votre question comme vous le feriez à un conseiller. Nomad repère la destination, le budget et les équipements recherchés, et répond aussi à vos questions sur les visas, les aéroports, les compagnies aériennes et toutes les informations du site.</p>
    <form id="smart-search" style="display:flex; gap:12px; flex-wrap:wrap; margin-top:22px;">
        <input id="smart-query" type="search" required value="Je recherche un hôtel à Djerba en Tunisie à moins de 900 euros la semaine avec un parc aquatique" placeholder="Exemple : un hôtel à Djerba à moins de 900 euros avec un parc aquatique" style="flex:1 1 520px; min-width:220px; padding:15px 16px; border:0; border-radius:12px; color:#123443; font-size:1rem;">
        <button class="btn-compare" type="submit" style="width:auto; padding:14px 22px; background:#e59a21;">Rechercher</button>
    </form>
    <p style="font-size:.86rem; color:#d6eef2; margin:12px 0 0;">Essayez : « Faut-il un visa pour l'Égypte ? », « Quel aéroport pour aller à Djerba ? », « Un camping en France avec piscine », « Quelle compagnie dessert Charm el-Cheikh ? »</p>
</main>
<section id="smart-answers" aria-live="polite"></section>
<section id="smart-results" aria-live="polite"></section>
{footer_html}
</div>
<script src="reponses-site.js"></script>
<script src="recherche-nomad.js"></script>
<script>
const hotels = {json.dumps(all_hotels, ensure_ascii=False)};
const DEST_CODES = {codes_pays_json};

const BASE_LIEN_VOL = "{base_lien_vol_recherche}";

function normaliserPays(txt) {{
    return normalize(txt).replace(/\\s+/g, '').replace(/-/g, '');
}}

function trouverVilleDepart(normalizedQuery) {{
    const motsCles = ['depuis ', 'de ', 'au depart de ', 'au départ de '];
    for (const v of VILLES_AEROPORTS) {{
        const nomVille = normalize(v.ville.split(',')[0]);
         if (nomVille.length > 3 && (' ' + normalizedQuery.replace(/[^a-z0-9]+/g, ' ') + ' ').includes(' ' + nomVille + ' ')) {{
            return v;
        }}
    }}
    return null;
}}
const stopWords = new Set(['je','recherche','cherche','un','une','des','de','du','la','le','les','a','à','en','au','aux','avec','pour','dans','sur','mon','ma','mes','hotel','hôtel','semaine','euros','euro','prix','moins','que','qui','et']);
['hebergement','hebergements','logement','logements','hotels','etablissement','etablissements','sejour','sejours','vacances','voyage','voyager','il','ils','elle','elles','ya','existe','existent','propose','proposez','proposer','moi','nous','vous','veux','voudrais','souhaite','besoin','trouver','trouve','avez','est','sont','ont','avoir','faut','visa','visas','compagnie','compagnies','aerienne','aeriennes','vol','vols','aeroport','aeroports','quel','quelle','quels','quelles','comment','combien','cette','ces','cet','notre','nos','votre','vos','quand','pourquoi','faire','aller','chez','vers','sans','donc','mais','son','ses','leur','leurs','ainsi','alors'].forEach(w => stopWords.add(w));
const aliases = {{
    'parc aquatique': ['parc aquatique','aqua parc','aquapark','aquatique'],
    'tout compris': ['tout compris','all inclusive'],
    'piscine': ['piscine'], 'plage': ['plage','bord de mer'], 'spa': ['spa','thalasso'],
    'famille': ['famille','familial'], 'adulte': ['adulte','adult only'],
    'sur l eau': ['sur l\\'eau','sur l eau','pilotis','overwater','over water','over-water','water villa','houseboat','peniche','bungalow sur l\\'eau','villa sur l\\'eau','chambre sur l\\'eau','cabane flottante','cabanes flottantes','logement flottant','hebergement flottant','maison flottante','villa flottante','bateau-maison','cabane sur l\\'eau']
}};
const noiseEquipment = new Set(['climatisation', 'wi-fi gratuit', 'connexion wi-fi gratuite', 'parking gratuit', 'parking prive', 'reception ouverte 24h/24', 'wi-fi', 'wifi gratuit']);
const allWorldCountries = ['france','espagne','italie','portugal','allemagne','belgique','suisse','angleterre','royaume-uni','grece','turquie','maroc','tunisie','egypte','emirats arabes unis','etats-unis','canada','mexique','bresil','japon','chine','thailande','vietnam','maldives','seychelles','ile maurice','indonesie','malaisie','singapour','inde','pays-bas','autriche','croatie','montenegro','albanie','hongrie','pologne','republique tcheque','chypre'];

function normalize(value) {{
    return String(value || '').toLowerCase().replace(/[\\u2019\\u2018`]/g, "'").normalize('NFD').replace(/[\\u0300-\\u036f]/g, '');
}}
function normalizePriceToWeek(priceText) {{
    const t = normalize(priceText);
    const numbers = (t.match(/\\d+(?:[.,]\\d+)?/g) || []).map(n => Number(n.replace(',', '.')));
    if (!numbers.length) return null;
    const avg = numbers.reduce((a, b) => a + b, 0) / numbers.length;
    return t.includes('nuit') ? avg * 7 : avg;
}}
function searchable(hotel) {{
    return normalize([hotel.nom, hotel.ville, hotel.pays, hotel.prix, hotel.description, hotel.image].concat(hotel.equipements || []).join(' '));
}}
function escapeText(value) {{
    return String(value || '').replace(/[&<>"']/g, char => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}}[char]));
}}
const knownCities = [...new Set(hotels.map(h => normalize(h.ville)).filter(Boolean))].sort((a, b) => b.length - a.length);
const knownCountries = [...new Set(hotels.map(h => normalize(h.pays)).filter(Boolean))].sort((a, b) => b.length - a.length);
const knownEquipment = [...new Set(hotels.flatMap(h => h.equipements || []).map(item => normalize(item)).filter(item => item.length > 2 && !noiseEquipment.has(item)))].sort((a, b) => b.length - a.length);
function findLocation(query, locations) {{
    return locations.find(location => query.includes(location)) || '';
}}
function renderHotel(hotel) {{
    const image = hotel.image ? `<img src="${{escapeText(hotel.image)}}" alt="${{escapeText(hotel.nom)}}" style="width:100%; height:190px; object-fit:cover; border-radius:14px; margin-bottom:14px;">` : '';
    const bookingButton = hotel.lien_booking ? `<a class="btn-booking" href="${{escapeText(hotel.lien_booking)}}" target="_blank" rel="noopener sponsored">Réserver sur Booking</a>` : '';
    const expediaButton = hotel.lien_expedia ? `<a class="btn-expedia" href="${{escapeText(hotel.lien_expedia)}}" target="_self" rel="sponsored">Réserver sur Expedia</a>` : '';
    return `<article class="card">${{image}}<h2 style="margin-top:0;">${{escapeText(hotel.nom)}}</h2><p style="color:var(--muted);">📍 ${{escapeText(hotel.ville)}}, ${{escapeText(hotel.pays)}} · ⭐ ${{escapeText(hotel.etoiles)}}</p><p style="color:var(--success); font-weight:700;">💰 ${{escapeText(hotel.prix)}}</p><a class="btn" href="${{encodeURI(hotel.slug)}}.html">Voir la fiche de l'hôtel</a>${{bookingButton}}${{expediaButton}}</article>`;
}}
function searchHotels(query) {{
    const normalized = normalize(query);
    const requestedCity = findLocation(normalized, knownCities);
    const requestedCountry = findLocation(normalized, knownCountries);
    const mentionedCountry = findLocation(normalized, allWorldCountries);
    const countryNotInInventory = mentionedCountry && !requestedCountry;
    const budgetMatch = normalized.match(/(?:moins de|a moins de|inferieur a|maximum|max|budget de)\\s*(\\d+)/);
    const budget = budgetMatch ? Number(budgetMatch[1]) : null;
    const requestedFeatures = Object.entries(aliases).filter(([, words]) => words.some(word => normalized.includes(normalize(word))));
    const requestedEquipment = knownEquipment.filter(equipment => normalized.includes(equipment));
    const rawTerms = normalized.replace(/[^a-z0-9à-ÿ ]/g, ' ').split(/\\s+/).filter(term => term.length > 2 && !stopWords.has(term) && !/^\\d+$/.test(term));
    const requestedTerms = rawTerms.filter(term => term !== requestedCity && term !== requestedCountry);
    const results = hotels.map(hotel => {{
        const text = searchable(hotel);
        const price = normalizePriceToWeek(hotel.prix);
        const matchedTerms = requestedTerms.filter(term => term.length > 4 ? text.includes(term) : (' ' + text.replace(/[^a-z0-9]+/g, ' ') + ' ').includes(' ' + term + ' '));
        let score = matchedTerms.length;
        const matchedFeatures = requestedFeatures.filter(([, words]) => words.some(word => text.includes(normalize(word))));
        const matchedEquipment = requestedEquipment.filter(equipment => text.includes(equipment));
        score += (matchedFeatures.length + matchedEquipment.length) * 4;
        const budgetOk = budget === null || price === null || price <= budget;
        const cityOk = !requestedCity || normalize(hotel.ville) === requestedCity;
        const countryOk = !requestedCountry || normalize(hotel.pays) === requestedCountry;
        const locationOk = cityOk && countryOk;
        const equipmentOk = requestedEquipment.every(equipment => matchedEquipment.includes(equipment));
        const featuresOk = requestedFeatures.every(([key, words]) => key === 'sur l eau' ? words.slice(2).some(word => text.includes(normalize(word))) : words.some(word => text.includes(normalize(word))));
       const typeTerms = requestedTerms.filter(term => ['camping','campement','auberge','hostel','riad','villa','appartement','residence','chalet','ecolodge','gite','bungalow','glamping','lodge','kasbah'].some(type => term.startsWith(type)));
        const typeOk = typeTerms.every(term => text.includes(term.length > 4 ? term.replace(/s$/, '') : term));
        return {{ hotel, score, budgetOk, locationOk, equipmentOk, featuresOk, price, typeOk, hasType: typeTerms.length > 0 }};
    }});
    if (countryNotInInventory) {{
        return [];
    }}
    const matched = results.filter(result => result.budgetOk && result.locationOk && result.equipmentOk && result.featuresOk && (requestedTerms.length === 0 || result.score > 0));
    if (matched.length > 0 || requestedTerms.length === 0) {{
        const strict = matched.filter(result => result.typeOk);
        const finalList = (strict.length > 0 && strict.length < matched.length) ? strict : matched;
        return finalList.sort((a, b) => b.score - a.score);
    }}
    return results.filter(result => result.budgetOk && result.locationOk && result.equipmentOk && result.featuresOk).sort((a, b) => b.score - a.score);
}}
const REPONSES_MANUELLES = window.NOMAD_REPONSES || [];
function racineMot(m) {{ return m.replace(/[sx]$/, '').replace(/e+$/, ''); }}
function motsCles(texte) {{
    return normalize(texte).replace(/[^a-z0-9 ]/g, ' ').split(/\\s+/)
        .filter(m => m.length > 2 && !stopWords.has(m)).map(racineMot);
}}
function reponseManuelle(query) {{
    const q = new Set(motsCles(query));
    if (!q.size) return null;
    let meilleure = null, meilleurScore = 0;
    for (const r of REPONSES_MANUELLES) {{
        if (r.assistant_seulement) continue;
        for (const question of r.questions) {{
            const t = [...new Set(motsCles(question))];
            if (!t.length) continue;
            const communs = t.filter(m => q.has(m)).length;
            if (communs < Math.min(2, t.length)) continue;
            const score = 2 * communs / (t.length + q.size);
            if (score > meilleurScore) {{ meilleure = r; meilleurScore = score; }}
        }}
    }}
    if (!meilleure || meilleurScore < 0.5) return null;
    const lien = meilleure.lien ? `<p style="margin:12px 0 0;"><a class="btn" href="${{escapeText(meilleure.lien)}}">${{escapeText(meilleure.lien_texte || 'Voir la page')}}</a></p>` : '';
    return {{
        html: `<div class="glass-box" style="margin-bottom:16px; border-left:5px solid var(--success);"><h3 style="margin-top:0;">💡 Réponse de Nomad</h3><p style="margin:0; line-height:1.7;">${{escapeText(meilleure.reponse)}}</p>${{lien}}</div>`
    }};
}}
document.getElementById('smart-search').addEventListener('submit', event => {{
    event.preventDefault();
    const query = document.getElementById('smart-query').value;
    const normalizedQuery = normalize(query);
    const mentionedCountryCheck = findLocation(normalizedQuery, allWorldCountries);
    const knownCountryCheck = findLocation(normalizedQuery, knownCountries);
    const isUnavailableCountry = mentionedCountryCheck && !knownCountryCheck;
    const destinationNormalisee = knownCountryCheck ? normaliserPays(knownCountryCheck) : null;
    const villeDepart = trouverVilleDepart(normalizedQuery);

    let extrasHtml = '';
    if (villeDepart && destinationNormalisee && DEST_CODES[destinationNormalisee]) {{
        const lienVol = BASE_LIEN_VOL + villeDepart.code + DEST_CODES[destinationNormalisee] + "1";
        extrasHtml += `<div class="glass-box" style="margin-bottom:16px; border-left:5px solid var(--primary);">
            <h3 style="margin-top:0;">✈️ Vol au départ de ${{escapeText(villeDepart.ville.split(',')[0])}}</h3>
            <a href="${{lienVol}}" target="_blank" rel="noopener sponsored nofollow" class="btn">Comparer les vols</a>
        </div>`;
    }}
    const results = searchHotels(query);
    const container = document.getElementById('smart-results');
    if (results.length === 0 && isUnavailableCountry) {{
        container.innerHTML =  '<div class="card"><h2>Destination non disponible</h2><p>Nous ne proposons pas encore d\\'hôtels pour cette destination. Essayez une autre ville ou un autre pays.</p></div>';
    }} else {{
        container.innerHTML = `<div class="glass-box" style="margin-bottom:20px;"><h2 style="margin-top:0;">${{results.length}} résultat(s) trouvé(s)</h2><p style="margin-bottom:0; color:var(--muted);">Les hôtels sont classés selon les critères détectés dans votre phrase.</p></div>` + (results.length ? results.map(result => renderHotel(result.hotel)).join('') : '<div class="card"><h2>Aucun résultat exact</h2><p>Essayez une destination plus large ou retirez un critère très précis.</p></div>');
    }}
     const manuelle = reponseManuelle(query);
    if (manuelle) {{
        document.getElementById('smart-answers').innerHTML = extrasHtml + manuelle.html;
        container.innerHTML = '';
        return;
    }}
    const answerPromise = window.nomadAnswer ? window.nomadAnswer(query, results.length) : Promise.resolve(null);
    answerPromise.then(answer => {{
        document.getElementById('smart-answers').innerHTML = extrasHtml + (answer && answer.html ? answer.html : '');
        if (answer && answer.hideHotels) {{ container.innerHTML = ''; }}
    }}).catch(() => {{ document.getElementById('smart-answers').innerHTML = extrasHtml; }});
}});
document.getElementById('smart-search').dispatchEvent(new Event('submit'));
</script></body></html>"""
write_html(OUTPUT_DIR / "vos-desirs-sont-des-ordres.html", recherche_intelligente_page)

# 2. Promo de la semaine
promo_html = ""
chemin_promo = os.path.join(data_dir, "promo_semaine.json")
if os.path.exists(chemin_promo):
    try:
        with open(chemin_promo, "r", encoding="utf-8") as f:
            promo = json.load(f)
            if isinstance(promo, dict):
                img_promo = promo.get("image", "")
                titre_promo = promo.get("titre", "")
                ville_promo = promo.get("ville", "")
                pays_promo = promo.get("pays", "")
                desc_promo = promo.get("description", "")
                lien_promo = update_booking_aid(promo.get("lien", ""), titre_promo, ville_promo, pays_promo)
                promo_html = f"""
                <div style="background-color: #1C2541; border: 1px solid #3A506B; border-radius: 12px; padding: 20px; height: 100%; box-sizing: border-box;">
                    {f'<img src="{img_promo}" alt="{escape_html(titre_promo)}" style="width: 100%; height: 160px; object-fit: cover; border-radius: 6px; margin-bottom: 8px;">' if img_promo else ''}
                    <h3 style="margin-top: 0; color: white;">{titre_promo}</h3>
                    {f"<p style='color: #94a3b8; font-size: 0.85em; margin-top: -8px; margin-bottom: 6px;'>📍 {ville_promo}{', ' if ville_promo and pays_promo else ''}{pays_promo}</p>" if (ville_promo or pays_promo) else ''}
                    <p style="color: white; font-size: 0.95em;">{desc_promo}</p>
                    {f'<a href="{lien_promo}" target="_blank" class="btn-booking" style="margin-top: 15px;">J\'en profite</a>' if lien_promo else ''}
                </div>
                """
    except Exception as e:
        print(f"Erreur promo : {e}")

# Carrousel
img_paths = ["images/image caroussel 2.png", "images/image_afrique.jpg", "images/image_astuce.jpg", "images/image_hotel.jpg", "images/image_tunisie.jpg"]
imgs_web = [get_public_image(p) for p in img_paths]

alt_textes = [
    "Découverte d'hôtels et de destinations",
    "Destination Afrique",
    "Astuce voyage",
    "Hôtel de voyage",
    "Destination Tunisie",
]

slides_html = ""
for i, (chemin, alt) in enumerate(zip(imgs_web, alt_textes)):
    if not chemin:
        continue
    delay = i * 3
    priorite = "eager" if i == 0 else "lazy"
    slides_html += f'<img class="hotel-slide-item" src="{chemin}" alt="{alt}" width="1600" height="350" loading="{priorite}" style="animation-delay: {delay}s;">'

carousel_html = f"""
<div style="width: 100%; height: 350px; position: relative; overflow: hidden; border-radius: 12px; background: #0e1117; border: 1px solid #3A506B;">
    <style>
    @keyframes customFade {{ 0% {{ opacity: 0; }} 6% {{ opacity: 1; }} 20% {{ opacity: 1; }} 26% {{ opacity: 0; }} 100% {{ opacity: 0; }} }}
    .hotel-slide-item {{ position: absolute; top: 0; left: 0; width: 100%; height: 100%; object-fit: cover; border-radius: 12px; opacity: 0; animation: customFade 15s infinite; }}
    </style>
    {slides_html}
</div>
"""

bouton_trajets = bouton_accueil()
bloc_trajets = bloc_accueil()
nb_hotels = len(all_hotels)
nb_logements = len(all_logements)
nb_pays = len({h['pays'] for h in all_hotels if h.get('pays')} | {l['pays'] for l in all_logements if l.get('pays')})
nb_hotels_txt = f"{(nb_hotels // 100) * 100:,}".replace(",", " ") + "+"
html_accueil = f"""<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Comparateur d’hôtels et trajets sans autoroute | MyHotelCompare</title>
<meta name="description" content="Comparateur d’hôtels et de logements insolites, avec un calculateur de trajets sans autoroute : péages, carburant et étapes.">
<link rel="canonical" href="{SITE_URL}/">
    {global_style}
</head>
<body>
    <div class="container">
        {menu_html}
        <div class="hero-banner">
    <div class="hero-badges">
        <span>✨ {nb_hotels_txt} hôtels comparés</span>
        <span>🛣️ Trajets sans autoroute</span>
        <span>🌿 Logements atypiques</span>
        <span>🛂 Infos visas par nationalité</span>
    </div>
    <h1 style="margin:0 0 10px; font-size: clamp(2rem, 4vw, 3rem); color:#fff;">Votre séjour au vrai prix : hôtel, carburant et péages.</h1>
    <p style="margin:0; max-width: 700px; font-size: 1.05rem; line-height: 1.7; color: #effcff;">Votre comparateur d’hôtels, de logements insolites et de trajets sans autoroute, avec les étapes, les visites et le coût total.</p>
    <div class="hero-actions">
        {bouton_trajets}
        <a href="hotels.html" class="btn-itineraire">🔍 Comparer les hôtels</a>
        <a href="itineraire-decouverte.html" class="btn-itineraire">🛣️ Itinéraire découverte</a>
    </div>
</div>

        {mosaique_html}
        {bloc_trajets}

        <div class="glass-box" style="margin: 10px 0 10px; text-align: center; background: linear-gradient(135deg, #075985 0%, #087f9b 100%); color: white;">
            <h2 style="margin-top:0; color: white;">🏨 Vous êtes propriétaire ou hôtelier ?</h2>
            <p style="color: #effcff; max-width: 640px; margin: 0 auto 18px; line-height: 1.6;">Référencez votre établissement sur MyHotelCompare et gagnez en visibilité auprès de nos visiteurs.</p>
            <a href="devenir-partenaire.html" class="btn" style="display:inline-block; text-decoration:none; background: linear-gradient(135deg, #e59a21, #f59e0b);">Inscrire mon établissement</a>
        </div>

        <div class="top-grid" style="display: grid; grid-template-columns: 1.2fr 0.8fr; gap: 24px; margin: 26px 0 10px;">
            <div>{carousel_html}</div>
            <div>{promo_html if promo_html else '<div class="card" style="height: 100%;"><h3>Offre spéciale</h3><p>Découvrez les meilleures promos du moment.</p></div>'}</div>
        </div>

        <div class="glass-box">
            <h2 style="margin-top: 0;">💡 Pourquoi utiliser MyHotelCompare ?</h2>
            <p style="margin: 0; line-height: 1.7;">Nous rassemblons pour vous les meilleurs hôtels, leurs prix, leurs équipements et leurs avis afin de vous aider à choisir plus vite et à partir plus serein.</p>
        </div>

        <div class="stat-grid">
    <div class="stat-item"><strong>{nb_hotels_txt}</strong><span>Hôtels référencés</span></div>
    <div class="stat-item"><strong>{nb_logements}</strong><span>Logements atypiques</span></div>
    <div class="stat-item"><strong>{nb_pays}</strong><span>Pays couverts</span></div>
</div>

        {temoignages_html}
        {footer_html}
    </div>
</body>
</html>
"""
write_html(OUTPUT_DIR / "index.html", html_accueil)

# Page dédiée au comparateur d'hôtels
html_hotels = f"""<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Comparateur d'hôtels | MyHotelCompare</title>
    <link rel="canonical" href="{SITE_URL}/hotels.html">
    {global_style}
</head>
<body>
    <div class="container">
        {menu_html}
        <div class="glass-box" style="margin-bottom: 20px;">
            <h1 style="margin-top:0;">🏨 Comparez deux hôtels en quelques clics</h1>
            <p style="margin: 0; line-height: 1.7;">1. Choisissez un pays pour chaque séjour. 2. Affinez éventuellement avec une ville. 3. Sélectionnez un hôtel de chaque côté, puis comparez.</p>
        </div>

        <div class="filters-box comparison-grid">
            <div class="glass-box">
                <h3 style="margin-top:0;">Premier séjour</h3>
                <div><label>Pays</label><select id="selectPays1" onchange="updateVilles(1)" required><option value="">Choisissez un pays *</option></select></div>
                <div><label>Ville (facultatif)</label><select id="selectVille1" onchange="updateHotels(1)"><option value="">Toutes les villes du pays</option></select></div>
                <div><label>Hôtel</label><select id="selectHotel1"><option value="">Choisissez un hôtel...</option></select></div>
            </div>
            <div class="glass-box">
                <h3 style="margin-top:0;">Deuxième séjour</h3>
                <div><label>Pays (facultatif)</label><select id="selectPays2" onchange="updateVilles(2)"><option value="">Choisissez un pays...</option></select></div>
                <div><label>Ville (facultatif)</label><select id="selectVille2" onchange="updateHotels(2)"><option value="">Toutes les villes du pays</option></select></div>
                <div><label>Hôtel</label><select id="selectHotel2"><option value="">Choisissez un hôtel...</option></select></div>
            </div>
        </div>
        <button class="btn-compare" onclick="lancerComparaison()">🚀 Lancer la comparaison</button>
        <div id="resultatComparaison" class="comparison-grid" style="margin-top: 30px;"></div>

        {footer_html}
    </div>

    <script>
        const initialHotels = {json.dumps(all_hotels, ensure_ascii=False)};
        let hotelsData = Array.isArray(initialHotels) ? initialHotels : [];

        function initFiltres() {{
            const paysSet = [...new Set(hotelsData.map(h => h.pays).filter(Boolean))].sort();
            [1, 2].forEach(side => {{
                const selectPays = document.getElementById('selectPays' + side);
                paysSet.forEach(p => {{
                    let opt = document.createElement('option');
                    opt.value = p; opt.textContent = p;
                    selectPays.appendChild(opt);
                }});
                updateVilles(side);
            }});
        }}

        function updateVilles(side) {{
            const pays = document.getElementById('selectPays' + side).value;
            const selectVille = document.getElementById('selectVille' + side);
            selectVille.innerHTML = '<option value="">Toutes les villes</option>';
            const villesSet = [...new Set(hotelsData.filter(h => pays && h.pays === pays).map(h => h.ville).filter(Boolean))].sort();
            villesSet.forEach(v => {{
                let opt = document.createElement('option');
                opt.value = v; opt.textContent = v;
                selectVille.appendChild(opt);
            }});
            document.getElementById('selectHotel' + side).innerHTML = '<option value="">Choisissez un hôtel...</option>';
            updateHotels(side);
        }}

        function updateHotels(side) {{
            const pays = document.getElementById('selectPays' + side).value;
            const ville = document.getElementById('selectVille' + side).value;
            const filtered = hotelsData.filter(h => pays && h.pays === pays && (!ville || h.ville === ville))
                .sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
            const selectHotel = document.getElementById('selectHotel' + side);
            selectHotel.innerHTML = '<option value="">Choisissez un hôtel...</option>';
            filtered.forEach(h => {{
                selectHotel.appendChild(new Option(h.nom, h.slug));
            }});
        }}

        function lancerComparaison() {{
            const pays1 = document.getElementById('selectPays1').value;
            const pays2 = document.getElementById('selectPays2').value;
            if (!pays1 && !pays2) {{
                document.getElementById('resultatComparaison').innerHTML = '<p style="color:#b42318; grid-column:span 2; text-align:center;">Choisissez au moins un pays pour lancer la comparaison.</p>';
                return;
            }}
            const h1 = hotelsData.find(h => h.slug === document.getElementById('selectHotel1').value);
            const h2 = hotelsData.find(h => h.slug === document.getElementById('selectHotel2').value);
            let html = '';
            if (h1) html += renderCard(h1);
            if (h2) html += renderCard(h2);
            document.getElementById('resultatComparaison').innerHTML = html || '<p style="color:#6e4d39; grid-column:span 2; text-align:center;">Veuillez sélectionner au moins un hôtel.</p>';
        }}

        function renderCard(h) {{
            const mapQuery = encodeURIComponent(h.nom + ', ' + h.ville + ', ' + h.pays);
            return `<div class="card">
                ${{h.image ? '<img src="' + h.image + '" alt="' + escapeText(h.nom) + '" style="width:100%; height:180px; object-fit:cover; border-radius:14px; margin-bottom:12px;">' : ''}}
                <h3><a href="${{h.slug}}.html" style="color:var(--secondary); text-decoration:none;">${{h.nom}}</a></h3>
                <p style="color:#6e4d39;">📍 ${{h.ville}}, ${{h.pays}} | ⭐ ${{h.etoiles}}</p>
                <p style="color:#15803d; font-weight:700;">💰 ${{h.prix}}</p>
                <a href="${{h.slug}}.html" style="display:block; background:var(--panel-strong); color:var(--text); padding:10px; text-align:center; text-decoration:none; border-radius:10px; margin-bottom:10px; font-weight:700;">📄 Voir la fiche détaillée</a>
                <a href="${{h.lien_booking}}" target="_blank" class="btn-booking">Réserver sur Booking</a>
                <a href="${{h.lien_expedia}}" target="_self" class="btn-expedia">Réserver sur Expedia</a>
                <iframe width="100%" height="150" style="border:0; border-radius:12px; margin-top:12px;" src="https://maps.google.com/maps?q=${{mapQuery}}&output=embed"></iframe>
            </div>`;
        }}

        function escapeText(value) {{
            return String(value || '').replace(/[&<>"']/g, char => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}}[char]));
        }}

        initFiltres();
    </script>
</body>
</html>
"""
write_html(OUTPUT_DIR / "hotels.html", html_hotels)

# Page dédiée au comparateur d'hôtels
html_hotels = f"""<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Comparateur d'hôtels | MyHotelCompare</title>
    <link rel="canonical" href="{SITE_URL}/hotels.html">
    {global_style}
</head>
<body>
    <div class="container">
        {menu_html}
        <div class="glass-box" style="margin-bottom: 20px;">
            <h1 style="margin-top:0;">🏨 Comparez deux hôtels en quelques clics</h1>
            <p style="margin: 0; line-height: 1.7;">1. Choisissez un pays pour chaque séjour. 2. Affinez éventuellement avec une ville. 3. Sélectionnez un hôtel de chaque côté, puis comparez.</p>
        </div>

        <div class="filters-box comparison-grid">
            <div class="glass-box">
                <h3 style="margin-top:0;">Premier séjour</h3>
                <div><label>Pays</label><select id="selectPays1" onchange="updateVilles(1)" required><option value="">Choisissez un pays *</option></select></div>
                <div><label>Ville (facultatif)</label><select id="selectVille1" onchange="updateHotels(1)"><option value="">Toutes les villes du pays</option></select></div>
                <div><label>Hôtel</label><select id="selectHotel1"><option value="">Choisissez un hôtel...</option></select></div>
            </div>
            <div class="glass-box">
                <h3 style="margin-top:0;">Deuxième séjour</h3>
                <div><label>Pays (facultatif)</label><select id="selectPays2" onchange="updateVilles(2)"><option value="">Choisissez un pays...</option></select></div>
                <div><label>Ville (facultatif)</label><select id="selectVille2" onchange="updateHotels(2)"><option value="">Toutes les villes du pays</option></select></div>
                <div><label>Hôtel</label><select id="selectHotel2"><option value="">Choisissez un hôtel...</option></select></div>
            </div>
        </div>
        <button class="btn-compare" onclick="lancerComparaison()">🚀 Lancer la comparaison</button>
        <div id="resultatComparaison" class="comparison-grid" style="margin-top: 30px;"></div>

        {footer_html}
    </div>

    <script>
        const initialHotels = {json.dumps(all_hotels, ensure_ascii=False)};
        let hotelsData = Array.isArray(initialHotels) ? initialHotels : [];

        function initFiltres() {{
            const paysSet = [...new Set(hotelsData.map(h => h.pays).filter(Boolean))].sort();
            [1, 2].forEach(side => {{
                const selectPays = document.getElementById('selectPays' + side);
                paysSet.forEach(p => {{
                    let opt = document.createElement('option');
                    opt.value = p; opt.textContent = p;
                    selectPays.appendChild(opt);
                }});
                updateVilles(side);
            }});
        }}

        function updateVilles(side) {{
            const pays = document.getElementById('selectPays' + side).value;
            const selectVille = document.getElementById('selectVille' + side);
            selectVille.innerHTML = '<option value="">Toutes les villes</option>';
            const villesSet = [...new Set(hotelsData.filter(h => pays && h.pays === pays).map(h => h.ville).filter(Boolean))].sort();
            villesSet.forEach(v => {{
                let opt = document.createElement('option');
                opt.value = v; opt.textContent = v;
                selectVille.appendChild(opt);
            }});
            document.getElementById('selectHotel' + side).innerHTML = '<option value="">Choisissez un hôtel...</option>';
            updateHotels(side);
        }}

        function updateHotels(side) {{
            const pays = document.getElementById('selectPays' + side).value;
            const ville = document.getElementById('selectVille' + side).value;
            const filtered = hotelsData.filter(h => pays && h.pays === pays && (!ville || h.ville === ville))
                .sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
            const selectHotel = document.getElementById('selectHotel' + side);
            selectHotel.innerHTML = '<option value="">Choisissez un hôtel...</option>';
            filtered.forEach(h => {{
                selectHotel.appendChild(new Option(h.nom, h.slug));
            }});
        }}

        function lancerComparaison() {{
            const pays1 = document.getElementById('selectPays1').value;
            const pays2 = document.getElementById('selectPays2').value;
            if (!pays1 && !pays2) {{
                document.getElementById('resultatComparaison').innerHTML = '<p style="color:#b42318; grid-column:span 2; text-align:center;">Choisissez au moins un pays pour lancer la comparaison.</p>';
                return;
            }}
            const h1 = hotelsData.find(h => h.slug === document.getElementById('selectHotel1').value);
            const h2 = hotelsData.find(h => h.slug === document.getElementById('selectHotel2').value);
            let html = '';
            if (h1) html += renderCard(h1);
            if (h2) html += renderCard(h2);
            document.getElementById('resultatComparaison').innerHTML = html || '<p style="color:#6e4d39; grid-column:span 2; text-align:center;">Veuillez sélectionner au moins un hôtel.</p>';
        }}

        function renderCard(h) {{
            const mapQuery = encodeURIComponent(h.nom + ', ' + h.ville + ', ' + h.pays);
            return `<div class="card">
                ${{h.image ? '<img src="' + h.image + '" alt="' + escapeText(h.nom) + '" style="width:100%; height:180px; object-fit:cover; border-radius:14px; margin-bottom:12px;">' : ''}}
                <h3><a href="${{h.slug}}.html" style="color:var(--secondary); text-decoration:none;">${{h.nom}}</a></h3>
                <p style="color:#6e4d39;">📍 ${{h.ville}}, ${{h.pays}} | ⭐ ${{h.etoiles}}</p>
                <p style="color:#15803d; font-weight:700;">💰 ${{h.prix}}</p>
                <a href="${{h.slug}}.html" style="display:block; background:var(--panel-strong); color:var(--text); padding:10px; text-align:center; text-decoration:none; border-radius:10px; margin-bottom:10px; font-weight:700;">📄 Voir la fiche détaillée</a>
                <a href="${{h.lien_booking}}" target="_blank" class="btn-booking">Réserver sur Booking</a>
                <a href="${{h.lien_expedia}}" target="_self" class="btn-expedia">Réserver sur Expedia</a>
                <iframe width="100%" height="150" style="border:0; border-radius:12px; margin-top:12px;" src="https://maps.google.com/maps?q=${{mapQuery}}&output=embed"></iframe>
            </div>`;
        }}

        function escapeText(value) {{
            return String(value || '').replace(/[&<>"']/g, char => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}}[char]));
        }}

        initFiltres();
    </script>
</body>
</html>
"""
write_html(OUTPUT_DIR / "hotels.html", html_hotels)
print("Pays sans code (hôtels) :", sorted({d.get("pays") for d in HOTELS_DATA_COMPLET.values() if d.get("pays") and normaliser_avec_alias(d["pays"]) not in CODES_PAYS}))
print("Pays sans code (logements atypiques) :", sorted({d.get("pays") for d in LOGEMENTS_DATA_COMPLET.values() if d.get("pays") and normaliser_avec_alias(d["pays"]) not in CODES_PAYS}))
# 4. Fiches individuelles des hôtels
for h_nom, d in HOTELS_DATA_COMPLET.items():
    slug = nettoyer_slug(h_nom)
    if not slug: continue
    
    l_booking = update_booking_aid(d.get('lien_booking', '#'), h_nom, d.get('ville', ''), d.get('pays', ''))
    l_expedia = update_expedia_link(d.get('lien_expedia', '#'), h_nom, d.get('ville', ''), d.get('pays', ''))
    equipements = d.get('equipements') or []
    points_positifs = [nettoyer_avis(p) for p in (d.get('points_positifs') or [])]
    points_negatifs = [nettoyer_avis(n) for n in (d.get('points_negatifs') or [])]
    pays_hotel = d.get('pays', 'la destination')
    widget_visa_html = generer_widget_visa(pays_hotel) or ""
    destination_vol = code_iata_destination(d)
    if destination_vol:
        base_lien_vol = LIEN_VOLS_TEMPLATE.split("{params}")[0]
        bloc_vols_html = f"""
        <div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--primary);">
            <h3 style="margin-top:0;">✈️ Trouver un vol pour {escape_html(pays_hotel)}</h3>
            <p style="color: var(--muted); font-size: 0.9rem;">Comparez les billets d'avion depuis n'importe quelle ville du monde.</p>
            <label style="font-size:0.85rem; color:var(--muted); display:block; margin-bottom:6px;">Ville de départ :</label>
            <input list="villes-depart-datalist" id="ville-depart-texte" placeholder="Tapez votre ville (ex: Strasbourg)" autocomplete="off" style="width:100%; max-width:320px; padding:9px; border-radius:10px; border:1px solid var(--line); margin-bottom:12px;">
            <datalist id="villes-depart-datalist"></datalist>
            <br>
            <a id="lien-comparer-vols" href="{lien_vols(d)}" target="_blank" rel="noopener sponsored nofollow" class="btn">Comparer les vols</a>
        </div>
        <script src="villes-aeroports.js"></script>
        <script>
        (function() {{
            const listeInput = document.getElementById('villes-depart-datalist');
            const parVille = {{}};
            VILLES_AEROPORTS.forEach(function(v) {{
                const opt = document.createElement('option');
                opt.value = v.ville;
                listeInput.appendChild(opt);
                parVille[v.ville] = v.code;
            }});
            document.getElementById('ville-depart-texte').addEventListener('input', function() {{
                const code = parVille[this.value];
                if (code) {{
                    document.getElementById('lien-comparer-vols').href = "{base_lien_vol}" + code + "{destination_vol}1";
                }}
            }});
        }})();
        </script>
        """
    else:
        bloc_vols_html = f"""
        <div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--primary);">
            <h3 style="margin-top:0;">✈️ Trouver un vol pour {escape_html(pays_hotel)}</h3>
            <p style="color: var(--muted); font-size: 0.9rem;">Comparez les billets d'avion depuis tous les aéroports et trouvez le meilleur prix.</p>
            <a href="{LIEN_VOLS_AVIASALES}" target="_blank" rel="noopener sponsored nofollow" class="btn">Comparer les vols</a>
        </div>
        """
    pour_qui = d.get('pour_qui') or {}
    avis_clients = d.get('avis_clients') or generer_avis_hotel(h_nom, d)
    nomad_insight = d.get('Nomad, vous en dit plus') or d.get('nomad_vous_en_dit_plus') or ""
    faq_items = d.get('faq') or []
    acces_info = d.get('acces') or {}
    comparatif_prix = d.get('comparatif_prix') or {}
    environs = d.get('environs') or ""
    hotels_similaires_noms = d.get('hotels_similaires') or []
    avertissement_sinai = d.get('avertissement_visa_sinai') or ""

    avertissement_sinai_html = ""
    if avertissement_sinai:
        avertissement_sinai_html = f"""
        <div class="glass-box" style="margin-top:14px; border-left:5px solid var(--warning); background:#fff8e8;">
            <p style="margin:0; font-weight:600;">⚠️ {escape_html(avertissement_sinai)}</p>
        </div>
        """
 
    faq_html = ""
    if faq_items:
        faq_html = "<h3>❓ Questions fréquentes</h3>" + "".join(
            f"""<div style="margin-bottom:14px;">
                <p style="font-weight:700; margin:0 0 4px;">{escape_html(item.get('question', ''))}</p>
                <p style="color:var(--muted); margin:0;">{escape_html(item.get('reponse', ''))}</p>
            </div>""" for item in faq_items if isinstance(item, dict)
        )
 
    acces_html = ""
    if acces_info:
        acces_html = "<h3>🧭 Accès</h3><ul>" + "".join(
            f"<li>{escape_html(str(v))}</li>" for v in acces_info.values() if v
        ) + "</ul>"
 
    comparatif_html = ""
    if comparatif_prix:
        rows = ""
        for site_nom, site_data in comparatif_prix.items():
            if site_nom == "note" or not isinstance(site_data, dict):
                continue
            rows += f"""<tr>
                <td style="padding:8px; border:1px solid var(--line);">{escape_html(site_nom.capitalize())}</td>
                <td style="padding:8px; border:1px solid var(--line);">{escape_html(site_data.get('prix_a_partir_de', ''))}</td>
                <td style="padding:8px; border:1px solid var(--line);">{escape_html(site_data.get('avantages', ''))}</td>
            </tr>"""
        if rows:
            comparatif_html = f"""<h3>💶 Comparatif de prix</h3>
            <table style="width:100%; border-collapse:collapse; margin-bottom:10px;">
                <tr style="background:var(--panel);">
                    <th style="text-align:left; padding:8px; border:1px solid var(--line);">Plateforme</th>
                    <th style="text-align:left; padding:8px; border:1px solid var(--line);">À partir de</th>
                    <th style="text-align:left; padding:8px; border:1px solid var(--line);">Avantage</th>
                </tr>
                {rows}
            </table>"""
 
    environs_html = f"<h3>📍 Aux alentours</h3><p>{escape_html(environs)}</p>" if environs else ""
 
    hotels_similaires_html = ""
    if hotels_similaires_noms:
        liens_similaires = ""
        for nom_similaire in hotels_similaires_noms:
            if nom_similaire in HOTELS_DATA_COMPLET:
                slug_similaire = nettoyer_slug(nom_similaire)
                liens_similaires += f'<li><a href="{slug_similaire}.html">{escape_html(nom_similaire)}</a></li>'
        if liens_similaires:
            hotels_similaires_html = f"<h3>🏨 Hôtels similaires</h3><ul>{liens_similaires}</ul>"
 
    extra_sections_html = comparatif_html + acces_html + environs_html + faq_html + hotels_similaires_html
 
 
# ============================================================
# Dans le f-string html_fiche, repère cette ligne existante :
#   {pour_qui_html}

 
    faq_html = ""
    if faq_items:
        faq_html = "<h3>❓ Questions fréquentes</h3>" + "".join(
            f"""<div style="margin-bottom:14px;">
                <p style="font-weight:700; margin:0 0 4px;">{escape_html(item.get('question', ''))}</p>
                <p style="color:var(--muted); margin:0;">{escape_html(item.get('reponse', ''))}</p>
            </div>""" for item in faq_items if isinstance(item, dict)
        )

    reviews_html = "".join(
        f"""
        <div class="review-card">
            <p style="margin:0; line-height:1.6; color: var(--text);">💬 {escape_html(a.get('texte', ''))}</p>
        </div>
        """ for a in avis_clients
    )

    equipements_html = f"<h3>🛠️ Équipements</h3><p>{escape_html(', '.join(map(str, equipements)))}</p>" if equipements else ""
    points_html = f"<h3>✅ Points Positifs</h3><ul>{''.join(f'<li>{escape_html(p)}</li>' for p in points_positifs)}</ul>" if points_positifs else ""
    points_negatifs_html = f"<h3>⚠️ Points négatifs</h3><ul>{''.join(f'<li>{escape_html(p)}</li>' for p in points_negatifs)}</ul>" if points_negatifs else ""
    pour_qui_html = ""
    if isinstance(pour_qui, dict):
        public = pour_qui.get('public') or pour_qui.get('pour_qui') or ""
        verdict = pour_qui.get('verdict') or ""
        details = " · ".join(str(pour_qui.get(key)) for key in ('ambiance', 'style') if pour_qui.get(key))
        pour_qui_html = f"""
        <div class="glass-box" style="margin-top: 22px;">
            <h3 style="margin-top:0;">🎯 Pour qui ?</h3>
            <p>{escape_html(public)}</p>
            {f'<p style="color:var(--muted);">{escape_html(details)}</p>' if details else ''}
            {f'<h3>🧭 Verdict Nomad</h3><p style="margin-bottom:0; line-height:1.7;">{escape_html(verdict)}</p>' if verdict else ''}   
    
        </div>
        """
    description = escape_html(d.get('description_ia') or d.get('description', ''))
    description_brute = d.get('description_ia') or d.get('description', '')
    meta_description = escape_html(nettoyer_avis(d.get('meta_description') or generer_meta_description(h_nom, d, description_brute)))
    titre_page = escape_html(nettoyer_avis(d.get('meta_title') or f"{h_nom} - {d.get('ville','')} | MyHotelCompare"))
    url_page = f"{SITE_URL}/{slug}.html"
    avis_reels = d.get('avis_clients') or None
    schema_json = generer_schema_hotel(h_nom, d, description_brute, avis_clients, url_page, avis_reels=avis_reels)
    hotel_og_tags = generer_og_tags(h_nom, meta_description, url_page, d.get('image', ''))
    # Texte alternatif de l'image principale : utilise "image_alt" du JSON si présent, sinon retombe sur le nom de l'hôtel
    image_alt_hotel = escape_html(nettoyer_avis(d.get('image_alt') or h_nom))

    html_fiche = f"""<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{titre_page}</title>
    <meta name="description" content="{meta_description}">
    <link rel="canonical" href="{url_page}">
    {hotel_og_tags}
    <script type="application/ld+json">{schema_json}</script>
    {global_style}
</head>
<body>
<div class="container">{menu_html}
<a href="index.html" style="color: var(--secondary); display: inline-block; margin-bottom: 15px; text-decoration: none; font-weight:700;">← Retour à l'accueil</a>
<div class="card">
    <h1>{escape_html(h_nom)}</h1>
    <p style="color: #6e4d39;">📍 {escape_html(d.get('ville',''))}, {escape_html(d.get('pays',''))} | ⭐ {escape_html(d.get('etoiles','N/C'))}</p>
    {f'<img src="{d.get("image")}" alt="{image_alt_hotel}" style="width:100%; max-height:350px; object-fit:cover; border-radius:16px; margin:15px 0;">' if d.get('image') else ''}
    <p style="color:#15803d; font-weight:700; font-size: 1.2em;">💰 {escape_html(d.get('prix_moyen', 'Sur demande'))}</p>

    <h3>✨ Description</h3>
    <p>{description}</p>
    {f'<div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--primary);"><h3 style="margin-top:0;">🧭 Nomad vous en dit plus</h3><p style="margin-bottom:0; line-height:1.7;">{escape_html(nomad_insight)}</p></div>' if nomad_insight else ''}
    {equipements_html}
    {points_html}
    {points_negatifs_html}
    {widget_visa_html}{avertissement_sinai_html}
    {pour_qui_html}{extra_sections_html}
    {bloc_vols_html}

    <div style="margin-top: 30px;">
        <a href="{l_booking}" target="_blank" class="btn-booking">Réserver sur Booking</a>
        <a href="{l_expedia}" target="_self" class="btn-expedia">Réserver sur Expedia</a>
    </div>
</div>

<div class="card">
    <h2 style="margin-top:0;">💬 Ce qu'en retiennent les voyageurs</h2>
    <p style="color:var(--muted); font-size:0.88rem; margin-top:-8px; margin-bottom:16px;">Synthèse des points qui reviennent le plus souvent dans les avis récents.</p>
    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px;">
        {reviews_html}
    </div>
</div>

{footer_html}
</div></body></html>"""
    with open(os.path.join(output_dir, f"{slug}.html"), "w", encoding="utf-8") as f:
        f.write(html_fiche)

# 4bis. Pages Logements Atypiques (vue d'ensemble, par type, fiches individuelles)
if types_uniques:
    # -- Page vue d'ensemble --
    logements_overview_cards = ""
    for type_nom in types_uniques:
        type_slug = nettoyer_slug(type_nom)
        nb = sum(1 for l in all_logements if l['type'] == type_nom)
        img = image_pour_type(type_nom, type_slug)
        icone = icone_type(type_slug)
        img_html = f'<img src="{img}" alt="{escape_html(type_nom)}" style="width:100%; height:160px; object-fit:cover; border-radius:12px; margin-bottom:10px;">' if img else ''
        icone_ronde_html = (
            f'<span style="display:inline-block; width:32px; height:32px; border-radius:50%; overflow:hidden; flex-shrink:0;"><img src="{img}" alt="{escape_html(type_nom)}" style="width:100%; height:100%; object-fit:cover;"></span>'
            if img else f'<span style="font-size:1.4rem;">{icone}</span>'
        )
        logements_overview_cards += f"""
        <div class="card">
            {img_html}
            <h3 style="margin-top:0; display:flex; align-items:center; gap:10px;">{icone_ronde_html} {escape_html(type_nom.capitalize())}</h3>
            <p style="color:var(--muted);">{nb} logement(s) disponible(s)</p>
            <a href="logement-{type_slug}.html" class="btn">Découvrir</a>
        </div>"""

        logements_avec_coords = [l for l in all_logements if l.get('lat') and l.get('lng')]
    carte_html = ""
    if logements_avec_coords:
        carte_html = f"""
        <div id="carte-logements" style="width:100%; height:460px; border-radius:16px; overflow:hidden; margin-bottom:20px; box-shadow: var(--shadow);"></div>
        <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
        <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
        <script>
        const logementsCarte = {json.dumps(logements_avec_coords, ensure_ascii=False)};
        const carte = L.map('carte-logements').setView([36.5, 8], 5);
         L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{
            attribution: 'Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community',
            maxZoom: 19
        }}).addTo(carte);
        const marqueurs = logementsCarte.map(l => {{
            const m = L.marker([l.lat, l.lng]).addTo(carte);
            m.bindPopup('<strong>' + l.nom + '</strong><br>' + l.ville + ', ' + l.pays + '<br><a href="atypique-' + l.slug + '.html">Voir la fiche</a>');
            return m;
        }});
        if (marqueurs.length > 0) {{
            carte.fitBounds(L.featureGroup(marqueurs).getBounds().pad(0.2));
        }}
        </script>
        """

    page_logements_overview = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Logements Atypiques | MyHotelCompare</title>
<link rel="canonical" href="{SITE_URL}/logements-atypiques.html">
{global_style}</head>
<body><div class="container">{menu_html}
<div class="glass-box" style="margin-bottom:20px;">
    <h1 style="margin-top:0;">🌿 Logements Atypiques</h1>
    <p>Cabanes, yourtes, bulles, roulottes... explorez des séjours qui sortent de l'ordinaire.</p>
</div>
{carte_html}
<div class="rental-grid">
{logements_overview_cards}
</div>
{footer_html}
</div></body></html>"""
    write_html(OUTPUT_DIR / "logements-atypiques.html", page_logements_overview)

    # -- Une page par type (avec filtre pays en JS) --
    for type_nom in types_uniques:
        type_slug = nettoyer_slug(type_nom)
        logements_du_type = [l for l in all_logements if l['type'] == type_nom]
        icone = icone_type(type_slug)
        image_categorie = image_pour_type(type_nom, type_slug)
        pays_options = "".join(
            f'<option value="{escape_html(p)}">{escape_html(p)}</option>'
            for p in sorted(set(l['pays'] for l in logements_du_type if l.get('pays')))
        )
        image_banniere_html = (
            f'<img src="{image_categorie}" alt="{escape_html(type_nom.capitalize())}" style="width:100%; max-height:280px; object-fit:cover; border-radius:16px; margin-bottom:18px;">'
            if image_categorie else ''
        )
        icone_ronde_html = (
            f'<span style="display:inline-block; width:38px; height:38px; border-radius:50%; overflow:hidden; flex-shrink:0;"><img src="{image_categorie}" alt="{escape_html(type_nom)}" style="width:100%; height:100%; object-fit:cover;"></span>'
            if image_categorie else f'<span style="font-size:1.6rem;">{icone}</span>'
        )

        page_type = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{escape_html(type_nom.capitalize())} - Logements Atypiques | MyHotelCompare</title>
<link rel="canonical" href="{SITE_URL}/logement-{type_slug}.html">
{global_style}</head>
<body><div class="container">{menu_html}
<a href="logements-atypiques.html" style="color: var(--secondary); display:inline-block; margin-bottom:15px; text-decoration:none; font-weight:700;">← Tous les logements atypiques</a>
{image_banniere_html}
<div class="glass-box" style="margin-bottom:20px;">
    <h1 style="margin-top:0; display:flex; align-items:center; gap:12px;">{icone_ronde_html} {escape_html(type_nom.capitalize())}</h1>
    <p>{len(logements_du_type)} logement(s) trouvé(s).</p>
    <label style="font-weight:700; display:block; margin-top:14px;">Filtrer par pays</label>
    <select id="filtre-pays" onchange="filtrerParPays()" style="width:100%; max-width:320px; padding:10px; border-radius:10px; border:1px solid var(--line); margin-top:6px;">
        <option value="">Tous les pays</option>
        {pays_options}
    </select>
</div>
<div id="liste-logements" class="rental-grid"></div>
{footer_html}
</div>
<script>
const logementsType = {json.dumps(logements_du_type, ensure_ascii=False)};
function escapeText(value) {{
    return String(value || '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}}[c]));
}}
function rendreCarte(l) {{
    return `<div class="card">
        ${{l.image ? '<img src="' + l.image + '" alt="' + escapeText(l.nom) + '" style="width:100%; height:160px; object-fit:cover; border-radius:12px; margin-bottom:10px;">' : ''}}
        <h3 style="margin-top:0;"><a href="atypique-${{l.slug}}.html" style="color:var(--secondary); text-decoration:none;">${{l.nom}}</a></h3>
        <p style="color:var(--muted);">📍 ${{l.ville}}, ${{l.pays}}</p>
        <p style="color:#15803d; font-weight:700;">💰 ${{l.prix}}</p>
        <a href="atypique-${{l.slug}}.html" class="btn">Voir la fiche</a>
    </div>`;
}}
function filtrerParPays() {{
    const pays = document.getElementById('filtre-pays').value;
    const filtres = pays ? logementsType.filter(l => l.pays === pays) : logementsType;
    document.getElementById('liste-logements').innerHTML = filtres.map(rendreCarte).join('') || '<p>Aucun logement pour ce pays.</p>';
}}
filtrerParPays();
</script>
</body></html>"""
        write_html(OUTPUT_DIR / f"logement-{type_slug}.html", page_type)

    # -- Fiches individuelles (préfixe "atypique-" pour ne jamais entrer en conflit avec les hôtels) --
    for nom_logement, d in LOGEMENTS_DATA_COMPLET.items():
        slug = nettoyer_slug(nom_logement)
        if not slug: continue

        lien_booking_brut = str(d.get('lien_booking', '') or '').strip()
        lien_expedia_brut = str(d.get('lien_expedia', '') or '').strip()
        lien_site_officiel = str(d.get('lien_site_officiel', '') or '').strip()
        l_booking = update_booking_aid(lien_booking_brut, nom_logement, d.get('ville', ''), d.get('pays', '')) if lien_booking_brut and lien_booking_brut != '#' else ''
        l_expedia = update_expedia_link(lien_expedia_brut, nom_logement, d.get('ville', ''), d.get('pays', '')) if lien_expedia_brut and lien_expedia_brut != '#' else ''
        equipements = d.get('equipements') or []
        points_positifs = [nettoyer_avis(p) for p in (d.get('points_positifs') or [])]
        points_negatifs = [nettoyer_avis(n) for n in (d.get('points_negatifs') or [])]
        pour_qui = d.get('pour_qui') or {}
        avis_clients = d.get('avis_clients') or generer_avis_hotel(nom_logement, d)
        nomad_insight = d.get('Nomad, vous en dit plus') or d.get('nomad_vous_en_dit_plus') or ""
        pays_logement = d.get('pays', 'la destination')
        widget_visa_html = generer_widget_visa(pays_logement) or ""
        faq_items = d.get('faq') or []
        acces_info = d.get('acces') or {}
        comparatif_prix = d.get('comparatif_prix') or {}
        environs = d.get('environs') or ""
        logements_similaires_noms = d.get('hotels_similaires') or d.get('logements_similaires') or []

        faq_html = ""
        if faq_items:
            faq_html = "<h3>❓ Questions fréquentes</h3>" + "".join(
                f"""<div style="margin-bottom:14px;">
                    <p style="font-weight:700; margin:0 0 4px;">{escape_html(item.get('question', ''))}</p>
                    <p style="color:var(--muted); margin:0;">{escape_html(item.get('reponse', ''))}</p>
                </div>""" for item in faq_items if isinstance(item, dict)
            )

        acces_html = ""
        if acces_info:
            acces_html = "<h3>🧭 Accès</h3><ul>" + "".join(
                f"<li>{escape_html(str(v))}</li>" for v in acces_info.values() if v
            ) + "</ul>"

        comparatif_html = ""
        if comparatif_prix:
            rows = ""
            for site_nom, site_data in comparatif_prix.items():
                if site_nom == "note" or not isinstance(site_data, dict):
                    continue
                rows += f"""<tr>
                    <td style="padding:8px; border:1px solid var(--line);">{escape_html(site_nom.capitalize())}</td>
                    <td style="padding:8px; border:1px solid var(--line);">{escape_html(site_data.get('prix_a_partir_de', ''))}</td>
                    <td style="padding:8px; border:1px solid var(--line);">{escape_html(site_data.get('avantages', ''))}</td>
                </tr>"""
            if rows:
                comparatif_html = f"""<h3>💶 Comparatif de prix</h3>
                <table style="width:100%; border-collapse:collapse; margin-bottom:10px;">
                    <tr style="background:var(--panel);">
                        <th style="text-align:left; padding:8px; border:1px solid var(--line);">Plateforme</th>
                        <th style="text-align:left; padding:8px; border:1px solid var(--line);">À partir de</th>
                        <th style="text-align:left; padding:8px; border:1px solid var(--line);">Avantage</th>
                    </tr>
                    {rows}
                </table>"""

        environs_html = f"<h3>📍 Aux alentours</h3><p>{escape_html(environs)}</p>" if environs else ""

        logements_similaires_html = ""
        if logements_similaires_noms:
            liens_similaires = ""
            for nom_similaire in logements_similaires_noms:
                if nom_similaire in LOGEMENTS_DATA_COMPLET:
                    slug_similaire = nettoyer_slug(nom_similaire)
                    liens_similaires += f'<li><a href="atypique-{slug_similaire}.html">{escape_html(nom_similaire)}</a></li>'
            if liens_similaires:
                logements_similaires_html = f"<h3>🏡 Logements similaires</h3><ul>{liens_similaires}</ul>"

        extra_sections_html = comparatif_html + acces_html + environs_html + faq_html + logements_similaires_html

        destination_vol = code_iata_destination(d)
        if destination_vol:
            base_lien_vol = LIEN_VOLS_TEMPLATE.split("{params}")[0]
            bloc_vols_html = f"""
            <div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--primary);">
                <h3 style="margin-top:0;">✈️ Trouver un vol pour {escape_html(pays_logement)}</h3>
                <p style="color: var(--muted); font-size: 0.9rem;">Comparez les billets d'avion depuis n'importe quelle ville du monde.</p>
                <label style="font-size:0.85rem; color:var(--muted); display:block; margin-bottom:6px;">Ville de départ :</label>
                <input list="villes-depart-datalist" id="ville-depart-texte" placeholder="Tapez votre ville (ex: Strasbourg)" autocomplete="off" style="width:100%; max-width:320px; padding:9px; border-radius:10px; border:1px solid var(--line); margin-bottom:12px;">
                <datalist id="villes-depart-datalist"></datalist>
                <br>
                <a id="lien-comparer-vols" href="{lien_vols(d)}" target="_blank" rel="noopener sponsored nofollow" class="btn">Comparer les vols</a>
            </div>
            <script src="villes-aeroports.js"></script>
            <script>
            (function() {{
                const listeInput = document.getElementById('villes-depart-datalist');
                const parVille = {{}};
                VILLES_AEROPORTS.forEach(function(v) {{
                    const opt = document.createElement('option');
                    opt.value = v.ville;
                    listeInput.appendChild(opt);
                    parVille[v.ville] = v.code;
                }});
                document.getElementById('ville-depart-texte').addEventListener('input', function() {{
                    const code = parVille[this.value];
                    if (code) {{
                        document.getElementById('lien-comparer-vols').href = "{base_lien_vol}" + code + "{destination_vol}1";
                    }}
                }});
            }})();
            </script>
            """
        else:
            bloc_vols_html = f"""
            <div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--primary);">
                <h3 style="margin-top:0;">✈️ Trouver un vol pour {escape_html(pays_logement)}</h3>
                <p style="color: var(--muted); font-size: 0.9rem;">Comparez les billets d'avion depuis tous les aéroports et trouvez le meilleur prix.</p>
                <a href="{LIEN_VOLS_AVIASALES}" target="_blank" rel="noopener sponsored nofollow" class="btn">Comparer les vols</a>
            </div>
            """
        type_nom = str(d.get('type') or 'atypique').strip().lower()
        type_slug = nettoyer_slug(type_nom)
        icone = icone_type(type_slug)

        reviews_html = "".join(
        f"""
        <div class="review-card">
            <p style="margin:0; line-height:1.6; color: var(--text);">💬 {escape_html(a.get('texte', ''))}</p>
        </div>
        """ for a in avis_clients
    )
        equipements_html = f"<h3>🛠️ Équipements</h3><p>{escape_html(', '.join(map(str, equipements)))}</p>" if equipements else ""
        points_html = f"<h3>✅ Points Positifs</h3><ul>{''.join(f'<li>{escape_html(p)}</li>' for p in points_positifs)}</ul>" if points_positifs else ""
        points_negatifs_html = f"<h3>⚠️ Points négatifs</h3><ul>{''.join(f'<li>{escape_html(n)}</li>' for n in points_negatifs)}</ul>" if points_negatifs else ""
        pour_qui_html = ""
        if isinstance(pour_qui, dict):
            public = pour_qui.get('public') or ""
            verdict = nettoyer_avis(pour_qui.get('verdict') or "")
            details = " · ".join(str(pour_qui.get(key)) for key in ('ambiance', 'style') if pour_qui.get(key))
            pour_qui_html = f"""
            <div class="glass-box" style="margin-top: 22px;">
                <h3 style="margin-top:0;">🎯 Pour qui ?</h3>
                <p>{escape_html(public)}</p>
                {f'<p style="color:var(--muted);">{escape_html(details)}</p>' if details else ''}
                {f'<h3>🧭 Verdict Nomad</h3><p style="margin-bottom:0; line-height:1.7;">{escape_html(verdict)}</p>' if verdict else ''}
            </div>
            """
        description = escape_html(d.get('description', ''))
        description_brute = d.get('description', '')
        meta_description = escape_html(d.get('meta_description') or generer_meta_description(nom_logement, d, description_brute))
        titre_page = escape_html(d.get('meta_title') or f"{nom_logement} - {d.get('ville','')} | MyHotelCompare")
        url_page = f"{SITE_URL}/atypique-{slug}.html"
        avis_reels = d.get('avis_clients') or None
        schema_json = generer_schema_hotel(nom_logement, d, description_brute, avis_clients, url_page, schema_type="LodgingBusiness", avis_reels=avis_reels)
        logement_og_tags = generer_og_tags(nom_logement, meta_description, url_page, d.get('image', ''))
        image_alt_logement = escape_html(d.get('image_alt') or nom_logement)
        
        boutons_reservation = ""
        if l_booking:
            boutons_reservation += f'<a href="{l_booking}" target="_blank" class="btn-booking">Réserver sur Booking</a>'
        if l_expedia:
            boutons_reservation += f'<a href="{l_expedia}" target="_self" class="btn-expedia">Réserver sur Expedia</a>'
        if lien_site_officiel:
            boutons_reservation += f'<a href="{escape_html(lien_site_officiel)}" target="_blank" rel="noopener" class="btn-site-officiel">Réserver sur leur site</a>'
        if not boutons_reservation:
            boutons_reservation = '<p style="color:var(--muted);">Réservation directe non disponible pour le moment — contactez l\'établissement.</p>'

        lat_fiche = d.get('lat')
        lng_fiche = d.get('lng')
        if lat_fiche not in (None, '') and lng_fiche not in (None, ''):
            map_query = f"{lat_fiche},{lng_fiche}"
        else:
            map_query = urllib.parse.quote(f"{nom_logement}, {d.get('ville', '')}, {d.get('pays', '')}")
        photo_carte_html = ""
        if d.get('image'):
            photo_carte_html = f"""
            <div class="fiche-photo-carte">
                <img src="{d.get("image")}" alt="{image_alt_logement}">
                <iframe loading="lazy" src="https://maps.google.com/maps?q={map_query}&t=k&output=embed"></iframe>
            </div>
            """

        html_fiche_logement = f"""<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{titre_page}</title>
    <meta name="description" content="{meta_description}">
    <link rel="canonical" href="{url_page}">
    {logement_og_tags}
    <script type="application/ld+json">{schema_json}</script>
    {global_style}
</head>
<body>
<div class="container">{menu_html}
<a href="logement-{type_slug}.html" style="color: var(--secondary); display: inline-block; margin-bottom: 15px; text-decoration: none; font-weight:700;">← Retour aux {escape_html(type_nom)}s</a>
<div class="card">
    <h1>{escape_html(nom_logement)}</h1>
    <p style="color: #6e4d39;">📍 {escape_html(d.get('ville',''))}, {escape_html(d.get('pays',''))} | {icone} {escape_html(type_nom.capitalize())}</p>
    {photo_carte_html}
    <p style="color:#15803d; font-weight:700; font-size: 1.2em;">💰 {escape_html(d.get('prix_moyen', 'Sur demande'))}</p>

    <h3>✨ Description</h3>
    <p>{description}</p>
    {f'<div class="glass-box" style="margin-top: 22px; border-left: 5px solid var(--primary);"><h3 style="margin-top:0;">🧭 Nomad vous en dit plus</h3><p style="margin-bottom:0; line-height:1.7;">{escape_html(nomad_insight)}</p></div>' if nomad_insight else ''}
    {equipements_html}
    {points_html}
    {points_negatifs_html}
    {widget_visa_html}
    {pour_qui_html}
    {bloc_vols_html}

    <div style="margin-top: 30px;">
        {boutons_reservation}
    </div>
</div>

<div class="card">
    <h2 style="margin-top:0;">💬 Ce qu'en retiennent les voyageurs</h2>
    <p style="color:var(--muted); font-size:0.88rem; margin-top:-8px; margin-bottom:16px;">Synthèse des points qui reviennent le plus souvent dans les avis récents.</p>
    <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px;">
        {reviews_html}
    </div>
</div>

{footer_html}
</div></body></html>"""
        write_html(OUTPUT_DIR / f"atypique-{slug}.html", html_fiche_logement)

# 5. Page Compagnies Aériennes
airlines_cards_html = ""
for a_nom, a_data in sorted(AIRLINES_DATA.items()):
    a_slug = nettoyer_slug(a_nom)
    logo_p = a_data.get("logo", "images/airbus_vol.jpg")
    
    fiche_airline = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>{a_nom}</title>{global_style}</head>
<body><div class="container">{menu_html}
<a href="compagnies-aeriennes.html" style="color: #38bdf8; display: inline-block; margin-bottom: 15px; text-decoration: none;">← Retour aux compagnies</a>
<div class="card">
    <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 15px;">
        <div>
            <h1>{a_nom}</h1>
            <p style="color: #94a3b8; margin: 0;">Catégorie : <b>{a_data.get('categorie', 'N/A')}</b> | Alliance : <b>{a_data.get('alliance', 'N/A')}</b> | Note : ⭐ <b>{a_data.get('note', 'N/A')}</b></p>
        </div>
        {f'<img src="{logo_p}" alt="Logo {escape_html(a_nom)}" style="max-height: 80px; object-fit: contain; border-radius: 6px;">' if os.path.exists(logo_p) else ''}
    </div>
    <hr style="border-color: #3A506B; margin: 20px 0;">
    <h3>📖 À propos</h3>
    <p>{a_data.get('resume', '')}</p>
    
    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-top: 20px;">
        <div>
            <p><b>📜 Histoire :</b> {a_data.get('histoire', 'N/A')}</p>
            <p><b>✈️ Flotte :</b> {a_data.get('flotte', 'N/A')}</p>
        </div>
        <div>
            <p><b>🧳 Bagages :</b> {a_data.get('bagages', 'N/A')}</p>
            <p><b>🛡️ Sécurité :</b> {a_data.get('securite', 'N/A')}</p>
        </div>
    </div>
    
    <h3>📍 Liaisons fréquentes</h3>
    <p>{', '.join(a_data.get('liaisons', []))}</p>
    
    <div style="background-color: #0b132b; padding: 15px; border-radius: 8px; border: 1px solid #3A506B; margin: 20px 0;">
        <p style="margin: 0; color: #38bdf8;"><b>🎯 Pour qui ?</b> {a_data.get('pour_qui', '')}</p>
    </div>

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px;">
        <div style="background-color: rgba(16, 185, 129, 0.1); padding: 15px; border-radius: 8px; border: 1px solid #10B981;">
            <h4 style="color: #10B981; margin-top: 0;">✅ Points Positifs</h4>
            <ul>{"".join([f"<li>{p}</li>" for p in a_data.get('points_positifs', [])])}</ul>
        </div>
        <div style="background-color: rgba(239, 68, 68, 0.1); padding: 15px; border-radius: 8px; border: 1px solid #ef4444;">
            <h4 style="color: #ef4444; margin-top: 0;">⚠️ Points de vigilance</h4>
            <ul>{"".join([f"<li>{n}</li>" for n in a_data.get('points_negatifs', [])])}</ul>
        </div>
    </div>

    {f'<div style="margin-top: 30px;"><a href="{a_data["lien"]}" target="_blank" class="btn" style="background-color: #0066cc; display: block; text-align: center;">Réserver le vol</a></div>' if a_data.get('lien') else ''}
</div>
{footer_html}
</div></body></html>"""
    with open(os.path.join(output_dir, f"{a_slug}.html"), "w", encoding="utf-8") as f: f.write(fiche_airline)

    airlines_cards_html += f"""
    <div class="card" style="display: flex; justify-content: space-between; align-items: center; gap: 20px;">
        <div>
            <h3>{a_nom}</h3>
            <p style="color: #94a3b8; margin: 5px 0;">{a_data.get('resume', '')[:120]}...</p>
            <span style="color: #38bdf8; font-size: 0.9em;">Alliance : {a_data.get('alliance', 'N/A')}</span>
        </div>
        <div style="text-align: right; flex-shrink: 0;">
            <span style="color: #fbbf24; font-weight: bold; font-size: 1.1em; display: block; margin-bottom: 10px;">⭐ {a_data.get('note', 'N/A')}</span>
            <a href="{a_slug}.html" class="btn" style="padding: 8px 15px; font-size: 0.9em; background:#3A506B;">Voir la fiche</a>
        </div>
    </div>"""

p_comp = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Compagnies Aériennes | MyHotelCompare</title>{global_style}</head>
<body><div class="container">{menu_html}
<h1>✈️ Guide des Compagnies Aériennes</h1>
<p style="color: #94a3b8; margin-bottom: 25px;">Analysez les caractéristiques, les avantages et les points d'attention de chaque compagnie.</p>
<label for="airline-selector" style="font-weight:700;">Choisissez une compagnie aérienne</label>
<select id="airline-selector" onchange="afficherCompagnie(this.value)" style="width:100%; max-width:520px; padding:12px; margin:10px 0 24px; border-radius:10px;">
    <option value="">Sélectionnez une compagnie...</option>
    {''.join(f'<option value="{a_slug}">{escape_html(a_nom)}</option>' for a_nom, a_data in sorted(AIRLINES_DATA.items()) for a_slug in [nettoyer_slug(a_nom)])}
</select>
<div id="airline-details" style="display:none;"></div>
<script>
function afficherCompagnie(slug) {{
    const details = document.getElementById('airline-details');
    if (!slug) {{ details.style.display = 'none'; details.innerHTML = ''; return; }}
    const link = document.createElement('a');
    link.href = slug + '.html'; link.className = 'btn'; link.textContent = 'Voir la fiche complète';
    details.innerHTML = '<div class="card"><h2>Compagnie sélectionnée</h2><p>Consultez sa présentation, ses services et ses points de vigilance.</p></div>';
    details.querySelector('.card').appendChild(link); details.style.display = 'block';
}}
</script>
{footer_html}
</div></body></html>"""
with open(os.path.join(output_dir, "compagnies-aeriennes.html"), "w", encoding="utf-8") as f: f.write(p_comp)

# 6. Page Loueurs de Véhicules
loueurs_data = {
    "Enterprise": {"rang": "#1 Mondial", "note": "4.4 / 5", "resume": "Leader mondial de la location, excellent service client, très présent dans les aéroports et les centres-villes."},
    "Hertz": {"rang": "#2 Mondial", "note": "4.0 / 5", "resume": "Présent dans le monde entier, grand choix de véhicules récents et service client fiable."},
    "Avis": {"rang": "#3 Mondial", "note": "4.1 / 5", "resume": "L'un des pionniers de la location, reconnu pour son service professionnel et ses programmes de fidélité."},
    "Sixt": {"rang": "#4 Mondial", "note": "4.3 / 5", "resume": "Flotte moderne, véhicules haut de gamme souvent disponibles et agences très bien placées."},
    "Europcar": {"rang": "#5 Mondial", "note": "3.9 / 5", "resume": "Réseau très étendu en Europe et formules de location flexibles adaptées aux voyageurs internationaux."},
    "Alamo": {"rang": "#6 Mondial", "note": "4.2 / 5", "resume": "Très populaire auprès des vacanciers, notamment pour ses options de choix de véhicule sur place."},
    "Budget": {"rang": "#7 Mondial", "note": "3.8 / 5", "resume": "Idéal pour les petits budgets, offre un très bon rapport qualité-prix sur une large gamme de véhicules."},
    "Dollar": {"rang": "#8 Mondial", "note": "3.7 / 5", "resume": "Tarifs souvent très compétitifs pour les locations de vacances en famille."},
    "Thrifty": {"rang": "#9 Mondial", "note": "3.7 / 5", "resume": "Solutions économiques et pratiques pour les voyageurs à la recherche de bons plans."}
}

loueurs_cards_html = ""
for l_nom, l_info in loueurs_data.items():
    loueurs_cards_html += f"""
    <div class="card" style="display: flex; justify-content: space-between; align-items: center; gap: 20px;">
        <div>
            <span style="background-color: #3b82f6; color: white; padding: 6px 12px; border-radius: 6px; font-weight: bold; font-size: 0.9em;">{l_info['rang']}</span>
            <h3 style="margin: 10px 0 5px 0;">{l_nom}</h3>
            <p style="color: #94a3b8; margin: 0;">{l_info['resume']}</p>
        </div>
        <div style="text-align: right; flex-shrink: 0;">
            <span style="color: #fbbf24; font-weight: bold; font-size: 1.1em;">⭐ {l_info['note']}</span>
        </div>
    </div>"""

p_loueurs = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Location de Véhicules | MyHotelCompare</title>{global_style}</head>
<body><div class="container">{menu_html}
<div class="card" style="background: linear-gradient(135deg, #d8f1f5 0%, #f4fcfd 100%);">
    <h1>🚗 Trouvez la meilleure voiture pour votre voyage</h1>
    <p>Comparez rapidement les offres des principaux loueurs et réservez au meilleur prix.</p>
    <div style="margin-top: 18px;">
        <script async src="https://tpemd.com/content?trs=552839&shmarker=751055&locale=fr&powered_by=true&border_radius=4&plain=true&show_logo=false&color_background=%23ffca28&color_button=%2355a539&color_text=%23000000&color_input_text=%23000000&color_button_text=%23ffffff&promo_id=4480&campaign_id=10" charset="utf-8"></script>
    </div>
</div>
<div class="card">
    <h1>🚗 Comparateur & Agences de Location de Véhicules</h1>
    <p>Recherchez et comparez les meilleurs loueurs de voitures à travers le monde.</p>
</div>
<h2 style="margin-top: 30px;">Nos partenaires loueurs</h2>
<div class="rental-grid">
{loueurs_cards_html}
</div>
{footer_html}
</div></body></html>"""
with open(os.path.join(output_dir, "loueurs-vehicules.html"), "w", encoding="utf-8") as f: f.write(p_loueurs)

# 7. Page Croisières
croisieres_data = {
    "Costa Croisières - Merveilles de la Méditerranée": {
        "compagnie": "Costa Croisières", "region": "Méditerranée Occidentale", "duree": "8 jours / 7 nuits",
        "depart": "Marseille (France)", "prix_moyen": "750€ / personne", "avis": "8,5/10 Très bien",
        "image": "https://www.costacroisieres.fr/map/itineraries/CIV07ACQ/images/fr_FR_CIV07ACQ_landscape_sd_1x.jpg",
        "lien_reservation": "https://www.costacroisieres.fr/cruises/CIV07ACQ/PA07261114.html",
        "description": "Une magnifique échappée ensoleillée à la découverte des plus beaux joyaux de la Méditerranée.",
        "itineraire": ["Jour 1 : Civitavecchia / Rome", "Jour 2 : Savone", "Jour 3 : Marseille", "Jour 4 : Barcelone", "Jour 5 : En navigation", "Jour 6 : La Goulette | Tunis", "Jour 7 : Palerme", "Jour 8 : Retour à Civitavecchia / Rome"]
    },
    "Costa Smeralda - Merveilles de la Méditerranée": {
        "compagnie": "Costa Croisières", "region": "Italie, France, Espagne", "duree": "6 jours / 5 nuits",
        "depart": "Civitavecchia | Rome", "prix_moyen": "918€ / 2 passagers", "avis": "Exceptionnel (4/5)",
        "image": "https://www.costacroisieres.fr/map/itineraries/CIV05A19/images/fr_FR_CIV05A19_landscape_sd_1x.jpg",
        "lien_reservation": "https://www.costacroisieres.fr/cruises/CIV05A19/SM05261106.html",
        "description": "Mini-Croisières de 6 jours en Méditerranée à bord du Costa Smeralda.",
        "itineraire": ["Jour 1 : Civitavecchia | Rome", "Jour 2 : Savone", "Jour 3 : Marseille", "Jour 4 : Barcelone", "Jour 5 : En navigation", "Jour 6 : Civitavecchia | Rome"]
    },
    "Costa Fascinosa - Caraïbes et Antilles": {
        "compagnie": "Costa Croisières", "region": "Caraïbes et Antilles", "duree": "8 jours / 7 nuits",
        "depart": "La Romana / Saint-Domingue", "prix_moyen": "918€ / 2 passagers", "avis": "Exceptionnel (4/5)",
        "image": "https://www.costacroisieres.fr/map/itineraries/LRM07A20/images/fr_FR_LRM07A20_landscape_sd_1x.jpg",
        "lien_reservation": "https://www.costacroisieres.fr/cruises/LRM07A20/FS07270117.html",
        "description": "Une croisière paradisiaque de 8 jours à travers les Caraïbes et les Antilles à bord du Costa Fascinosa.",
        "itineraire": ["Jour 1 : La Romana", "Jour 2 : Mer des Caraïbes", "Jour 3 : Martinique", "Jour 4 : Barbade", "Jour 5 : Guadeloupe", "Jour 6 : Saint-Kitts", "Jour 7 : Tortola", "Jour 8 : La Romana"]
    }
}

croisieres_list_html = ""
for c_nom, c_data in croisieres_data.items():
    c_slug = nettoyer_slug(c_nom)
    fiche_croisiere = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>{c_nom}</title>{global_style}</head>
<body><div class="container">{menu_html}
<a href="croisieres.html" style="color: #38bdf8; display: inline-block; margin-bottom: 15px; text-decoration: none;">← Retour aux croisières</a>
<div class="card">
    <h1>{c_nom}</h1>
    <p style="color: #94a3b8;">🚢 {c_data['compagnie']} | 📍 Région : {c_data['region']} | ⏱️ {c_data['duree']}</p>
    {f'<img src="{c_data["image"]}" alt="{escape_html(c_nom)}" style="width:100%; max-height:350px; object-fit:cover; border-radius:8px; margin:15px 0;">' if c_data['image'] else ''}
    <h3>✨ Description</h3><p>{c_data['description']}</p>
    <h3>🗺️ Itinéraire détaillé</h3>
    <ul>{"".join([f"<li>{etape}</li>" for etape in c_data['itineraire']])}</ul>
    <h3>⭐ Avis : {c_data['avis']} | 💰 Prix : {c_data['prix_moyen']}</h3>
    <div style="margin-top: 30px;">
        <a href="{c_data['lien_reservation']}" target="_blank" class="btn" style="background-color: #003580; display: block; text-align: center;">Réserver cette croisière</a>
    </div>
</div>
{footer_html}
</div></body></html>"""
    with open(os.path.join(output_dir, f"{c_slug}.html"), "w", encoding="utf-8") as f: f.write(fiche_croisiere)

    croisieres_list_html += f"""
    <div class="card">
        {f'<img src="{c_data["image"]}" alt="{escape_html(c_nom)}" style="width:100%; height:180px; object-fit:cover; border-radius:8px; margin-bottom:10px;">' if c_data['image'] else ''}
        <h3>{c_nom}</h3>
        <p style="color:#94a3b8;">📍 {c_data['region']} | ⏱️ {c_data['duree']} | ⭐ {c_data['avis']}</p>
        <p style="color:#10B981; font-weight:bold;">💰 {c_data['prix_moyen']}</p>
        <p>{c_data['description']}</p>
        <a href="{c_slug}.html" class="btn" style="background:#3A506B;">📄 Voir l'itinéraire détaillé</a>
        <a href="{c_data['lien_reservation']}" target="_blank" class="btn" style="background-color: #003580; display:block; text-align:center;">Réserver</a>
    </div>"""

croisiere_page = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Nos Croisières | MyHotelCompare</title>{global_style}</head>
<body><div class="container">{menu_html}
<h1>🚢 Nos Croisières Exclusives</h1>
<p style="color: #94a3b8; margin-bottom: 25px;">Partez en mer avec notre sélection de croisières inoubliables.</p>
{croisieres_list_html}
{footer_html}
</div></body></html>"""
with open(os.path.join(output_dir, "croisieres.html"), "w", encoding="utf-8") as f: f.write(croisiere_page)

# 8. Blog dynamique
blog_featured_html = ""
blog_grid_cards = ""
if os.path.exists("blog_data.json"):
    with open("blog_data.json", "r", encoding="utf-8") as f:
        articles = json.load(f)
        for index, art in enumerate(articles):
            art_title = art.get('titre', '')
            art_slug = nettoyer_slug(art.get('slug') or art_title)
            if not art_slug: continue
            
            images_art = art.get('images', [])
            img_art = get_public_image(images_art[0] if images_art else art.get('image', ''))
            details_texte = art.get('details', '').replace('\n', '<br>')
            art_url = f"{SITE_URL}/{art_slug}.html"
            art_og_tags = generer_og_tags(art_title, art.get('resume', ''), art_url, img_art)

            article_page = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{art_title} | Blog</title>
<meta name="description" content="{escape_html(art.get('resume', ''))}">
<link rel="canonical" href="{art_url}">
{art_og_tags}
{global_style}</head>
<body><div class="container">{menu_html}
<a href="blog.html" style="color: #38bdf8; display: inline-block; margin-bottom: 15px; text-decoration: none;">← Retour au blog</a>
<div class="card">
    <h1>{art_title}</h1>
    {f'<img src="{img_art}" alt="{escape_html(art_title)}" style="width:100%; height:340px; object-fit:cover; object-position:center 35%; border-radius:16px; margin:20px 0; box-shadow: var(--shadow);">' if img_art else ''}
    {generer_carte_itineraire(art)}
    <p style="font-size: 1.1em; line-height: 1.8;">{details_texte}</p>
</div>
{footer_html}
</div></body></html>"""
            with open(os.path.join(output_dir, f"{art_slug}.html"), "w", encoding="utf-8") as f: f.write(article_page)

            if index == 0:
                # Article vedette : mise en avant en grand format
                blog_featured_html = f"""
                <div class="card" style="margin-bottom: 26px;">
                    <span style="display:inline-block; background:var(--primary); color:white; font-size:0.78rem; font-weight:700; padding:5px 12px; border-radius:999px; margin-bottom:14px;">✨ Dernier article</span>
                    {f'<img src="{img_art}" alt="{escape_html(art_title)}" style="width:100%; max-height:340px; object-fit:cover; border-radius:14px; margin-bottom:16px;">' if img_art else ''}
                    <h2 style="margin:0 0 10px; font-size:1.6rem;">{art_title}</h2>
                    <p style="color:var(--muted); line-height:1.6; margin-bottom:16px;">{art.get('resume', '')}</p>
                    <a href="{art_slug}.html" class="btn">Lire l'article complet</a>
                </div>"""
            else:
                # Autres articles : carte compacte dans la grille
                blog_grid_cards += f"""
                <div class="card">
                    {f'<img src="{img_art}" alt="{escape_html(art_title)}" style="width:100%; height:170px; object-fit:cover; border-radius:12px; margin-bottom:12px;">' if img_art else ''}
                    <h3 style="margin-top:0; font-size:1.05rem;">{art_title}</h3>
                    <p style="color:var(--muted); font-size:0.9rem; line-height:1.5;">{art.get('resume', '')}</p>
                    <a href="{art_slug}.html" class="btn">Lire l'article complet</a>
                </div>"""

blog_page = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Notre Blog Voyage | MyHotelCompare</title>{global_style}</head>
<body><div class="container">{menu_html}
<div class="glass-box" style="margin-bottom:20px;">
    <h1 style="margin-top:0;">📖 Notre Blog Voyage</h1>
    <p style="color: var(--muted); margin:0;">Découvrez tous nos conseils d'experts, récits de voyage et guides pratiques.</p>
</div>
{blog_featured_html}
<div class="rental-grid">
{blog_grid_cards}
</div>
{footer_html}
</div></body></html>"""
with open(os.path.join(output_dir, "blog.html"), "w", encoding="utf-8") as f: f.write(blog_page)

def generer_reponses_manuelles():
    """Écrit reponses-site.js à partir de reponses_site.json : réponses écrites à la main,
    prioritaires sur la page « Vos désirs sont des ordres »."""
    chemin = BASE_DIR / "reponses_site.json"
    try:
        reponses = json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else []
    except Exception as e:
        print(f"reponses_site.json ignoré : {e}")
        reponses = []
    reponses = [r for r in reponses if isinstance(r, dict) and r.get("questions") and r.get("reponse")]
    write_html(OUTPUT_DIR / "reponses-site.js",
               "window.NOMAD_REPONSES=" + json.dumps(reponses, ensure_ascii=False, separators=(",", ":")) + ";")
    print(f"Réponses manuelles : {len(reponses)}")


generer_base_connaissances(loueurs_data, croisieres_data)
generer_reponses_manuelles()
generate_information_pages()
generate_itineraire_page(OUTPUT_DIR, global_style, menu_html, footer_html, SITE_URL)
generate_trajets_pages(OUTPUT_DIR, global_style, menu_html, footer_html, SITE_URL)
generate_seo_files()

print("Génération réussie à 100% avec l'intégration complète des témoignages et du footer Formspree !")

if WATCH_MODE:
    print("Surveillance active : enregistre un fichier JSON pour régénérer le site. Ctrl+C pour arrêter.")
    watched_files = [*DATA_DIR.rglob("*.json"), BASE_DIR / "blog_data.json"]

    def snapshot():
        return {
            str(path): (path.stat().st_mtime_ns, path.stat().st_size)
            for path in watched_files
            if path.exists()
        }

    previous_snapshot = snapshot()
    try:
        while True:
            time.sleep(1)
            current_snapshot = snapshot()
            if current_snapshot != previous_snapshot:
                print("Modification JSON détectée : régénération en cours...")
                subprocess.run([sys.executable, str(Path(__file__).resolve()), "--reset"], check=True)
                watched_files = [*DATA_DIR.rglob("*.json"), BASE_DIR / "blog_data.json"]
                previous_snapshot = snapshot()
                print("Régénération terminée.")
    except KeyboardInterrupt:
        print("Surveillance arrêtée.")