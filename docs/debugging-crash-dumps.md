# Reading a crash dump from a OnePlus in crash-dump mode

The phone shows `Qualcomm CrashDump Mode` and enumerates as `05c6:900e`
(Sahara, memory-dump mode). Nothing here writes to flash.

## Get a fresh crash

A dump is produced by the crash itself, so reset and let it crash again:

    # hold Power 10-15s (some units need Power + Vol Up) until the screen is black
    lsusb | grep 05c6      # expect 05c6:900e once it has crashed again

Do not power off and leave it off: DDR loses the image on a full power cycle.
Resetting is fine, switching off is not.

## Read the regions the bootloader exposes

    uv run lindroid edl memorydump --serial 4c9def28

Writes a fresh directory under `~/.local/share/lindroid/phones/<serial>/edl/`
and never touches a previous dump. The client ends with a Sahara reset, so the
phone reboots and crashes again afterwards; that is expected.

These regions are often empty even when the phone died hard. On the 7T Pro the
`KMSG` and `PMSG` regions hold bitmaps, not text, and `CD_STRCT` is all zeros.
Do not conclude from them alone that nothing was logged.

## Read arbitrary physical memory

The real kernel log is not in the crash-dump table. Read it directly:

    uv run lindroid edl read 0x80000000 0x20000000 --serial 4c9def28

That is 512 MiB and takes about 13 s at ~40 MiB/s. The kernel log buffer sits
in low DDR; on the 7T Pro the current build's log starts at `0x82f60480` and
begins with `Booting Linux on physical CPU 0x0`.

Several ranges in one session:

    uv run lindroid edl read 0x82f60480 0x100000 --out /tmp/log.bin

The phone hands out one Sahara hello per crash, so a second run cannot start a
new session. If a run is interrupted, the phone is left waiting for another
read; either pass `--attach`, or reset it back into a fresh crash with:

    uv run tools/edl/memread.py --reset-only

`--reset` does the same after the reads.

## Find the evidence

    uv run lindroid edl analyze <file-or-dump-directory>

Reports panic and boot-failure markers with the text around each hit, and any
ramoops headers.

Beware of false positives: a raw DDR image contains the kernel's `.rodata`,
so `Kernel panic - not syncing: %s` matches the *format string* long before it
matches a real log line. A real line has a timestamp and no `%s`:

    [    0.500683] KE Project from SMEM_PROJECT_INFO:19801

Rendered log lines look like `[<seconds>.<micros>]`, so grepping for that
pattern is the reliable way to reconstruct a log from a raw image.




