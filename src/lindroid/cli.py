"""lindroid command line entry point."""

from __future__ import annotations

import argparse
import sys

from lindroid import detect, devices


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lindroid", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("devices", help="list supported phones").set_defaults(func=cmd_devices)
    sub.add_parser("status", help="show phones attached to this host").set_defaults(
        func=cmd_status
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
