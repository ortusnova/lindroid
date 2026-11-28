"""Thin wrappers over adb for one phone, identified by serial."""

from __future__ import annotations

import subprocess


class AdbError(RuntimeError):
    pass


class Phone:
    def __init__(self, serial: str):
        self.serial = serial

    def _adb(self, *args: str) -> bytes:
        result = subprocess.run(
            ["adb", "-s", self.serial, *args],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=120,
        )
        if result.returncode != 0:
            raise AdbError(result.stderr.decode(errors="replace").strip())
        return result.stdout

    def shell(self, command: str) -> str:
        return self._adb("shell", command).decode().replace("\r", "").strip()

    def require_root(self) -> None:
        if self.shell("id -u") != "0":
            raise AdbError(
                "adb shell is not root: run `adb root` (Rooted debugging) or boot recovery"
            )

    def read_sectors(self, block: str, sector_size: int, first: int, count: int) -> bytes:
        data = self._adb(
            "exec-out",
            f"dd if=/dev/block/{block} bs={sector_size} skip={first} count={count} 2>/dev/null",
        )
        if len(data) != sector_size * count:
            raise AdbError(f"short read from {block}: {len(data)} bytes")
        return data

    def partition_sha256(self, label: str) -> str:
        out = self.shell(f"sha256sum /dev/block/by-name/{label}")
        return out.split()[0]

    def has_partition(self, label: str) -> bool:
        return self.shell(f"[ -e /dev/block/by-name/{label} ] && echo yes || true") == "yes"

    def pull_partition(self, label: str, dest) -> None:
        with open(dest, "wb") as f:
            result = subprocess.run(
                ["adb", "-s", self.serial, "exec-out", f"cat /dev/block/by-name/{label}"],
                stdout=f,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                timeout=1800,
            )
        if result.returncode != 0:
            raise AdbError(result.stderr.decode(errors="replace").strip())

    def getprop(self, name: str) -> str:
        return self.shell(f"getprop {name}")

    def block_sectors(self, block: str, sector_size: int) -> int:
        return int(self.shell(f"blockdev --getsize64 /dev/block/{block}")) // sector_size
