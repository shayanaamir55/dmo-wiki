import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from DrissionPage import ChromiumPage
from tqdm import tqdm

BASE_URL = "https://dmowiki.com"
DATA_DIR = Path("data")
RAW_HTML_DIR = DATA_DIR / "raw_html"
IMAGES_DIR = DATA_DIR / "images"

IMAGES_DIR.mkdir(parents=True, exist_ok=True)


def get_cf_session():
    print("Obtaining Cloudflare clearance for image downloader...")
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


def scan_all_missing_images():
    existing_files = {f.name.lower() for f in IMAGES_DIR.glob("*")}
    missing_srcs = set()

    for html_file in RAW_HTML_DIR.glob("*.html"):
        try:
            with open(html_file, "r", encoding="utf-8", errors="ignore") as f:
                soup = BeautifulSoup(f.read(), "lxml")
                for img in soup.find_all("img"):
                    src = img.get("src")
                    if not src or src.startswith("data:"):
                        continue
                    fname = Path(urlparse(src).path).name.lower()
                    if fname and fname not in existing_files:
                        missing_srcs.add(src)
        except Exception:
            pass

    return list(missing_srcs)


def download_img(session, src):
    full_url = urljoin(BASE_URL, src)
    filename = Path(urlparse(src).path).name
    if not filename:
        return src, False

    filename = unquote(filename).replace("_", " ")
    local_path = IMAGES_DIR / filename

    if local_path.exists() and local_path.stat().st_size > 0:
        return src, True

    try:
        res = session.get(full_url, timeout=15)
        if res.status_code == 200 and len(res.content) > 0:
            with open(local_path, "wb") as f:
                f.write(res.content)
            return src, True
        else:
            return src, False
    except Exception:
        return src, False


def main():
    print("Scanning all raw HTML pages for missing images...")
    missing = scan_all_missing_images()
    print(f"Total missing image assets identified: {len(missing)}")

    if not missing:
        print("No missing images found.")
        return

    session = get_cf_session()

    success = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=16) as executor:
        futures = {executor.submit(download_img, session, src): src for src in missing}
        for future in tqdm(as_completed(futures), total=len(missing), desc="Downloading missing images"):
            src, ok = future.result()
            if ok:
                success += 1
            else:
                failed += 1

    print(f"Finished downloading missing images. Downloaded: {success}, Failed: {failed}")


if __name__ == "__main__":
    main()
