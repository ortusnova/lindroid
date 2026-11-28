# Milestone 1: dual-boot OnePlus 7 Pro (guacamole)

Goal: a custom LineageOS 24 build with dual-boot support, built on taichi and
flashed to slot A, with postmarketOS on slot B rooted on `linuxroot`, and a
power-menu entry on each OS that reboots into the other.

## Starting state (from p1 `~/lineage-guacamole`, 2026-11-25)

- Official `lineage-24.0-20261123-nightly-guacamole` sideloaded to both slots,
  so both slots' firmware matches LOS 24.
- GPT on LUN 0 (`sda`) split 50/50: `userdata` and `linuxroot`, about 122 GB
  each. New tables are in `gpt-plan/`, the originals in `backup/gpt/`.
- 12 GB backup of all partitions in `backup/parts` with `SHA256SUMS`.
- Stock OxygenOS H.41 `boot`, `dtbo` and `vbmeta` in `stock-H.41/`.

To confirm when the phone is attached: `lindroid status`, then compare the
live GPT against `gpt-plan/`.

## Tasks

Each task ends with a check that proves it, then a commit.

1. **Scaffold.** CLI, device profiles, `devices` and `status`. Check: tests
   pass, `lindroid status` lists the phone when attached. *(done)*
2. **Import the 7 Pro state.** Move `install-lineage.sh` logic and the GPT
   plan into `lindroid` (GPT files are small and belong in git; the backup
   and zips stay outside). Check: `lindroid gpt verify` reads the live GPT and
   matches the plan byte for byte. *(done: layout rules live in the profile;
   exact per-serial tables live in `~/.local/share/lindroid/phones/<serial>/`
   because they hold device-unique GUIDs)*
2a. **Identity protection.** Protected partitions per profile (static and
   live), `lindroid identity backup|import|list|check|scan-edl`, a write guard
   every future write path must call, and `require_safe_backup` as the gate
   before any write. Backups are owner-only plain files with SHA256SUMS, on p1
   and mirrored to taichi. Check: the real 6T MSM package is refused (it
   writes keystore and 12 other identity partitions); the Nov 25 backup and a
   live backup are mirrored and verify on taichi; static partitions are
   identical between them. *(done)*
3. **Pinned LOS 24 manifest.** `local_manifest.xml` for guacamole pinned to
   commits: `device/oneplus/guacamole`, `device/oneplus/sm8150-common`,
   `hardware/oneplus`, `hardware/oplus`, `kernel/oneplus/sm8150`, and the
   TheMuppets `guacamole` and `sm8150-common` blobs. Check: a test asserts
   every project is pinned to a 40-character commit.
4. **Remote build plumbing.** Port the 6T container build (`Containerfile`,
   `build-lineage.sh`) and the git-bundle transfer to taichi, parameterised by
   device profile. `lindroid build lineage guacamole` runs sync and build on
   taichi and copies the images back to p1. Check: `doctor` passes on taichi.
5. **Stock baseline build.** Unmodified LOS 24 `user` build, signed with our
   keys. Flash to slot A. Check: the phone boots, and `userdata` and
   `linuxroot` are untouched.
6. **Port the boot-selection service.** Forward-port `vendor-extra/bootselect`
   (Boot HAL service, AIDL, SELinux policy) from LOS 20 to LOS 24. Check: its
   unit tests pass in the tree, and on the phone the service switches the
   active slot.
7. **Port the SystemUI power menu.** Forward-port
   `0001-systemui-dualboot-power-menu.patch`. Check: the power menu offers
   "Reboot to postmarketOS" and the choice persists across normal reboots.
8. **postmarketOS on slot B.** Build `oneplus-guacamole` with pmbootstrap,
   rootfs on `linuxroot`, boot image on `boot_b`. Check: slot B boots pmOS and
   LOS on slot A still boots.
9. **Linux-side power menu.** A pmOS reboot action that selects slot A.
   Check: a full A, B, A, B cycle that passes on hardware.

## Risks

- taichi has 393 GB free. A LOS 24 tree plus `out/` and ccache may need more
  than that; check before task 4's sync.
- pmOS `oneplus-guacamole` is in pmaports `testing`. Hardware support may be
  partial.
- The 6T bootselect service is written against LOS 20 HAL interfaces. LOS 24
  may need a newer Boot HAL AIDL version.
