from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
DB_PATH = DATA_DIR / "state.db"
CARD_IMAGES_DIR = DATA_DIR / "card_images"
REFERENCE_DIR = DATA_DIR / "reference"
OUTPUT_DIR = DATA_DIR / "output"
PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

POKEMONTCG_IO_API_KEY = os.getenv("POKEMONTCG_IO_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
POKEAPI_BASE_URL = os.getenv("POKEAPI_BASE_URL", "https://pokeapi.co/api/v2")
ANNOTATION_MODEL = os.getenv("ANNOTATION_MODEL", "gemini-2.5-flash")
ANNOTATION_VERSION = "v3"
ANNOTATION_WORKERS = int(os.getenv("ANNOTATION_WORKERS", "4"))
DOWNLOAD_WORKERS = int(os.getenv("DOWNLOAD_WORKERS", "12"))
POKEAPI_WORKERS = int(os.getenv("POKEAPI_WORKERS", "8"))
IMAGE_MAX_PIXELS = int(os.getenv("IMAGE_MAX_PIXELS", "1024"))
BATCH_CHUNK_SIZE = int(os.getenv("BATCH_CHUNK_SIZE", "200"))
BATCH_BUILD_WORKERS = int(os.getenv("BATCH_BUILD_WORKERS", "8"))
GEMINI_UPLOAD_WORKERS = int(os.getenv("GEMINI_UPLOAD_WORKERS", "4"))
BATCH_POLL_INTERVAL = int(os.getenv("BATCH_POLL_INTERVAL", "30"))
BATCH_STALE_MINUTES = int(os.getenv("BATCH_STALE_MINUTES", "45"))
REFERENCE_SPECIES_BATCH = int(os.getenv("REFERENCE_SPECIES_BATCH", "50"))


def ensure_data_dirs() -> None:
    for path in (DATA_DIR, CARD_IMAGES_DIR, REFERENCE_DIR, OUTPUT_DIR):
        path.mkdir(parents=True, exist_ok=True)
