#!/usr/bin/env python3
"""Read physical memory from a phone in Sahara memory-dump mode.

The crash-dump table only lists the regions the bootloader chose to expose.
The kernel's pstore/ramoops area is normally not in that table, so a panic log
can sit in DDR untouched while every ``memorydump`` run returns an empty KMSG
region. This reads physical ranges directly.

Read-only: no flash is touched. Several ranges can be read in one session,
which matters because the phone only hands out one Sahara hello per crash.

    uv run --project tools/edl python tools/edl/memread.py \
        0xA9800000 0x400000 ramoops.bin \
        0x85eb9f04 0xe6c cmm.bin

If a run is interrupted the phone is left waiting for another read, and the
next run cannot get a hello. Either pass --attach (with the right --bits) or
use --reset-only to reboot the phone back into a fresh crash-dump session.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from edlclient.Config.usb_ids import default_ids
from edlclient.Library.Connection.usblib import usb_class
from edlclient.Library.sahara import sahara
from edlclient.Library.sahara_defs import cmd_t, sahara_mode_t


def parse_int(text: str) -> int:
    return int(text, 0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="memread", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "spec",
        nargs="*",
        metavar="ADDRESS LENGTH OUTFILE",
        help="one or more address/length/outfile triples",
    )
    parser.add_argument(
        "--reset-only",
        action="store_true",
        help="just send a Sahara reset and exit (reboots the phone)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="send a Sahara reset after the reads (reboots the phone)",
    )
    parser.add_argument(
        "--attach",
        action="store_true",
        help="skip the hello and reuse an open memory-dump session",
    )
    parser.add_argument(
        "--bits",
        type=int,
        choices=(32, 64),
        default=64,
        help="address width when attaching (default: 64)",
    )
    parser.add_argument("--debug", action="store_true", help="log the USB protocol")
    return parser


def parse_specs(spec: list[str]) -> list[tuple[int, int, str]]:
    if len(spec) % 3:
        raise SystemExit("address/length/outfile must come in threes")
    return [
        (parse_int(spec[i]), parse_int(spec[i + 1]), spec[i + 2])
        for i in range(0, len(spec), 3)
    ]


def connect_device(debug: bool):
    level = logging.DEBUG if debug else logging.CRITICAL
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.WARNING, format="%(message)s"
    )
    cdc = usb_class(loglevel=level, portconfig=default_ids)
    if not cdc.connect(portname=None):
        print("no Qualcomm device on USB", file=sys.stderr)
        return None
    print(f"device {cdc.vid:04x}:{cdc.pid:04x}")
    cdc.timeout = 1500
    return cdc


def open_session(sah, args) -> int:
    """Get the phone into a state where memory reads are accepted."""
    if args.attach:
        print(f"attaching to an open session ({args.bits}-bit)")
        sah.bit64 = args.bits == 64
        return 0

    resp = sah.connect()
    if resp.get("mode") != "sahara" or resp.get("cmd") != cmd_t.SAHARA_HELLO_REQ:
        print(
            f"device did not send a Sahara hello (got {resp.get('mode')}); "
            "if an earlier read was interrupted, retry with --attach or --reset-only",
            file=sys.stderr,
        )
        return 3

    hello = resp["data"]
    if hello.mode != sahara_mode_t.SAHARA_MODE_MEMORY_DEBUG:
        print(
            f"device is not in memory-dump mode (mode={hello.mode}); "
            "reset it into crash-dump mode first",
            file=sys.stderr,
        )
        return 4

    if not sah.cmd_hello(sahara_mode_t.SAHARA_MODE_MEMORY_DEBUG, version=sah.version):
        print("could not answer the Sahara hello", file=sys.stderr)
        return 5
    desc = sah.get_rsp()
    if desc.get("cmd") not in (
        cmd_t.SAHARA_MEMORY_DEBUG,
        cmd_t.SAHARA_64BIT_MEMORY_DEBUG,
    ):
        print(f"unexpected memory-debug reply: {desc.get('cmd')}", file=sys.stderr)
        return 6
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    specs = parse_specs(args.spec)
    if not specs and not args.reset_only:
        raise SystemExit("give at least one address/length/outfile triple")

    cdc = connect_device(args.debug)
    if cdc is None:
        return 2

    sah = sahara(cdc, logging.CRITICAL)
    sah.programmer = ""

    if args.reset_only:
        print("sending a Sahara reset")
        sah.connect()  # consume the hello if there is one
        ok = sah.cmd_reset()
        print("reset accepted" if ok else "reset not acknowledged")
        return 0 if ok else 8

    code = open_session(sah, args)
    if code:
        return code

    for address, length, outfile in specs:
        print(f"reading {length:#x} bytes from {address:#x} into {outfile}")
        started = time.monotonic()
        with open(outfile, "wb") as out:
            sah.read_memory(address, length, display=True, wf=out)
            written = out.tell()
        elapsed = time.monotonic() - started
        if written != length:
            print(f"short read: {written} of {length} bytes", file=sys.stderr)
            return 7
        rate = written / elapsed / 1024 if elapsed else 0
        print(f"wrote {written} bytes in {elapsed:.1f}s ({rate:.0f} KiB/s)")

    if args.reset:
        print("resetting the phone")
        sah.cmd_reset()
    return 0


if __name__ == "__main__":
    sys.exit(main())
