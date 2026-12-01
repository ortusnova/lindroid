import json
import struct

from lindroid import builds
from lindroid.devices import Device


PROPERTIES = """\
ro.lineage.version=24.0-20261201-UNOFFICIAL-hotdog
ro.build.type=userdebug
ro.build.date.utc=1796096839
ro.debuggable=1
ro.adb.secure=0
ro.build.version.security_patch=2026-11-01
"""


def test_fetch_reads_properties_across_target_files_layout(monkeypatch, tmp_path):
    device = Device(
        codename="hotdog",
        name="OnePlus 7T Pro",
        soc="sm8150",
        role="planned",
        lineage={"branch": "lineage-24.0", "lunch": "lineage_hotdog", "images": []},
        linux={},
    )
    commands = []

    def fake_ssh(host, command):
        assert host == "taichi"
        commands.append(command)
        return PROPERTIES if command.startswith("find ") else ""

    monkeypatch.setattr(builds, "_ssh", fake_ssh)
    monkeypatch.setattr(builds, "builds_dir", lambda _codename: tmp_path)
    monkeypatch.setattr(builds.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(builds, "verify", lambda _dest: None)

    dest = builds.fetch(device)

    expected_root = builds.target_files_dir(device, device.lineage["branch"])
    assert commands[0].startswith(f"find {expected_root} -type f ")
    assert "-name build.prop" in commands[0]
    assert "-name prop.default" in commands[0]
    assert json.loads((dest / "build.json").read_text()) == builds.parse_props(PROPERTIES)


def test_fetch_reads_super_from_product_out(monkeypatch, tmp_path):
    device = Device(
        codename="hotdog",
        name="OnePlus 7T Pro",
        soc="sm8150",
        role="planned",
        lineage={"branch": "lineage-24.0", "lunch": "lineage_hotdog",
                 "images": ["boot", "super"]},
        linux={},
    )
    commands, rsync = [], []

    def fake_ssh(_host, command):
        commands.append(command)
        if command.startswith("find "):
            return PROPERTIES
        return f"{'0' * 64}  {command.rsplit('/', 1)[1].removeprefix('sha256sum ')}\n" \
            if command.startswith("cd ") else ""

    def fake_run(*args, **kwargs):
        rsync.append(args[0])

    monkeypatch.setattr(builds, "_ssh", fake_ssh)
    monkeypatch.setattr(builds, "builds_dir", lambda _codename: tmp_path)
    monkeypatch.setattr(builds.subprocess, "run", fake_run)
    monkeypatch.setattr(builds, "verify", lambda _dest: None)

    builds.fetch(device)
    root = builds.target_files_dir(device, device.lineage["branch"])
    assert commands[1] == f"cd {root}/IMAGES && sha256sum boot.img"
    assert commands[2] == (f"cd {builds.TREE}/lineage-24.0/out/target/product/hotdog && "
                           "sha256sum super.img")
    assert rsync[0][-2:] == [f"taichi:{builds.TREE}/lineage-24.0/out/target/product/hotdog/super.img",
                             f"{tmp_path}/24.0-20261201-UNOFFICIAL-hotdog-userdebug-1796096839/"]


def _boot_image(tmp_path, kernel: bytes, header_version: int = 2):
    header = bytearray(4096)
    header[0:8] = b"ANDROID!"
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 36, 4096)
    struct.pack_into("<I", header, 40, header_version)
    image = tmp_path / "boot.img"
    image.write_bytes(bytes(header) + kernel)
    return image


def test_boot_kernel_version_reads_the_release_string(tmp_path):
    kernel = (b"\x00" * 64
              + b"Linux version 4.14.357-openela-perf-g9f007fac27dc-dirty (builder) #5 SMP"
              + b"\x00" * 64)
    image = _boot_image(tmp_path, kernel)
    assert builds.boot_kernel_version(image) == "4.14.357-openela-perf-g9f007fac27dc-dirty"


def test_boot_kernel_version_ignores_the_rodata_format_string(tmp_path):
    # .rodata holds the literal "Linux version %s" long before the real string
    kernel = (b"Linux version %s (%s)\x00" * 8
              + b"Linux version 4.14.357-openela-perf-g9f007fac27dc-dirty (b) #5 SMP"
              + b"\x00" * 64)
    image = _boot_image(tmp_path, kernel)
    assert builds.boot_kernel_version(image) == "4.14.357-openela-perf-g9f007fac27dc-dirty"


def test_boot_kernel_version_is_none_when_the_kernel_is_elsewhere(tmp_path):
    # header v3+ keeps the kernel out of boot.img
    image = _boot_image(tmp_path, b"Linux version 6.1.0", header_version=3)
    assert builds.boot_kernel_version(image) is None


def test_boot_kernel_version_is_none_for_a_missing_image(tmp_path):
    assert builds.boot_kernel_version(tmp_path / "nope.img") is None
