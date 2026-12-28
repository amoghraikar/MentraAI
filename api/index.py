"""Vercel Python Serverless entrypoint for Mentra FastAPI backend."""

import os
from pathlib import Path
import sys

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Disable local Ollama warm-up inside serverless runtime
os.environ.setdefault("LOCAL_LLM_WARMUP_ON_STARTUP", "false")
os.environ.setdefault("VERCEL", "1")

from app.main import app  # noqa: E402, F401
