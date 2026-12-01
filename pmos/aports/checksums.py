#!/usr/bin/env python3
"""Refresh the sha512sums of local source files in pmos/aports APKBUILDs.

    pmos/aports/checksums.py            rewrite every APKBUILD under pmos/aports
    pmos/aports/checksums.py --check    exit 1 if any would change

Only files that sit next to the APKBUILD are hashed. Checksums of downloaded
sources (kernel tarball, firmware blobs) are pins taken from upstream and are
never recomputed here. A local source with no line yet gets one, placed after
the source listed before it (abuild compares the two lists in order).
"""
import hashlib
import pathlib
import re
import sys

BLOCK = re.compile(r'^sha512sums="\n(.*?)^"$', re.S | re.M)


def local_sources(text, directory):
    """Local file names from the source= block, in order."""
    match = re.search(r'^source="(.*?)"', text, re.S | re.M)
    names = []
    for token in (match.group(1).split() if match else []):
        name = token.split("::")[0]
        if "$" not in name and (directory / name).is_file():
            names.append(name)
    return names


def source_names(text):
    """File names of every source= entry, downloaded ones included, in order.

    Variables set in the APKBUILD are expanded so that a downloaded source
    such as name-$_pkgver.tar.xz matches its checksum line. An entry whose
    name still holds a variable afterwards matches no line and is ignored.
    """
    match = re.search(r'^source="(.*?)"', text, re.S | re.M)
    if not match:
        return []
    variables = dict(re.findall(r'^(\w+)=([^"\s]*)$', text, re.M))
    variables.update(re.findall(r'^(\w+)="([^"]*)"', text, re.M))
    block = match.group(1)
    for _ in range(5):
        block = re.sub(r"\$\{?(\w+)\}?", lambda m: variables.get(m.group(1), m.group(0)), block)
    return [token.split("::")[0].rsplit("/", 1)[-1] for token in block.split()]


def refresh(apkbuild):
    text = apkbuild.read_text()
    block = BLOCK.search(text)
    if not block:
        return text, text
    directory = apkbuild.parent
    lines, seen = [], set()
    for line in block.group(1).splitlines():
        digest, _, name = line.partition("  ")
        if name and (directory / name).is_file():
            digest = hashlib.sha512((directory / name).read_bytes()).hexdigest()
            seen.add(name)
        lines.append(f"{digest}  {name}" if name else line)
    # abuild checks sources against sha512sums in order, so a new file's line
    # goes right after the line of the nearest source listed before it,
    # whether that one is local or downloaded.
    order = source_names(text)
    for name in local_sources(text, directory):
        if name not in seen:
            digest = hashlib.sha512((directory / name).read_bytes()).hexdigest()
            names = [line.partition("  ")[2] for line in lines]
            before = order[:order.index(name)] if name in order else []
            at = next((names.index(n) + 1 for n in reversed(before) if n in names), 0)
            lines.insert(at, f"{digest}  {name}")
    new_block = 'sha512sums="\n' + "\n".join(lines) + '\n"'
    return text, text[:block.start()] + new_block + text[block.end():]


def main():
    check = "--check" in sys.argv[1:]
    stale = []
    for apkbuild in sorted(pathlib.Path(__file__).parent.rglob("APKBUILD")):
        old, new = refresh(apkbuild)
        if old != new:
            stale.append(apkbuild)
            if not check:
                apkbuild.write_text(new)
                print(f"updated {apkbuild}")
    if check and stale:
        for apkbuild in stale:
            print(f"stale checksums: {apkbuild}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
