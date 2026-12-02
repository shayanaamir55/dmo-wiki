import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import unquote

BASE_DIR = Path(__file__).parent.resolve()
DATA_DIR = BASE_DIR / "data"
PAGES_DIR = DATA_DIR / "pages"
RAW_HTML_DIR = DATA_DIR / "raw_html"
IMAGES_DIR = DATA_DIR / "images"
DB_FILE = DATA_DIR / "database.sqlite"
PUBLIC_DATA_DIR = BASE_DIR / "web_app" / "public" / "data"
PUBLIC_DATA_DIR.mkdir(parents=True, exist_ok=True)

# Post-OX Digimon indicators and specific names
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

# Substrings that uniquely identify removed maps, areas, dungeons and items beyond Verdandi and Odaiba
BEYOND_ODAIBA_SUBSTRINGS = [
    # Zero Unit & Key Rings
    'zero unit', 'zero-unit', 'zerounit', 'spiral key', 'key ring', 'ghost key',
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

def should_exclude(title, categories=[]):
    tl = title.lower().strip()
    if tl in WHITELIST_KEEP:
        return False

    if tl in EXACT_EXCLUDES:
        return True

    # Exclude all Patch, Update, and Event pages
    if any(k in tl for k in ['patch', 'update', 'event', 'anniversary', 'christmas', 'valentine', 'easter', 'happy new year']):
        return True
    if re.match(r'^(201\d|202\d)\b', tl) or re.match(r'^\d{2}/\d{2}/\d{4}$', tl):
        return True

    # Exact check for Nightmare map or Nightmare Lv.
    if tl == 'nightmare' or tl.startswith('nightmare lv.'):
        return True

    # Exact check for Digimon Frontier area page
    if tl == 'digimon frontier':
        return True

    # Check post-OX Digimon
    for kw in POST_OX_KEYWORDS:
        if kw in tl:
            return True

    # Check beyond Odaiba maps & items
    for kw in BEYOND_ODAIBA_SUBSTRINGS:
        if kw in tl:
            return True

    # Check categories (ensure Nightmare Soldiers is NOT excluded)
    cats_lower = [str(c).lower() for c in categories]
    if 'digimon rank u' in cats_lower or 'digimon rank u+' in cats_lower:
        return True
    for c in cats_lower:
        if any(k in c for k in ['d-reaper', 'dreaper', 'spiral mountain', 'digimon frontier']):
            return True
        if c in ['nightmare', 'green zone', 'shinjuku']:
            return True

    return False

def sanitize_equipment_text(text):
    if not text:
        return ""
    bad_terms = ["spiral key ring", "spiral key", "ghost key ring", "ghost keyring", "zero unit", "zerounit", "zero-unit", "kaiser´s goggles", "kaiser's goggles"]
    lines = text.split("\n")
    clean = []
    for line in lines:
        ll = line.lower()
        if any(b in ll for b in bad_terms):
            continue
        clean.append(line)
    return "\n".join(clean)

def rebrand_text(text):
    if not text:
        return ""
    text = text.replace("Digimon Masters Online Wiki", "Digimon Master Reborn Wiki")
    text = text.replace("Digimon Masters Online", "Digimon Master Reborn")
    text = text.replace("DMO Wiki", "DMR Wiki")
    text = text.replace("DMO", "DMR")
    return text

def main():
    print("Rebuilding clean dataset with strict post-OX, Zero Unit, Spiral Mountain, and D-Reaper removals...")

    # Index local images on disk
    local_images = {f.name.lower(): f.name for f in IMAGES_DIR.glob("*")}

    # Connect to SQLite
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    c.execute("DROP TABLE IF EXISTS pages")
    c.execute("""
        CREATE TABLE pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT UNIQUE,
            url TEXT,
            categories TEXT,
            text TEXT,
            html_file TEXT,
            json_file TEXT,
            scraped_at TEXT
        )
    """)

    c.execute("DROP TABLE IF EXISTS images")
    c.execute("""
        CREATE TABLE images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_title TEXT,
            image_name TEXT,
            image_url TEXT,
            local_file TEXT
        )
    """)

    pages_index = []
    full_pages = {}
    categories_map = {}
    image_mappings = []

    page_files = sorted(PAGES_DIR.glob("*.json"))
    kept_count = 0
    excluded_count = 0

    for pf in page_files:
        try:
            with open(pf, "r", encoding="utf-8", errors="ignore") as f:
                pdata = json.load(f)
        except Exception:
            continue

        title = pdata.get("title", pf.stem).strip()
        url = pdata.get("url", f"https://dmowiki.com/{title.replace(' ', '_')}")
        categories = pdata.get("categories", [])
        text = sanitize_equipment_text(pdata.get("text", ""))
        images = pdata.get("images", [])
        links = pdata.get("links", [])
        scraped_at = pdata.get("scraped_at", "2026-08-11")

        # Exclude post-OX, Zero Unit, Spiral Mountain, D-Reaper
        if should_exclude(title, categories):
            excluded_count += 1
            continue

        clean_cats = [cat for cat in categories if cat not in ("Categories", "Pages with broken file links", "Category")]

        # Determine page type
        cats_lower = [cat.lower() for cat in clean_cats]
        if "digimon" in cats_lower or "mercenary digimon" in cats_lower:
            page_type = "digimon"
        elif "item" in cats_lower or "items" in cats_lower:
            page_type = "item"
        elif "maps" in cats_lower or "map" in cats_lower:
            page_type = "map"
        elif "main quest" in cats_lower or "sub quest" in cats_lower or "daily quest" in cats_lower:
            page_type = "quest"
        else:
            page_type = "article"

        # Raw HTML path
        html_file = str(RAW_HTML_DIR / f"{title}.html")
        if not os.path.exists(html_file):
            safe_name = re.sub(r'[<>:"/\\|?*]', "_", title).strip()
            cand = RAW_HTML_DIR / f"{safe_name}.html"
            if cand.exists():
                html_file = str(cand)

        c.execute("""
            INSERT OR REPLACE INTO pages (title, url, categories, text, html_file, json_file, scraped_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (title, url, json.dumps(clean_cats, ensure_ascii=False), text, html_file, str(pf), scraped_at))

        # Map images
        preview_img = None
        for img in images:
            img_url = img.get("url", "")
            img_name = img.get("name", "")
            if not img_url:
                continue

            local_filename = None
            filename_from_url = Path(unquote(img_url)).name
            if filename_from_url.lower() in local_images:
                local_filename = f"data/images/{local_images[filename_from_url.lower()]}"
            elif img_name and img_name.lower() in local_images:
                local_filename = f"data/images/{local_images[img_name.lower()]}"

            image_mappings.append((title, img_name, img_url, local_filename))

            if not preview_img:
                name_lower = (img_name or filename_from_url).lower()
                if not any(skip in name_lower for skip in ["button", "arrow", "logo", "bullet", "icon", "badge", "bar"]):
                    preview_img = f"/images_asset/{local_filename.split('/')[-1]}" if local_filename else img_url

        display_title = rebrand_text(title)
        snippet = rebrand_text(text[:250].strip().replace("\n", " ")) if text else ""

        page_summary = {
            "title": title,
            "display_title": display_title,
            "type": page_type,
            "categories": clean_cats,
            "snippet": snippet,
            "image": preview_img,
            "images_count": len(images),
            "links_count": len(links),
        }
        pages_index.append(page_summary)

        full_pages[title] = {
            "title": title,
            "display_title": display_title,
            "categories": clean_cats,
            "text": rebrand_text(text),
            "images": images,
            "links": links,
            "type": page_type,
            "scraped_at": scraped_at,
        }

        for cat in clean_cats:
            categories_map[cat] = categories_map.get(cat, 0) + 1

        kept_count += 1

    c.executemany("""
        INSERT INTO images (page_title, image_name, image_url, local_file)
        VALUES (?, ?, ?, ?)
    """, image_mappings)

    conn.commit()
    conn.close()

    print(f"Dataset complete: Kept {kept_count} pages, Excluded {excluded_count} pages.")

    sorted_categories = sorted(
        [{"name": k, "count": v} for k, v in categories_map.items()],
        key=lambda x: x["count"],
        reverse=True
    )

    with open(PUBLIC_DATA_DIR / "pages_index.json", "w", encoding="utf-8") as f:
        json.dump(pages_index, f, indent=2, ensure_ascii=False)

    with open(PUBLIC_DATA_DIR / "full_pages.json", "w", encoding="utf-8") as f:
        json.dump(full_pages, f, indent=2, ensure_ascii=False)

    with open(PUBLIC_DATA_DIR / "categories.json", "w", encoding="utf-8") as f:
        json.dump(sorted_categories, f, indent=2, ensure_ascii=False)

    print("Saved pages_index.json, full_pages.json, categories.json successfully.")

if __name__ == "__main__":
    main()
