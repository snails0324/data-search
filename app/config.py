from pathlib import Path
import os

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = PROJECT_ROOT / "data"
RAW_HTML_DIR = DATA_DIR / "raw" / "html"
RAW_TEXT_DIR = DATA_DIR / "raw" / "text"
RAW_IMAGE_DIR = DATA_DIR / "raw" / "images"
PROCESSED_DIR = DATA_DIR / "processed"
EXPORT_DIR = DATA_DIR / "exports"
LOG_DIR = DATA_DIR / "logs"
DB_PATH = DATA_DIR / "database.sqlite3"

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "nomic-embed-text:latest")
SEARCH_API_URL = os.getenv("SEARCH_API_URL", "").strip()
SEARCH_API_KEY = os.getenv("SEARCH_API_KEY", "").strip()
GOOGLE_SEARCH_API_KEY = os.getenv("GOOGLE_SEARCH_API_KEY", "").strip()
GOOGLE_SEARCH_ENGINE_ID = os.getenv("GOOGLE_SEARCH_ENGINE_ID", "").strip()
MAX_TEXT_ITEMS = int(os.getenv("MAX_TEXT_ITEMS", "500"))
MAX_IMAGE_ITEMS = int(os.getenv("MAX_IMAGE_ITEMS", "500"))
LIST_TARGET_ITEMS = int(os.getenv("LIST_TARGET_ITEMS", "500"))
DEFAULT_TARGET_ITEMS = int(os.getenv("DEFAULT_TARGET_ITEMS", "500"))
LIST_CRAWL_DEPTH = int(os.getenv("LIST_CRAWL_DEPTH", "3"))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
MAX_CRAWL_DEPTH = int(os.getenv("MAX_CRAWL_DEPTH", "1"))
MAX_CANDIDATE_URLS = int(os.getenv("MAX_CANDIDATE_URLS", "5000"))
MAX_PAGES_PER_DOMAIN = int(os.getenv("MAX_PAGES_PER_DOMAIN", "500"))
SOURCE_DOMAIN_TARGET = int(os.getenv("SOURCE_DOMAIN_TARGET", "80"))
SOURCE_QUERY_LIMIT = int(os.getenv("SOURCE_QUERY_LIMIT", "72"))
SOURCE_SEARCH_PAGES = int(os.getenv("SOURCE_SEARCH_PAGES", "3"))
SOURCE_CATALOG_QUERY_LIMIT = int(os.getenv("SOURCE_CATALOG_QUERY_LIMIT", "10"))
SOURCE_CATALOG_RESULTS_PER_QUERY = int(os.getenv("SOURCE_CATALOG_RESULTS_PER_QUERY", "20"))


def ensure_dirs() -> None:
    for path in (
        DATA_DIR,
        RAW_HTML_DIR,
        RAW_TEXT_DIR,
        RAW_IMAGE_DIR,
        PROCESSED_DIR,
        EXPORT_DIR,
        LOG_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)
