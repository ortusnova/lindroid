"""lindroid command line entry point."""

from __future__ import annotations

import argparse
import sys

from lindroid import adb, detect, devices, gpt, state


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
