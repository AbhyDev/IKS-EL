import os
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RUNTIME = Path(os.environ.get("IKS_RUNTIME_DIR", ROOT / ".runtime"))
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip() or "openai/gpt-oss-20b"
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
DENSE_ENABLED = os.environ.get("IKS_DENSE_SEARCH", "0") == "1"
EPO_KEY = os.environ.get("EPO_CONSUMER_KEY", "").strip()
EPO_SECRET = os.environ.get("EPO_CONSUMER_SECRET", "").strip()
