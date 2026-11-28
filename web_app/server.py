import http.server
import json
import os
import re
import socketserver
import sqlite3
import sys
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

BASE_DIR = Path(__file__).parent.resolve()
ROOT_DIR = BASE_DIR.parent.resolve()
sys.path.insert(0, str(ROOT_DIR))

from page_transformer import transform_page_html, render_search_results_page, is_excluded_page, get_page_icon

PORT = int(os.environ.get("PORT", 8080))
DATA_IMAGES_DIR = (ROOT_DIR / "data" / "images").resolve()
DB_FILE = (ROOT_DIR / "data" / "database.sqlite").resolve()
STYLES_DIR = (BASE_DIR / "public" / "styles").resolve()
PUBLIC_DATA_DIR = (BASE_DIR / "public" / "data").resolve()

PAGES_INDEX = []
def load_pages_index():
    global PAGES_INDEX
    try:
        with open(PUBLIC_DATA_DIR / "pages_index.json", "r", encoding="utf-8") as f:
            PAGES_INDEX = json.load(f)
    except Exception:
        pass

load_pages_index()

EXACT_IMAGE_MAP = {}
BASE_IMAGE_MAP = {}

def clean_image_key(name):
    if not name:
        return ""
    s = re.sub(r'^\d+px-', '', name)
    s = unquote(s).lower().replace('_', ' ').strip()
    return s

def refresh_image_files_index():
    global EXACT_IMAGE_MAP, BASE_IMAGE_MAP
    if DATA_IMAGES_DIR.exists():
        for f in DATA_IMAGES_DIR.glob("*"):
            fname = f.name
            fl = fname.lower()
            EXACT_IMAGE_MAP[fl] = fname
            EXACT_IMAGE_MAP[fl.replace('_', ' ')] = fname
            EXACT_IMAGE_MAP[fl.replace(' ', '_')] = fname

            k = clean_image_key(fname)
            if k not in BASE_IMAGE_MAP:
                BASE_IMAGE_MAP[k] = []
            BASE_IMAGE_MAP[k].append(fname)

refresh_image_files_index()

def get_vector_svg_icon(name):
    icons = {
        "menu": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M1 3v2h18V3zm0 8h18V9H1zm0 6h18v-2H1z"/></svg>',
        "appearance": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M10 2a8 8 0 1 0 8 8 8 8 0 0 0-8-8zm0 14a6 6 0 1 1 6-6 6 6 0 0 1-6 6z"/></svg>',
        "listBullet": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M2 4a2 2 0 1 1-2-2 2 2 0 0 1 2 2zm0 6a2 2 0 1 1-2-2 2 2 0 0 1 2 2zm0 6a2 2 0 1 1-2-2 2 2 0 0 1 2 2zm4-11h14v2H6zm0 6h14v2H6zm0 6h14v2H6z"/></svg>',
        "search": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M12.2 13.6a7 7 0 1 1 1.4-1.4l5.4 5.4-1.4 1.4zM3 8a5 5 0 1 0 10 0A5 5 0 0 0 3 8z"/></svg>',
        "ellipsis": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><circle cx="4" cy="10" r="2"/><circle cx="10" cy="10" r="2"/><circle cx="16" cy="10" r="2"/></svg>',
        "bell": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M16 14v-4a6 6 0 1 0-12 0v4L2 16h16zM8 17a2 2 0 0 0 4 0z"/></svg>',
        "tray": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M2 3h16v14H2zm2 2v8h3a3 3 0 0 0 6 0h3V5z"/></svg>',
        "userAvatar": '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><circle cx="10" cy="6" r="4"/><path d="M2 18a8 8 0 0 1 16 0z"/></svg>',
    }
    return icons.get(name, '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20"><path d="M10 2a8 8 0 1 0 8 8 8 8 0 0 0-8-8z"/></svg>')

RESOLVED_IMAGE_PATH_CACHE = {}
FILE_BYTES_CACHE = {}

def resolve_local_image_path(path):
    if path in RESOLVED_IMAGE_PATH_CACHE:
        return RESOLVED_IMAGE_PATH_CACHE[path]

    parsed = unquote(urlparse(path).path.split('?')[0])
    filename = Path(parsed).name
    if not filename:
        return None

    filename_lower = filename.lower().strip()
    if filename_lower in ("logo.png", "favicon.ico") or "/skins/dmo/logo.png" in path.lower():
        logo_file = STYLES_DIR / "logo.png"
        if logo_file.exists():
            RESOLVED_IMAGE_PATH_CACHE[path] = logo_file
            return logo_file

    # 1. Exact match / space / underscore
    if filename_lower in EXACT_IMAGE_MAP:
        res = DATA_IMAGES_DIR / EXACT_IMAGE_MAP[filename_lower]
        RESOLVED_IMAGE_PATH_CACHE[path] = res
        return res
    fl_space = filename_lower.replace('_', ' ')
    if fl_space in EXACT_IMAGE_MAP:
        res = DATA_IMAGES_DIR / EXACT_IMAGE_MAP[fl_space]
        RESOLVED_IMAGE_PATH_CACHE[path] = res
        return res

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
        res = DATA_IMAGES_DIR / best
        RESOLVED_IMAGE_PATH_CACHE[path] = res
        return res

    # 3. Check parent directory if this is a thumbnail path e.g. /images/thumb/7/72/MirageGaogamon.png/168px-...
    parent_name = Path(parsed).parent.name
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
            res = DATA_IMAGES_DIR / best
            RESOLVED_IMAGE_PATH_CACHE[path] = res
            return res

    RESOLVED_IMAGE_PATH_CACHE[path] = None
    return None

class DigimonMasterRebornHandler(http.server.SimpleHTTPRequestHandler):
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed_url = urlparse(self.path)
        path = unquote(parsed_url.path)
        query_params = parse_qs(parsed_url.query)

        # 1. Favicon and Logo quick routes
        if path in ("/favicon.ico", "/skins/dmo/favicon.ico"):
            fav = STYLES_DIR / "logo.png"
            if fav.exists():
                self.serve_file(fav)
                return

        if path in ("/styles/logo.png", "/skins/dmo/logo.png"):
            logo = STYLES_DIR / "logo.png"
            if logo.exists():
                self.serve_file(logo)
                return

        # 2. Handle /load.php for Vector 2022 icons, styles, and scripts
        if path == "/load.php":
            modules = query_params.get("modules", [""])[0]
            image_name = query_params.get("image", [""])[0]
            only = query_params.get("only", [""])[0]

            if image_name or "skins.vector.icons" in modules:
                svg_content = get_vector_svg_icon(image_name)
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(svg_content.encode("utf-8"))))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(svg_content.encode("utf-8"))
                return
            elif only == "styles":
                self.send_response(200)
                self.send_header("Content-Type", "text/css; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"/* Vector load.php styles */")
                return
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"/* Vector load.php scripts */")
                return

        # 3. Route /styles/<filename>
        if path.startswith("/styles/"):
            filename = path.replace("/styles/", "", 1)
            target_file = STYLES_DIR / filename
            if target_file.exists() and target_file.is_file():
                self.serve_file(target_file)
                return
            else:
                self.send_error(404, "Style asset not found")
                return

        # 4. Route /public/data/<filename>
        if path.startswith("/public/data/"):
            filename = path.replace("/public/data/", "", 1)
            target_file = PUBLIC_DATA_DIR / filename
            if target_file.exists() and target_file.is_file():
                self.serve_file(target_file)
                return
            else:
                self.send_error(404, "Data file not found")
                return

        # 5. Route /images_asset/<filename> or /images/... to local image files
        if path.startswith("/images_asset/") or path.startswith("/images/"):
            target_file = resolve_local_image_path(path)
            if target_file and target_file.exists() and target_file.is_file():
                self.serve_file(target_file)
                return
            else:
                # 1x1 transparent PNG fallback to eliminate broken image icons without external redirects
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")
                return

        # 6. Route skins or resources
        if "/skins/" in path or "/resources/" in path:
            filename = Path(path).name
            target_file = STYLES_DIR / filename
            if target_file.exists() and target_file.is_file():
                self.serve_file(target_file)
                return
            else:
                self.send_response(200)
                if path.endswith(".css"):
                    self.send_header("Content-Type", "text/css")
                elif path.endswith(".svg"):
                    self.send_header("Content-Type", "image/svg+xml")
                else:
                    self.send_header("Content-Type", "application/javascript")
                self.end_headers()
                return

        # 6.5 Live Autocomplete Suggestions API
        if path == "/api/search_suggestions":
            q = query_params.get("q", [""])[0].strip().lower()
            if not q:
                self.send_json_response([])
                return

            load_pages_index()
            suggestions = []
            seen = set()

            # Exact & Prefix title matches
            for p in PAGES_INDEX:
                t = p.get("title", "")
                if is_excluded_page(t):
                    continue
                tl = t.lower()
                dtl = p.get("display_title", "").lower()
                if tl == q or dtl == q or tl.startswith(q) or dtl.startswith(q):
                    if tl not in seen:
                        seen.add(tl)
                        suggestions.append({
                            "title": t,
                            "display_title": p.get("display_title", t),
                            "type": p.get("type", "article").capitalize(),
                            "icon": p.get("image") or get_page_icon(t)
                        })
                        if len(suggestions) >= 10:
                            break

            # Substring title matches
            if len(suggestions) < 10:
                for p in PAGES_INDEX:
                    t = p.get("title", "")
                    if is_excluded_page(t):
                        continue
                    tl = t.lower()
                    dtl = p.get("display_title", "").lower()
                    if q in tl or q in dtl:
                        if tl not in seen:
                            seen.add(tl)
                            suggestions.append({
                                "title": t,
                                "display_title": p.get("display_title", t),
                                "type": p.get("type", "article").capitalize(),
                                "icon": p.get("image") or get_page_icon(t)
                            })
                            if len(suggestions) >= 10:
                                break

            # Text/category matches if still under 8
            if len(suggestions) < 8:
                try:
                    conn = sqlite3.connect(DB_FILE)
                    cur = conn.cursor()
                    like_q = f"%{q}%"
                    for row in cur.execute("SELECT title, categories FROM pages WHERE (lower(categories) LIKE ? OR lower(text) LIKE ?) LIMIT 20", (like_q, like_q)):
                        t = row[0]
                        tl = t.lower()
                        if tl not in seen and not is_excluded_page(t):
                            seen.add(tl)
                            suggestions.append({
                                "title": t,
                                "display_title": t,
                                "type": "Article",
                                "icon": get_page_icon(t)
                            })
                            if len(suggestions) >= 10:
                                break
                    conn.close()
                except Exception:
                    pass

            self.send_json_response(suggestions)
            return

        # 7. Search queries (from form or ?search=...)
        if "search" in query_params or path in ("/search", "/search/"):
            search_query = query_params.get("search", [""])[0].strip()
            if not search_query:
                self.send_response(302)
                self.send_header("Location", "/wiki/Main_Page")
                self.end_headers()
                return

            q = search_query.lower()
            like_q = f"%{q}%"
            matches = []

            try:
                conn = sqlite3.connect(DB_FILE)
                cur = conn.cursor()
                cur.execute("""
                    SELECT title, categories, text FROM pages
                    WHERE lower(title) LIKE ? OR lower(categories) LIKE ? OR lower(text) LIKE ?
                """, (like_q, like_q, like_q))
                rows = cur.fetchall()
                conn.close()

                for title, cats, text in rows:
                    if is_excluded_page(title):
                        continue
                    tl = title.lower()
                    score = 0
                    if tl == q:
                        score = 100
                    elif tl.startswith(q):
                        score = 80
                    elif q in tl:
                        score = 60
                    elif q in cats.lower():
                        score = 40
                    else:
                        score = 20

                    idx = text.lower().find(q)
                    if idx != -1:
                        start = max(0, idx - 60)
                        end = min(len(text), idx + len(q) + 90)
                        snip = text[start:end].replace("\n", " ").strip()
                        if start > 0:
                            snip = "..." + snip
                        if end < len(text):
                            snip = snip + "..."
                    else:
                        snip = text[:150].replace("\n", " ").strip() + "..."

                    matches.append({
                        "score": score,
                        "title": title,
                        "display_title": title,
                        "categories": cats,
                        "snippet": snip,
                        "image": get_page_icon(title)
                    })

                matches.sort(key=lambda x: (-x["score"], x["title"].lower()))
            except Exception as e:
                print("Search error:", e)

            transformed_html = render_search_results_page(search_query, matches)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            encoded = transformed_html.encode("utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            return

        # 8. Extract wiki page title
        title = None
        if "title" in query_params:
            title = query_params["title"][0]

        if not title:
            if path in ("/", "/index.php", "/wiki", "/wiki/"):
                title = "Main Page"
            elif path.startswith("/wiki/"):
                title = path.replace("/wiki/", "", 1)
            elif path.startswith("/index.php/"):
                title = path.replace("/index.php/", "", 1)
            else:
                if "." in path.split("/")[-1]:
                    self.send_error(404, "Asset not found")
                    return
                title = path.lstrip("/")

        clean_title = unquote(title).split("#")[0].split("?")[0].replace("_", " ")
        if not clean_title or clean_title == "Main Page":
            clean_title = "Main Page"

        transformed_html = transform_page_html(clean_title)

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        encoded = transformed_html.encode("utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def send_json_response(self, data):
        payload = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(payload)

    def serve_file(self, file_path):
        ext = file_path.suffix.lower()
        content_type = "text/plain"
        is_static_asset = False
        if ext == ".css":
            content_type = "text/css; charset=utf-8"
            is_static_asset = True
        elif ext == ".js":
            content_type = "application/javascript; charset=utf-8"
            is_static_asset = True
        elif ext == ".json":
            content_type = "application/json; charset=utf-8"
        elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"):
            is_static_asset = True
            if ext == ".png": content_type = "image/png"
            elif ext in (".jpg", ".jpeg"): content_type = "image/jpeg"
            elif ext == ".gif": content_type = "image/gif"
            elif ext == ".webp": content_type = "image/webp"
            elif ext == ".svg": content_type = "image/svg+xml"

        cache_key = str(file_path)
        if cache_key in FILE_BYTES_CACHE:
            content_bytes = FILE_BYTES_CACHE[cache_key]
        else:
            with open(file_path, "rb") as f:
                content_bytes = f.read()
            if len(content_bytes) < 1024 * 1024:  # Cache files under 1MB in RAM
                FILE_BYTES_CACHE[cache_key] = content_bytes

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content_bytes)))
        if is_static_asset:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(content_bytes)

class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True

def main():
    os.chdir(BASE_DIR)

    with ThreadedTCPServer(("0.0.0.0", PORT), DigimonMasterRebornHandler) as httpd:
        print("=" * 60)
        print(f"DIGIMON MASTER REBORN MEDIAWIKI SERVER RUNNING")
        print(f"URL: http://localhost:{PORT}")
        print("=" * 60)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("Server stopped.")

if __name__ == "__main__":
    main()
