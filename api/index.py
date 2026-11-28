import sys
from pathlib import Path

# Add root directory to sys.path so web_app and page_transformer can be imported
ROOT_DIR = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(ROOT_DIR))

from web_app.server import DigimonMasterRebornHandler

class handler(DigimonMasterRebornHandler):
    pass
