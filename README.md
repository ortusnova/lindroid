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

## Usage

```sh
uv sync
uv run lindroid devices   # supported phones
uv run lindroid status    # phones attached over adb/fastboot
uv run pytest
```

See `docs/plans/` for the current milestone.
