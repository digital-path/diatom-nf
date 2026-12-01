import os
import sys
from pathlib import Path

os.environ.setdefault(
    "DATABASE_URI", "postgresql+asyncpg://postgres:postgres@localhost:5432/app"
)
os.environ.setdefault("REDIS_DSN", "redis://localhost:6379/0")
os.environ.setdefault("USERX3", "test")
os.environ.setdefault("PASSWORDX3", "test")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
