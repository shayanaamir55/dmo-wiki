import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import requests
from DrissionPage import ChromiumPage
from tqdm import tqdm

BASE_URL = "https://dmowiki.com"
DATA_DIR = Path("data")
IMAGES_DIR = DATA_DIR / "images"
DB_FILE = DATA_DIR / "database.sqlite"

IMAGES_DIR.mkdir(parents=True, exist_ok=True)


def get_cf_session():
    print("Obtaining Cloudflare clearance for image correction...")
    page = ChromiumPage()
    try:
        page.get(f"{BASE_URL}/Main_Page")
        page.wait(3)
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
    print("Cloudflare session ready.")
    return session


def get_correct_filename_from_url(url):
    path = urlparse(url).path
    filename = Path(path).name
    if not filename:
        return None
    return unquote(filename).replace("_", " ")


def download_image_file(session, url):
    filename = get_correct_filename_from_url(url)
    if not filename:
        return url, None, False

    local_path = IMAGES_DIR / filename
    if local_path.exists() and local_path.stat().st_size > 0:
        return url, str(local_path), True

    full_url = urljoin(BASE_URL, url)
    try:
        res = session.get(full_url, timeout=15)
        if res.status_code == 200 and len(res.content) > 0:
            with open(local_path, "wb") as f:
                f.write(res.content)
            return url, str(local_path), True
        else:
            return url, None, False
    except Exception:
        return url, None, False


def main():
    print("Scanning database for all unique image URLs...")
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    c.execute("SELECT DISTINCT image_url FROM images WHERE image_url IS NOT NULL AND image_url != ''")
    urls = [r[0] for r in c.fetchall()]
    print(f"Found {len(urls)} unique image URLs.")

    session = get_cf_session()

    success = 0
    failed = 0

    print("Downloading/Verifying all images under their correct URL-based filenames...")
    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = {executor.submit(download_image_file, session, url): url for url in urls}
        for future in tqdm(as_completed(futures), total=len(urls), desc="Correcting images"):
            url, local_path, ok = future.result()
            if ok and local_path:
                success += 1
                # Update database mapping with the correct filename
                c.execute("UPDATE images SET local_file = ?, image_name = ? WHERE image_url = ?", 
                          (local_path, Path(local_path).name, url))
            else:
                failed += 1

    conn.commit()
    conn.close()

    print(f"Image correction complete. Correctly mapped: {success}, Failed: {failed}")


if __name__ == "__main__":
    main()
