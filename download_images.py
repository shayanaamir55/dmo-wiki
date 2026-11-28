import logging
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import requests
from DrissionPage import ChromiumPage
from tqdm import tqdm

# ============================================================
# CONFIGURATION
# ============================================================

BASE_URL = "https://dmowiki.com"
DATA_DIR = Path("data")
IMAGES_DIR = DATA_DIR / "images"
DB_FILE = DATA_DIR / "database.sqlite"

MAX_WORKERS = 16
REQUEST_TIMEOUT = 20

IMAGES_DIR.mkdir(parents=True, exist_ok=True)
Path("logs").mkdir(parents=True, exist_ok=True)

# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    filename="logs/image_downloader.log",
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

# ============================================================
# UTILITIES
# ============================================================

def safe_filename(name):
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    name = name.strip()
    if not name:
        name = "image"
    return name[:180]


def get_cf_session():
    """Launch Chromium via DrissionPage to obtain Cloudflare clearance cookies."""
    print("Obtaining Cloudflare session clearance...")
    page = ChromiumPage()
    try:
        page.get(f"{BASE_URL}/Special:AllPages")
        start = time.time()
        while "Just a moment" in page.title and time.time() - start < 30:
            time.sleep(1)

        cookies = {c["name"]: c["value"] for c in page.cookies()}
        user_agent = page.user_agent
    finally:
        page.quit()

    session = requests.Session()
    session.headers.update({
        "User-Agent": user_agent,
        "Referer": BASE_URL + "/",
    })
    session.cookies.update(cookies)
    print("Cloudflare clearance obtained successfully.")
    return session


def download_single_image(session, row):
    image_name, image_url = row
    full_url = urljoin(BASE_URL, image_url)

    parsed_path = Path(urlparse(image_url).path)
    file_ext = parsed_path.suffix if parsed_path.suffix else ".png"

    clean_name = safe_filename(image_name)
    if not clean_name.endswith(file_ext):
        filename = f"{clean_name}{file_ext}"
    else:
        filename = clean_name

    local_path = IMAGES_DIR / filename

    # Avoid overwriting distinct files with identical names
    counter = 1
    while local_path.exists() and local_path.stat().st_size == 0:
        local_path.unlink()

    while local_path.exists():
        stem = Path(filename).stem
        local_path = IMAGES_DIR / f"{stem}_{counter}{file_ext}"
        counter += 1

    try:
        res = session.get(full_url, timeout=REQUEST_TIMEOUT)
        if res.status_code == 200 and len(res.content) > 0:
            with open(local_path, "wb") as f:
                f.write(res.content)
            return image_url, str(local_path), True
        else:
            logging.warning("HTTP %s for image %s", res.status_code, full_url)
            return image_url, None, False
    except Exception as err:
        logging.error("Failed to download %s: %s", full_url, err)
        return image_url, None, False


def main():
    print()
    print("=" * 60)
    print("DMO WIKI IMAGE DOWNLOADER")
    print("=" * 60)
    print()

    session = get_cf_session()

    connection = sqlite3.connect(DB_FILE, check_same_thread=False)
    cursor = connection.cursor()

    cursor.execute("""
        SELECT DISTINCT image_name, image_url
        FROM images
        WHERE image_url IS NOT NULL AND image_url != '' AND (local_file IS NULL OR local_file = '')
    """)
    rows = cursor.fetchall()
    print(f"Pending image downloads in DB: {len(rows)}")

    if not rows:
        print("No pending images to download.")
        return

    success_count = 0
    fail_count = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(download_single_image, session, row): row for row in rows}

        for future in tqdm(as_completed(futures), total=len(rows), desc="Downloading images"):
            image_url, local_file, ok = future.result()
            if ok and local_file:
                success_count += 1
                cursor.execute("""
                    UPDATE images
                    SET local_file = ?
                    WHERE image_url = ?
                """, (local_file, image_url))
                if success_count % 50 == 0:
                    connection.commit()
            else:
                fail_count += 1

    connection.commit()
    connection.close()

    print()
    print("=" * 60)
    print("IMAGE DOWNLOAD FINISHED")
    print("=" * 60)
    print(f"Downloaded: {success_count}")
    print(f"Failed:     {fail_count}")
    print()


if __name__ == "__main__":
    main()
