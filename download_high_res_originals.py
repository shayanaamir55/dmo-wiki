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

def get_cf_session():
    print("Obtaining Cloudflare clearance...")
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


def get_original_url_and_filename(image_url):
    parsed = urlparse(image_url)
    path = parsed.path

    # Check if it is a thumbnail path: /images/thumb/a/a9/Renamon.png/250px-Renamon.png
    if "/images/thumb/" in path:
        # Reconstruct original path by removing "/thumb/" and the trailing "/<size>px-<filename>"
        match = re.match(r'^/images/thumb/(.+)/[^/]+$', path)
        if match:
            original_path = f"/images/{match.group(1)}"
            filename = Path(original_path).name
            return original_path, unquote(filename).replace("_", " ")

    # Otherwise, it's already an original path or static asset
    filename = Path(path).name
    return path, unquote(filename).replace("_", " ")


def download_original_image(session, row):
    image_url = row[0]
    original_path, filename = get_original_url_and_filename(image_url)
    if not filename:
        return image_url, None, False

    local_path = IMAGES_DIR / filename
    full_url = urljoin(BASE_URL, original_path)

    try:
        res = session.get(full_url, timeout=15)
        if res.status_code == 200 and len(res.content) > 0:
            with open(local_path, "wb") as f:
                f.write(res.content)
            return image_url, str(local_path), True
        else:
            # Fallback to downloading the thumbnail itself if original is not accessible
            thumb_path = IMAGES_DIR / Path(urlparse(image_url).path).name
            res_thumb = session.get(urljoin(BASE_URL, image_url), timeout=15)
            if res_thumb.status_code == 200 and len(res_thumb.content) > 0:
                with open(thumb_path, "wb") as f:
                    f.write(res_thumb.content)
                return image_url, str(thumb_path), True
            return image_url, None, False
    except Exception:
        return image_url, None, False


def main():
    print("Scanning database for unique images...")
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()

    c.execute("SELECT DISTINCT image_url FROM images WHERE image_url IS NOT NULL AND image_url != ''")
    rows = c.fetchall()
    print(f"Found {len(rows)} image URLs in database.")

    session = get_cf_session()

    success = 0
    failed = 0

    print("Downloading high-res originals...")
    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = {executor.submit(download_original_image, session, r): r[0] for r in rows}
        for future in tqdm(as_completed(futures), total=len(rows), desc="Downloading original images"):
            url, local_path, ok = future.result()
            if ok and local_path:
                success += 1
                # Update all entries in the images table mapping this URL to the correct file on disk
                c.execute("UPDATE images SET local_file = ?, image_name = ? WHERE image_url = ?",
                          (local_path, Path(local_path).name, url))
            else:
                failed += 1

    conn.commit()
    conn.close()

    print(f"High-res original images download complete. Successfully saved: {success}, Failed: {failed}")


if __name__ == "__main__":
    main()
