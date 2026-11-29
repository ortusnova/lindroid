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
3. **Pinned LOS 24 lock.** The whole tree (platform, device trees for
   `guacamole`, `sm8150-common`, `hardware/oneplus`, `hardware/oplus`,
   `kernel/oneplus/sm8150`, and the TheMuppets blobs) cut at one moment and
   pinned to exact commits in `lineage/locks/lineage-24.0/`. Baseline cut:
   **2026-11-23T14:02:21Z**, patch level 2026-11-01. The first cut was
   05:26:08Z, the build time of the official nightly on the phone, but that
   fell inside a 4-day upstream build break (exfatprogs 1.4.5 merged Nov 19
   without its Android.bp change; fixed Nov 23 14:02Z). Moving the cut to
   the fix changed only `external/exfatprogs`. Lesson: an official build's
   timestamp is when it started, not when its source was synced, so it does
   not identify the source it was built from. Needs the
   taichi sync from task 4. Check: a test asserts every project is pinned to
   a 40-character commit, and `lindroid lineage status` exits 0. *(done:
   1,249 projects, 24 moved back from their tips, patch 2026-11-01; the
   taichi tree verifies against the lock)*
4. **Remote build plumbing.** Port the 6T container build (`Containerfile`,
   `build-lineage.sh`) and the git-bundle transfer to taichi, parameterised by
   device profile. `lindroid build lineage guacamole` runs sync and build on
   taichi and copies the images back to p1. Check: `doctor` passes on taichi.
   *(in progress: `lineage/build.sh` image, doctor, sync, lock and checkout
   work on taichi at `/mnt/nvme/lindroid/lineage-24.0`; the sync uses
   `--partial-clone` and came to 111 GiB. Remaining: the build phase and the
   p1 side.)*
5. **Stock baseline build.** Unmodified LOS 24 build, signed with our keys.
   Flash to slot A. Check: the phone boots, and `userdata` and `linuxroot`
   are untouched. *(done 2026-11-28 as the developer variant the user asked
   for: userdebug, ro.debuggable=1, no adb prompt, rooted debugging seeded.
   `lindroid build fetch` + `lindroid flash lineage --yes` wrote boot, dtbo,
   vbmeta, system and vendor to slot a only; firmware already matched.
   First flash with new keys needed a data format via `adb reboot recovery`
   (the bootloader ignores `fastboot reboot recovery`). `flash verify`,
   `identity check` and `gpt verify` pass.)*
6. **Port the boot-selection service.** Forward-port `vendor-extra/bootselect`
   (Boot HAL service, AIDL, SELinux policy) from LOS 20 to LOS 24. Check: its
   unit tests pass in the tree, and on the phone the service switches the
   active slot. *(built: AIDL boot HAL, 12 host tests pass; hardware pending)*
7. **Port the SystemUI power menu.** Forward-port
   `0001-systemui-dualboot-power-menu.patch`. Check: the power menu offers
   "Reboot to postmarketOS" and the choice persists across normal reboots.
   *(built: lineage/patches/frameworks/base, label from ro.lindroid.linux_name;
   hardware pending)*
8. **postmarketOS on slot B.** Build `oneplus-guacamole` with pmbootstrap and
   the **Plasma Mobile** UI (not Phosh), rootfs on `linuxroot`, boot image on
   `boot_b`. Check: slot B boots pmOS and
   LOS on slot A still boots. *(built rootless with pmbootstrap 3.12.1 in podman;
   boot_b and linuxroot written once; `fastboot erase dtbo_b` hung the
   bootloader, so dtbo_b is now zero-filled by flashing instead; display, GPU,
   touch and keys come from guacamole_nura's kernel and device tree, see
   `pmos/aports/README.md`, proven on hardware 2026-11-28)*
9. **Linux-side power menu.** A pmOS reboot action that selects slot A.
   *(built: pmos/overlay launcher + polkit + qbootctl; qbootctl.service marks
   slot b successful at boot; hardware pending)*
   Check: a full A, B, A, B cycle that passes on hardware.

## Source update policy

LineageOS has no tagged releases; `lineage-24.0` is a rolling branch and
official "nightlies" are weekly builds of whatever it holds. We pin instead.

- **Security updates: immediately.** The trigger is a new
  `release: Bump Security String to YYYY-MM-01` commit in `vendor/lineage`
  (Sep 11, Oct 6 and Nov 4 in 2026). `lindroid lineage status` detects it
  (exit 2) and confirms the value in the flag file, not only the title. The
  new lock is the state of every repo at that commit's time: features merged
  before it come along, nothing merged after it does. Security fixes land in
  the same branches as features across ~1,240 repos, so picking out only the
  security commits is not reliable.
- **Feature updates: manual, by choice.**
- **Each re-lock** is its own lindroid commit, and must pass the stock build
  before our patches are rebuilt on top. A cut can land in a window where
  upstream itself does not build; the fix is to move the cut forward to the
  upstream fix and diff the locks to show exactly what else moved, never to
  carry a local patch for an upstream break. Flashing stays manual (it needs the
  phone and a safe identity backup).
- **To verify at the 2026-12 bump:** that Lineage bumps the string after the
  month's patches have merged, by checking what merged just before it.

## Risks

- taichi has 393 GB free. A LOS 24 tree plus `out/` and ccache may need more
  than that; check before task 4's sync.
- pmOS `oneplus-guacamole` is in pmaports `testing`. Hardware support may be
  partial.
- The 6T bootselect service is written against LOS 20 HAL interfaces. LOS 24
  may need a newer Boot HAL AIDL version.
