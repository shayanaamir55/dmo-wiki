import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path

DB_FILE = Path("data/database.sqlite")
PUBLIC_DATA_DIR = Path("web_app/public/data")
CUTOFF_DATE = datetime(2018, 11, 19).date()

# List of Digimon ranks and specific names to remove (post-Omegamon X content)
REMOVE_RANKS = ["Digimon Rank U", "Digimon Rank U+", "Digimon Rank SSS+", "Digimon Rank SS", "Digimon Rank S", "Digimon Rank A+"]
KEEP_SSS_PLUS = ["Omegamon X", "OX"]

# Royal Knights & others released after Omegamon X (SSS/SS+/SS)
REMOVE_POST_OX_DIGIMON = [
    "Jesmon X", "Gankoomon X", "Sleipmon X", "Duftmon X", "Dynasmon X",
    "Craniamon X", "Craniummon X", "UlforceVeedramon X", "LordKnightmon X",
    "Examon X", "Beelzemon X", "Chaosdramon X", "Mastemon", "DarknessBagramon",
    "Shoutmon DX", "Shoutmon X7", "Chaosmon", "Shinmon", "Abbadomon", "Rafflesimon",
    "Aegisdramon", "RustTyrannomon", "Gandamon", "Gammamon", "Jellymon", "Angoramon",
    "Leopardmon X", "Mummymon X", "Paildramon X", "Bagramon", "Zhuqiaomon", "Sefirotmon",
    "KaiserGreymon", "Machinedramon X", "Imperialdramon Fighter Mode", "Imperialdramon Paladin Mode",
    "WarGreymon X"
]

REMOVED_REFERENCE_TITLES = tuple(sorted(
    set(
        [
            "Main Page",
            "Main page",
            "Amplification Booster",
            "Amplification Booster +100%",
            "Amplification Booster +200%",
            "Amplification Booster +300%",
            "Amplification Booster +500%",
            "Amplification Booster +1000%",
            *REMOVE_POST_OX_DIGIMON,
        ]
    ),
    key=lambda item: len(item),
    reverse=True,
))


def parse_last_edited_date(text):
    if not text:
        return None
    match = re.search(r"This page was last edited on\s+(.+?)(?:, at\s+\d{2}:\d{2}|\.)", text, re.I)
    if not match:
        return None
    raw = match.group(1).strip()
    for fmt in ("%d %B %Y", "%d %B %Y, at %H:%M"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def clean_text_branding(text):
    if not text:
        return ""
    text = text.replace("Digimon Masters Online Wiki", "Digimon Master Reborn Wiki")
    text = text.replace("Digimon Masters Online", "Digimon Master Reborn")
    text = text.replace("DMO Wiki", "DMR Wiki")
    text = text.replace("DMO", "DMR")
    return text

def _matches_removed_reference(value):
    if value is None:
        return False
    normalized = str(value).strip().lower()
    if not normalized:
        return False
    return any(marker.lower() in normalized for marker in REMOVED_REFERENCE_TITLES if marker.lower() != "omegamon x")


def prune_deleted_references(images, links):
    cleaned_images = []
    for image in images or []:
        name = image.get("name", "")
        url = image.get("url", "")
        if _matches_removed_reference(name) or _matches_removed_reference(url):
            continue
        cleaned_images.append(image)

    cleaned_links = []
    for link in links or []:
        title = link.get("title", "")
        url = link.get("url", "")
        if _matches_removed_reference(title) or _matches_removed_reference(url):
            continue
        cleaned_links.append(link)

    return cleaned_images, cleaned_links


def should_remove_page(title, categories, text=""):
    title_lower = title.lower().strip()
    cats_lower = [str(c).lower() for c in categories]

    if not title_lower:
        return True

    if title_lower in {"main page", "main_page"}:
        return True

    if "u+" in title_lower or any("digimon rank u+" in c for c in cats_lower) or any("digimon rank u" in c for c in cats_lower):
        return True

    last_edited_date = parse_last_edited_date(text)
    if last_edited_date and last_edited_date > CUTOFF_DATE:
        return True

    # Keep only Omegamon X itself; remove every page that is part of the post-OX branch.
    if title_lower in {"omegamon x", "ox"}:
        return False
    if title_lower.startswith("omegamon"):
        return True
    if title_lower > "omegamon x":
        return True

    # 1. Remove Dungeons (DGs)
    if "instance dungeon" in cats_lower or "instance dungeon" in title_lower or "(instance dungeon)" in title_lower:
        return True

    # 2. Remove Maps
    if "maps" in cats_lower or "map" in cats_lower:
        return True

    # 3. Remove Items generally, including all event-item rows.
    if "item" in cats_lower or "items" in cats_lower:
        return True

    # 4. Remove Item endings
    item_endings = ["coin", "ticket", "box", "package", "egg", "gift", "coupon", "cube", "ring", "necklace", "earring", "bracelet", "consumable", "seal card", "seal", "seals"]
    if any(title_lower.endswith(ending) for ending in item_endings):
        return True

    # 5. Remove event pages and event-only content
    if any(token in title_lower for token in ["event", "(event)", "event item", "log-in event", "attendance", "daily reward"]) or "collectable" in title_lower:
        return True

    # 6. Remove post-Omegamon X Digimon and associated content.
    for cat in categories:
        cat_lower = str(cat).lower()
        if cat_lower in {c.lower() for c in REMOVE_RANKS}:
            return True
        if cat_lower == "digimon rank sss+" and title_lower not in {"omegamon x", "ox"}:
            return True

    for name in REMOVE_POST_OX_DIGIMON:
        if name.lower() in title_lower:
            return True

    post_ox_keywords = ["awaken", "extreme", "shin", "burst mode", "royal knights", "x-antibody", "mega x", "omni", "alter-b", "alter-s"]
    if any(keyword in title_lower for keyword in post_ox_keywords):
        if "omegamon x" in title_lower:
            return False
        return True

    if any(keyword in title_lower for keyword in ["bond of bravery", "bond of friendship", "yuki no kizuna", "yujo no kizuna"]):
        return True

    return False

def main():
    print("Filtering database to remove post-Omegamon X Digimon, DGs, maps, items, and event items...")

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    c.execute("""
        SELECT title, url, categories, text, html_file, json_file, scraped_at
        FROM pages
    """)

    pages_index = []
    full_pages = {}
    categories_map = {}

    removed_count = 0
    kept_count = 0

    rows = c.fetchall()
    for row in rows:
        title, url, cats_json, text, html_file, json_file, scraped_at = row
        
        try:
            categories = json.loads(cats_json) if cats_json else []
        except Exception:
            categories = []

        # Filter categories
        clean_cats = [c for c in categories if c not in ("Categories", "Pages with broken file links")]

        # Determine if this page should be removed
        if should_remove_page(title, clean_cats, text):
            removed_count += 1
            # Delete from SQLite database as well to keep it perfectly clean
            c.execute("DELETE FROM pages WHERE title = ?", (title,))
            c.execute("DELETE FROM links WHERE source_title = ?", (title,))
            c.execute("DELETE FROM images WHERE page_title = ?", (title,))
            continue

        kept_count += 1

        # Read JSON file if available to get images and links
        images = []
        links = []
        if json_file and Path(json_file).exists():
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    pdata = json.load(f)
                    images = pdata.get("images", [])
                    links = pdata.get("links", [])
                images, links = prune_deleted_references(images, links)
            except Exception:
                pass

        # Rebrand text
        clean_title = clean_text_branding(title)
        snippet = clean_text_branding(text[:300]) if text else ""

        # Classify page type
        page_type = "article"
        cats_lower = [c.lower() for c in clean_cats]
        if "digimon" in cats_lower or "mercenary digimon" in cats_lower:
            page_type = "digimon"

        # Image preview
        preview_img = None
        for img in images:
            img_name = img.get("name", "").lower()
            if not any(skip in img_name for skip in ["button", "icon", "arrow", "logo", "bullet"]):
                preview_img = img.get("url")
                break

        page_summary = {
            "title": title,
            "display_title": clean_title,
            "type": page_type,
            "categories": clean_cats,
            "snippet": snippet,
            "image": preview_img,
            "images_count": len(images),
            "links_count": len(links),
        }

        pages_index.append(page_summary)

        # Map categories
        for cat in clean_cats:
            if cat not in categories_map:
                categories_map[cat] = 0
            categories_map[cat] += 1

        # Store full page entry
        full_pages[title] = {
            "title": title,
            "display_title": clean_title,
            "categories": clean_cats,
            "text": clean_text_branding(text),
            "images": images,
            "links": links,
            "type": page_type,
            "scraped_at": scraped_at,
        }

    conn.commit()
    conn.close()

    print(f"Filtering complete. Kept: {kept_count}, Removed: {removed_count}")

    # Sort categories by count
    sorted_categories = sorted(
        [{"name": k, "count": v} for k, v in categories_map.items()],
        key=lambda x: x["count"],
        reverse=True
    )

    # Save index.json
    with open(PUBLIC_DATA_DIR / "pages_index.json", "w", encoding="utf-8") as f:
        json.dump(pages_index, f, indent=2, ensure_ascii=False)

    # Save categories.json
    with open(PUBLIC_DATA_DIR / "categories.json", "w", encoding="utf-8") as f:
        json.dump(sorted_categories, f, indent=2, ensure_ascii=False)

    # Save full pages dictionary
    with open(PUBLIC_DATA_DIR / "full_pages.json", "w", encoding="utf-8") as f:
        json.dump(full_pages, f, indent=2, ensure_ascii=False)

    print("Filtered datasets generated successfully.")

if __name__ == "__main__":
    main()
