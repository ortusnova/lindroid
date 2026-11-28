"""Per-phone local state kept outside git: backups and exact partition tables.

These files hold device-unique IDs (disk and partition GUIDs), which is why
they never go in the public repository.
"""

from __future__ import annotations

import os
from pathlib import Path


def phone_dir(serial: str) -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "lindroid" / "phones" / serial
