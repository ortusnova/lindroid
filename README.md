# lindroid

One CLI to build, flash and manage OnePlus phones that dual-boot LineageOS
(slot A) and Linux (slot B).

| Phone | Codename | Android | Linux | Status |
|---|---|---|---|---|
| OnePlus 7 Pro | guacamole | LineageOS 24 (custom) | postmarketOS | primary target |
| OnePlus 7T Pro | hotdog | LineageOS 24 (custom) | postmarketOS | planned |
| OnePlus 6T | fajita | LineageOS 20 (custom) | Droidian | reference only |

The 6T work lives in [briancappello/oneplus6t](https://github.com/briancappello/oneplus6t)
(branch `los20-port`). This repo ports its proven pieces forward; it does not
build the 6T.

## Hosts

- **taichi**: build host (32 cores, podman). LineageOS source trees and signing
  keys live here, outside this repo.
- **p1**: phones plug in here. Flashing and device commands run here.

## Building

LineageOS is built by `lineage/build.sh` on taichi, inside a podman container.
`lindroid` does not build; it fetches finished builds and flashes them.

```sh
./lineage/build.sh image                        # once: the toolchain container
./lineage/build.sh build guacamole --developer  # what guacamole currently runs
./lineage/build.sh build hotdog --developer
```

`--developer` is what you want for any phone that runs `lindroid identity
backup`: it selects `userdebug` and exports `WITH_ADB_INSECURE=true` and
`LINDROID_DEVELOPER_MODE=true`, which together give `ro.debuggable=1` and the
`developer-mode-seed` service that writes `/data/adbroot/enabled`. Without it,
`userdebug` alone still ships `ro.debuggable=0` (LineageOS sets
`PRODUCT_NOT_DEBUGGABLE_IN_USERDEBUG` in `vendor/lineage/config/common.mk`) and
`adb root` is refused.

**Never run `mka`/`brunch`/`breakfast` by hand on the tree.** A hand-run build
skips the container, the two environment variables and the `vendor/extra`
overlay sync, and silently produces an image with no rooted debugging. It also
resolves tools against the host instead of the container, so it fails on
whatever the host happens to lack.

Each phase (`sync`, `lock`, `checkout`, `repair`, `keys`, `build`) is
described at the top of `lineage/build.sh`.

## Usage

```sh
uv sync
uv run lindroid build fetch hotdog    # copy a finished build from taichi
uv run lindroid devices   # supported phones
uv run lindroid status    # phones attached over adb/fastboot
uv run lindroid gpt verify          # dual-boot partition table (read-only)
uv run lindroid identity backup     # first thing on any new phone
uv run lindroid identity check      # static identity partitions unchanged?
uv run lindroid edl memorydump      # crash regions from a phone in EDL memory-dump mode
uv run pytest
```

## Identity protection

Device-unique partitions (attestation `keystore`, modem EFS, `persist`, NV
data) cannot be regenerated once lost. The 6T lost its keystore to an MSM/EDL
factory package that programs it from an empty file.

- Each device profile lists its protected partitions as `static` (must never
  change) or `live` (rewritten by the phone at runtime).
- `identity backup` dumps them over root adb, checks each transfer against an
  on-phone `sha256sum`, and mirrors the backup to taichi, where `sha256sum -c`
  must pass. Nothing that writes to a phone may run without such a backup.
- Every write goes through `lindroid.guard`, which refuses protected
  partitions. `identity scan-edl` refuses EDL/MSM packages that touch them.
- Backups live in `~/.local/share/lindroid/phones/<serial>/identity/` on both
  hosts, owner-only. They are never committed: they hold IMEIs and keys.

See `docs/plans/` for the current milestone.
