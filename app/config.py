import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env_file(path=None):
    """Load key=value pairs from .env without overriding explicit environment variables."""
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return
    env_path = Path(path) if path is not None else ROOT / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_env_file()

DATA = ROOT / "data" / "nfl-big-data-bowl-2027"
DB = Path(os.environ.get("NFL_DB_PATH", str(ROOT / "data" / "curated" / "nfl.duckdb")))
STATE_DIR = Path(os.environ.get("NFL_STATE_DIR", str(ROOT / "data" / "state")))
