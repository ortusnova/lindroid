# pmaports packages lindroid replaces

Each package directory here replaces the one in the pinned pmaports checkout
(`pmos/lock.toml`) whole. `pmos/build.sh` copies them in after it resets the
checkout. The layout mirrors pmaports.

Hardware support for the OnePlus 7 Pro comes from projects that already run it
on real phones. Their files are copied here unchanged unless "Local changes"
says otherwise. Do not replace them with our own guesses: change them only for
a reason found on our hardware, and record it below.

## Sources

| Project | Commit | Used for |
|---|---|---|
| [emilyastranova/guacamole_nura](https://github.com/emilyastranova/guacamole_nura) | `70e6dd14271584e81555bc01ce57971bc8d3bdf9` (2026-11-24) | Kernel patches `0004`-`0051`, kernel config, device tree, device package files |
| [jboptical/guacamole-linux-kit](https://github.com/jboptical/guacamole-linux-kit) | `677763d1d856bcd1f497481a9428c79bb2aa1790` (2026-10-28) | Kernel patches `0101`, `0103`, `0104`, `0105` |
| [M1DNYT3/firmware-oneplus-guacamole](https://github.com/M1DNYT3/firmware-oneplus-guacamole) | `f071a51faf6f6250c35662e8091deb2cb484a025` | GPU zap shader, downloaded at build time |
| pmaports `v26.06` | `pmos/lock.toml` | Kernel patches `0001`-`0003`, `deviceinfo` |

guacamole_nura is the base. It already carries the OnePlus 7T Pro work from
[Sr-0w/hotdog-linux-bringup](https://github.com/Sr-0w/hotdog-linux-bringup)
(panel driver, cameras, charger) and the user-space pieces from M1DNYT3's
pmaports fork (charge daemon, firmware repository).

M1DNYT3's kernel branch (`sm8150-6.17-guacamole` on gitlab.postmarketos.org)
is not stacked on top. Its panel driver, device tree, UFS and charger commits
solve the same problems a second way, and the two sets have never run
together.

## Licences

The copied files keep their upstream licences: kernel patches and the device
tree are GPL-2.0 (the device tree is dual BSD-3-Clause where its header says
so), guacamole_nura and guacamole-linux-kit are GPL-3.0, and pmaports files are
as marked in their headers. Firmware is proprietary and is never stored here.

## linux-postmarketos-qcom-sm8150

The kernel is `v6.17.0-sm8150` from gitlab.com/sm8150-mainline/linux, the same
tag pmaports v26.06 builds.

- `APKBUILD`, `config-*`, `0001`-`0051`: guacamole_nura
  `device/testing/linux-postmarketos-qcom-sm8150`, package release r33.
- `0101`, `0103`, `0104`, `0105`: guacamole-linux-kit `patches-kernel`. Its
  `0102` is left out: guacamole_nura's `0047` is the upstream fix for the same
  bug and the two do not apply together.
- `sm8150-oneplus-guacamole.dts`: guacamole_nura's `base_guacamole_working.dts`
  after its `scripts/patch_dtb.py` (reserved-memory fixes and the bootloader's
  board IDs). guacamole_nura boots this flattened tree, not the in-tree file
  that patch `0004` edits. To regenerate it, run that script in a
  guacamole_nura checkout and copy `/tmp/patched_guacamole.dts`.

Local changes:

- `APKBUILD`: `pkgrel`, the four kit patches and the device tree added to
  `source`, and `prepare()` copies the device tree over the in-tree one so the
  package installs it as `qcom/sm8150-oneplus-guacamole.dtb`.

## device-oneplus-guacamole

- `deviceinfo`: pmaports v26.06, unchanged. guacamole_nura builds its boot
  image by hand as header version 2 with a separate DTB. The pmaports layout
  (header version 0, DTB appended) is the one our phone's bootloader has
  booted from `boot_b`, so it stays.
- Everything else: guacamole_nura `device/testing/device-oneplus-guacamole`.
  Only the charge policy, the DisplayPort hotplug rule, the Wi-Fi shutdown
  unit and the Plasma Mobile preset are packaged so far.

## firmware-oneplus-guacamole

A cut-down guacamole_nura `firmware-oneplus-guacamole`: the GPU zap shader
only.

Local changes:

- Files install under `/usr/lib/firmware`. v26.06 has a merged `/usr`.

## Checksums

`pmos/aports/checksums.py` rewrites the `sha512sums` of files in this tree.
Checksums of downloaded sources are pins from upstream and stay as they are.
`tests/test_aports.py` fails when a checksum is stale.
