"""Import first in every script (`import _bootstrap  # noqa: F401`).

Makes `python scripts/<name>.py` work from any folder, natively and in Docker:
- puts /backend on sys.path so `db`, `settings`, `collectors`, `analysis` are importable;
- switches stdout/stderr to UTF-8 (the Windows console defaults to cp1250 and crashes on ș/ț);
- sets up logging, with secret values removed from every line (settings.install_log_redaction).
"""

import logging
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

from settings import install_log_redaction  # noqa: E402 - needs /backend on sys.path, set above

install_log_redaction()  # API keys never reach the console, even inside a client's error message
