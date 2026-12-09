"""Run the project's API for the recordings: DEMO_MODE, own port, no keys, no worker.

The app itself is unchanged; it only also accepts the browser origin of the recording web server.
    ../../.venv/Scripts/python serve_api.py
"""

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WEB_PORT = int(os.environ.get("VIDEO_WEB_PORT", "3200"))
API_PORT = int(os.environ.get("VIDEO_API_PORT", "8200"))

os.environ["DEMO_MODE"] = "true"
os.environ["DB_PATH"] = str(REPO / "data" / "voc.db")  # only locates data/snapshots; never opened in demo mode
for name in ("ANTHROPIC_API_KEY", "PMH_ANTHROPIC_API_KEY", "APIFY_TOKEN", "YOUTUBE_API_KEY"):
    os.environ.pop(name, None)

sys.path.insert(0, str(REPO / "backend"))
os.chdir(REPO / "backend")

import uvicorn  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from api.main import app  # noqa: E402

app.add_middleware(
    CORSMiddleware,
    allow_origins=[f"http://localhost:{WEB_PORT}"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=API_PORT, log_level="warning")
