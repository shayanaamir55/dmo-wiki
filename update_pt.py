import re

with open("page_transformer.py", "r") as f:
    content = f.read()

if "import sqlite3" not in content:
    new_imports = "import sqlite3\n"
    content = content.replace("import re\n", "import re\n" + new_imports)

init_logic = """
URL_TO_LOCAL_IMAGE = {}
def refresh_image_files_index():
    global IMAGE_FILES_INDEX, URL_TO_LOCAL_IMAGE
    if IMAGES_DIR.exists():
        IMAGE_FILES_INDEX = {f.name.lower(): f.name for f in IMAGES_DIR.glob("*")}
    
    # Load exact DB mapping
    db_path = DATA_DIR / "database.sqlite"
    if db_path.exists():
        try:
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            c.execute("SELECT image_url, local_file FROM images WHERE local_file IS NOT NULL")
            for url, local in c.fetchall():
                URL_TO_LOCAL_IMAGE[url] = Path(local).name
            conn.close()
        except Exception as e:
            print("Error loading image mapping:", e)
"""
content = re.sub(r'def refresh_image_files_index\(\):[\s\S]*?IMAGE_FILES_INDEX = \{f\.name\.lower\(\): f\.name for f in IMAGES_DIR\.glob\("\*"\)\}', init_logic.strip(), content)

resolve_logic = """
def resolve_local_image_src(src):
    if not src:
        return src
    
    # Check exact database mapping first!
    if src in URL_TO_LOCAL_IMAGE:
        return f"/images_asset/{URL_TO_LOCAL_IMAGE[src]}"

    # Decode URL-encoded filename
    filename = Path(urlparse(src).path).name
    filename_decoded = unquote(filename)
"""
content = re.sub(r'def resolve_local_image_src\(src\):\n    if not src:\n        return src\n    \n    # Decode URL-encoded filename\n    filename = Path\(urlparse\(src\)\.path\)\.name\n    filename_decoded = unquote\(filename\)', resolve_logic.strip(), content)

with open("page_transformer.py", "w") as f:
    f.write(content)
