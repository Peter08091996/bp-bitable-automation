from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
SCHEMA_PATH = ROOT / "schema" / "base_schema.json"
RUNTIME_DIR = ROOT / ".runtime"
TABLE_IDS_PATH = RUNTIME_DIR / "table_ids.json"
UPLOAD_DIR = ROOT / "uploads"


def load_env(path: Path | None = None) -> None:
    env_path = path or ROOT / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def app_token_from_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    match = re.search(r"/base/([^/?#]+)", parsed.path)
    return match.group(1) if match else None


def feishu_app_token() -> str | None:
    return os.environ.get("FEISHU_BASE_APP_TOKEN") or app_token_from_url(os.environ.get("FEISHU_BASE_URL"))

