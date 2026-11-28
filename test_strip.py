import json
from bs4 import BeautifulSoup
from urllib.parse import unquote
import sys

# Load full pages
with open("web_app/public/data/full_pages.json", "r") as f:
    FULL_PAGES = json.load(f)

with open("data/raw_html/Main Page.html", "r") as f:
    soup = BeautifulSoup(f.read(), "html.parser")

to_remove = set()
for a in soup.find_all("a", href=True):
    href = a.get("href")
    if not href: continue
    if href.startswith("/") and not href.startswith("/images") and not href.startswith("/styles"):
        page_title = unquote(href.lstrip("/")).replace("_", " ").strip()
        if page_title.startswith("index.php?title="):
            page_title = page_title.split("=")[1].split("&")[0].replace("_", " ")
            
        if page_title and page_title not in FULL_PAGES and page_title != "Main Page":
            parent_td = a.find_parent("td")
            if parent_td:
                to_remove.add(parent_td)
            else:
                parent_li = a.find_parent("li")
                if parent_li:
                    to_remove.add(parent_li)
                else:
                    to_remove.add(a)

print(f"Elements to remove: {len(to_remove)}")
for el in to_remove:
    el.decompose()

print("Abbadomon present:", "Abbadomon" in str(soup))
