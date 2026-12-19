"""Shared settings, loaded from .env (looks in this folder, then one level up)."""
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent

# Loads walmart-source-db/.env first; if you keep .env in the parent folder
# (e.g. Walmart-DE/.env) that is picked up too. First value found wins.
for _env in (ROOT / ".env", ROOT.parent / ".env"):
    if _env.exists():
        load_dotenv(_env)

# ---- Postgres ----
POSTGRES_USER = os.getenv("POSTGRES_USER", "walmart_user")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "walmart_pass")
POSTGRES_DB = os.getenv("POSTGRES_DB", "walmart_db")
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5434"))
POSTGRES_SCHEMA = os.getenv("POSTGRES_SCHEMA", "raw")

# ---- Groq ----
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

# ---- Dataset layout: walmart_dataset/data/*.csv and walmart_dataset/ddl/*.sql ----
DATASET_DIR = ROOT / "walmart_dataset"
DATA_DIR = DATASET_DIR / "data"
DDL_DIR = DATASET_DIR / "ddl"


def db_url() -> URL:
    """SQLAlchemy URL (handles special characters in the password safely)."""
    return URL.create(
        "postgresql+psycopg2",
        username=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        database=POSTGRES_DB,
    )
