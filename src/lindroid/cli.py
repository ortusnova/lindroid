"""lindroid command line entry point."""

from __future__ import annotations

import argparse
import sys

from datetime import datetime, timezone
from pathlib import Path

import json
import time

from lindroid import adb, analysis, builds, detect, device, devices, edl, flash, gpt, guard, identity, lineage, recovery, signing, state

REPO_ROOT = Path(__file__).resolve().parents[2]


def cmd_devices(args: argparse.Namespace) -> int:
    for d in devices.all_devices():
        print(
            f"{d.codename:<10} {d.name:<15} {d.role:<9} "
            f"LineageOS {d.lineage['branch']} (slot {d.lineage['slot']}) + "
            f"{d.linux['distro']} (slot {d.linux['slot']})"
        )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    phones = detect.attached()
    if not phones:
        print("no phone attached over adb or fastboot")
        return 1
    for p in phones:
        print(f"{p.serial:<12} {p.mode:<10} {p.codename or 'unknown'}")
    return 0


def pick_phone(serial: str | None) -> detect.Attached:
    phones = [p for p in detect.attached() if serial in (None, p.serial)]
    if len(phones) != 1:
        found = ", ".join(p.serial for p in phones) or "none"
        raise SystemExit(f"need exactly one phone (found: {found}); pass --serial")
    return phones[0]


def _exact_match(phone: adb.Phone, rules: dict, total: int) -> list[str]:
    """Compare against the exact tables saved for this serial, if any."""
    lun, ss = rules["lun"], rules["sector_size"]
    problems = []
    for kind in ("primary", "backup"):
        saved = state.phone_dir(phone.serial) / "gpt" / f"{lun}-{kind}.bin"
        if not saved.exists():
            continue
        want = saved.read_bytes()
        n = len(want) // ss
        first = 0 if kind == "primary" else total - n
        if phone.read_sectors(lun, ss, first, n) != want:
            problems.append(f"{lun} {kind} GPT differs from {saved}")
        else:
            print(f"{lun} {kind} GPT matches {saved} byte for byte")
    return problems


def cmd_gpt_verify(args: argparse.Namespace) -> int:
    attached = pick_phone(args.serial)
    if attached.codename is None:
        raise SystemExit(f"{attached.serial}: codename unknown in mode {attached.mode}")
    profile = devices.load(attached.codename)
    if profile.gpt is None:
        raise SystemExit(f"{profile.codename} has no dual-boot GPT layout defined yet")
    rules = profile.gpt
    phone = adb.Phone(attached.serial)
    phone.require_root()

    primary, backup = gpt.read_tables(phone, rules["lun"], rules["sector_size"])
    problems = gpt.check_dualboot(primary, backup, rules)
    for name in (rules["data_partition"], rules["rootfs_partition"]):
        try:
            p = primary.get(name)
            gib = p.sectors * rules["sector_size"] / 2**30
            print(f"{name:<10} sectors {p.first}-{p.last}  {gib:.1f} GiB")
        except gpt.GptError:
            pass
    total = phone.block_sectors(rules["lun"], rules["sector_size"])
    problems += _exact_match(phone, rules, total)

    for problem in problems:
        print(f"FAIL: {problem}")
    print("GPT OK" if not problems else f"GPT has {len(problems)} problem(s)")
    return 1 if problems else 0


def _rooted_profile(serial: str | None) -> tuple[devices.Device, adb.Phone]:
    attached = pick_phone(serial)
    if attached.codename is None:
        raise SystemExit(f"{attached.serial}: codename unknown in mode {attached.mode}")
    profile = devices.load(attached.codename)
    if not profile.identity:
        raise SystemExit(f"{profile.codename} has no identity partitions defined")
    phone = adb.Phone(attached.serial)
    phone.require_root()
    return profile, phone


def _show(backup: identity.Backup) -> None:
    m = backup.meta
    where = f"mirrored to {m['mirror']['host']}" if backup.mirrored else "NOT mirrored"
    print(f"{backup.path.name}  {m['codename']}  {len(backup.sums)} partitions  {where}")
    blank = [
        label for label in sorted(backup.sums)
        if identity.is_blank(backup.path / "parts" / f"{label}.img")
    ]
    if blank:
        print(f"  blank (all zero): {', '.join(blank)}")


def cmd_identity_backup(args: argparse.Namespace) -> int:
    profile, phone = _rooted_profile(args.serial)
    backup = identity.take(profile, phone)
    print(f"saved and verified {backup.path}")
    backup = identity.mirror(backup, args.mirror)
    print(f"mirrored and verified on {args.mirror}")
    _show(backup)
    return 0


def cmd_identity_import(args: argparse.Namespace) -> int:
    profile = devices.load(args.codename)
    source = Path(args.source).expanduser()
    taken_at = args.taken_at or datetime.fromtimestamp(
        (source / "SHA256SUMS").stat().st_mtime
    ).astimezone().isoformat(timespec="seconds")
    backup = identity.import_dir(profile, args.serial, source, taken_at)
    print(f"imported and verified {backup.path}")
    backup = identity.mirror(backup, args.mirror)
    print(f"mirrored and verified on {args.mirror}")
    _show(backup)
    return 0


def cmd_identity_list(args: argparse.Namespace) -> int:
    found = identity.backups(args.serial)
    for backup in found:
        _show(backup)
    if not found:
        print(f"no identity backups for {args.serial}")
    return 0 if found else 1


def cmd_identity_check(args: argparse.Namespace) -> int:
    profile, phone = _rooted_profile(args.serial)
    reference = identity.require_safe_backup(phone.serial)
    static, live = identity.drift(profile, phone, reference)
    print(f"compared against {reference.path.name}")
    if live:
        print(f"live partitions changed (expected at runtime): {', '.join(live)}")
    for label in static:
        print(f"FAIL: static identity partition changed: {label}")
    print("identity OK" if not static else "IDENTITY DAMAGED: restore from backup")
    return 1 if static else 0


def cmd_identity_scan_edl(args: argparse.Namespace) -> int:
    profile = devices.load(args.codename)
    try:
        guard.check_edl_package(profile, Path(args.package))
    except guard.ProtectedPartition as e:
        print(f"UNSAFE: {e}")
        return 1
    print("package writes no protected partitions")
    return 0


def cmd_lineage_status(args: argparse.Namespace) -> int:
    """Exit 0 when the lock is current, 2 when a security update is due."""
    branches = sorted({d.lineage["branch"] for d in devices.all_devices() if d.role != "reference"})
    due = False
    for branch in branches:
        bump = lineage.upstream_bump(branch)
        lock = lineage.read_lock(REPO_ROOT, branch)
        print(f"{branch}: upstream security patch {bump.level} "
              f"(bumped {bump.committed_at}, {bump.commit[:12]})")
        if lock is None:
            due = True
            print("  NO LOCK: create the baseline lock first")
            continue
        print(f"  locked at {lock.cut_at}, patch {lock.security_patch} ({lock.reason})")
        if lineage.security_update_due(lock, bump):
            due = True
            print(f"  SECURITY UPDATE DUE: re-lock at {bump.committed_at}")
    return 2 if due else 0


def cmd_build_fetch(args: argparse.Namespace) -> int:
    dest = builds.fetch(devices.load(args.codename), args.host)
    props = json.loads((dest / "build.json").read_text())
    print(f"fetched and verified {dest}")
    print(f"  {props['ro.lineage.version']} {props['ro.build.type']}, "
          f"patch {props['ro.build.version.security_patch']}, "
          f"debuggable={props['ro.debuggable']} adb.secure={props['ro.adb.secure']}")
    return 0


def cmd_build_fetch_pmos(args: argparse.Namespace) -> int:
    dest = builds.fetch_pmos(devices.load(args.codename), args.host)
    meta = json.loads((dest / "build.json").read_text())
    print(f"fetched and verified {dest}")
    print(f"  postmarketOS {meta['ui']}, root UUID {meta['root_uuid']}, pmaports {meta['pmaports'][:12]}")
    return 0


def cmd_flash_pmos(args: argparse.Namespace) -> int:
    profile, phone = _rooted_profile(args.serial)
    build_dir = Path(args.build) if args.build else builds.latest_pmos(profile.codename)
    p = flash.plan_linux(profile, phone.serial, build_dir)
    reference = flash.gate(profile, phone)
    print(f"phone {phone.serial} ({profile.codename}), identity OK against {reference.path.name}")
    print(f"build {build_dir.name}")
    for partition, image in p.writes:
        print(f"  {partition:<10} <- {image.name} ({image.stat().st_size // 2**20} MiB)")
    for partition in p.zero_fills:
        print(f"  {partition:<10} <- zeros, written on the phone")
    print(f"written from recovery and read back; then set_active {p.slot} via fastbootd, boot postmarketOS")
    if not args.yes:
        print("plan only; pass --yes to flash")
        return 0
    flash.execute(p, recovery.Recovery(phone.serial), device)
    print("rebooting into postmarketOS; first boot takes a few minutes")
    return 0


def _last_flash_path(serial: str) -> Path:
    return state.phone_dir(serial) / "last-flash.json"


def cmd_flash_lineage(args: argparse.Namespace) -> int:
    profile, phone = _rooted_profile(args.serial)
    build_dir = Path(args.build) if args.build else builds.latest(profile.codename)
    p = flash.plan(profile, phone.serial, build_dir)
    reference = flash.gate(profile, phone)
    print(f"phone {phone.serial} ({profile.codename}), identity OK against {reference.path.name}")
    print(f"build {build_dir.name}")
    props = p.build
    built = datetime.fromtimestamp(int(props["ro.build.date.utc"]), timezone.utc)
    print(f"  lineage   {props['ro.lineage.version']}  {props['ro.build.type']}"
          f"  security patch {props['ro.build.version.security_patch']}")
    print(f"  built     {built:%Y-%m-%d %H:%M:%SZ}")
    print(f"  kernel    {p.kernel_version or 'not in boot.img (header v3+)'}")
    print("  checksums verified against SHA256SUMS")
    for partition, image in p.writes:
        print(f"  {partition:<10} <- {image.name} ({image.stat().st_size // 2**20} MiB)")
    print(f"written from recovery and read back; then set_active {p.slot} via fastbootd, boot")
    if not _last_flash_path(phone.serial).exists():
        print("WARNING: lindroid has never flashed this phone. If its current OS is signed")
        print("  with other keys, format data after this flash: `adb reboot recovery`, then")
        print("  Factory reset -> Format data/factory reset.")
    if not args.yes:
        print("plan only; pass --yes to flash")
        return 0
    flash.execute(p, recovery.Recovery(phone.serial), device)
    _last_flash_path(phone.serial).write_text(json.dumps(
        {"build": str(build_dir), "props": p.build, "slot": p.slot}, indent=2) + "\n")
    print(f"booted; run `lindroid flash verify --serial {phone.serial}`")
    return 0


def _wait_for_android(serial: str, seconds: int) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        phones = [p for p in detect.attached() if p.serial == serial]
        if phones and phones[0].mode == "device":
            phone = adb.Phone(serial)
            if phone.getprop("sys.boot_completed") == "1":
                return
        time.sleep(5)
    raise SystemExit(f"{serial} did not finish booting Android within {seconds}s")


def cmd_flash_verify(args: argparse.Namespace) -> int:
    # The phone is usually still booting here, so with --serial wait for it
    # rather than requiring it to be attached already.
    serial = args.serial or pick_phone(None).serial
    record = json.loads(_last_flash_path(serial).read_text())
    _wait_for_android(serial, args.wait)
    phone = adb.Phone(serial)
    profile = devices.load(phone.getprop("ro.lineage.device"))
    problems = []
    for key, want in record["props"].items():
        got = phone.getprop(key)
        if got != want:
            problems.append(f"{key} is {got!r}, flashed build has {want!r}")
    if phone.getprop("ro.boot.slot_suffix") != f"_{record['slot']}":
        problems.append(f"booted slot {phone.getprop('ro.boot.slot_suffix')}, expected _{record['slot']}")
    if profile.lineage.get("developer"):
        phone._adb("root")  # restarts adbd as root
        time.sleep(3)
        _wait_for_android(serial, 60)
        if phone.shell("id -u") != "0":
            problems.append("adb root did not give a root shell")
        for key, want in (("development_settings_enabled", "1"), ("adb_enabled", "1"),
                          ("stay_on_while_plugged_in", "7")):
            got = phone.shell(f"settings get global {key}")
            if got != want:
                problems.append(f"settings global {key} is {got!r}, expected {want!r}")
    for problem in problems:
        print(f"FAIL: {problem}")
    print(f"booted {phone.getprop('ro.lineage.version')} {phone.getprop('ro.build.type')} "
          f"on slot {phone.getprop('ro.boot.slot_suffix')}")
    if problems:
        return 1
    print("flash OK; now run `lindroid identity check` and `lindroid gpt verify`")
    return 0


def cmd_signing_fetch(args: argparse.Namespace) -> int:
    dest = signing.fetch(args.host)
    count = sum(1 for _ in dest.glob("*.pk8"))
    print(f"release keys verified on {args.host} and mirrored to {dest} ({count} .pk8)")
    return 0


def cmd_edl_memorydump(args: argparse.Namespace) -> int:
    partitions = args.partitions.split(",") if args.partitions else edl.CRASH_PARTITIONS
    out = edl.memorydump(
        partitions,
        serial=args.serial,
        tool=Path(args.tool) if args.tool else None,
        debug=not args.no_debug,
    )
    print(f"memory dump saved in {out}")
    return 0


def cmd_edl_read(args: argparse.Namespace) -> int:
    out = edl.read_memory(
        args.address,
        args.length,
        serial=args.serial,
        tool=Path(args.tool) if args.tool else None,
        out=Path(args.out) if args.out else None,
        reset=args.reset,
        debug=args.debug,
    )
    print(f"raw read saved in {out}")
    return 0


def cmd_edl_analyze(args: argparse.Namespace) -> int:
    print(analysis.describe(Path(args.path), limit=args.limit))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lindroid", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("devices", help="list supported phones").set_defaults(func=cmd_devices)
    sub.add_parser("status", help="show phones attached to this host").set_defaults(
        func=cmd_status
    )
    gpt_cmd = sub.add_parser("gpt", help="partition table checks").add_subparsers(
        dest="gpt_command", required=True
    )
    verify = gpt_cmd.add_parser("verify", help="check the dual-boot GPT (read-only)")
    verify.add_argument("--serial")
    verify.set_defaults(func=cmd_gpt_verify)

    ident = sub.add_parser(
        "identity", help="back up and protect device-unique partitions"
    ).add_subparsers(dest="identity_command", required=True)
    p = ident.add_parser("backup", help="dump, verify and mirror identity partitions")
    p.add_argument("--serial")
    p.add_argument("--mirror", default=identity.DEFAULT_MIRROR)
    p.set_defaults(func=cmd_identity_backup)
    p = ident.add_parser("import", help="import identity partitions from an old full backup")
    p.add_argument("source", help="directory with parts/<label>.img and SHA256SUMS")
    p.add_argument("--serial", required=True)
    p.add_argument("--codename", required=True)
    p.add_argument("--taken-at", help="ISO time of the original backup (default: SHA256SUMS mtime)")
    p.add_argument("--mirror", default=identity.DEFAULT_MIRROR)
    p.set_defaults(func=cmd_identity_import)
    p = ident.add_parser("list", help="list identity backups for a serial")
    p.add_argument("--serial", required=True)
    p.set_defaults(func=cmd_identity_list)
    p = ident.add_parser("check", help="compare the phone against its latest safe backup")
    p.add_argument("--serial")
    p.set_defaults(func=cmd_identity_check)
    p = ident.add_parser("scan-edl", help="refuse an EDL/MSM package that writes identity")
    p.add_argument("package", help="directory containing rawprogram*.xml")
    p.add_argument("--codename", required=True)
    p.set_defaults(func=cmd_identity_scan_edl)

    lin = sub.add_parser("lineage", help="LineageOS source locks").add_subparsers(
        dest="lineage_command", required=True
    )
    p = lin.add_parser("status", help="compare our locks with upstream security bumps")
    p.set_defaults(func=cmd_lineage_status)

    sig = sub.add_parser("signing", help="LineageOS release keys").add_subparsers(
        dest="signing_command", required=True
    )
    p = sig.add_parser("fetch", help="mirror the release keys from the build host")
    p.add_argument("--host", default=identity.DEFAULT_MIRROR)
    p.set_defaults(func=cmd_signing_fetch)

    edl_cmd = sub.add_parser(
        "edl", help="low-level EDL operations"
    ).add_subparsers(dest="edl_command", required=True)
    p = edl_cmd.add_parser(
        "memorydump", help="dump crash regions from a phone in EDL memory-dump mode"
    )
    p.add_argument("--serial", help="phone serial used to file the dump (default: unknown)")
    p.add_argument(
        "--partitions",
        help=f"comma-separated memory regions (default: {','.join(edl.CRASH_PARTITIONS)})",
    )
    p.add_argument(
        "--tool",
        help="path to the upstream edl.py (default: ~/oneplus6t/edl/edl.py)",
    )
    p.add_argument(
        "--no-debug",
        action="store_true",
        help="do not pass --debugmode to the EDL client",
    )
    p.set_defaults(func=cmd_edl_memorydump)

    p = edl_cmd.add_parser(
        "read",
        help="read a physical address range from a phone in memory-dump mode",
    )
    p.add_argument("address", type=lambda text: int(text, 0), help="e.g. 0xA9800000")
    p.add_argument("length", type=lambda text: int(text, 0), help="e.g. 0x400000")
    p.add_argument("--serial", help="phone serial used to file the read (default: unknown)")
    p.add_argument("--out", help="write the bytes here instead of a fresh directory")
    p.add_argument(
        "--reset",
        action="store_true",
        help="reset the phone afterwards (reboots it and discards DDR)",
    )
    p.add_argument("--debug", action="store_true", help="log the USB protocol")
    p.add_argument(
        "--tool",
        help="path to the upstream edl.py (default: the vendored tools/edl/edl.py)",
    )
    p.set_defaults(func=cmd_edl_read)

    p = edl_cmd.add_parser(
        "analyze", help="scan a crash dump for panic and boot-failure markers"
    )
    p.add_argument("path", help="a file, or a dump directory to scan recursively")
    p.add_argument("--limit", type=int, default=40, help="markers per file (default: 40)")
    p.set_defaults(func=cmd_edl_analyze)

    bld = sub.add_parser("build", help="built LineageOS images").add_subparsers(
        dest="build_command", required=True
    )
    p = bld.add_parser("fetch", help="copy and verify the latest build from the build host")
    p.add_argument("codename")
    p.add_argument("--host", default=identity.DEFAULT_MIRROR)
    p.set_defaults(func=cmd_build_fetch)
    p = bld.add_parser("fetch-pmos", help="copy and verify the postmarketOS build")
    p.add_argument("codename")
    p.add_argument("--host", default=identity.DEFAULT_MIRROR)
    p.set_defaults(func=cmd_build_fetch_pmos)

    fl = sub.add_parser("flash", help="flash a phone").add_subparsers(
        dest="flash_command", required=True
    )
    p = fl.add_parser("lineage", help="flash LineageOS to its slot (plan only without --yes)")
    p.add_argument("--serial")
    p.add_argument("--build", help="fetched build directory (default: latest)")
    p.add_argument("--yes", action="store_true", help="actually flash")
    p.set_defaults(func=cmd_flash_lineage)
    p = fl.add_parser("pmos", help="flash postmarketOS to the Linux slot (plan only without --yes)")
    p.add_argument("--serial")
    p.add_argument("--build", help="fetched postmarketOS build directory (default: latest)")
    p.add_argument("--yes", action="store_true", help="actually flash")
    p.set_defaults(func=cmd_flash_pmos)
    p = fl.add_parser("verify", help="check the phone booted the flashed build")
    p.add_argument("--serial")
    p.add_argument("--wait", type=int, default=600, help="seconds to wait for boot")
    p.set_defaults(func=cmd_flash_verify)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
