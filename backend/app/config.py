"""Runtime configuration: .env loading and filesystem paths."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
ENV_FILE = PROJECT_ROOT / ".env"


def load_env() -> None:
    """Load the project-root .env if present. Existing environment variables win."""
    if ENV_FILE.is_file():
        load_dotenv(ENV_FILE, override=False)


def static_dir() -> Path:
    """Directory of the built frontend (Next.js static export)."""
    return Path(os.environ.get("STATIC_DIR") or BACKEND_DIR / "static")
