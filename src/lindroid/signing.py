"""Mirror the LineageOS release keys from the build host to this host.

The keys are generated once on the build host (lineage/build.sh keys). Losing
them means every phone running our builds needs a userdata wipe to take the
next one, so a second verified copy is kept here, like identity backups.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from lindroid.identity import DEFAULT_MIRROR

REMOTE_PATH = ".local/share/lindroid/signing/release"


class SigningError(RuntimeError):
    pass


def local_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "lindroid" / "signing" / "release"


def _run(*cmd: str, cwd: Path | None = None) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if result.returncode != 0:
        raise SigningError(f"{' '.join(cmd)}: {result.stderr.strip()}")


def fetch(host: str = DEFAULT_MIRROR) -> Path:
    """Copy the keys from `host`, verifying them there first and here after."""
    _run("ssh", host, f"cd {REMOTE_PATH} && sha256sum --quiet -c SHA256SUMS")
    dest = local_dir()
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(dest.parent, 0o700)
    _run("rsync", "-a", "--chmod=Du=rwx,Dgo=,Fu=r,Fgo=", f"{host}:{REMOTE_PATH}/", f"{dest}/")
    _run("sha256sum", "--quiet", "-c", "SHA256SUMS", cwd=dest)
    return dest
