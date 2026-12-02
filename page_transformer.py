import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from bs4 import BeautifulSoup, Comment

BASE_DIR = Path(__file__).parent.resolve()
DATA_DIR = BASE_DIR / "data"
RAW_HTML_DIR = DATA_DIR / "raw_html"
IMAGES_DIR = DATA_DIR / "images"
DB_FILE = DATA_DIR / "database.sqlite"
PUBLIC_DATA_DIR = BASE_DIR / "web_app" / "public" / "data"

# Index local image files with normalization variants and base keys
EXACT_IMAGE_MAP = {}
BASE_IMAGE_MAP = {}
_IMAGE_INDEX_LOADED = False

def clean_image_key(name):
    if not name:
        return ""
    # Strip any leading digits+px- prefix (e.g. 168px-MirageGaogamon.png -> MirageGaogamon.png)
    s = re.sub(r'^\d+px-', '', name)
    s = unquote(s).lower().replace('_', ' ').strip()
    return s

def build_image_index():
    global EXACT_IMAGE_MAP, BASE_IMAGE_MAP, _IMAGE_INDEX_LOADED
    if _IMAGE_INDEX_LOADED:
        return
    _IMAGE_INDEX_LOADED = True

    if IMAGES_DIR.exists():
        for f in IMAGES_DIR.glob("*"):
            fname = f.name
            fl = fname.lower()
            EXACT_IMAGE_MAP[fl] = fname
            EXACT_IMAGE_MAP[fl.replace('_', ' ')] = fname
            EXACT_IMAGE_MAP[fl.replace(' ', '_')] = fname

            k = clean_image_key(fname)
            if k not in BASE_IMAGE_MAP:
                BASE_IMAGE_MAP[k] = []
            BASE_IMAGE_MAP[k].append(fname)

build_image_index()

RAW_HTML_MAP = {}
def build_raw_html_map():
    global RAW_HTML_MAP
    if RAW_HTML_MAP:
        return
    if RAW_HTML_DIR.exists():
        for f in RAW_HTML_DIR.glob("*.html"):
            RAW_HTML_MAP[f.stem.lower()] = f
            RAW_HTML_MAP[f.stem.lower().replace('_', ' ')] = f
            RAW_HTML_MAP[f.stem.lower().replace(' ', '_')] = f

build_raw_html_map()

KNOWN_ALIASES = {
    'gentle breeze village': 'Breeze Village',
    'gentle breeze village (quest)': 'Breeze Village',
    'flame terminal': 'Terminal of Flame',
    'terminal in crisis': 'Terminal of Flame',
    'forest terminal': 'Digital World (Digimon Frontier)',
    'digivice': 'Digivices',
    'card master': 'Card System',
    'guide: true digivice': 'Digivices',
    'last evolution: kizuna': 'Main Page',
    'ab': 'Omegamon Alter-B',
    'alter-b': 'Omegamon Alter-B',
    'zd': 'Omegamon Zwart D',
    'zwart d': 'Omegamon Zwart D',
    'ox': 'Omegamon X',
    'aox': 'Alphamon Ouryuken X',
}

def get_category_pages(cat_name):
    clean_cat = cat_name.replace("Category:", "").strip()
    if not clean_cat:
        return []
    variants = [clean_cat]
    if not clean_cat.endswith("Attribute") and not clean_cat.endswith("Type"):
        variants.append(f"{clean_cat} Attribute")
        variants.append(f"{clean_cat} Type")
    try:
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        placeholders = " OR ".join(["categories LIKE ?" for _ in variants])
        params = [f"%\"{v}\"%" for v in variants]
        cursor.execute(f"SELECT title FROM pages WHERE {placeholders} ORDER BY title ASC;", params)
        rows = [r[0] for r in cursor.fetchall() if not is_excluded_page(r[0])]
        conn.close()
        return rows
    except Exception:
        return []

INFOBOX_RENDER_CACHE = {}
INFOBOX_ICON_CACHE = {}

def _extract_infobox_image(name, want_icon=False):
    cache = INFOBOX_ICON_CACHE if want_icon else INFOBOX_RENDER_CACHE
    key = name.lower().strip()
    if key in cache:
        return cache[key]

    build_raw_html_map()
    clean_sp = name.replace("_", " ").strip()
    fn = safe_filename(clean_sp).lower()
    html_path = RAW_HTML_MAP.get(fn)
    if not html_path or not html_path.exists():
        cache[key] = None
        return None

    try:
        with open(html_path, "r", encoding="utf-8", errors="ignore") as f:
            raw = f.read()
        soup = BeautifulSoup(raw, "lxml")

        # Follow wiki redirect if applicable
        redir = soup.find(class_="redirectMsg")
        if redir:
            a = redir.find("a", href=True)
            if a:
                target = a.get("title") or a.get_text(strip=True)
                if target and target.lower().strip() != key:
                    res = _extract_infobox_image(target, want_icon=want_icon)
                    cache[key] = res
                    return res

        # If looking for an icon, check for an _Icon.png link matching this Digimon
        if want_icon:
            for img in soup.find_all("img"):
                src = img.get("src", "")
                if "icon" in src.lower() and "x-antibody" not in src.lower():
                    a = img.find_parent("a")
                    atitle = (a.get("title") or "").lower().strip() if a else ""
                    if atitle == key or (atitle and atitle in key):
                        res = resolve_local_image_src(src)
                        if res and res.startswith("/images_asset/"):
                            cache[key] = res
                            return res

        # Otherwise extract primary large render from infobox or parser output
        container = soup.find(id="scraper-infobox") or soup.find(class_="infobox") or soup.find(class_="mw-parser-output")
        if container:
            for img in container.find_all("img"):
                src = img.get("src", "")
                if not src or "images" not in src:
                    continue
                sl = src.lower()
                if any(b in sl for b in ["_icon", " icon", "attribute", "arrow", "8594", "8595", "8596", "vaccine.png", "virus.png", "data.png", "none.png"]):
                    continue
                try:
                    w = int(img.get("width") or 0)
                except Exception:
                    w = 0
                if w >= 80 or "250px" in sl or "200px" in sl or "300px" in sl or "150px" in sl:
                    res = resolve_local_image_src(src)
                    if res and res.startswith("/images_asset/"):
                        cache[key] = res
                        return res
    except Exception:
        pass

    cache[key] = None
    return None

def get_page_icon(name):
    if not name:
        return None
    build_image_index()
    clean_sp = name.replace("_", " ")
    base_no_paren = re.sub(r"\s*\([^)]*\)", "", clean_sp).strip()
    candidates = [
        f"{name} Icon.png".lower(),
        f"{clean_sp} Icon.png".lower(),
        f"{base_no_paren} Icon.png".lower(),
        f"{name} Icon_1.png".lower(),
        f"{clean_sp} Icon_1.png".lower(),
        f"{base_no_paren} Icon_1.png".lower(),
        f"{name}.png".lower(),
        f"{clean_sp}.png".lower(),
        f"{base_no_paren}.png".lower(),
        f"250px-{name}.png".lower(),
        f"250px-{clean_sp}.png".lower(),
        f"250px-{base_no_paren}.png".lower(),
        f"120px-{clean_sp}.png".lower(),
        f"84px-{clean_sp}.png".lower(),
        f"50px-{clean_sp}.png".lower(),
        f"43px-{clean_sp}.png".lower(),
    ]
    for c in candidates:
        if c in EXACT_IMAGE_MAP:
            return f"/images_asset/{quote(EXACT_IMAGE_MAP[c])}"

    k = clean_image_key(base_no_paren)
    if k in BASE_IMAGE_MAP:
        for c in BASE_IMAGE_MAP[k]:
            if "icon" in c.lower():
                return f"/images_asset/{quote(c)}"
        return f"/images_asset/{quote(BASE_IMAGE_MAP[k][0])}"

    return _extract_infobox_image(name, want_icon=True)

def get_page_3d_render(name):
    if not name:
        return None
    build_image_index()
    clean_sp = name.replace("_", " ").strip()
    base_no_paren = re.sub(r"\s*\([^)]*\)", "", clean_sp).strip()

    aliases = {
        "ab": "Omegamon Alter-B",
        "alter-b": "Omegamon Alter-B",
        "zd": "Omegamon Zwart D",
        "zwart d": "Omegamon Zwart D",
        "ox": "Omegamon X",
        "aox": "Alphamon Ouryuken X",
        "alphamon ouryuken x": "Alphamon Ouryuken",
        "alphamon ouryuken (x-antibody system)": "Alphamon Ouryuken",
        "apocalymon (psychic)": "Apocalymon",
        "apocalymon (사념체)": "Apocalymon",
        "armageddemon (conflation)": "Armageddemon",
        "huanglongmon": "Fanglongmon",
        "imperialdramon (paladin mode)(jogress)": "Imperialdramon (Paladin Mode)",
        "moon millenniumon": "MoonMillenniummon"
    }

    target_name = aliases.get(clean_sp.lower(), clean_sp)
    target_base = aliases.get(base_no_paren.lower(), base_no_paren)

    render_candidates = [
        f"250px-{target_name}.png".lower(),
        f"250px-{target_base}.png".lower(),
        f"{target_name}.png".lower(),
        f"{target_base}.png".lower(),
        f"200px-{target_name}.png".lower(),
        f"200px-{target_base}.png".lower(),
        f"300px-{target_name}.png".lower(),
        f"300px-{target_base}.png".lower(),
        f"250px-{clean_sp}.png".lower(),
        f"250px-{base_no_paren}.png".lower(),
        f"{clean_sp}.png".lower(),
        f"{base_no_paren}.png".lower(),
        f"200px-{clean_sp}.png".lower(),
        f"300px-{clean_sp}.png".lower(),
    ]
    for c in render_candidates:
        if c in EXACT_IMAGE_MAP:
            return f"/images_asset/{quote(EXACT_IMAGE_MAP[c])}"

    for target in [target_name, target_base, clean_sp, base_no_paren]:
        k = clean_image_key(target)
        if k in BASE_IMAGE_MAP:
            for c in BASE_IMAGE_MAP[k]:
                cl = c.lower()
                if "icon" not in cl and "banner" not in cl and "card" not in cl and "hatch" not in cl:
                    return f"/images_asset/{quote(c)}"

    for target in [target_name, target_base, clean_sp, base_no_paren]:
        k = clean_image_key(target)
        if k in BASE_IMAGE_MAP:
            for c in BASE_IMAGE_MAP[k]:
                if "250px" in c:
                    return f"/images_asset/{quote(c)}"

    infobox_render = _extract_infobox_image(name, want_icon=False)
    if infobox_render:
        return infobox_render

    return get_page_icon(name)

def get_similar_pages(title):
    words = [w for w in re.split(r'[\s:_-]+', title) if len(w) > 2 and w.lower() not in ("guide", "the", "page", "area")]
    if not words:
        return []
    try:
        conn = sqlite3.connect(DB_FILE)
        cursor = conn.cursor()
        clauses = " OR ".join(["title LIKE ?" for _ in words])
        params = [f"%{w}%" for w in words]
        cursor.execute(f"SELECT title FROM pages WHERE ({clauses}) LIMIT 8;", params)
        rows = [r[0] for r in cursor.fetchall() if not is_excluded_page(r[0]) and r[0].lower() != title.lower()]
        conn.close()
        return rows
    except Exception:
        return []

FULL_PAGES = {}
def load_full_pages():
    global FULL_PAGES
    fp_path = PUBLIC_DATA_DIR / "full_pages.json"
    if fp_path.exists():
        try:
            with open(fp_path, "r", encoding="utf-8") as f:
                FULL_PAGES = json.load(f)
        except Exception:
            pass

load_full_pages()

# Post-OX Digimon indicators & specific names
POST_OX_KEYWORDS = [
    # Variations
    '(awaken)', '(extreme)', '(shin)', 'kizuna', 'bond of', 'merciful mode',
    # Post-OX X-Antibodies (released after Omegamon X)
    'jesmon x', 'gankoomon x', 'craniummon x', 'craniamon x', 'sleipmon x', 'duftmon x',
    'dynasmon x', 'ulforceveedramon x', 'lordknightmon x', 'examon x', 'gallantmon x',
    'dukemon x', 'beelzemon x', 'chaosdramon x', 'leopardmon x', 'mummymon x',
    'paildramon x', 'machinedramon x', 'barbamon x', 'demon x', 'megidramon x',
    'rosemon x', 'grandiskuwagamon x', 'grandracmon x', 'gigaseadramon x', 'dinotigermon x',
    'tigervespamon x', 'cannonbeemon x', 'waspmon x', 'fanbeemon x', 'dracmon x',
    'sangloupmon x', 'matadormon x', 'palmon x', 'togemon x', 'lillymon x', 'guilmon x',
    'growlmon x', 'wargrowlmon x', 'minervamon x', 'lilithmon x', 'grademon x',
    'magnamon x',
    # Specific post-OX Digimon & forms (Omegamon Alter-B and Zwart D are intentionally KEPT)
    'zeedmillenniummon', 'ogudomon', 'ordinemon',
    'meicrackmon- vicious mode', 'meicrackmon', 'negamon', 'rusttyranomon', 'rusttyrannomon',
    'medievaldukemon', 'medievalgallantmon', 'gaioumon', 'gaiomon', 'slashangemon',
    'future mode', 'lotusmon', 'ophanimon falldown mode',
    # Ghost Game
    'gammamon', 'jellymon', 'angoramon', 'betelgammamon', 'bettelgammamon',
    'symbareangoramon', 'tesla jellymon', 'amphimon', 'canoweissmon', 'canweissmon', 'siriusmon',
    'thetismon', 'lamortemon', 'diarbbitmon',
    # Xros Wars / Shoutmon
    'shoutmon x7', 'shoutmon x5', 'shoutmon x4', 'shoutmon x3', 'shoutmon x2', 'shoutmon dx',
    'x7sm', 'omegashoutmon', 'zekegreymon', 'mailbirdramon', 'sparrowmon', 'greymon (2010)',
    'greymon (c)', 'metalgreymon (c)', 'xros up', 'xross up',
    'ballistamon', 'dark knightmon', 'darkknightmon',
    # Packages
    'cross package',
    # Other post-OX
    'mastemon', 'chaosmon', 'rafflesimon', 'aegisdramon', 'shinmon', 'bagramon',
    'darknessbagramon', 'abbadomon', 'done devimon', 'donedevimon', 'bloomlordmon',
    'goddramon', 'quantumon', 'eosmon', 'kuzuhamon - miko mode'
]

EXACT_EXCLUDES = {'aoa', 'zeed', 'exa', 'x7', '傭兵數碼精靈', '%e5%82%ad%e5%85%b5%e6%95%b8%e7%a2%bc%e7%b2%be%e9%9d%88'}

WHITELIST_KEEP = {
    'omegamon x', 'ox',
    'omegamon alter-b', 'alter-b', 'ab',
    'omegamon zwart d', 'zwart d', 'zd',
    'alphamon ouryuken x', 'aox',
    'alphamon ouryuken', 'alphamon',
    'zeedgarurumon',
    # Specific map names and items to keep safe
    'versandi terminal', 'verdandi terminal',
    'uprising flame', 'uprising flame (easy mode)', 'uprising flame (hard mode)', 'uprising flame (instance dungeon)',
    'd-terminal underground summon square',
    'gankoomon', 'kaisergreymon', 'kaiserleomon', 'flamedramon'
}

ARROW_FILENAMES = {
    '8594.png', '8595.png', '8596.png', '7895.png', '8257.png', '%e2%86%b3.png',
    '8594', '8595', '8596', '7895', '8257', 'e2%86%b3'
}

# Substrings that uniquely identify removed maps, areas, dungeons and items beyond Verdandi and Odaiba
BEYOND_ODAIBA_SUBSTRINGS = [
    # Zero Unit
    'zero unit', 'zero-unit', 'zerounit',
    # Digimon Frontier maps, quests & items
    'breeze village', 'gentle breeze', 'terminal of flame', 'flame terminal',
    'wind factory', 'terminal underground', 'forest terminal',
    'digital world (digimon frontier)', 'digimon frontier (quest)',
    # Spiral Mountain / Domains
    'spiral mountain', 'domains of metalseadramon', 'marine dragon domain',
    'domain of puppetmon', 'front yard of marionette mansion', 'forest of marionette',
    'domain of piedmon', 'stage of clown', 'domain of machinedramon', 'dark web',
    'back of the empire dungeon', 'metal empire', 'underground city',
    'destruction and regeneration', 'boundaries of yin and yang', 'ancient ruins of secret',
    'secret ancient ruins', 'hidden nest of waterdragon', 'void space dungeon', 'void space',
    'the void', '무의 공간',
    # Kaiser Maps & items
    'kaiser base', 'kaiser domain dungeon', 'kaiser domain', "kaiser's territory",
    "kaiser's laboratory", 'digimon kaiser (dungeon)', "kaiser's shining spirit box",
    'chasing digimon kaiser', "digimon kaiser's skullgreymon", "digimon kaiser's scream",
    # D-Reaper Area, Shinjuku, Maps & Items
    'd-reaper', 'd reaper', 'dreaper', 'shinjuku', 'd-ark',
    # Nightmare maps
    'the top of a nightmare',
    # Xros Wars & Misc
    'green zone', 'miso village', 'neverland', 'village of smiles',
    'rainbow bridge', "gankoomon's training ground", "gankoomon’s training ground",
    'xros loader', 'fusion loader', 'susa digivice', 'eos digivice', 'eos dvice',
    # Recent post-OX systems
    'digital draw', 'digital fusion', 'd-unit', 'd-unit hacking', 'd-unit fusion', 'digimon breakthrough'
]

MAINTENANCE_CATEGORIES = {
    'pages with reference errors',
    'missing digimon image',
    'pages using duplicate arguments in template calls',
    'pages with broken file links',
    'missing attack image',
    'missing attack type',
    'missing elemental attribute',
}

def is_excluded_page(title):
    if not title:
        return False
    tl = title.lower().strip()
    if tl in WHITELIST_KEEP:
        return False

    tl_no_cat = tl.replace("category:", "", 1).strip() if tl.startswith("category:") else tl
    if tl_no_cat in MAINTENANCE_CATEGORIES:
        return True

    if tl in EXACT_EXCLUDES:
        return True

    # Check for legacy Chinese mercenary page
    if '傭兵' in tl or '%e5%82%ad' in tl:
        return True

    # Exact check for Nightmare map or Nightmare Lv.
    if tl == 'nightmare' or tl.startswith('nightmare lv.'):
        return True

    # Exact check for Digimon Frontier area page
    if tl in ('digimon frontier', 'breeze village', 'gentle breeze village', 'wind factory', 'flame terminal', 'terminal of flame', 'terminal underground', 'digital world (digimon frontier)'):
        return True

    # Exclude all Patch, Update, and Event pages
    if any(k in tl for k in ['patch', 'update', 'event', 'anniversary', 'christmas', 'valentine', 'easter', 'happy new year']):
        return True
    if re.match(r'^(201\d|202\d)\b', tl) or re.match(r'^\d{2}/\d{2}/\d{4}$', tl):
        return True

    for kw in POST_OX_KEYWORDS:
        if kw in tl:
            return True

    for kw in BEYOND_ODAIBA_SUBSTRINGS:
        if kw in tl:
            return True

    return False

def rebrand_text(text):
    if not text:
        return ""
    text = text.replace("Digimon Masters Online Wiki", "Digimon Master Reborn Wiki")
    text = text.replace("Digimon Masters Online", "Digimon Master Reborn")
    text = text.replace("DMO Wiki", "DMR Wiki")
    text = text.replace("DMO", "DMR")
    return text

def safe_filename(name):
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = name.strip()
    if not name:
        name = "untitled"
    return name[:180]

def resolve_local_image_src(src):
    if not src or src.startswith("data:") or src.startswith("/styles/"):
        return src

    src_lower = src.lower()
    if "/skins/dmo/logo.png" in src_lower or src_lower in ("logo.png", "/skins/dmo/logo.png"):
        return "/styles/logo.png"

    build_image_index()

    parsed_path = unquote(urlparse(src).path.split('?')[0])
    filename = Path(parsed_path).name
    if not filename:
        return src

    filename_lower = filename.lower().strip()

    # 1. Exact match / space / underscore
    if filename_lower in EXACT_IMAGE_MAP:
        return f"/images_asset/{quote(EXACT_IMAGE_MAP[filename_lower])}"
    fl_space = filename_lower.replace('_', ' ')
    if fl_space in EXACT_IMAGE_MAP:
        return f"/images_asset/{quote(EXACT_IMAGE_MAP[fl_space])}"

    # Extract target px if requested
    target_px = None
    px_match = re.match(r'^(\d+)px-', filename)
    if px_match:
        try:
            target_px = int(px_match.group(1))
        except Exception:
            pass

    # 2. Base name match from BASE_IMAGE_MAP
    k = clean_image_key(filename)
    if k in BASE_IMAGE_MAP:
        candidates = BASE_IMAGE_MAP[k]
        best = candidates[0]
        if target_px:
            def px_dist(c):
                m = re.match(r'^(\d+)px-', c)
                if m:
                    return abs(int(m.group(1)) - target_px)
                return 9999
            best = min(candidates, key=px_dist)
        else:
            for c in candidates:
                if "250px" in c:
                    best = c
                    break
        return f"/images_asset/{quote(best)}"

    # 3. Check parent directory if this is a thumbnail path e.g. /images/thumb/7/72/MirageGaogamon.png/168px-...
    parent_name = Path(parsed_path).parent.name
    if parent_name and "." in parent_name:
        pk = clean_image_key(parent_name)
        if pk in BASE_IMAGE_MAP:
            candidates = BASE_IMAGE_MAP[pk]
            best = candidates[0]
            if target_px:
                def px_dist(c):
                    m = re.match(r'^(\d+)px-', c)
                    if m:
                        return abs(int(m.group(1)) - target_px)
                    return 9999
                best = min(candidates, key=px_dist)
            else:
                for c in candidates:
                    if "250px" in c:
                        best = c
                        break
            return f"/images_asset/{quote(best)}"

    # 4. Local asset fallback
    return f"/images_asset/{quote(filename)}"

def transform_page_html(title="Main Page"):
    if not title or title.strip() in ("", "Main_Page", "Main Page", "index.php"):
        title = "Main Page"

    clean_title = unquote(title).replace("_", " ").strip()
    tl = clean_title.lower()

    # 1. Known Aliases / Redirects
    if tl in KNOWN_ALIASES:
        clean_title = KNOWN_ALIASES[tl]
        tl = clean_title.lower()

    # 2. Dynamic MediaWiki Category Pages
    if clean_title.startswith("Category:"):
        pages = get_category_pages(clean_title)
        return render_category_page(clean_title, pages)

    # 3. Exclude post-OX and removed areas directly
    if is_excluded_page(clean_title):
        return render_excluded_page(clean_title)

    load_full_pages()
    build_raw_html_map()

    # 4. Find raw HTML file with case-insensitive and safe-filename index
    html_path = None
    if tl in RAW_HTML_MAP:
        html_path = RAW_HTML_MAP[tl]
    else:
        fn = safe_filename(clean_title).lower()
        if fn in RAW_HTML_MAP:
            html_path = RAW_HTML_MAP[fn]

    if not html_path or not html_path.exists():
        if clean_title in FULL_PAGES:
            return render_structured_page(clean_title, FULL_PAGES[clean_title])
        for k, v in FULL_PAGES.items():
            if k.lower() == tl:
                return render_structured_page(k, v)
        return render_missing_page(clean_title)

    try:
        with open(html_path, "r", encoding="utf-8", errors="ignore") as f:
            raw_html = f.read()
    except Exception:
        return render_missing_page(clean_title)

    soup = BeautifulSoup(raw_html, "lxml")

    # Decompose duplicate header logo elements so only single mw-logo-icon remains
    for el in list(soup.find_all(class_=["mw-logo-container", "mw-logo-wordmark", "mw-logo-tagline"])):
        el.decompose()

    # 1. Stylesheets: replace MediaWiki load.php with local vector stylesheets
    for link in list(soup.find_all("link", rel="stylesheet")):
        link.decompose()

    head = soup.find("head")
    if head:
        # Ensure favicon uses new transparent DMR logo
        for fav in list(head.find_all("link", rel=lambda r: r and "icon" in str(r).lower())):
            fav["href"] = "/styles/logo.png?v=3"
        head.append(soup.new_tag("link", rel="stylesheet", href="/styles/vector_1.css"))
        head.append(soup.new_tag("link", rel="stylesheet", href="/styles/vector_2.css"))
        head.append(soup.new_tag("link", rel="stylesheet", href="/styles/vector_3.css"))
        
        # Inject modern Cyber-Blue Digimon Master Reborn UI & tableheader fixes
        style_override = soup.new_tag("style")
        style_override.string = """
        /* Global Modern DMR UI Base */
        body {
          background: #eef3f9 !important;
          color: #1e293b !important;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif !important;
        }

        /* Sleek Dark Cyber-Navy Header Bar */
        .vector-header-container {
          background: linear-gradient(90deg, #061024 0%, #0d2248 50%, #061024 100%) !important;
          border-bottom: 2px solid #2563eb !important;
          box-shadow: 0 4px 18px rgba(6, 16, 36, 0.25) !important;
          max-width: 100% !important;
          width: 100% !important;
          margin: 0 !important;
          padding: 0 !important;
        }
        .mw-header {
          max-width: 1360px !important;
          margin: 0 auto !important;
          padding: 8px 1.5rem !important;
          min-height: 66px !important;
          background: transparent !important;
          color: #ffffff !important;
          overflow: visible !important;
        }

        /* Logo styling (transparent PNG cutout) */
        .mw-logo {
          display: flex !important;
          align-items: center !important;
          text-decoration: none !important;
          height: 100% !important;
          gap: 10px !important;
        }
        .mw-logo img.mw-logo-icon {
          width: auto !important;
          height: 50px !important;
          max-width: 170px !important;
          object-fit: contain !important;
          position: static !important;
          top: auto !important;
          display: block !important;
          filter: drop-shadow(0 2px 6px rgba(56, 189, 248, 0.35)) !important;
        }
        .mw-logo-wordmark, .mw-logo-tagline, .mw-logo-container {
          display: none !important;
        }

        /* Header Buttons, Menu Icon & Search Input on Dark Navy Bar */
        .vector-header .cdx-button--weight-quiet,
        .vector-header .vector-dropdown-label {
          color: #e2e8f0 !important;
        }
        .vector-header .cdx-button--weight-quiet:hover,
        .vector-header .vector-dropdown-label:hover {
          background-color: rgba(255, 255, 255, 0.12) !important;
        }
        .vector-header .vector-dropdown-content,
        .vector-header .vector-dropdown-content a {
          color: #1e293b !important;
        }
        .vector-header .vector-dropdown-content {
          background: #ffffff !important;
          border-radius: 8px !important;
          border: 1px solid #cbd5e1 !important;
          box-shadow: 0 10px 28px rgba(15, 23, 42, 0.18) !important;
        }
        #searchInput, .vector-search-box .cdx-text-input__input {
          background: rgba(255, 255, 255, 0.96) !important;
          color: #0f172a !important;
          border: 1px solid #3b82f6 !important;
          border-radius: 6px 0 0 6px !important;
        }
        #searchform .cdx-search-input__end-button {
          background: #2563eb !important;
          color: #ffffff !important;
          border: 1px solid #2563eb !important;
          border-radius: 0 6px 6px 0 !important;
          font-weight: 600 !important;
        }
        #searchform .cdx-search-input__end-button:hover {
          background: #1d4ed8 !important;
        }

        /* Hide logged-out MediaWiki clutter (Login/Create Account/Edit/View Source) */
        .vector-user-links,
        #p-personal,
        #vector-page-tools-dropdown,
        #p-views,
        .vector-page-toolbar,
        #siteSub {
          display: none !important;
        }

        /* Vector 2022 Hamburger Menu Toggle */
        .vector-main-menu-dropdown:hover .vector-dropdown-content,
        #vector-main-menu-dropdown-checkbox:checked ~ .vector-dropdown-content,
        .vector-dropdown:hover .vector-dropdown-content,
        .vector-dropdown-checkbox:checked ~ .vector-dropdown-content {
          opacity: 1 !important;
          visibility: visible !important;
          display: block !important;
        }

        /* Clean Main Card Container */
        .mw-page-container {
          background: transparent !important;
          max-width: 1360px !important;
          margin: 18px auto 32px auto !important;
          padding: 0 1.25rem !important;
        }
        .mw-page-container-inner {
          background: #ffffff !important;
          border-radius: 12px !important;
          border: 1px solid #dbe4f0 !important;
          box-shadow: 0 6px 24px rgba(15, 23, 42, 0.06) !important;
          padding: 1.5rem 2rem !important;
        }
        #firstHeading, .mw-first-heading {
          color: #0f172a !important;
          font-weight: 700 !important;
          border-bottom: 2px solid #2563eb !important;
          padding-bottom: 8px !important;
          margin-bottom: 16px !important;
        }

        /* Main Page Hero Banner */
        .dmr-hero-banner {
          position: relative;
          width: 100%;
          border-radius: 12px;
          overflow: hidden;
          margin: 0 0 1.5rem 0;
          border: 1px solid rgba(59, 130, 246, 0.35);
          box-shadow: 0 10px 28px rgba(6, 16, 36, 0.22);
          background: #040b17;
        }
        .dmr-hero-banner img {
          width: 100%;
          height: 250px;
          object-fit: cover;
          object-position: center;
          display: block;
        }
        .dmr-hero-caption {
          background: linear-gradient(90deg, rgba(6, 16, 36, 0.94) 0%, rgba(15, 38, 82, 0.92) 100%);
          padding: 10px 18px;
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 8px;
          border-top: 1px solid rgba(96, 165, 250, 0.3);
        }
        .dmr-hero-badge {
          background: #2563eb;
          color: #ffffff;
          font-size: 0.78rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          padding: 3px 10px;
          border-radius: 999px;
        }
        .dmr-hero-desc {
          color: #cbd5e1;
          font-size: 0.88rem;
          font-weight: 500;
        }

        /* Fix chunky black text-outline on .tableheader & match cyber-blue theme */
        .tableheader,
        th.tableheader,
        td.tableheader,
        table.wikitable > tr > th.tableheader,
        table.wikitable > * > tr > th.tableheader,
        table.wikitable > tr > td.tableheader,
        table.wikitable > * > tr > td.tableheader {
          background: linear-gradient(135deg, #0b1a36 0%, #153162 100%) !important;
          background-image: linear-gradient(135deg, #0b1a36 0%, #153162 100%) !important;
          color: #ffffff !important;
          text-shadow: 0 1px 2px rgba(0, 0, 0, 0.45) !important;
          -webkit-text-stroke: 0 !important;
          font-weight: 600 !important;
          letter-spacing: 0.015em !important;
          border: 1px solid #1e4280 !important;
          padding: 7px 12px !important;
        }
        .tableheader a,
        .tableheader a:visited,
        th.tableheader a {
          color: #7cc4ff !important;
        }

        /* Clean right-floated Infobox */
        .infobox, table.infobox, #scraper-infobox {
          float: right !important;
          clear: right !important;
          margin: 0 0 1.5em 1.75em !important;
          width: 320px !important;
          max-width: 320px !important;
          background: #f8fafc !important;
          border-radius: 8px !important;
          overflow: hidden !important;
          box-shadow: 0 2px 10px rgba(15, 23, 42, 0.06) !important;
        }

        /* Prevent evolution tables & headings from clearing floats and jumping underneath */
        h1, h2, h3, h4, h5, h6, table, .wikitable {
          clear: none !important;
        }

        /* Wikitable clean styling */
        table.wikitable {
          background-color: #ffffff !important;
          color: #1e293b !important;
          border: 1px solid #cbd5e1 !important;
          border-collapse: collapse !important;
        }
        table.wikitable > tr > th, table.wikitable > tr > td,
        table.wikitable > * > tr > th, table.wikitable > * > tr > td {
          border: 1px solid #cbd5e1 !important;
          padding: 0.4em 0.65em !important;
        }
        table.wikitable > tr > th:not(.tableheader),
        table.wikitable > * > tr > th:not(.tableheader) {
          background-color: #e8eff8 !important;
          color: #0f172a !important;
          font-weight: 600 !important;
          text-align: center !important;
        }

        /* Table of Contents & Category Box */
        #toc, .toc {
          background: #f8fafc !important;
          border: 1px solid #cbd5e1 !important;
          border-radius: 8px !important;
          padding: 10px 16px !important;
        }
        #catlinks {
          background: #f8fafc !important;
          border: 1px solid #cbd5e1 !important;
          border-radius: 8px !important;
          padding: 10px 14px !important;
          margin-top: 24px !important;
        }

        /* Align inline icons in tables */
        .mw-file-element {
          vertical-align: middle !important;
          display: inline-block !important;
        }

        /* Vector icons mask-size fix */
        .vector-icon {
          background-color: currentColor !important;
          display: inline-block !important;
          vertical-align: middle !important;
        }

        /* Allow search dropdown to pop out of MediaWiki search input wrappers */
        .cdx-text-input,
        .cdx-text-input__input,
        .cdx-search-input,
        .cdx-search-input__input-wrapper,
        .vector-search-box-inner,
        .search-box,
        .mw-header {
          overflow: visible !important;
        }

        /* DMR Live Autocomplete Dropdown */
        .dmr-search-wrapper {
          position: relative !important;
          display: block !important;
          width: 100% !important;
        }
        .dmr-autocomplete-dropdown {
          position: absolute !important;
          top: 100% !important;
          left: 0 !important;
          right: auto !important;
          min-width: 320px !important;
          width: max-content !important;
          max-width: 480px !important;
          background: #ffffff !important;
          border: 1px solid #cbd5e1 !important;
          border-radius: 8px !important;
          box-shadow: 0 10px 28px rgba(15, 23, 42, 0.18) !important;
          z-index: 9999999 !important;
          margin-top: 4px !important;
          max-height: 420px !important;
          overflow-y: auto !important;
          text-align: left !important;
        }
        .dmr-suggestion-item {
          display: flex !important;
          align-items: center !important;
          gap: 10px !important;
          padding: 8px 12px !important;
          text-decoration: none !important;
          color: #202122 !important;
          border-bottom: 1px solid #f0f0f0 !important;
          transition: background 0.1s !important;
        }
        .dmr-suggestion-item:hover, .dmr-suggestion-item.active {
          background-color: #eaf3ff !important;
        }
        .dmr-suggestion-item mark {
          background-color: #ffe066 !important;
          color: inherit !important;
          font-weight: bold !important;
          padding: 0 1px !important;
        }
        /* Ad & Discover More purge */
        #siteNotice,
        .vector-2022-ad,
        .vector-sitenotice-container,
        ins.adsbygoogle,
        .google-auto-placed,
        .google-aiuf,
        .goog-rtopics,
        .goog-rentries,
        [id^="aswift_"],
        iframe[src*="google"],
        iframe[name*="google"] {
          display: none !important;
          visibility: hidden !important;
          height: 0 !important;
          width: 0 !important;
          margin: 0 !important;
          padding: 0 !important;
          overflow: hidden !important;
        }
        """
        head.append(style_override)

    # Ensure header logo always points directly to our transparent DMR logo
    for img in list(soup.find_all("img", class_="mw-logo-icon")):
        img["src"] = "/styles/logo.png?v=3"
        img["alt"] = "Digimon Master Reborn Wiki"

    # 2. Decompose external ads, beacons, tracking scripts, Discover more, google-anno
    for s in list(soup.find_all("script")):
        src = s.get("src", "")
        if any(k in src for k in ["pagead", "googletagmanager", "fundingchoices", "cloudflare", "load.php"]):
            s.decompose()

    for ad in list(soup.find_all(lambda el: el.name in ['ins', 'div', 'iframe'] and (
        any(k in str(el.get('class', [])) for k in ['vector-2022-ad', 'adsbygoogle', 'google-auto-placed', 'google-aiuf', 'goog-rtopics', 'goog-rentries']) or
        any(k in str(el.get('id', '')) for k in ['vector-2022-leaderboard-ad', 'siteNotice']) or
        (el.name == 'iframe' and any(k in el.get('src', '') for k in ['google', 'recaptcha', 'sodar', 'doubleclick']))
    ))):
        ad.decompose()

    # Decompose injected Google AdSense chip divs (google-anno-sc/google-anno-skip), unwrap inline text spans
    for ganno in list(soup.find_all(class_=lambda c: c and "google-anno" in str(c))):
        if getattr(ganno, "attrs", None) is None:
            continue
        cls = " ".join(ganno.get("class") or [])
        if ganno.name == "div" or "google-anno-sc" in cls or "google-anno-skip" in cls:
            ganno.decompose()
        else:
            ganno.unwrap()

    for el in list(soup.find_all(string=lambda t: t and 'Discover more' in t)):
        p = el.parent
        top = p.find_parent(lambda a: any(k in str(a.get('class', [])) for k in ['goog-rtopics', 'google-aiuf', 'vector-2022-ad', 'adsbygoogle', 'siteNotice']))
        if top:
            top.decompose()
        elif p:
            p.decompose()

    # 3. Rebrand Title Tag
    if soup.title and soup.title.string:
        soup.title.string = rebrand_text(soup.title.string)

    # 4. Rebrand text in body and cap any level mentions > 120 (130-180 -> 120)
    lvl_cap_re = re.compile(r'\b(Lv\.?\s*|Level\s+)(1[3-9]\d)\b', re.IGNORECASE)
    for element in soup.find_all(string=True):
        if element.parent and element.parent.name not in ["script", "style"]:
            orig = str(element)
            updated = rebrand_text(orig) if ("Digimon Masters Online" in orig or "DMO Wiki" in orig) else orig
            if lvl_cap_re.search(updated):
                updated = lvl_cap_re.sub(r'\g<1>120', updated)
            if updated != orig:
                element.replace_with(updated)

    # Cap Experience Table rows at Level 120
    if clean_title == "Experience Table":
        for tr in list(soup.find_all("tr")):
            if getattr(tr, "attrs", None) is None or tr.find("table"):
                continue
            first_cell = tr.find(["td", "th"])
            if first_cell:
                txt = first_cell.get_text(strip=True)
                if txt.isdigit() and int(txt) > 120:
                    tr.decompose()

    # 5. Remove "Hatching" section
    for h in list(soup.find_all(["h2", "h3"])):
        h_text = h.get_text(strip=True).lower()
        if "hatching" in h_text:
            curr = h.find_next_sibling()
            while curr and curr.name not in ["h1", "h2"]:
                nxt = curr.find_next_sibling()
                curr.decompose()
                curr = nxt
            h.decompose()

    # 6. Remove "Known drops" section
    for h in list(soup.find_all(["h2", "h3"])):
        h_text = h.get_text(strip=True).lower()
        if "known drops" in h_text or "known_drops" in h_text:
            curr = h.find_next_sibling()
            while curr and curr.name not in ["h1", "h2"]:
                nxt = curr.find_next_sibling()
                curr.decompose()
                curr = nxt
            h.decompose()

    # Inject Hero Banner at the top of Main Page
    if clean_title == "Main Page":
        parser_out = soup.find(class_="mw-parser-output")
        if parser_out and not parser_out.find(class_="dmr-hero-banner"):
            banner_div = soup.new_tag("div", **{"class": "dmr-hero-banner"})
            banner_img = soup.new_tag("img", src="/styles/banner.jpg?v=2", alt="Digimon Master Reborn Wiki")
            caption_div = soup.new_tag("div", **{"class": "dmr-hero-caption"})
            badge_span = soup.new_tag("span", **{"class": "dmr-hero-badge"})
            badge_span.string = "Digimon Master Reborn Database"
            desc_span = soup.new_tag("span", **{"class": "dmr-hero-desc"})
            desc_span.string = "Digivolutions, Stats, Quests, Seals, Equipment & Maps (Verdandi & Odaiba)"
            caption_div.append(badge_span)
            caption_div.append(desc_span)
            banner_div.append(banner_img)
            banner_div.append(caption_div)
            parser_out.insert(0, banner_div)

    # Rebrand & update "New Digimon" section on Main Page to show DMR pinnacle Digimon (SSS+)
    for ndh in list(soup.find_all(lambda el: el.name in ["div", "h2", "h3"] and "tableheader" in el.get("class", []) and "new digimon" in el.get_text().lower())):
        ndh.string = "Pinnacle Digimon (SSS+)"
        tbl = ndh.find_next("table")
        if tbl:
            tbl.clear()
            tbody = soup.new_tag("tbody")
            pinnacle_digimon = [
                ("Omegamon X", "/wiki/Omegamon_X", get_page_icon("Omegamon X")),
                ("Omegamon Alter-B", "/wiki/Omegamon_Alter-B", get_page_icon("Omegamon Alter-B")),
                ("Omegamon Zwart D", "/wiki/Omegamon_Zwart_D", get_page_icon("Omegamon Zwart D")),
                ("Alphamon Ouryuken X", "/wiki/Alphamon_Ouryuken_X", get_page_icon("Alphamon Ouryuken X")),
            ]
            for name, link, icon in pinnacle_digimon:
                tr = soup.new_tag("tr")
                td = soup.new_tag("td")
                if icon:
                    img = soup.new_tag("img", src=icon, width="44", height="44", style="vertical-align: middle; margin-right: 8px; border-radius: 4px;")
                    a_img = soup.new_tag("a", href=link)
                    a_img.append(img)
                    td.append(a_img)
                a_txt = soup.new_tag("a", href=link, style="font-weight: 600;")
                a_txt.string = name
                td.append(a_txt)
                tr.append(td)
                tbody.append(tr)
            tbl.append(tbody)

    # Clean Updates section on Main Page to show only Verdandi & Odaiba
    if clean_title == "Main Page":
        updates_header = soup.find(lambda el: el.name in ["div", "h2", "h3"] and "tableheader" in el.get("class", []) and "updates" in el.get_text().lower())
        if updates_header:
            updates_header.string = "New Expansions (Verdandi & Odaiba)"
            td_parent = updates_header.find_parent("td")
            if td_parent:
                ul_elem = td_parent.find("ul")
                if ul_elem:
                    ul_elem.clear()
                    allowed_expansions = [
                        ("Versandi Terminal", "/wiki/Versandi_Terminal"),
                        ("Camp Site", "/wiki/Camp_Site"),
                        ("Valley of Light", "/wiki/Valley_of_Light"),
                        ("Shibuya", "/wiki/Shibuya"),
                        ("Tokyo Tower", "/wiki/Tokyo_Tower"),
                        ("Tokyo Tower Observatory", "/wiki/Tokyo_Tower_Observatory"),
                        ("Minato City", "/wiki/Minato_City"),
                        ("Odaiba", "/wiki/Odaiba"),
                        ("Fuji TV Rooftop", "/wiki/Fuji_TV_Rooftop"),
                        ("Big Sight", "/wiki/Big_Sight"),
                        ("Venomous Vortex", "/wiki/Venomous_Vortex"),
                        ("Royal Base", "/wiki/Royal_Base"),
                    ]
                    for m_name, m_url in allowed_expansions:
                        li_tag = soup.new_tag("li")
                        a_tag = soup.new_tag("a", href=m_url)
                        a_tag.string = m_name
                        li_tag.append(a_tag)
                        ul_elem.append(li_tag)

    # Clean Maps page (remove Shinjuku, D-Reaper, Spiral Mountain, Xros Wars, Digital World)
    if clean_title in ["Maps", "World Map", "Map"]:
        sections_to_purge = ["shinjuku", "d-reaper", "spiral mountain", "xros wars area", "digital world"]
        for h in list(soup.find_all(["h2", "h3"])):
            h_text = h.get_text().strip().lower()
            if any(s == h_text or f" {s} " in f" {h_text} " for s in sections_to_purge):
                curr = h.next_sibling
                while curr and getattr(curr, "name", None) not in ["h2", "h3"]:
                    nxt = curr.next_sibling
                    if hasattr(curr, "decompose"):
                        curr.decompose()
                    curr = nxt
                h.decompose()

    # Clean Level Up Guide & Old Leveling for Max Level 120 (Verdandi & Odaiba)
    if clean_title in ["Level Up Guide", "LevelUpGuide", "Old Leveling"]:
        for el in list(soup.find_all(["p", "li"])):
            if getattr(el, "attrs", None) is None:
                continue
            t = el.get_text(" ", strip=True).lower()
            if any(k in t for k in [
                "very important for d-unit", "spiral mountain and d-reaper",
                "130+ digimon", "d-ark vice", "key ring"
            ]):
                el.decompose()

        for text_node in list(soup.find_all(string=True)):
            if text_node.parent and text_node.parent.name not in ["script", "style"]:
                s = str(text_node)
                orig_s = s
                s = s.replace("Maps are only necessary from 150 onwards; before that, they have become quite unnecessary without a quest.", "Leveling maps in Digimon Master Reborn progress up to Level 120 (Verdandi Terminal & Odaiba).")
                s = s.replace("max 130", "max 120").replace("Tamer 140", "Tamer Lv. 120").replace("to 150", "to 120")
                s = s.replace("level 140", "level 120").replace("101-150", "101-120").replace("81-140", "81-120").replace("81-121(130/135/140)", "81-120")
                if s != orig_s:
                    text_node.replace_with(s)

        for tr in list(soup.find_all("tr")):
            if getattr(tr, "attrs", None) is None or tr.find("table"):
                continue
            tr_txt = tr.get_text(" ", strip=True).lower()
            if any(k in tr_txt for k in [
                "91-103", "103-140", "140-150", "150-170", "150-180", "tamer 160",
                "121-150", "150+", "130-150", "110-170", "level 120 - 130", "level 130 - 140",
                "west_shinjuku", "east_shinjuku", "west shinjuku", "east shinjuku",
                "kaiser's_territory", "kaiser's territory", "kaiser domain dungeon",
                "back_of_the_empire", "back of the empire", "stage_of_clown", "stage of clown",
                "void space", "spiral mountain", "rainbow bridge", "the top of a nightmare", "underground city"
            ]):
                tr.decompose()

        # Append clean 91-120 Odaiba/Verdandi row on Level Up Guide Map table if missing
        map_span = soup.find("span", id="Map")
        if map_span and map_span.parent:
            map_tbl = map_span.parent.find_next("table")
            if map_tbl:
                tbody = map_tbl.find("tbody") or map_tbl
                if "91-120" not in map_tbl.get_text():
                    new_tr = soup.new_tag("tr")
                    td1 = soup.new_tag("td"); td1.string = "91-120"
                    td2 = soup.new_tag("td"); td2.string = "Area Quests & Wild Digimon"
                    td3 = soup.new_tag("td")
                    a1 = soup.new_tag("a", href="/wiki/Odaiba"); a1.string = "Odaiba"
                    a2 = soup.new_tag("a", href="/wiki/Big_Sight"); a2.string = "Big Sight"
                    a3 = soup.new_tag("a", href="/wiki/Versandi_Terminal"); a3.string = "Versandi Terminal"
                    td3.append(a1); td3.append(", "); td3.append(a2); td3.append(" / "); td3.append(a3)
                    new_tr.append(td1); new_tr.append(td2); new_tr.append(td3)
                    tbody.append(new_tr)

    # 7. Purge Spiral Key Ring, Zero Unit, Kaiser Goggles, Ghost Key, D-Ark, New Dungeon Digivices, Cite errors/refs, and Post-OX sections
    # 7.0 Purge Cite errors and reference lists/footnotes
    for el in list(soup.find_all(class_=lambda c: c and ("mw-ext-cite-error" in c or "mw-references-wrap" in c))):
        if getattr(el, "attrs", None) is not None:
            el.decompose()
    for el in list(soup.find_all("ol", class_="references")):
        if getattr(el, "attrs", None) is not None:
            el.decompose()
    for el in list(soup.find_all("sup", class_="reference")):
        if getattr(el, "attrs", None) is not None:
            el.decompose()

    # A. Purge TOC links
    for a in list(soup.find_all("a")):
        if getattr(a, "attrs", None) is None or "href" not in a.attrs:
            continue
        href = str(a.get("href", "")).lower()
        text = a.get_text().lower()
        if "no_set-effect" not in href and "no set-effect" not in text and any(k in href or k in text for k in [
            "spiral_key", "spiral key", "ghost_key", "ghost key",
            "kaiser´s_goggles", "kaiser's_goggles", "zero_unit", "zero unit", "neverland",
            "digital_draw", "digital draw", "digital_fusion", "digital fusion",
            "d-unit", "d_unit", "breakthrough", "傭兵",
            "d-ark", "d_ark", "new_dungeon", "susa_digivice", "eos_digivice", "key_rings", "key rings",
            "set_clothing", "set clothing", "set-effect´s", "set-effect's", "armor_parts", "armor parts",
            "perma_costume", "perma costume", "perma_id_cards", "perma id cards", "magnetic_id_card", "magnetic id card"
        ]):
            parent_li = a.find_parent("li")
            if parent_li:
                parent_li.decompose()
            else:
                a.decompose()

    # B. Decompose collapsible sections for removed series (Spiral Mountain, D-Reaper, Kaiser, Frontier)
    removed_series_keywords = [
        "spiral mountain series", "spiral mountain",
        "d-reaper series", "d-reaper", "d reaper",
        "kaiser domain series", "kaiser domain",
        "digimon frontier series", "digimon frontier", "frontier series"
    ]
    for col in list(soup.find_all(class_=lambda c: c and "mw-collapsible" in c)):
        if getattr(col, "attrs", None) is None:
            continue
        col_text = col.get_text().strip().lower()
        if any(s in col_text for s in removed_series_keywords):
            prev = col.find_previous_sibling(["div", "p", "h3", "h4"])
            if prev and any(s in prev.get_text().strip().lower() for s in removed_series_keywords):
                prev.decompose()
            col.decompose()

    # C. Purge Section Headings (h1, h2, h3, h4, h5, span.mw-headline) respecting heading hierarchy
    bad_headings = [
        "spiral key", "spiral key ring", "ghost key", "ghost keyring", "key rings",
        "kaiser´s goggles", "kaiser's goggles", "digimon kaiser´s goggles",
        "zero unit", "zero-unit", "zerounit",
        "spiral mountain series", "spiral mountain",
        "d-reaper series", "d-reaper", "d reaper",
        "kaiser domain series", "kaiser domain",
        "digimon frontier series", "digimon frontier", "frontier series",
        "digital draw", "digital fusion", "d-unit", "d-unit hacking", "d-unit fusion", "digimon breakthrough",
        "d-ark limited edition auras", "d-ark",
        "new dungeon´s digivice", "new dungeon's digivice", "new dungeon’s digivice",
        "susa digivice", "eos digivice",
        "set clothing", "set-effect´s", "set-effect's", "armor parts",
        "perma costume", "perma id cards", "perma id card", "magnetic id card"
    ]
    h_levels = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5}
    for h in list(soup.find_all(["h1", "h2", "h3", "h4", "h5", "span"])):
        if getattr(h, "attrs", None) is None:
            continue
        if h.name == "span" and "mw-headline" not in (h.get("class") or []):
            continue
        h_text = h.get_text().strip().lower()
        if "no set-effect" in h_text:
            continue
        if len(h_text) < 100 and any(k in h_text for k in bad_headings):
            parent_h = h.find_parent(["h1", "h2", "h3", "h4", "h5"]) or h
            if getattr(parent_h, "attrs", None) is None:
                continue
            target_lvl = h_levels.get(parent_h.name, 6)
            curr = parent_h.next_sibling
            while curr:
                if hasattr(curr, "name") and curr.name in h_levels and h_levels[curr.name] <= target_lvl:
                    break
                nxt = curr.next_sibling
                if hasattr(curr, "decompose"):
                    curr.decompose()
                curr = nxt
            parent_h.decompose()

    # D0. Decompose standalone Zero Unit stat tables completely so no headless stat rows remain
    for t in list(soup.find_all("table")):
        if getattr(t, "attrs", None) is None:
            continue
        first_tr = t.find("tr")
        if first_tr:
            first_txt = first_tr.get_text().strip().lower()
            if len(t.get_text().strip()) < 600 and any(z in first_txt for z in ["zero unit", "zero-unit", "zerounit"]):
                t.decompose()

    # D. Purge table rows
    bad_row_keywords = [
        "spiral key", "spiral key ring", "ghost key", "ghost keyring",
        "zero unit", "zero-unit", "zerounit",
        "kaiser´s goggles", "kaiser's goggles", "digimon kaiser´s goggles",
        "materials collectible from spiral mountain", "materials collectible from forest of the beginning",
        "materials collectible from forest of marionette", "materials collectible from metal empire",
        "neverland", "gentle breeze village", "breeze village",
        "digital draw", "digital fusion", "d-unit", "d-unit hacking", "d-unit fusion", "digimon breakthrough",
        "d-ark", "susa digivice", "eos digivice", "eos dvice", "ring of light weekly", "xros,fusion",
        "yolei,t.k", "yolei-heart", "t.k-light", "davis-power", "*:spirit",
        "spirit helmet", "spirit accessory", "spirit top", "spirit bottom", "spirit gloves", "spirit shoes",
        "perma costume", "magnetic id card"
    ]
    for tr in list(soup.find_all("tr")):
        if getattr(tr, "attrs", None) is None:
            continue
        # Never decompose layout container rows that hold child tables or columns
        if tr.find("table"):
            continue
        tr_text = tr.get_text().strip().lower()
        if len(tr_text) < 2500:
            if any(k in tr_text for k in bad_row_keywords):
                tr.decompose()
            elif any(kw in tr_text for kw in POST_OX_KEYWORDS):
                # Check if the row contains ANY kept Digimon (ignore helper links like X-Antibody System or File:)
                helper_links = {"x-antibody system", "x-antibody factor", "jogress", "burst mode", "armor digivolution", "variant"}
                links = tr.find_all("a", href=True)
                has_kept_digimon = False
                if links:
                    for l in links:
                        lhref = unquote(str(l.get("href", ""))).lower()
                        ltitle = (l.get("title") or l.get_text() or "").strip().lower()
                        if (
                            not ltitle
                            or ltitle in helper_links
                            or ltitle.startswith(("file:", "category:", "x-antibody factor", "x-antibody system", "link={{{x-antibody"))
                            or "x-antibody factor" in ltitle
                            or "/file:" in lhref
                            or "/x-antibody_factor" in lhref
                            or "/x-antibody factor" in lhref
                        ):
                            continue
                        if ltitle in WHITELIST_KEEP or not is_excluded_page(ltitle):
                            has_kept_digimon = True
                            break
                if not has_kept_digimon and 'omegamon x' not in tr_text and 'zeedgarurumon' not in tr_text:
                    # Also remove an immediately preceding pure-arrow row (e.g. ↓ pointing to excluded X-Antibody)
                    prev_tr = tr.find_previous_sibling("tr")
                    if prev_tr and not prev_tr.find("a"):
                        pimgs = prev_tr.find_all("img")
                        if pimgs and all(any(arr in (img.get("src") or "").lower() for arr in ARROW_FILENAMES) for img in pimgs) and not prev_tr.get_text(strip=True):
                            prev_tr.decompose()
                    tr.decompose()

    # 8. Resolve all Image src attributes and strip srcset
    for img in soup.find_all("img"):
        if img.has_attr("srcset"):
            del img["srcset"]
        if img.has_attr("data-srcset"):
            del img["data-srcset"]
        src = img.get("src")
        if src:
            new_src = resolve_local_image_src(src)
            img["src"] = new_src

    # 9. Rewrite links and safely prune excluded links
    bad_link_terms = [
        "digital draw", "digital fusion", "d-unit", "d-unit hacking", "d-unit fusion", "digimon breakthrough",
        "傭兵數碼精靈", "%e5%82%ad%e5%85%b5%e6%95%b8%e7%a2%bc%e7%b2%be%e9%9d%88",
        "gentle breeze village", "flame terminal", "wind factory", "terminal underground",
        "spiral mountain", "kaiser's territory", "shinjuku (d-reaper)", "rainbow bridge",
        "gankoomon’s training ground", "gankoomon's training ground", "abbadomon core", "negamon",
        "d-ark", "xros loader", "fusion loader"
    ]
    for a in list(soup.find_all("a", href=True)):
        if getattr(a, "attrs", None) is None:
            continue
        href = a.get("href", "")
        if not href:
            continue

        target_title = None
        if href.startswith("/wiki/"):
            target_title = unquote(href.replace("/wiki/", "", 1).split("#")[0].split("?")[0]).replace("_", " ")
        elif href.startswith("/index.php"):
            parsed = parse_qs(urlparse(href).query)
            if "title" in parsed:
                target_title = unquote(parsed["title"][0]).replace("_", " ")
            elif href.startswith("/index.php/"):
                target_title = unquote(href.replace("/index.php/", "", 1).split("#")[0].split("?")[0]).replace("_", " ")
        elif href.startswith("/") and not href.startswith(("/images", "/styles", "/public", "/skins", "/resources")):
            target_title = unquote(href.lstrip("/").split("#")[0].split("?")[0]).replace("_", " ")

        a_text = a.get_text().strip().lower()
        tl = (target_title or "").lower().strip()

        is_bad = False
        if any(b in a_text or b in tl or b in href.lower() for b in bad_link_terms):
            is_bad = True
        elif target_title and is_excluded_page(target_title):
            is_bad = True

        if is_bad:
            parent_li = a.find_parent("li")
            if parent_li:
                parent_li.decompose()
            else:
                parent_td = a.find_parent("td")
                if parent_td:
                    wrapper = a.find_parent(lambda el: el.name in ["span", "figure"] and el.find_parent("td") == parent_td)
                    if not wrapper:
                        wrapper = a
                    prev_s = wrapper.find_previous_sibling()
                    if prev_s and any(arr in str(prev_s).lower() for arr in ARROW_FILENAMES):
                        prev_s.decompose()
                    else:
                        next_s = wrapper.find_next_sibling()
                        if next_s and any(arr in str(next_s).lower() for arr in ARROW_FILENAMES):
                            next_s.decompose()
                    wrapper.decompose()
                else:
                    parent_fig = a.find_parent(["figure", "span"])
                    if parent_fig and ("mw-default-size" in parent_fig.get("class", []) or "mw-halign-center" in parent_fig.get("class", [])):
                        parent_fig.decompose()
                    else:
                        a.decompose()
        else:
            canonical = KNOWN_ALIASES.get(target_title.lower(), target_title) if target_title else ""
            if canonical:
                a["href"] = f"/wiki/{quote(canonical)}"
            if a.has_attr("class") and "new" in a["class"]:
                classes = [c for c in a["class"] if c != "new"]
                if classes:
                    a["class"] = classes
                else:
                    del a["class"]

    # 9.5 Clean up orphan arrows, orphan X-Antibody captions, and empty cells in evolution tables
    helper_titles = {"x-antibody system", "x-antibody factor", "jogress", "burst mode", "armor digivolution", "variant"}
    for table in soup.find_all("table"):
        for tr in list(table.find_all("tr")):
            if getattr(tr, "attrs", None) is None or tr.find("table"):
                continue
            tr_txt = tr.get_text(" ", strip=True).lower()
            if "x-antibody factor" in tr_txt:
                real_links = []
                for a in tr.find_all("a", href=True):
                    lhref = unquote(str(a.get("href", ""))).lower()
                    ltitle = (a.get("title") or a.get_text() or "").strip().lower()
                    if (
                        not ltitle
                        or ltitle in helper_titles
                        or ltitle.startswith(("file:", "category:", "x-antibody factor", "x-antibody system", "link={{{x-antibody"))
                        or "x-antibody factor" in ltitle
                        or "/file:" in lhref
                        or "/x-antibody_factor" in lhref
                        or "/x-antibody factor" in lhref
                    ):
                        continue
                    real_links.append(a)
                if not real_links:
                    prev_tr = tr.find_previous_sibling("tr")
                    if prev_tr and not prev_tr.find("a") and not prev_tr.get_text(strip=True):
                        pimgs = prev_tr.find_all("img")
                        if pimgs and all(any(arr in (img.get("src") or "").lower() for arr in ARROW_FILENAMES) for img in pimgs):
                            prev_tr.decompose()
                    tr.decompose()
                    continue

            tds = tr.find_all("td")
            for i in range(1, len(tds)):
                if not tds[i].get_text().strip() and not tds[i].find("img"):
                    prev_td = tds[i-1]
                    prev_imgs = prev_td.find_all("img")
                    if prev_imgs and not prev_td.find("a") and all(any(arr in (img.get("src") or "").lower() for arr in ARROW_FILENAMES) for img in prev_imgs):
                        prev_td.clear()

    # 9.6 Decompose completely empty tables left over from section/row pruning
    for table in list(soup.find_all("table")):
        if getattr(table, "attrs", None) is None:
            continue
        if not table.get_text(strip=True) and not table.find("img"):
            table.decompose()

    # 9.7 Decompose empty #catlinks container if all category items were maintenance/excluded
    catlinks = soup.find(id="catlinks")
    if catlinks and not catlinks.find_all("li"):
        catlinks.decompose()

    # 9.8 Prune empty placeholder headings (bottom-up from h5 to h2) inside .mw-parser-output
    parser_out = soup.find(class_="mw-parser-output")
    if parser_out:
        h_lvls = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5}
        for lvl in [5, 4, 3, 2]:
            for h in list(parser_out.find_all(f"h{lvl}")):
                if getattr(h, "attrs", None) is None:
                    continue
                if h.get("id") == "mw-toc-heading" or "contents" in h.get_text(strip=True).lower():
                    continue
                has_content = False
                to_clean = []
                curr = h.next_sibling
                while curr:
                    if isinstance(curr, Comment):
                        curr = curr.next_sibling
                        continue
                    cname = getattr(curr, "name", None)
                    if cname in h_lvls and h_lvls[cname] <= lvl:
                        break
                    if cname:
                        c_classes = curr.get("class") or []
                        if cname in ["style", "meta", "link", "script"] or "printfooter" in c_classes or curr.get("id") == "catlinks":
                            curr = curr.next_sibling
                            continue
                        if cname in ["table", "ul", "ol", "img", "dl", "pre"] or curr.find("img") or curr.find("table") or curr.find("ul") or curr.find("ol") or curr.get_text(strip=True):
                            has_content = True
                            break
                        to_clean.append(curr)
                    else:
                        if str(curr).strip():
                            has_content = True
                            break
                    curr = curr.next_sibling

                if not has_content:
                    # Also remove matching TOC link if one exists
                    headline = h.find(class_="mw-headline")
                    if headline and headline.get("id"):
                        hid = headline["id"]
                        for a in list(soup.find_all("a", href=f"#{hid}")):
                            li = a.find_parent("li")
                            if li:
                                li.decompose()
                            else:
                                a.decompose()
                    for empty_el in to_clean:
                        if getattr(empty_el, "attrs", None) is not None:
                            empty_el.decompose()
                    h.decompose()

    # 10. Inject live search script into the MediaWiki search bar
    body = soup.find("body")
    if body:
        script_tag = soup.new_tag("script")
        script_tag.string = """
        (function() {
          const searchInput = document.querySelector('#searchInput, input[name="search"]');
          if (!searchInput) return;

          const form = searchInput.closest('form');
          if (form) {
            form.action = '/';
            form.method = 'GET';
            searchInput.name = 'search';
          }

          const parent = searchInput.parentElement;
          if (!parent.classList.contains('dmr-search-wrapper')) {
            const wrapper = document.createElement('div');
            wrapper.className = 'dmr-search-wrapper';
            wrapper.style.position = 'relative';
            wrapper.style.display = 'inline-block';
            parent.insertBefore(wrapper, searchInput);
            wrapper.appendChild(searchInput);

            const dropdown = document.createElement('div');
            dropdown.id = 'dmr-search-dropdown';
            dropdown.className = 'dmr-autocomplete-dropdown';
            dropdown.style.display = 'none';
            wrapper.appendChild(dropdown);
          }

          const dropdown = document.getElementById('dmr-search-dropdown');
          let activeIndex = -1;
          let debounceTimer = null;

          function renderSuggestions(items, query) {
            if (!items || items.length === 0) {
              dropdown.innerHTML = '<div style="padding: 10px 14px; color: #72777d; font-size: 0.9rem;">No matching pages found</div>';
              dropdown.style.display = 'block';
              return;
            }

            const escapedQuery = query.replace(/[-\\/\\\\^$*+?.()|[\\]{}]/g, '\\\\$&');
            const reg = new RegExp('(' + escapedQuery + ')', 'gi');
            let html = '';
            items.forEach((item, idx) => {
              const highlightedTitle = item.display_title.replace(reg, '<mark>$1</mark>');
              const iconSrc = item.icon || '/styles/logo.png';
              const badge = item.type || 'Article';
              html += '<a href="/wiki/' + encodeURIComponent(item.title) + '" class="dmr-suggestion-item" data-index="' + idx + '">' +
                '<img src="' + iconSrc + '" style="width: 32px; height: 32px; object-fit: contain; border-radius: 4px; background: #f8f9fa; flex-shrink: 0;" />' +
                '<div style="flex: 1; min-width: 0;">' +
                  '<div style="font-weight: 600; font-size: 0.95rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #202122;">' + highlightedTitle + '</div>' +
                  '<div style="font-size: 0.75rem; color: #72777d;">' + badge + '</div>' +
                '</div>' +
              '</a>';
            });

            html += '<a href="/?search=' + encodeURIComponent(query) + '" style="display: block; padding: 10px 14px; background: #f8f9fa; font-size: 0.85rem; color: #3366cc; text-align: center; font-weight: 600; text-decoration: none; border-top: 1px solid #eaecf0;">' +
              'See all results for "' + query.replace(/</g, '&lt;') + '" →' +
            '</a>';

            dropdown.innerHTML = html;
            dropdown.style.display = 'block';
            activeIndex = -1;
          }

          searchInput.addEventListener('input', function() {
            clearTimeout(debounceTimer);
            const q = this.value.trim();
            if (!q) {
              dropdown.style.display = 'none';
              return;
            }
            debounceTimer = setTimeout(() => {
              fetch('/api/search_suggestions?q=' + encodeURIComponent(q))
                .then(r => r.json())
                .then(data => renderSuggestions(data, q))
                .catch(() => { dropdown.style.display = 'none'; });
            }, 120);
          });

          searchInput.addEventListener('keydown', function(e) {
            const items = dropdown.querySelectorAll('.dmr-suggestion-item');
            if (dropdown.style.display !== 'none' && items.length > 0) {
              if (e.key === 'ArrowDown') {
                e.preventDefault();
                activeIndex = (activeIndex + 1) % items.length;
                updateActiveItem(items);
                return;
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                activeIndex = (activeIndex - 1 + items.length) % items.length;
                updateActiveItem(items);
                return;
              } else if (e.key === 'Enter') {
                if (activeIndex >= 0 && activeIndex < items.length) {
                  e.preventDefault();
                  items[activeIndex].click();
                  return;
                }
              } else if (e.key === 'Escape') {
                dropdown.style.display = 'none';
                return;
              }
            }
          });

          function updateActiveItem(items) {
            items.forEach((it, idx) => {
              if (idx === activeIndex) {
                it.classList.add('active');
                it.scrollIntoView({ block: 'nearest' });
              } else {
                it.classList.remove('active');
              }
            });
          }

          document.addEventListener('click', function(e) {
            if (!searchInput.contains(e.target) && !dropdown.contains(e.target)) {
              dropdown.style.display = 'none';
            }
          });
        })();
        """
        body.append(script_tag)

    return str(soup)

def render_structured_page(title, page_data):
    clean_title = rebrand_text(title)
    cats = [c for c in page_data.get("categories", []) if not is_excluded_page(c)]
    cats_html = "".join([f'<a href="/wiki/{quote(c)}" style="margin-right: 8px; font-size: 0.85rem; background: #eaecf0; padding: 2px 6px; border-radius: 3px; text-decoration: none; color: #3366cc;">{c}</a>' for c in cats])

    text_content = page_data.get("text", "")
    paragraphs = "".join([f"<p>{p.strip()}</p>" for p in text_content.split("\n\n") if p.strip()])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>{clean_title} - Digimon Master Reborn Wiki</title>
  <link rel="icon" href="/styles/logo.png">
  <link rel="stylesheet" href="/styles/vector_1.css">
  <link rel="stylesheet" href="/styles/vector_2.css">
  <link rel="stylesheet" href="/styles/vector_3.css">
</head>
<body class="skin-vector skin-vector-search-vue mediawiki ltr sitedir-ltr mw-hide-empty-elt ns-0 ns-subject page-{quote(title)} rootpage-{quote(title)} skin-vector-2022 action-view" style="background: #eef3f9; margin: 0;">
  <div style="background: linear-gradient(90deg, #061024 0%, #0d2248 50%, #061024 100%); border-bottom: 2px solid #2563eb; box-shadow: 0 4px 18px rgba(6, 16, 36, 0.25);">
    <header class="vector-header mw-header" style="max-width: 1360px; margin: 0 auto; padding: 8px 24px; min-height: 64px; display: flex; align-items: center; justify-content: space-between; background: transparent;">
      <a href="/wiki/Main_Page" style="display: flex; align-items: center; text-decoration: none; gap: 12px;">
        <img src="/styles/logo.png?v=3" style="height: 48px; width: auto; object-fit: contain; filter: drop-shadow(0 2px 6px rgba(56,189,248,0.35));">
        <span style="font-weight: 700; font-size: 1.15rem; color: #ffffff; letter-spacing: 0.02em;">Digimon Master Reborn Wiki</span>
      </a>
      <form action="/" method="GET" style="display: flex; gap: 0;">
        <input type="text" name="search" id="searchInput" placeholder="Search DMR Wiki..." style="padding: 7px 12px; border: 1px solid #3b82f6; border-radius: 6px 0 0 6px; min-width: 260px; background: #ffffff; color: #0f172a;">
        <button type="submit" style="padding: 7px 14px; background: #2563eb; color: #ffffff; border: 1px solid #2563eb; border-radius: 0 6px 6px 0; font-weight: 600; cursor: pointer;">Search</button>
      </form>
    </header>
  </div>
  <div class="mw-page-container" style="max-width: 1360px; margin: 18px auto 32px auto; padding: 0 1.25rem;">
    <div class="mw-content-container" style="background: #ffffff; border-radius: 12px; border: 1px solid #dbe4f0; box-shadow: 0 6px 24px rgba(15, 23, 42, 0.06); padding: 24px 32px;">
      <h1 id="firstHeading" class="firstHeading mw-first-heading" style="color: #0f172a; font-weight: 700; border-bottom: 2px solid #2563eb; padding-bottom: 8px; margin-top: 0;">{clean_title}</h1>
      <div style="margin-bottom: 1.5rem;">{cats_html}</div>
      <div id="bodyContent" class="mw-parser-output">
        {paragraphs}
      </div>
    </div>
  </div>
</body>
</html>"""

def render_search_results_page(query, matches):
    clean_query = escape_html(query)

    results_html = ""
    if not matches:
        results_html = f"""
        <div style="background-color: #f8f9fa; border: 1px solid #eaecf0; padding: 1.5rem; border-radius: 6px; margin: 1.5rem 0;">
          <h3 style="margin: 0 0 0.5rem 0; color: #202122; font-size: 1.15rem;">No exact articles found for "{clean_query}"</h3>
          <p style="margin: 0; color: #54595d; font-size: 0.95rem;">Check your spelling, try fewer keywords, or browse categories from the Main Page.</p>
        </div>
        """
    else:
        escaped_q = re.escape(query.strip())
        reg = re.compile(f"({escaped_q})", re.IGNORECASE) if escaped_q else None

        results_html = f"""
        <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #eaecf0; padding-bottom: 10px; margin-bottom: 1.5rem;">
          <div style="font-size: 1.05rem; color: #54595d;">
            Found <strong style="color: #202122;">{len(matches)}</strong> matching page{'s' if len(matches) != 1 else ''} for <strong style="color: #3366cc;">"{clean_query}"</strong>
          </div>
        </div>
        <div style="display: flex; flex-direction: column; gap: 1rem;">
        """
        for m in matches:
            t = m.get("display_title", m.get("title", ""))
            raw_t = m.get("title", "")
            s = m.get("snippet", "")
            cats = m.get("categories", [])
            if isinstance(cats, str):
                try:
                    cats = json.loads(cats)
                except Exception:
                    cats = []
            cats = [c for c in cats if not is_excluded_page(c)]

            # Highlight matching query in title and snippet
            t_escaped = escape_html(t)
            s_escaped = escape_html(s)
            if reg:
                t_highlighted = reg.sub(r'<mark style="background-color: #ffe066; padding: 0 2px; border-radius: 2px;">\1</mark>', t_escaped)
                s_highlighted = reg.sub(r'<mark style="background-color: #ffe066; padding: 0 2px; border-radius: 2px;">\1</mark>', s_escaped)
            else:
                t_highlighted = t_escaped
                s_highlighted = s_escaped

            img_src = m.get("image") or m.get("icon") or get_page_icon(raw_t)
            img_tag = f'<img src="{img_src}" style="width: 52px; height: 52px; object-fit: contain; margin-right: 14px; border: 1px solid #eaecf0; border-radius: 6px; background: #f8f9fa; flex-shrink: 0;">' if img_src else '<div style="width: 52px; height: 52px; display: flex; align-items: center; justify-content: center; background: #f8f9fa; border: 1px solid #eaecf0; border-radius: 6px; font-size: 1.5rem; margin-right: 14px; flex-shrink: 0;">📄</div>'

            cats_pills = "".join([f'<span style="display: inline-block; background: #eaf3ff; color: #3366cc; font-size: 0.75rem; font-weight: 500; padding: 2px 7px; border-radius: 10px; margin-right: 6px;">{escape_html(c)}</span>' for c in cats[:3]])

            results_html += f"""
            <div style="display: flex; align-items: flex-start; padding: 14px 16px; border: 1px solid #c8ccd1; border-radius: 8px; background: #ffffff; transition: box-shadow 0.15s ease, border-color 0.15s ease;" onmouseover="this.style.borderColor='#3366cc'; this.style.boxShadow='0 2px 8px rgba(0,0,0,0.08)';" onmouseout="this.style.borderColor='#c8ccd1'; this.style.boxShadow='none';">
              {img_tag}
              <div style="flex: 1; min-width: 0;">
                <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                  <a href="/wiki/{quote(raw_t)}" style="font-size: 1.15rem; font-weight: bold; color: #3366cc; text-decoration: none;">{t_highlighted}</a>
                  {cats_pills}
                </div>
                <p style="margin: 6px 0 0 0; font-size: 0.92rem; color: #54595d; line-height: 1.5;">{s_highlighted}</p>
              </div>
            </div>
            """
        results_html += "</div>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Search: {clean_query} - Digimon Master Reborn Wiki</title>
  <link rel="icon" href="/styles/logo.png">
  <link rel="stylesheet" href="/styles/vector_1.css">
  <link rel="stylesheet" href="/styles/vector_2.css">
  <link rel="stylesheet" href="/styles/vector_3.css">
  <style>
    .mw-page-container {{
      max-width: 1360px !important;
      margin: 0 auto !important;
      padding: 0 1.5rem !important;
    }}
    .cdx-text-input,
    .cdx-text-input__input,
    .cdx-search-input,
    .cdx-search-input__input-wrapper,
    .vector-search-box-inner,
    .search-box,
    .mw-header {{
      overflow: visible !important;
    }}
    .dmr-search-wrapper {{
      position: relative !important;
      display: block !important;
      width: 100% !important;
    }}
    .dmr-autocomplete-dropdown {{
      position: absolute !important;
      top: 100% !important;
      left: 0 !important;
      right: auto !important;
      min-width: 320px !important;
      width: max-content !important;
      max-width: 480px !important;
      background: #ffffff !important;
      border: 1px solid #a2a9b1 !important;
      border-radius: 6px !important;
      box-shadow: 0 8px 24px rgba(0,0,0,0.2) !important;
      z-index: 9999999 !important;
      margin-top: 4px !important;
      max-height: 420px !important;
      overflow-y: auto !important;
      text-align: left !important;
    }}
    .dmr-suggestion-item {{
      display: flex !important;
      align-items: center !important;
      gap: 10px !important;
      padding: 8px 12px !important;
      text-decoration: none !important;
      color: #202122 !important;
      border-bottom: 1px solid #f0f0f0 !important;
      transition: background 0.1s !important;
    }}
    .dmr-suggestion-item:hover, .dmr-suggestion-item.active {{
      background-color: #eaf3ff !important;
    }}
    .dmr-suggestion-item mark {{
      background-color: #ffe066 !important;
      color: inherit !important;
      font-weight: bold !important;
      padding: 0 1px !important;
    }}
  </style>
</head>
<body class="skin-vector skin-vector-search-vue mediawiki ltr sitedir-ltr mw-hide-empty-elt ns-0 ns-subject skin-vector-2022 action-view" style="background: #eef3f9; margin: 0;">
  <div style="background: linear-gradient(90deg, #061024 0%, #0d2248 50%, #061024 100%); border-bottom: 2px solid #2563eb; box-shadow: 0 4px 18px rgba(6, 16, 36, 0.25);">
    <header class="vector-header mw-header" style="max-width: 1360px; margin: 0 auto; padding: 8px 24px; min-height: 64px; display: flex; align-items: center; justify-content: space-between; background: transparent;">
      <a href="/wiki/Main_Page" class="mw-logo" style="display: flex; align-items: center; text-decoration: none; gap: 12px;">
        <img src="/styles/logo.png?v=3" style="height: 48px; width: auto; object-fit: contain; filter: drop-shadow(0 2px 6px rgba(56,189,248,0.35));">
        <span style="font-weight: 700; font-size: 1.15rem; color: #ffffff; letter-spacing: 0.02em;">Digimon Master Reborn Wiki</span>
      </a>
      <form action="/" method="GET" style="display: flex; gap: 0;">
        <input type="text" name="search" id="searchInput" value="{clean_query}" placeholder="Search DMR Wiki..." style="padding: 7px 12px; border: 1px solid #3b82f6; border-radius: 6px 0 0 6px; min-width: 280px; font-size: 0.95rem; background: #ffffff; color: #0f172a;">
        <button type="submit" style="padding: 7px 14px; background: #2563eb; color: #ffffff; border: 1px solid #2563eb; border-radius: 0 6px 6px 0; font-weight: 600; cursor: pointer;">Search</button>
      </form>
    </header>
  </div>
  <div class="mw-page-container" style="max-width: 1360px; margin: 18px auto 32px auto; padding: 0 1.25rem;">
    <div class="mw-content-container" style="background: #ffffff; border-radius: 12px; border: 1px solid #dbe4f0; box-shadow: 0 6px 24px rgba(15, 23, 42, 0.06); padding: 24px 32px;">
      <h1 id="firstHeading" class="firstHeading mw-first-heading" style="font-size: 1.8rem; color: #0f172a; font-weight: 700; border-bottom: 2px solid #2563eb; padding-bottom: 8px; margin-top: 0;">Search Results</h1>
      <div id="bodyContent" class="mw-parser-output" style="margin-top: 1.25rem;">
        {results_html}
      </div>
    </div>
  </div>
  <script>
  (function() {{
    const searchInput = document.querySelector('#searchInput, input[name="search"]');
    if (!searchInput) return;

    const form = searchInput.closest('form');
    if (form) {{
      form.action = '/';
      form.method = 'GET';
      searchInput.name = 'search';
    }}

    const parent = searchInput.parentElement;
    if (!parent.classList.contains('dmr-search-wrapper')) {{
      const wrapper = document.createElement('div');
      wrapper.className = 'dmr-search-wrapper';
      wrapper.style.position = 'relative';
      wrapper.style.display = 'inline-block';
      parent.insertBefore(wrapper, searchInput);
      wrapper.appendChild(searchInput);

      const dropdown = document.createElement('div');
      dropdown.id = 'dmr-search-dropdown';
      dropdown.className = 'dmr-autocomplete-dropdown';
      dropdown.style.display = 'none';
      wrapper.appendChild(dropdown);
    }}

    const dropdown = document.getElementById('dmr-search-dropdown');
    let activeIndex = -1;
    let debounceTimer = null;

    function renderSuggestions(items, query) {{
      if (!items || items.length === 0) {{
        dropdown.innerHTML = '<div style="padding: 10px 14px; color: #72777d; font-size: 0.9rem;">No matching pages found</div>';
        dropdown.style.display = 'block';
        return;
      }}

      const escapedQuery = query.replace(/[-\\/\\\\^$*+?.()|[\\]{{}}]/g, '\\\\$&');
      const reg = new RegExp('(' + escapedQuery + ')', 'gi');
      let html = '';
      items.forEach((item, idx) => {{
        const highlightedTitle = item.display_title.replace(reg, '<mark>$1</mark>');
        const iconSrc = item.icon || '/styles/logo.png';
        const badge = item.type || 'Article';
        html += '<a href="/wiki/' + encodeURIComponent(item.title) + '" class="dmr-suggestion-item" data-index="' + idx + '">' +
          '<img src="' + iconSrc + '" style="width: 32px; height: 32px; object-fit: contain; border-radius: 4px; background: #f8f9fa; flex-shrink: 0;" />' +
          '<div style="flex: 1; min-width: 0;">' +
            '<div style="font-weight: 600; font-size: 0.95rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #202122;">' + highlightedTitle + '</div>' +
            '<div style="font-size: 0.75rem; color: #72777d;">' + badge + '</div>' +
          '</div>' +
        '</a>';
      }});

      html += '<a href="/?search=' + encodeURIComponent(query) + '" style="display: block; padding: 10px 14px; background: #f8f9fa; font-size: 0.85rem; color: #3366cc; text-align: center; font-weight: 600; text-decoration: none; border-top: 1px solid #eaecf0;">' +
        'See all results for "' + query.replace(/</g, '&lt;') + '" →' +
      '</a>';

      dropdown.innerHTML = html;
      dropdown.style.display = 'block';
      activeIndex = -1;
    }}

    searchInput.addEventListener('input', function() {{
      clearTimeout(debounceTimer);
      const q = this.value.trim();
      if (!q) {{
        dropdown.style.display = 'none';
        return;
      }}
      debounceTimer = setTimeout(() => {{
        fetch('/api/search_suggestions?q=' + encodeURIComponent(q))
          .then(r => r.json())
          .then(data => renderSuggestions(data, q))
          .catch(() => {{ dropdown.style.display = 'none'; }});
      }}, 120);
    }});

    searchInput.addEventListener('keydown', function(e) {{
      const items = dropdown.querySelectorAll('.dmr-suggestion-item');
      if (dropdown.style.display !== 'none' && items.length > 0) {{
        if (e.key === 'ArrowDown') {{
          e.preventDefault();
          activeIndex = (activeIndex + 1) % items.length;
          updateActiveItem(items);
          return;
        }} else if (e.key === 'ArrowUp') {{
          e.preventDefault();
          activeIndex = (activeIndex - 1 + items.length) % items.length;
          updateActiveItem(items);
          return;
        }} else if (e.key === 'Enter') {{
          if (activeIndex >= 0 && activeIndex < items.length) {{
            e.preventDefault();
            items[activeIndex].click();
            return;
          }}
        }} else if (e.key === 'Escape') {{
          dropdown.style.display = 'none';
          return;
        }}
      }}
    }});

    function updateActiveItem(items) {{
      items.forEach((it, idx) => {{
        if (idx === activeIndex) {{
          it.classList.add('active');
          it.scrollIntoView({{ block: 'nearest' }});
        }} else {{
          it.classList.remove('active');
        }}
      }});
    }}

    document.addEventListener('click', function(e) {{
      if (!searchInput.contains(e.target) && !dropdown.contains(e.target)) {{
        dropdown.style.display = 'none';
      }}
    }});
  }})();
  </script>
</body>
</html>"""

def render_page_shell(title, inner_content_html):
    clean_title = escape_html(title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>{clean_title} - Digimon Master Reborn Wiki</title>
  <link rel="icon" href="/styles/logo.png">
  <link rel="stylesheet" href="/styles/vector_1.css">
  <link rel="stylesheet" href="/styles/vector_2.css">
  <link rel="stylesheet" href="/styles/vector_3.css">
  <style>
    .mw-logo img.mw-logo-icon {{
      height: 44px !important;
      width: auto !important;
      max-width: 140px !important;
      object-fit: contain !important;
    }}
    .mw-page-container {{
      max-width: 1360px !important;
      margin: 0 auto !important;
      padding: 0 1.5rem !important;
    }}
    .cdx-text-input,
    .cdx-text-input__input,
    .cdx-search-input,
    .cdx-search-input__input-wrapper,
    .vector-search-box-inner,
    .search-box,
    .mw-header {{
      overflow: visible !important;
    }}
    .dmr-search-wrapper {{
      position: relative !important;
      display: block !important;
      width: 100% !important;
    }}
    .dmr-autocomplete-dropdown {{
      position: absolute !important;
      top: 100% !important;
      left: 0 !important;
      right: auto !important;
      min-width: 320px !important;
      width: max-content !important;
      max-width: 480px !important;
      background: #ffffff !important;
      border: 1px solid #a2a9b1 !important;
      border-radius: 6px !important;
      box-shadow: 0 8px 24px rgba(0,0,0,0.2) !important;
      z-index: 9999999 !important;
      margin-top: 4px !important;
      max-height: 420px !important;
      overflow-y: auto !important;
      text-align: left !important;
    }}
    .dmr-suggestion-item {{
      display: flex !important;
      align-items: center !important;
      gap: 10px !important;
      padding: 8px 12px !important;
      text-decoration: none !important;
      color: #202122 !important;
      border-bottom: 1px solid #f0f0f0 !important;
      transition: background 0.1s !important;
    }}
    .dmr-suggestion-item:hover, .dmr-suggestion-item.active {{
      background-color: #eaf3ff !important;
    }}
    .dmr-suggestion-item mark {{
      background-color: #ffe066 !important;
      color: inherit !important;
      font-weight: bold !important;
      padding: 0 1px !important;
    }}
  </style>
</head>
<body class="skin-vector skin-vector-search-vue mediawiki ltr sitedir-ltr mw-hide-empty-elt ns-0 ns-subject skin-vector-2022 action-view" style="background: #eef3f9; margin: 0;">
  <div style="background: linear-gradient(90deg, #061024 0%, #0d2248 50%, #061024 100%); border-bottom: 2px solid #2563eb; box-shadow: 0 4px 18px rgba(6, 16, 36, 0.25);">
    <header class="vector-header mw-header" style="max-width: 1360px; margin: 0 auto; padding: 8px 24px; min-height: 64px; display: flex; align-items: center; justify-content: space-between; background: transparent;">
      <a href="/wiki/Main_Page" class="mw-logo" style="display: flex; align-items: center; text-decoration: none; gap: 12px;">
        <img src="/styles/logo.png?v=3" class="mw-logo-icon" alt="DMR Wiki" style="height: 48px; width: auto; object-fit: contain; filter: drop-shadow(0 2px 6px rgba(56,189,248,0.35));">
        <span style="font-weight: 700; font-size: 1.15rem; color: #ffffff; letter-spacing: 0.02em;">Digimon Master Reborn Wiki</span>
      </a>
      <form action="/" method="GET" style="display: flex; gap: 0;">
        <input type="text" name="search" id="searchInput" placeholder="Search DMR Wiki..." style="padding: 7px 12px; border: 1px solid #3b82f6; border-radius: 6px 0 0 6px; min-width: 260px; background: #ffffff; color: #0f172a;">
        <button type="submit" style="padding: 7px 14px; background: #2563eb; color: #ffffff; border: 1px solid #2563eb; border-radius: 0 6px 6px 0; font-weight: 600; cursor: pointer;">Search</button>
      </form>
    </header>
  </div>
  <div class="mw-page-container" style="max-width: 1360px; margin: 18px auto 32px auto; padding: 0 1.25rem;">
    <div class="mw-content-container" style="background: #ffffff; border-radius: 12px; border: 1px solid #dbe4f0; box-shadow: 0 6px 24px rgba(15, 23, 42, 0.06); padding: 24px 32px;">
      <h1 id="firstHeading" class="firstHeading mw-first-heading" style="font-size: 1.8rem; color: #0f172a; font-weight: 700; border-bottom: 2px solid #2563eb; padding-bottom: 8px; margin-top: 0;">{clean_title}</h1>
      <div id="bodyContent" class="mw-parser-output" style="margin-top: 1rem;">
        {inner_content_html}
      </div>
    </div>
  </div>
  <script>
  (function() {{
    const searchInput = document.querySelector('#searchInput, input[name="search"]');
    if (!searchInput) return;

    const form = searchInput.closest('form');
    if (form) {{
      form.action = '/';
      form.method = 'GET';
      searchInput.name = 'search';
    }}

    const parent = searchInput.parentElement;
    if (!parent.classList.contains('dmr-search-wrapper')) {{
      const wrapper = document.createElement('div');
      wrapper.className = 'dmr-search-wrapper';
      wrapper.style.position = 'relative';
      wrapper.style.display = 'inline-block';
      parent.insertBefore(wrapper, searchInput);
      wrapper.appendChild(searchInput);

      const dropdown = document.createElement('div');
      dropdown.id = 'dmr-search-dropdown';
      dropdown.className = 'dmr-autocomplete-dropdown';
      dropdown.style.display = 'none';
      wrapper.appendChild(dropdown);
    }}

    const dropdown = document.getElementById('dmr-search-dropdown');
    let activeIndex = -1;
    let debounceTimer = null;

    function renderSuggestions(items, query) {{
      if (!items || items.length === 0) {{
        dropdown.innerHTML = '<div style="padding: 10px 14px; color: #72777d; font-size: 0.9rem;">No matching pages found</div>';
        dropdown.style.display = 'block';
        return;
      }}

      const escapedQuery = query.replace(/[-\\/\\\\^$*+?.()|[\\]{{}}]/g, '\\\\$&');
      const reg = new RegExp('(' + escapedQuery + ')', 'gi');
      let html = '';
      items.forEach((item, idx) => {{
        const highlightedTitle = item.display_title.replace(reg, '<mark>$1</mark>');
        const iconSrc = item.icon || '/styles/logo.png';
        const badge = item.type || 'Article';
        html += '<a href="/wiki/' + encodeURIComponent(item.title) + '" class="dmr-suggestion-item" data-index="' + idx + '">' +
          '<img src="' + iconSrc + '" style="width: 32px; height: 32px; object-fit: contain; border-radius: 4px; background: #f8f9fa; flex-shrink: 0;" />' +
          '<div style="flex: 1; min-width: 0;">' +
            '<div style="font-weight: 600; font-size: 0.95rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #202122;">' + highlightedTitle + '</div>' +
            '<div style="font-size: 0.75rem; color: #72777d;">' + badge + '</div>' +
          '</div>' +
        '</a>';
      }});

      html += '<a href="/?search=' + encodeURIComponent(query) + '" style="display: block; padding: 10px 14px; background: #f8f9fa; font-size: 0.85rem; color: #3366cc; text-align: center; font-weight: 600; text-decoration: none; border-top: 1px solid #eaecf0;">' +
        'See all results for "' + query.replace(/</g, '&lt;') + '" →' +
      '</a>';

      dropdown.innerHTML = html;
      dropdown.style.display = 'block';
      activeIndex = -1;
    }}

    searchInput.addEventListener('input', function() {{
      clearTimeout(debounceTimer);
      const q = this.value.trim();
      if (!q) {{
        dropdown.style.display = 'none';
        return;
      }}
      debounceTimer = setTimeout(() => {{
        fetch('/api/search_suggestions?q=' + encodeURIComponent(q))
          .then(r => r.json())
          .then(data => renderSuggestions(data, q))
          .catch(() => {{ dropdown.style.display = 'none'; }});
      }}, 120);
    }});

    searchInput.addEventListener('keydown', function(e) {{
      const items = dropdown.querySelectorAll('.dmr-suggestion-item');
      if (dropdown.style.display !== 'none' && items.length > 0) {{
        if (e.key === 'ArrowDown') {{
          e.preventDefault();
          activeIndex = (activeIndex + 1) % items.length;
          updateActiveItem(items);
          return;
        }} else if (e.key === 'ArrowUp') {{
          e.preventDefault();
          activeIndex = (activeIndex - 1 + items.length) % items.length;
          updateActiveItem(items);
          return;
        }} else if (e.key === 'Enter') {{
          if (activeIndex >= 0 && activeIndex < items.length) {{
            e.preventDefault();
            items[activeIndex].click();
            return;
          }}
        }} else if (e.key === 'Escape') {{
          dropdown.style.display = 'none';
          return;
        }}
      }}
    }});

    function updateActiveItem(items) {{
      items.forEach((it, idx) => {{
        if (idx === activeIndex) {{
          it.classList.add('active');
          it.scrollIntoView({{ block: 'nearest' }});
        }} else {{
          it.classList.remove('active');
        }}
      }});
    }}

    document.addEventListener('click', function(e) {{
      if (!searchInput.contains(e.target) && !dropdown.contains(e.target)) {{
        dropdown.style.display = 'none';
      }}
    }});
  }})();
  </script>
</body>
</html>"""

def render_category_page(cat_name, pages):
    clean_cat = cat_name.replace("Category:", "").strip()
    display_title = f"Category:{clean_cat}"

    if not pages:
        content_html = f"""
        <p>This category currently contains no pages in Digimon Master Reborn.</p>
        <p style="margin-top: 1.5rem;"><a href="/wiki/Main_Page" style="padding: 0.5rem 1rem; background: #3366cc; color: #ffffff; text-decoration: none; border-radius: 4px; font-weight: 500;">← Return to Main Page</a></p>
        """
        return render_page_shell(display_title, content_html)

    # Filter out duplicate abbreviation aliases if full name is present in this category
    full_names = {p.lower() for p in pages if len(p) > 4}
    filtered_pages = []
    for p in pages:
        pl = p.lower()
        if pl == 'ab' and 'omegamon alter-b' in full_names:
            continue
        if pl == 'zd' and 'omegamon zwart d' in full_names:
            continue
        if pl == 'ox' and 'omegamon x' in full_names:
            continue
        if pl == 'aox' and 'alphamon ouryuken x' in full_names:
            continue
        filtered_pages.append(p)

    from collections import defaultdict
    groups = defaultdict(list)
    for p in filtered_pages:
        letter = p[0].upper() if p else "#"
        if not letter.isalpha():
            letter = "#"
        groups[letter].append(p)

    sections_html = ""
    for letter in sorted(groups.keys()):
        cards = []
        for item in groups[letter]:
            render_url = get_page_3d_render(item)
            if render_url:
                img_tag = f'<img src="{render_url}" alt="{escape_html(item)}" style="max-height: 140px; max-width: 90%; object-fit: contain; filter: drop-shadow(0 4px 6px rgba(0,0,0,0.18));" onerror="this.style.display=\'none\';">'
            else:
                img_tag = f'<div style="font-size: 2.5rem; color: #a2a9b1;">👾</div>'

            cards.append(f"""
            <a href="/wiki/{quote(item)}" style="display: flex; flex-direction: column; align-items: center; justify-content: space-between; padding: 14px 12px; border: 1px solid #c8ccd1; border-radius: 8px; background: #ffffff; text-decoration: none; color: #202122; transition: all 0.2s ease; box-shadow: 0 1px 3px rgba(0,0,0,0.06); text-align: center; height: 100%; box-sizing: border-box;" onmouseover="this.style.borderColor='#3366cc'; this.style.transform='translateY(-3px)'; this.style.boxShadow='0 6px 12px rgba(0,0,0,0.1)';" onmouseout="this.style.borderColor='#c8ccd1'; this.style.transform='none'; this.style.boxShadow='0 1px 3px rgba(0,0,0,0.06)';">
              <div style="width: 100%; height: 150px; display: flex; align-items: center; justify-content: center; background: radial-gradient(circle, #ffffff 50%, #f4f6f8 100%); border-radius: 6px; margin-bottom: 10px; overflow: hidden; padding: 4px;">
                {img_tag}
              </div>
              <span style="font-weight: 600; font-size: 0.95rem; color: #202122; line-height: 1.35; margin-top: auto;">{escape_html(item)}</span>
            </a>
            """)
        cards_html = "".join(cards)
        sections_html += f"""
        <div style="margin-top: 2rem;">
          <h3 style="border-bottom: 1px solid #c8ccd1; padding-bottom: 4px; color: #202122; font-size: 1.25rem;">{letter}</h3>
          <div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(185px, 1fr)); gap: 16px; margin-top: 1rem;">
            {cards_html}
          </div>
        </div>
        """

    content_html = f"""
    <p style="color: #54595d; font-size: 0.95rem; margin-bottom: 1.5rem;">
      The following <strong>{len(filtered_pages)}</strong> pages are in this category.
    </p>
    {sections_html}
    <div style="margin-top: 3rem; border-top: 1px solid #eaecf0; padding-top: 1.5rem;">
      <a href="/wiki/Main_Page" style="display: inline-block; padding: 0.5rem 1.25rem; background: #3366cc; color: #ffffff; text-decoration: none; border-radius: 4px; font-weight: 500;">← Return to Main Page</a>
    </div>
    """
    return render_page_shell(display_title, content_html)

def render_missing_page(title):
    clean_title = escape_html(title)
    similar = get_similar_pages(title)

    similar_html = ""
    if similar:
        links = "".join([f'<li style="margin-bottom: 6px;"><a href="/wiki/{quote(s)}" style="color: #3366cc; font-size: 1rem; text-decoration: none; font-weight: 500;">{escape_html(s)}</a></li>' for s in similar])
        similar_html = f"""
        <div style="margin-top: 2rem;">
          <h3 style="color: #202122; font-size: 1.15rem; border-bottom: 1px solid #eaecf0; padding-bottom: 6px;">Related Articles in Digimon Master Reborn:</h3>
          <ul style="padding-left: 24px; line-height: 1.6; margin-top: 0.75rem;">
            {links}
          </ul>
        </div>
        """

    content_html = f"""
    <div style="background-color: #f8f9fa; border: 1px solid #eaecf0; padding: 1.25rem 1.5rem; border-radius: 4px; margin: 1rem 0 1.5rem 0;">
      <p style="margin: 0 0 0.5rem 0; font-size: 1.1rem; color: #202122;"><strong>There is currently no text on this page.</strong></p>
      <p style="margin: 0; color: #54595d; font-size: 0.95rem;">This article was not included or created on the wiki. You can <a href="/?search={quote(title)}" style="color: #3366cc; font-weight: 500;">search for "{clean_title}"</a> in other articles, or explore related topics below.</p>
    </div>
    {similar_html}
    <div style="margin-top: 2.5rem;">
      <a href="/wiki/Main_Page" style="display: inline-block; padding: 0.5rem 1.25rem; background: #3366cc; color: #ffffff; text-decoration: none; border-radius: 4px; font-weight: 500;">← Return to Main Page</a>
    </div>
    """
    return render_page_shell(title, content_html)

def render_excluded_page(title):
    clean_title = escape_html(title)
    content_html = f"""
    <div style="background-color: #fef6f6; border: 1px solid #f5c6cb; color: #721c24; padding: 1.25rem 1.5rem; border-radius: 4px; margin: 1.5rem 0;">
      <h3 style="margin: 0 0 0.5rem 0; color: #721c24; font-size: 1.15rem;">Content Excluded from Digimon Master Reborn</h3>
      <p style="margin: 0 0 0.75rem 0; line-height: 1.5;">The page <strong>"{clean_title}"</strong> contains post-Omegamon X content, Zero Unit equipment, or removed areas beyond Verdandi and Odaiba (Spiral Mountain, D-Reaper, Frontier, Kaiser, Nightmare, etc.) and is intentionally excluded in DMR.</p>
      <p style="margin: 0;"><a href="/wiki/Main_Page" style="color: #3366cc; font-weight: 500; text-decoration: none;">← Return to Main Page</a></p>
    </div>
    """
    return render_page_shell(f"{title} (Excluded)", content_html)

def render_404_page(title):
    return render_missing_page(title)

def escape_html(str_val):
    if not str_val:
        return ""
    return str_val.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
