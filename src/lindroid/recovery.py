"""Write partitions from a root recovery over adb, and prove every write.

The OnePlus 6T project replaced `fastboot flash` with this after its
bootloader repeatedly wedged on large sparse flashes (needing a physical
reset), and reported OKAY for a linuxroot that read back with 14 corrupt
extents. The 7 Pro's bootloader wedged the same way on 2026-11-28. Here every
write is read back and hashed on the phone before anything reboots.

Differences from the 6T transport:
- each extent is its own `adb exec-in` stream with no dd `count`, so a short
  pipe read cannot be miscounted as a full block and shift later data;
- discarded space is only trusted to read as zeros after sampling proves it
  on this phone; otherwise zero extents are written on the phone itself.
"""

from __future__ import annotations

import hashlib
import random
import subprocess
from pathlib import Path

from lindroid import sparse

ZERO_BLOCK_SHA = hashlib.sha256(bytes(sparse.BLOCK)).hexdigest()


class RecoveryError(RuntimeError):
    pass


def node(label: str) -> str:
    return f"/dev/block/by-name/{label}"


class Recovery:
    def __init__(self, serial: str, run=subprocess.run):
        self.serial = serial
        self._run = run

    # --- adb primitives -------------------------------------------------
    def shell(self, command: str, timeout: int = 600) -> str:
        r = self._run(["adb", "-s", self.serial, "shell", "-T", command],
                      capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise RecoveryError(f"recovery command failed ({r.returncode}): {command[:120]}: "
                                f"{r.stderr.strip()}")
        return r.stdout.replace("\r", "").strip()

    def exec_in(self, command: str, chunks, timeout: int = 1800) -> None:
        """Run `command` on the phone with `chunks` (bytes) as its stdin.

        Through `adb shell -T` (the shell protocol: binary-safe framed stdin,
        and the client waits for the remote exit status), not `adb exec-in`,
        whose client can exit while the phone is still writing. On
        2026-11-28 that let a read-back race a correct write of boot_a.
        """
        p = subprocess.Popen(["adb", "-s", self.serial, "shell", "-T", command],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for data in chunks:
                p.stdin.write(data)
            p.stdin.close()
            _out, err = p.communicate(timeout=timeout)
        except BaseException:
            p.kill()
            p.wait()
            raise
        if p.returncode != 0:
            raise RecoveryError(f"stream failed ({p.returncode}): {command}: {err.decode(errors='replace')}")

    # --- state ----------------------------------------------------------
    def require(self) -> None:
        # Not `ro.bootmode == recovery`: a kernel booted into RAM by
        # `fastboot boot recovery.img` reports "fastboot" there, though it is a
        # recovery with root adbd and the raw block devices. What matters is
        # that the shell is root and the by-name tree is readable, and that we
        # are not in a booted Android (mode "device"), whose filesystems are
        # mounted and whose partitions must not be written underneath it.
        if self.shell("id -u", timeout=15) != "0":
            raise RecoveryError("recovery adb shell is not root")
        if self.shell("getprop ro.bootmode", timeout=15) == "normal":
            raise RecoveryError("phone is running Android, not a recovery")
        if self.shell("ls /dev/block/by-name >/dev/null 2>&1 && echo ok", timeout=15) != "ok":
            raise RecoveryError("phone does not expose /dev/block/by-name")
        missing = [t for t in ("dd", "sha256sum", "head", "blockdev", "blkdiscard")
                   if self.shell(f"command -v {t} >/dev/null 2>&1 && echo ok || echo missing",
                                 timeout=15) != "ok"]
        if missing:
            raise RecoveryError(f"recovery lacks {', '.join(missing)}")

    def size(self, label: str) -> int:
        return int(self.shell(f"blockdev --getsize64 {node(label)}"))

    def head_sha(self, label: str, length: int) -> str:
        return self.shell(f"head -c {length} {node(label)} | sha256sum", timeout=1800).split()[0]

    def extent_sha(self, label: str, offset: int, size: int) -> str:
        return self.shell(
            f"dd if={node(label)} bs=4096 skip={offset // 4096} count={size // 4096} 2>/dev/null | sha256sum",
            timeout=1800).split()[0]

    # --- writes ---------------------------------------------------------
    def write_image(self, label: str, image: Path, log=print) -> None:
        """A plain image at the start of the partition, then hashed back."""
        length = image.stat().st_size
        if length > self.size(label):
            raise RecoveryError(f"{image.name} is larger than {label}")
        log(f"  {label}: streaming {length // 2**20} MiB")

        def chunks():
            with open(image, "rb") as f:
                while data := f.read(1 << 20):
                    yield data
        self.exec_in(f"dd of={node(label)} bs=1048576 2>/dev/null && sync", chunks())
        want = hashlib.sha256(image.read_bytes()).hexdigest()
        if self.head_sha(label, length) != want:
            raise RecoveryError(f"{label} read-back differs from {image.name}")
        log(f"  {label}: read-back matches")

    def zero(self, label: str, log=print) -> None:
        """Zero a whole partition on the phone, then prove it."""
        size = self.size(label)
        self.shell(f"dd if=/dev/zero of={node(label)} bs=4096 count={size // 4096} 2>/dev/null; sync",
                   timeout=1800)
        want = hashlib.sha256(bytes(size)).hexdigest()
        if self.head_sha(label, size) != want:
            raise RecoveryError(f"{label} did not read back as zeros")
        log(f"  {label}: zeroed and read back ({size // 2**20} MiB)")

    def write_sparse(self, label: str, image: Path, log=print, samples: int = 64) -> None:
        """Discard the partition, write every defined extent, hash each back."""
        expanded = sparse.expanded_size(image)
        if expanded != self.size(label):
            raise RecoveryError(f"{image.name} expands to {expanded}, {label} is {self.size(label)}")
        extents = sparse.extents(image)
        data = [e for e in extents if not e.is_zero_fill]
        zeros = [e for e in extents if e.is_zero_fill]

        log(f"  {label}: discarding")
        self.shell(f"blkdiscard {node(label)}", timeout=1800)
        if zeros and not self._discard_reads_zero(label, zeros, samples):
            log(f"  {label}: discarded blocks do not read as zeros here; zero-filling on the phone")
            script = "; ".join(
                f"dd if=/dev/zero of={node(label)} bs=4096 seek={e.offset // 4096} "
                f"count={e.size // 4096} conv=notrunc 2>/dev/null" for e in zeros)
            self.shell(script + "; sync", timeout=7200)

        log(f"  {label}: writing {len(data)} extents ({sum(e.size for e in data) // 2**20} MiB)")
        for i, e in enumerate(data, 1):
            # No count: dd copies to end of input, so a short pipe read is a
            # short sequential write, never a miscounted block.
            self.exec_in(
                f"dd of={node(label)} bs=4096 seek={e.offset // 4096} conv=notrunc 2>/dev/null",
                sparse.payload(image, e))
            if i % 25 == 0 or i == len(data):
                log(f"    {i}/{len(data)}")
        self.shell("sync")

        bad = [e for e in data if self.extent_sha(label, e.offset, e.size) != sparse.digest(image, e)]
        if bad:
            raise RecoveryError(f"{label}: {len(bad)} of {len(data)} extents read back wrong "
                                f"(first at byte {bad[0].offset})")
        log(f"  {label}: all {len(data)} extents read back and match")

    def _discard_reads_zero(self, label: str, zeros, samples: int) -> bool:
        rng = random.Random(0)
        picks = [rng.choice(zeros) for _ in range(samples)]
        for e in picks:
            block = e.offset + rng.randrange(e.size // sparse.BLOCK) * sparse.BLOCK
            if self.extent_sha(label, block, sparse.BLOCK) != ZERO_BLOCK_SHA:
                return False
        return True
