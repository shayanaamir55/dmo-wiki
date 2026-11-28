import json
import sqlite3
from pathlib import Path

from filter_database import prune_deleted_references, should_remove_page

DB_FILE = Path("data/database.sqlite")
OUTPUT_DIR = Path("web_app/public/data")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def clean_text_branding(text):
    if not text:
        return ""
    text = text.replace("Digimon Masters Online Wiki", "Digimon Masters Reborn Wiki")
    text = text.replace("Digimon Masters Online", "Digimon Masters Reborn")
    text = text.replace("DMO Wiki", "DMR Wiki")
    text = text.replace("DMO", "DMR")
    return text

def main():
    print("Compiling site data for Digimon Masters Reborn Wiki...")

    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    c.execute("""
        SELECT title, url, categories, text, html_file, json_file, scraped_at
        FROM pages
    """)

    pages_index = []
    full_pages = {}
    categories_map = {}

    # Main Page is intentionally excluded to match the requested trimmed dataset.
    for row in c.fetchall():
        title, url, cats_json, text, html_file, json_file, scraped_at = row
        
        try:
            categories = json.loads(cats_json) if cats_json else []
        except Exception:
            categories = []

        # Filter out generic category meta labels
        clean_cats = [c for c in categories if c not in ("Categories", "Pages with broken file links")]

        if should_remove_page(title, clean_cats, text):
            continue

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
        elif "item" in cats_lower or "items" in cats_lower:
            page_type = "item"
        elif "maps" in cats_lower or "map" in cats_lower:
            page_type = "map"
        elif "main quest" in cats_lower or "sub quest" in cats_lower or "daily quest" in cats_lower:
            page_type = "quest"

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

    print(f"Total pages processed: {len(pages_index)}")

    # Sort categories by count
    sorted_categories = sorted(
        [{"name": k, "count": v} for k, v in categories_map.items()],
        key=lambda x: x["count"],
        reverse=True
    )

    # Save index.json
    with open(OUTPUT_DIR / "pages_index.json", "w", encoding="utf-8") as f:
        json.dump(pages_index, f, indent=2, ensure_ascii=False)

    # Save categories.json
    with open(OUTPUT_DIR / "categories.json", "w", encoding="utf-8") as f:
        json.dump(sorted_categories, f, indent=2, ensure_ascii=False)

    # Save full pages dictionary
    with open(OUTPUT_DIR / "full_pages.json", "w", encoding="utf-8") as f:
        json.dump(full_pages, f, indent=2, ensure_ascii=False)

    print("Data compilation completed successfully.")

if __name__ == "__main__":
    main()
