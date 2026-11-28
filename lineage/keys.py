#!/usr/bin/env python3
"""Verify a generated LineageOS release key set.

    keys.py verify KEYS_DIR TREE SUBJECT

AOSP's development/tools/make_key ends with `trap '...; exit 1' EXIT`, so it
exits 1 on success and its status proves nothing. This checks the output
instead: every key the template expects exists, each private key matches its
certificate, the key sizes are what the template asks for, and every
certificate carries our subject.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path


def expected_keys(tree: Path) -> dict[str, int]:
    """Key name -> RSA bits, mirroring the template's keys.sh."""
    keys = {"avb": 4096}
    for pk8 in sorted((tree / "build/make/target/product/security").glob("*.pk8")):
        keys[pk8.stem] = 2048
    keys_mk = (tree / "lineage/scripts/lineage-priv-template/keys.mk").read_text()
    for name in sorted(set(re.findall(r":(\S+override)", keys_mk))):
        keys[name] = 4096
    return keys


def openssl(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["openssl", *args], input=data, capture_output=True, check=True).stdout


def check_key(directory: Path, name: str, bits: int, subject: str) -> list[str]:
    pk8, cert = directory / f"{name}.pk8", directory / f"{name}.x509.pem"
    if not pk8.is_file() or not cert.is_file():
        return [f"{name}: missing .pk8 or .x509.pem"]
    problems = []
    from_key = openssl("pkey", "-inform", "DER", "-in", str(pk8), "-pubout", "-outform", "DER")
    pub_pem = openssl("x509", "-in", str(cert), "-pubkey", "-noout")
    from_cert = openssl("pkey", "-pubin", "-outform", "DER", data=pub_pem)
    if from_key != from_cert:
        problems.append(f"{name}: private key does not match certificate")
    text = openssl("x509", "-in", str(cert), "-noout", "-text").decode()
    if f"({bits} bit)" not in text:
        problems.append(f"{name}: expected a {bits}-bit key")
    issuer = openssl("x509", "-in", str(cert), "-noout", "-subject", "-nameopt", "compat").decode()
    if subject not in issuer:
        problems.append(f"{name}: subject is not {subject!r}")
    return problems


def verify(keys_dir, tree, subject) -> int:
    keys_dir, tree = Path(keys_dir), Path(tree)
    keys = expected_keys(tree)
    problems = [p for name, bits in keys.items() for p in check_key(keys_dir, name, bits, subject)]
    for required in ("keys.mk", "Android.bp", "avb_custom_key.bin"):
        if not (keys_dir / required).is_file():
            problems.append(f"missing {required}")
    for p in problems:
        print(f"FAIL: {p}", file=sys.stderr)
    if problems:
        raise SystemExit(f"{len(problems)} problem(s) in {keys_dir}")
    print(f"release keys OK: {len(keys)} keys match their certificates and sizes")
    return 0


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:]
    sys.exit({"verify": verify}[cmd](*rest))
