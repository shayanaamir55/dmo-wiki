import argparse
import json
import logging
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

from bs4 import BeautifulSoup
from DrissionPage import ChromiumPage
from tqdm import tqdm

# ============================================================
# CONFIGURATION
# ============================================================

BASE_URL = "https://dmowiki.com"
DATA_DIR = Path("data")
PAGES_DIR = DATA_DIR / "pages"
IMAGES_DIR = DATA_DIR / "images"
HTML_DIR = DATA_DIR / "raw_html"

DB_FILE = DATA_DIR / "database.sqlite"
PROGRESS_FILE = Path("progress.json")

# Default is full crawl; use --limit 5 for a quick test.
TEST_LIMIT = None

REQUEST_DELAY = 1.0
MAX_RETRIES = 4

# ============================================================
# DIRECTORIES
# ============================================================

for directory in [
    DATA_DIR,
    PAGES_DIR,
    IMAGES_DIR,
    HTML_DIR,
    Path("logs"),
]:
    directory.mkdir(parents=True, exist_ok=True)

# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    filename="logs/scraper.log",
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

console = logging.StreamHandler()
console.setLevel(logging.INFO)
logging.getLogger().addHandler(console)

# ============================================================
# DATABASE
# ============================================================

def init_database():
    connection = sqlite3.connect(DB_FILE, timeout=60.0)

    cursor = connection.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT UNIQUE,
            url TEXT,
            page_id TEXT,
            namespace INTEGER,
            categories TEXT,
            text TEXT,
            html_file TEXT,
            json_file TEXT,
            scraped_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_title TEXT,
            target_title TEXT,
            target_url TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_title TEXT,
            image_name TEXT,
            image_url TEXT,
            local_file TEXT
        )
    """)

    connection.commit()
    return connection

# ============================================================
# PROGRESS
# ============================================================

def load_progress():
    if not PROGRESS_FILE.exists():
        return {"completed": [], "failed": []}

    try:
        with open(PROGRESS_FILE, "r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        return {"completed": [], "failed": []}


def save_progress(progress):
    temporary_file = PROGRESS_FILE.with_suffix(".tmp")
    with open(temporary_file, "w", encoding="utf-8") as file:
        json.dump(progress, file, indent=2, ensure_ascii=False)
    temporary_file.replace(PROGRESS_FILE)

# ============================================================
# CLEAN FILENAME
# ============================================================

def safe_filename(name):
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = name.strip()
    if not name:
        name = "untitled"
    return name[:180]

# ============================================================
# PAGE TITLE DISCOVERY
# ============================================================

def normalize_title_from_href(href):
    if not href or href.startswith("#"):
        return None

    href = href.strip()

    if href.startswith("http://") or href.startswith("https://"):
        parsed = urlparse(href)
        if parsed.netloc and parsed.netloc != urlparse(BASE_URL).netloc:
            return None
        href = parsed.path

    if href.startswith("/index.php?"):
        params = parse_qs(urlparse(href).query)
        title = params.get("title", [None])[0]
        if title:
            return unquote(title).replace("_", " ")
        return None

    if "/wiki/" in href:
        candidate = href.split("/wiki/", 1)[1]
        candidate = candidate.split("?", 1)[0].split("#", 1)[0]
        return unquote(candidate).replace("_", " ")

    if href.startswith("/"):
        candidate = href.lstrip("/").split("?", 1)[0].split("#", 1)[0]
        if candidate and candidate not in {"index.php", "Main_Page", "Special:Search"}:
            return unquote(candidate).replace("_", " ")

    return None


def wait_for_cloudflare(page, timeout=30):
    start = time.time()
    while "Just a moment" in page.title and time.time() - start < timeout:
        time.sleep(1)


def get_all_pages(page, limit=None):
    logging.info("Discovering article list from Special:AllPages...")
    pages = []
    seen = set()

    current_url = f"{BASE_URL}/Special:AllPages"

    while True:
        try:
            page.get(current_url)
            wait_for_cloudflare(page)
            time.sleep(1.5)
        except Exception as error:
            logging.exception("Failed to load Special:AllPages page (%s): %s", current_url, error)
            break

        soup = BeautifulSoup(page.html, "lxml")
        content_area = soup.select_one("#mw-content-text")
        if not content_area:
            break

        anchors = content_area.select("li a[href]")
        for element in anchors:
            text = element.get_text(" ", strip=True)
            href = element.get("href", "")

            if not text or href.startswith("#"):
                continue

            if re.match(r"^(Next page|Previous page|Main Page|Discussion|Search|All pages)$", text, re.IGNORECASE):
                continue

            title = normalize_title_from_href(href) or text

            if not title:
                continue

            title = title.strip()
            if title in seen:
                continue

            if ":" in title:
                continue

            pages.append({"title": title, "pageid": None, "ns": 0})
            seen.add(title)

            if limit and len(pages) >= limit:
                logging.info("Reached title discovery limit of %s.", limit)
                return pages

        next_a = None
        for a in content_area.select("a[href*='Special:AllPages']"):
            if "Next page" in a.get_text():
                next_a = a
                break

        if not next_a or not next_a.get("href"):
            break

        current_url = urljoin(BASE_URL, next_a["href"])

    logging.info("Found %s page titles via browser crawl.", len(pages))
    return pages

# ============================================================
# PAGE CONTENT EXTRACTION
# ============================================================

def extract_page_data(page_info, html):
    title = page_info["title"]
    soup = BeautifulSoup(html, "lxml")

    text = soup.get_text("\n", strip=True)

    categories = []
    for element in soup.select("#catlinks a, .mw-normal-catlinks a, .catlinks a"):
        category = element.get_text(" ", strip=True)
        if category and category not in categories:
            categories.append(category)

    links = []
    seen_links = set()
    for element in soup.select("#bodyContent a[href]"):
        href = element.get("href", "")
        normalized = normalize_title_from_href(href)
        if not normalized or normalized in seen_links or ":" in normalized:
            continue
        seen_links.add(normalized)
        links.append({
            "title": normalized,
            "url": urljoin(BASE_URL, href),
        })

    external_links = []
    for element in soup.select("#bodyContent a[href]"):
        href = element.get("href", "")
        if href.startswith("http://") or href.startswith("https://"):
            external_links.append(href)

    images = []
    for image in soup.select("#bodyContent img[src]"):
        src = image.get("src", "")
        if not src or src.startswith("data:"):
            continue
        image_name = image.get("alt") or Path(urlparse(src).path).name or "image"
        images.append({
            "name": unquote(image_name).replace("_", " "),
            "url": src,
            "local_file": None,
        })

    return {
        "title": title,
        "page_id": page_info.get("pageid") or "browser",
        "namespace": page_info.get("ns", 0),
        "url": urljoin(BASE_URL, quote(title.replace(" ", "_"), safe="_/:()![]?&=%-")),
        "text": text,
        "html": html,
        "categories": categories,
        "links": links,
        "external_links": external_links,
        "images": images,
    }

# ============================================================
# SAVE PAGE
# ============================================================

def save_page(connection, page_data):
    title = page_data["title"]
    filename = safe_filename(title)
    html_file = HTML_DIR / f"{filename}.html"
    json_file = PAGES_DIR / f"{filename}.json"

    with open(html_file, "w", encoding="utf-8") as file:
        file.write(page_data["html"])

    json_data = {
        "title": page_data["title"],
        "page_id": page_data["page_id"],
        "namespace": page_data["namespace"],
        "url": page_data["url"],
        "text": page_data["text"],
        "categories": page_data["categories"],
        "links": page_data["links"],
        "external_links": page_data["external_links"],
        "images": page_data["images"],
    }

    with open(json_file, "w", encoding="utf-8") as file:
        json.dump(json_data, file, indent=2, ensure_ascii=False)

    cursor = connection.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO pages (
            title,
            url,
            page_id,
            namespace,
            categories,
            text,
            html_file,
            json_file,
            scraped_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
    """, (
        page_data["title"],
        page_data["url"],
        str(page_data["page_id"]),
        page_data["namespace"],
        json.dumps(page_data["categories"], ensure_ascii=False),
        page_data["text"],
        str(html_file),
        str(json_file),
    ))

    cursor.execute("DELETE FROM links WHERE source_title = ?", (title,))
    for link in page_data["links"]:
        cursor.execute("""
            INSERT INTO links (source_title, target_title, target_url)
            VALUES (?, ?, ?)
        """, (title, link["title"], link["url"]))

    cursor.execute("DELETE FROM images WHERE page_title = ?", (title,))
    for image in page_data["images"]:
        cursor.execute("""
            INSERT INTO images (page_title, image_name, image_url, local_file)
            VALUES (?, ?, ?, ?)
        """, (title, image["name"], image["url"], image["local_file"]))

    connection.commit()

# ============================================================
# MAIN SCRAPER
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="DMO wiki browser-based scraper")
    parser.add_argument("--limit", type=int, default=TEST_LIMIT, help="Limit the number of pages to scrape; default is all pages")
    args = parser.parse_args()

    print()
    print("=" * 60)
    print("DMO WIKI BROWSER SCRAPER")
    print("=" * 60)
    print()

    connection = init_database()
    progress = load_progress()
    completed = set(progress.get("completed", []))
    failed = set(progress.get("failed", []))

    page = ChromiumPage()

    try:
        pages = get_all_pages(page, limit=args.limit)
        if not pages:
            logging.error("No pages were found.")
            return

        print(f"Pages queued: {len(pages)}")

        for index, page_info in enumerate(tqdm(pages, desc="Scraping pages"), start=1):
            title = page_info["title"]
            if title in completed:
                continue

            logging.info("[%s/%s] %s", index, len(pages), title)

            url = f"{BASE_URL}/index.php?title={quote(title.replace(' ', '_'))}"
            try:
                page.get(url)
                wait_for_cloudflare(page)
                time.sleep(1.0)
                html = page.html
            except Exception as error:
                logging.exception("Browser navigation failed for %s: %s", title, error)
                failed.add(title)
                progress["failed"] = list(failed)
                save_progress(progress)
                continue

            try:
                page_data = extract_page_data(page_info, html)
                save_page(connection, page_data)
                completed.add(title)
                progress["completed"] = list(completed)
                progress["failed"] = list(failed)
                save_progress(progress)
            except Exception as error:
                logging.exception("Error processing %s: %s", title, error)
                failed.add(title)
                progress["failed"] = list(failed)
                save_progress(progress)

            time.sleep(REQUEST_DELAY)

    finally:
        page.quit()

    connection.close()

    print()
    print("=" * 60)
    print("SCRAPING FINISHED")
    print("=" * 60)
    print(f"Completed: {len(completed)}")
    print(f"Failed:    {len(failed)}")
    print(f"Database:  {DB_FILE}")
    print()


if __name__ == "__main__":
    main()

