"""Fetch built LineageOS images from the build host and keep them verified.

A fetched build is a directory:

    builds/<codename>/<lineage version>-<build type>-<build date utc>/
        <partition>.img     one per entry in the profile's lineage.images
        SHA256SUMS          computed on the build host, checked here
        build.json          build properties the flash step checks
"""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
from pathlib import Path

from lindroid.devices import Device
from lindroid.identity import DEFAULT_MIRROR

TREE = "/mnt/nvme/lindroid"
PROPS = ("ro.lineage.version", "ro.build.type", "ro.build.date.utc",
         "ro.debuggable", "ro.adb.secure", "ro.build.version.security_patch")


class BuildError(RuntimeError):
    pass


def builds_dir(codename: str) -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "lindroid" / "builds" / codename


def _ssh(host: str, command: str) -> str:
    result = subprocess.run(["ssh", host, command], capture_output=True, text=True)
    if result.returncode != 0:
        raise BuildError(f"{host}: {result.stderr.strip()}")
    return result.stdout


def target_files_dir(device: Device, branch: str) -> str:
    return (f"{TREE}/{branch}/out/target/product/{device.codename}/obj/PACKAGING/"
            f"target_files_intermediates/{device.lineage['lunch']}-target_files")


def parse_props(text: str) -> dict[str, str]:
    props = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key in PROPS:
            props[key] = value.strip()
    return props


def image_source(device: Device, image: str, target_files: str) -> str:
    """Remote path of one fetched image.

    super.img is assembled in PRODUCT_OUT and target-files carries only
    super_empty.img (build/make's IMAGES_TO_BUILD has no `super` entry).
    """
    if image == "super":
        return (f"{TREE}/{device.lineage['branch']}/out/target/product/"
                f"{device.codename}/super.img")
    return f"{target_files}/IMAGES/{image}.img"


def fetch(device: Device, host: str = DEFAULT_MIRROR) -> Path:
    tf = target_files_dir(device, device.lineage["branch"])
    images = device.lineage["images"]
    # Properties are spread over partition build.prop files and ramdisk
    # prop.default files (hotdog uses PRODUCT and SYSTEM_EXT), so read them all.
    command = (f"find {tf} -type f \\( -name build.prop "
               "-o -name prop.default \\) -exec cat {} +")
    props = parse_props(_ssh(host, command))
    missing = [p for p in PROPS if p not in props]
    if missing:
        raise BuildError(f"build.prop lacks {missing}")
    name = f"{props['ro.lineage.version']}-{props['ro.build.type']}-{props['ro.build.date.utc']}"
    dest = builds_dir(device.codename) / name
    remote_images = [image_source(device, i, tf) for i in images]
    sums = "".join(
        _ssh(host, f"cd {path.rsplit('/', 1)[0]} && sha256sum {path.rsplit('/', 1)[1]}")
        for path in remote_images
    )
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "SHA256SUMS").write_text(sums)
    sources = [f"{host}:{path}" for path in remote_images]
    subprocess.run(["rsync", "-a", "--progress", *sources, f"{dest}/"], check=True)
    verify(dest)
    (dest / "build.json").write_text(json.dumps(props, indent=2) + "\n")
    return dest


PMOS_OUT = f"{TREE}/pmos/out"


def latest_pmos(codename: str) -> Path:
    found = [p for p in builds_dir(codename).glob("pmos-*") if (p / "build.json").exists()]
    if not found:
        raise BuildError(f"no fetched postmarketOS builds: run `lindroid build fetch-pmos {codename}`")
    return max(found, key=lambda p: (p / "build.json").stat().st_mtime)


def fetch_pmos(device: Device, host: str = DEFAULT_MIRROR) -> Path:
    """Copy pmos/build.sh output: <codename>-boot.img and -linuxroot.img."""
    c = device.codename
    sums = _ssh(host, f"cat {PMOS_OUT}/{c}-SHA256SUMS")
    by_name = {line.split()[1]: line.split()[0] for line in sums.splitlines() if line.strip()}
    root_sha = by_name[f"{c}-linuxroot.img"]
    meta = {
        "distro": "postmarketos",
        "ui": device.linux["pmos_ui"],
        "root_uuid": _ssh(host, f"cat {PMOS_OUT}/{c}.root-uuid").strip(),
        "pmaports": _ssh(host, f"git -C {TREE}/pmos/work/pmaports rev-parse HEAD").strip(),
    }
    dest = builds_dir(c) / f"pmos-{meta['ui']}-{root_sha[:12]}"
    dest.mkdir(parents=True, exist_ok=True)
    for kind in ("boot", "linuxroot"):
        subprocess.run(["rsync", "-a", f"{host}:{PMOS_OUT}/{c}-{kind}.img", f"{dest}/{kind}.img"],
                       check=True)
    (dest / "SHA256SUMS").write_text(
        f"{by_name[f'{c}-boot.img']}  boot.img\n{root_sha}  linuxroot.img\n")
    verify(dest)
    (dest / "build.json").write_text(json.dumps(meta, indent=2) + "\n")
    return dest


def verify(build: Path) -> None:
    result = subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=build,
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise BuildError(f"{build} fails its checksums: {result.stdout.strip()}")


BOOT_MAGIC = b"ANDROID!"


def boot_kernel_version(image: Path) -> str | None:
    """The kernel release string inside an Android boot image, if it has one.

    A boot header v0-v2 carries the kernel directly. v3 and later keep it in a
    separate image, so there is nothing to read here and None is returned.
    Reading this is how a flash plan proves which kernel it is about to write,
    instead of trusting the directory name.
    """
    if not image.is_file():
        return None
    with image.open("rb") as handle:
        header = handle.read(4096)
        if header[:8] != BOOT_MAGIC:
            return None
        kernel_size = struct.unpack("<I", header[8:12])[0]
        page_size = struct.unpack("<I", header[36:40])[0]
        header_version = struct.unpack("<I", header[40:44])[0]
        if header_version >= 3 or not page_size or not kernel_size:
            return None
        handle.seek(page_size)
        kernel = handle.read(kernel_size)
    match = re.search(rb"Linux version (\d[^\x00 (]*)", kernel)
    return match.group(1).decode() if match else None


def latest(codename: str) -> Path:
    found = sorted(p for p in builds_dir(codename).glob("*")
                   if (p / "build.json").exists() and not p.name.startswith("pmos-"))
    if not found:
        raise BuildError(f"no fetched builds for {codename}: run `lindroid build fetch {codename}`")
    return max(found, key=lambda p: int(json.loads((p / "build.json").read_text())["ro.build.date.utc"]))
