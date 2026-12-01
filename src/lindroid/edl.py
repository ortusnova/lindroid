"""Read-only EDL memory dumps for crash debugging.

Wraps the Qualcomm Sahara client in ~/oneplus6t/edl. The upstream tool is
good at the protocol and bad at two things we care about: it deletes its
own output directory on every run, and its progress is easy to hide behind
a pipe. This command gives it a fresh directory per run and streams every
line of its output to the terminal and to edl.log.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

from lindroid import state

DEFAULT_TOOL = Path(__file__).resolve().parents[2] / "tools" / "edl" / "edl.py"

# The small regions that carry why the phone crashed. The DDR regions in
# the same memory table are 2 GiB each and are not pulled by default.
CRASH_PARTITIONS = (
    "KMSG.txt",
    "PMSG.bin",
    "device_info.txt",
    "CD_STRCT.BIN",
    "CD_BTDDR.BIN",
    "CD_BTIMM.BIN",
    "CD_SHIMM.BIN",
    "RST_STAT.BIN",
    "PMIC_PON.BIN",
    "PMON_HIS.BIN",
    "FSM_STS.BIN",
    "FSM_CTRL.BIN",
    "PART_BIN.BIN",
    "load.cmm",
)


class EdlError(RuntimeError):
    pass


def default_tool() -> Path:
    override = os.environ.get("LINDROID_EDL_TOOL")
    return Path(override).expanduser() if override else DEFAULT_TOOL


def _uv() -> str:
    uv = shutil.which("uv")
    if uv is None:
        raise EdlError("uv is required to run the EDL client; install uv first")
    return uv


def _new_dir(serial: str | None) -> Path:
    """A fresh dump directory; a previous dump is never touched."""
    root = state.phone_dir(serial or "unknown") / "edl"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = root / f"{stamp}-memorydump"
    n = 2
    while out.exists():
        out = root / f"{stamp}-{n}-memorydump"
        n += 1
    (out / "logs").mkdir(parents=True)
    return out


def _dump_summary(out: Path) -> str:
    memory = out / "memory"
    if not memory.is_dir():
        return "no memory regions were dumped"
    files = sorted(memory.iterdir())
    size = sum(f.stat().st_size for f in files if f.is_file())
    return f"{len(files)} region(s), {size // 1024} KiB in {memory}"


def memorydump(
    partitions: Sequence[str],
    serial: str | None = None,
    tool: Path | None = None,
    debug: bool = True,
    log: Callable[[str], None] = print,
    _popen=subprocess.Popen,
) -> Path:
    """Dump memory regions from a phone in Sahara memory-dump mode.

    Read-only with respect to the phone: the upstream client is only asked
    to dump memory, never to write flash. Output is streamed line by line
    so a slow dump is visible as a slow dump, not as silence.
    """
    # When stdout is a pipe (as under a shell tool), Python block-buffers
    # print(), which makes a slow dump look like a hang. Force line
    # buffering before anything is printed.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except AttributeError:  # pragma: no cover - very old Python
        pass

    tool = (tool or default_tool()).expanduser()
    if not tool.is_file():
        raise EdlError(f"no EDL client at {tool}; pass --tool or set LINDROID_EDL_TOOL")

    out = _new_dir(serial)
    cmd = [
        _uv(), "run", "--project", str(tool.parent), "python", str(tool),
        "memorydump", f"--partitions={','.join(partitions)}",
    ]
    if debug:
        cmd.append("--debugmode")

    log(f"EDL client: {tool}")
    log(f"Dump directory: {out}")
    log(f"Running: {' '.join(cmd)}")

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    with open(out / "edl.log", "w", encoding="utf-8") as logfile:
        proc = _popen(
            cmd,
            cwd=out,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            log(line.rstrip("\n"))
            logfile.write(line)
        code = proc.wait()
    if code != 0:
        raise EdlError(f"EDL client exited with status {code}; log kept in {out / 'edl.log'}")
    log(_dump_summary(out))
    return out
