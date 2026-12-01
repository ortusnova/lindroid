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
| [emilyastranova/guacamole_nura](https://github.com/emilyastranova/guacamole_nura) | `70e6dd14271584e81555bc01ce57971bc8d3bdf9` (2026-11-24) | Kernel patches `0004`-`0051`, kernel config, device tree, device package files, `hexagonrpcd`, `iio-sensor-proxy` |
| [jboptical/guacamole-linux-kit](https://github.com/jboptical/guacamole-linux-kit) | `677763d1d856bcd1f497481a9428c79bb2aa1790` (2026-10-28) | Kernel patches `0101`, `0103`, `0104`, `0105`; where the sensor files are read from |
| [Sr-0w/hotdog-linux-bringup](https://github.com/Sr-0w/hotdog-linux-bringup) | `47087509c4289c2580c54f5433e55366b2e00445` (2026-08-29) | `libcamera` package |
| [M1DNYT3/firmware-oneplus-guacamole](https://github.com/M1DNYT3/firmware-oneplus-guacamole) | `f071a51faf6f6250c35662e8091deb2cb484a025` | GPU zap shader, downloaded at build time |
| pmaports `v26.06` | `pmos/lock.toml` | Kernel patches `0001`-`0003`, `deviceinfo` |
| Alpine aports `3.24-stable` | `d38e00a5d2447d175671e621baf01f92f94b25f2` | `plasma-camera` package |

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
so), guacamole_nura and guacamole-linux-kit are GPL-3.0, hotdog-linux-bringup
is GPL-2.0 (libcamera itself is LGPL-2.1-or-later), and pmaports files are as
marked in their headers. Firmware is proprietary and is never stored here.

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
- `sm8150-oneplus-guacamole.dts`: `/chosen` describes the bootloader's splash
  framebuffer (and `aliases` gets `display0`), as the pmaports device tree and
  guacamole-linux-kit do. The initramfs waits 10 seconds for a framebuffer
  device, and without the node none exists until the display driver loads.
  The panel shows nothing from this framebuffer after the first half second;
  the picture comes from the display driver (see `modules-initfs` below).

## device-oneplus-guacamole

- `deviceinfo`: pmaports v26.06, unchanged. guacamole_nura builds its boot
  image by hand as header version 2 with a separate DTB. The pmaports layout
  (header version 0, DTB appended) is the one our phone's bootloader has
  booted from `boot_b`, so it stays.
- Everything else: guacamole_nura `device/testing/device-oneplus-guacamole`.

Local changes:

- `modules-initfs` loads the display driver and the panel driver from the
  initramfs, so the boot splash appears about 2 seconds after the kernel
  starts instead of when the root filesystem's udev loads them. guacamole_nura
  made the driver a module because the built-in one hung about every second
  boot once the DisplayPort controller was enabled; as a module loaded from
  the initramfs it came up in 5 of 5 boots here (2026-11-28). If boots start
  hanging with a dark screen, remove this file first.

- `kernel-cmdline.conf` is ours; no reference project has it. The OnePlus
  bootloader appends a bare `debug` to the kernel command line and systemd
  then logs at debug level (about 34,000 journal lines two minutes into a
  boot). systemd applies command-line settings in order, so a
  `systemd.log_level=` of ours, which comes earlier, loses; checked on the
  phone with systemd's own `SYSTEMD_PROC_CMDLINE` override. An environment
  variable wins over the command line, so the file sets `SYSTEMD_LOG_LEVEL=info`
  for systemd (the kernel hands it to init) and, with `systemd.setenv=`, for
  the services it starts. For a debug session: `systemd-analyze log-level
  debug`.
- The sensor tarball is named and made differently, see below.

Not packaged: the OpenRC subpackage.

### The sensor files

The sensors sit behind the SLPI sensor DSP. `hexagonrpcd` serves it the
files in `/usr/share/qcom` (sensor configuration and DSP libraries from the
stock partitions), `guacamole-sensors-registry` imports this phone's sensor
registry from `persist` on first boot, and `iio-sensor-proxy` offers the
sensors on D-Bus. All of it is guacamole_nura's.

The stock files are not downloadable, and the registry snapshot is one phone's
calibration, so the tarball is never stored in git. To make it, with the phone
running this port and connected:

1. `PHONE_SSH="ssh ... user@172.16.42.1" pmos/extract-sensor-files.sh <outdir>`
2. Copy `guacamole-sensors-<date>.tar.gz` to
   `$LINDROID_PMOS/blobs/device/testing/device-oneplus-guacamole/`.
3. Set `_sensors` and the tarball's checksum in the APKBUILD.

Local changes, both for reasons found on our phone:

- `pmos/extract-sensor-files.sh` replaces guacamole_nura's
  `scripts/extract_sensor_files.sh`. That script reads slot b only; our slot
  b holds a LineageOS vendor image, so the script takes the first slot that
  has the files (b, then a), as guacamole-linux-kit's `setup-sensors.sh` does.
  Both `dsp` slots are byte-identical here. It reads `persist` with `debugfs`
  instead of mounting it, as the kit and the registry import do: `persist` is
  an identity partition and is never mounted by us.
- The files are from an OxygenOS 12 vendor (the kit's base), not OxygenOS 11
  (guacamole_nura's). This unit's registry names an LSM6DS3C accelerometer;
  guacamole_nura's phone has an LSM6DSM. The mount matrix rule is unchanged.

## libcamera

hotdog-linux-bringup `aports/temp/libcamera` (libcamera 0.7.2, release r12),
copied whole with no local changes. It replaces pmaports `temp/libcamera`
(0.7.1) and adds the sensor data and tuning files for the S5K3M5, IMX586 and
IMX481, without which libcamera logs "Failed to create camera sensor helper".

This is not guacamole_nura's `device/testing/libcamera`, for a reason found on
our release: that package is libcamera 0.8.0, made for postmarketOS edge.
v26.06 ships 0.7.1, and its binary `pipewire-libs` (which holds the libcamera
plugin; `pipewire-spa-libcamera` is an empty package in v26.06) and
`plasma-camera` both link `libcamera.so.0.7`. Taking 0.8.0 would mean forking
both. The 7T Pro package stays on the 0.7 library, and its three sensor-data
patches and four tuning files are byte-identical to guacamole_nura's (which
took them from it). They do not apply to 0.7.1, so the package version moves
to 0.7.2 with them.

Differences from guacamole_nura's package that come with this choice: the
contrast autofocus is the 7T Pro original (`0005`) with its follow-ups
`0008`-`0010`, not guacamole_nura's port to 0.8.0 (`0006`); the IMX471 front
sensor data is a patch (`0007`) because 0.7.2 does not have it; the quad-Bayer
and output-size patches of the 0.8.0 package are absent.

Not copied: the 7T Pro device package turns off WirePlumber's libcamera
monitor (`90-hotdog-camera.conf`) because it kept the camera graph open
there. Here `cam` captured from all three sensors and Plasma Camera took a
photo with the monitor running, so it stays on, as in guacamole_nura.

`libcamera-tools` (`cam`) is not part of the image; install it to test.

## hexagonrpcd, iio-sensor-proxy

guacamole_nura `device/testing/hexagonrpcd` (0.4.0, release r4) and
`device/testing/iio-sensor-proxy` (3.9, release r3), unchanged. Each is
Alpine 3.24's own package plus patches (writable file service for the sensor
DSP; open the sensors before exporting the D-Bus interface), with the release
one above Alpine's. If Alpine raises its release, raise these too, or the
unpatched package wins.

## plasma-camera

Alpine `community/plasma-camera` 2.1.1 with one patch of our own. This is not
hardware support and no reference project carries it.

Local changes:

- `0001`: the application sets its desktop file name to
  `org.kde.plasma.camera`. A window's app ID should equal the name of its
  desktop file (xdg-shell `set_app_id`), and Plasma Mobile's launcher relies
  on that to bring a running application forward instead of starting it
  again. The application's ID was `org.kde.plasma-camera`, the installed
  desktop file is `org.kde.plasma.camera.desktop`, so tapping the Camera icon
  started a second instance, which showed "camera not available" because the
  first still held the camera. Not fixed upstream as of 2026-11-29; drop this
  package once it is.
- `APKBUILD`: the patch, and `pkgver` carries the `9999` prefix pmaports uses
  for forks of Alpine packages, so the build wins over Alpine's.

Other applications can have the same fault. `/usr/libexec/lindroid/app-id-check`
(`pmos/ui/plasma-mobile`) reports any open window whose app ID names no
desktop entry; a user timer runs it every few minutes and notifies once per
offender, and `app-id-check --all` opens every launcher application in turn.

## firmware-oneplus-guacamole

guacamole_nura `firmware-oneplus-guacamole`, release r6.

Local changes:

- Files install under `/usr/lib/firmware`. v26.06 has a merged `/usr`.
- The firmware tarball is cut from LineageOS 24.0 nightly 20261123 instead of
  20261011. It carries the same WLAN build (`WLAN.HL.3.0.c8-00232`).
- The audio DSP image (`adsp.*`) is added from the same M1DNYT3 commit.
  guacamole_nura's `docs/PORTING.md` lists it as part of this package, the
  device tree asks for it, and its APKBUILD leaves it out.

### The firmware tarball

Wi-Fi, Bluetooth and IPA firmware is proprietary and comes from a LineageOS
build, so it is neither downloadable by the APKBUILD nor stored in git.
`pmos/build.sh` copies `$LINDROID_PMOS/blobs/` over the pmaports checkout, in
the same layout. To make the tarball:

1. Download `lineage-24.0-20261123-nightly-guacamole-signed.zip` from
   download.lineageos.org (sha256
   `ec80370614341207e4ae92762c7c9d84f754a83db217bf3f94da6163d401a35a`).
2. Run guacamole_nura's `scripts/extract_lineage_firmware.py <zip> <outdir>`
   (needs `mcopy` and `debugfs`). The output is deterministic.
3. Copy `firmware-oneplus-guacamole-24.0-20261123.tar.gz` to
   `$LINDROID_PMOS/blobs/device/testing/firmware-oneplus-guacamole/`.

For another LineageOS build, change `_losfw` and the tarball's checksum in the
APKBUILD.

## Known open

Checked against the reference projects on 2026-11-29; nothing here is fixed.

- **Brightness tearing.** The picture tears while the brightness slider moves
  and settles when it stops. Each brightness write that meets a frame in
  transfer gives `dsi_err_worker: status=5` (DSI timeout plus FIFO error; the
  kernel only logs it). On the phone, 100 writes over SSH produced the error
  with a static screen and with the camera preview running, and 5 seconds of
  preview without writes produced none. No project has a fix: the kit's
  `0103` is the only kernel change and its author says it only narrows the
  window, the 7T Pro project has the same fault open as its issue 6, and
  M1DNYT3's panel driver sets brightness the same way. The kit and the 7T Pro
  project turn off dimming before screen-off so that fades do not trigger it;
  that does nothing for the slider and is not applied here.
- **Alert slider.** Not supported; the owner chose to drop it. The 7T Pro
  project's `gpio-keys` node (TLMM 125, 134 and 27, `ABS_SND_PROFILE`, picked
  up by feedbackd's `fbd-alert-slider`) works as an input device here, and the
  vendor device tree gives the 7 Pro the same three pins. But with GPIO 134
  claimed by Linux the sensor DSP's sensor service never appears: two boots
  with the node had no sensors, and four boots without GPIO 134 (no node, or
  only the other two pins) had them. This phone's sensor registry gives the
  AK0991x magnetometer its interrupt on GPIO 134. The kernel release went
  from r35 to r39 over these test builds with no change to the device tree.
- **Sensor registry updates are not saved.** At each boot the sensor DSP tries
  about 650 times to create `temp.json` next to the registry, which
  `hexagonrpcd` maps to the read-only `/usr/share/qcom/sensors`. The sensors
  work from the registry imported from `persist`; runtime calibration updates
  are lost.
- **Suspend.** The phone does not wake from s2idle. Automatic suspend is off
  (`pmos/overlays/guacamole/etc/xdg/powerdevilrc`); an explicit suspend still
  ends in a reset or a dark phone.

## Checksums

`pmos/aports/checksums.py` rewrites the `sha512sums` of files in this tree.
Checksums of downloaded sources are pins from upstream and stay as they are.
`tests/test_aports.py` fails when a checksum is stale.
