#!/usr/bin/env bash
#
# Build LineageOS 24 in a podman container on the build host (taichi).
#
#   lineage/build.sh image      build the toolchain image
#   lineage/build.sh doctor     check disk, runtime and uid mapping
#   lineage/build.sh sync       repo init + sync at branch tips (floating)
#   lineage/build.sh lock CUT REASON
#                               cut every project at CUT (ISO 8601) into
#                               lineage/locks/<branch>/ (needs a floating sync)
#   lineage/build.sh checkout   sync the tree to the committed lock
#   lineage/build.sh repair     re-fetch projects whose checkout is incomplete
#   lineage/build.sh keys       generate the release keys (once, ever)
#   lineage/build.sh build DEVICE [--developer]
#                               lunch + m target-files-package; user by
#                               default, userdebug + root + no adb prompt
#                               with --developer
#
# Environment:
#   LINDROID_WORK  tree + out/ + ccache  (default /mnt/nvme/lindroid/<branch>)
#   SYNC_JOBS      repo sync parallelism (default 8)
#   BUILD_JOBS     build parallelism     (default nproc)
#   MIN_FREE_GB    disk guard            (default 150 for sync, 250 for build)
#   CCACHE_GB      ccache cap            (default 50)
#   LINDROID_GAPPS_ZIP / LINDROID_GAPPS_SHA256
#                  MindTheGapps package baked into both products (default: the
#                  pinned 17.0.0-arm64 build on the build host)
#   BUILD_TARGETS  what `build` makes    (default target-files-package; set
#                  module names to compile just those, e.g. while porting)
#
# The tree lives outside this repository on purpose: it is hundreds of GB and
# takes hours to fetch, and a checkout of this repo is disposable.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BRANCH="lineage-24.0"
WORK="${LINDROID_WORK:-/mnt/nvme/lindroid/$BRANCH}"
SYNC_JOBS="${SYNC_JOBS:-8}"
BUILD_JOBS="${BUILD_JOBS:-$(nproc)}"
CCACHE_GB="${CCACHE_GB:-50}"
# MindTheGapps is baked into both products. The zip is ~520 MB and stays on
# the build host, never in git; the digest below is what makes it reproducible.
GAPPS_ZIP="${LINDROID_GAPPS_ZIP:-/mnt/nvme/lindroid/gapps/MindTheGapps.zip}"
GAPPS_SHA256="${LINDROID_GAPPS_SHA256:-3e4cbb79d9b5caf74ebbbfaacf2097a59c48ad9432eaeff4c879842fda3bbd75}"
IMAGE_TAG="localhost/lindroid-lineage:$(sha256sum "$HERE/Containerfile" | cut -c1-12)"
MANIFEST_URL="https://github.com/LineageOS/android.git"
REPO_REV="v2.74.1"
REPO_COMMIT="83eb32ef8758d5f89bdc7237b7513e40cadd1409"
LOCK_DIR="$HERE/locks/$BRANCH"

die() { echo "build.sh: $*" >&2; exit 1; }

# Rootless podman: --userns=keep-id maps the host uid to the same uid inside,
# so every file the container writes into the tree is owned by the invoking
# user. Adding --user on top fights keep-id.
#
# --pids-limit: podman's default of 2048 is hit deep into the Java half of the
# build (dozens of parallel r8/d8 JVMs) and fails as "unable to create native
# thread", which reads like memory exhaustion and is not.
# --shm-size: the 63 MB default was never chosen by anyone; Java tooling uses
# shared memory.
# --network=none except for sync: a build must not reach the network.
in_container() {
    podman run --rm --pull=never -i \
        --network="${NETWORK:-none}" \
        --pids-limit=32768 \
        --shm-size=2g \
        --userns=keep-id \
        -v "$WORK":/aosp:z \
        -v "$HERE":/port:ro \
        -e HOME=/aosp/.home \
        -e USE_CCACHE=1 \
        -e CCACHE_EXEC=/usr/bin/ccache \
        -e CCACHE_DIR=/aosp/.ccache \
        -w /aosp \
        "$IMAGE_TAG" \
        /bin/bash -c "$1"
}
# Not `bash -euo pipefail -c`: build/envsetup.sh reads unset variables and
# returns non-zero in places strict mode treats as fatal. Callers chain with &&.

check_disk() {
    local need=$1 free_gb
    mkdir -p "$WORK"
    free_gb=$(df -BG --output=avail "$WORK" | tail -1 | tr -dc '0-9')
    echo ">>> $WORK has ${free_gb} GB free (need $need GB)"
    [ "$free_gb" -ge "$need" ] || die "not enough free space at $WORK (set MIN_FREE_GB to override)"
}

# One run per tree. Two soong processes collide on out/.lock; the second dies
# after 10 s while the first keeps going, and a shared log redirect hides it.
single_instance() {
    mkdir -p "$WORK"
    exec 9>"$WORK/.build.lock"
    flock -n 9 || die "another run owns $WORK"
}

# repo refuses to init without a git identity. The [filter "lfs"] block is
# what `git lfs install` writes; without it LFS files (the prebuilt WebView
# APKs) are silently not created and the build fails much later.
seed_home() {
    mkdir -p "$WORK/.home" "$WORK/.ccache"
    cat > "$WORK/.home/.gitconfig" <<'EOF'
[user]
	name = lindroid builder
	email = builder@localhost
[color]
	ui = false
[advice]
	detachedHead = false
[filter "lfs"]
	clean = git-lfs clean -- %f
	smudge = git-lfs smudge -- %f
	process = git-lfs filter-process
	required = true
EOF
}

phase_image() {
    podman image exists "$IMAGE_TAG" && { echo ">>> $IMAGE_TAG already built"; return; }
    podman build -t "$IMAGE_TAG" -f "$HERE/Containerfile" "$HERE"
}

phase_doctor() {
    check_disk "${MIN_FREE_GB:-150}"
    podman image exists "$IMAGE_TAG" || die "image $IMAGE_TAG missing; run: $0 image"
    local probe="$WORK/.doctor-probe"
    echo host > "$probe"
    in_container 'test "$(cat /aosp/.doctor-probe)" = host && echo container >> /aosp/.doctor-probe' \
        || { rm -f "$probe"; die "container cannot read and write the tree"; }
    [ "$(stat -c %U "$probe")" = "$(id -un)" ] \
        || { rm -f "$probe"; die "container wrote files as $(stat -c %U "$probe"), not $(id -un)"; }
    rm -f "$probe"
    in_container 'echo "    repo:  $(repo --version 2>/dev/null | grep launcher)"; echo "    git:   $(git --version)"; echo "    glibc: $(ldd --version | head -1)"'
    echo ">>> doctor OK: $(id -un) owns what the container writes in $WORK"
}

# --partial-clone --clone-filter=blob:none fetches every commit and tree but
# file contents only for what is checked out. The lock needs commit history
# (to cut by time); it never needs old file contents. Shallow (clone-depth)
# projects are excluded: they have no history to skip, and partial clone
# would move their multi-GB downloads into checkout, which repo never retries
# (see lock.py shallow).
repo_init() {
    local exclude="${PARTIAL_EXCLUDE:-}"
    NETWORK=host in_container "repo init -u '$MANIFEST_URL' -b '$BRANCH' --repo-rev='$REPO_REV' \
        --git-lfs --no-clone-bundle --partial-clone --clone-filter=blob:none \
        ${exclude:+--partial-clone-exclude='$exclude'} $*"
    in_container "test \"\$(git -C .repo/repo rev-parse HEAD)\" = '$REPO_COMMIT'" \
        || die ".repo/repo is not git-repo $REPO_REV"
}

# Re-running repo sync is safe and resumes where it stopped. The first full
# sync of lineage-24.0 (2026-11-28) fetched everything, then failed checking
# out prebuilts/module_sdk/Bluetooth ("Cannot initialize work tree"); the same
# project synced cleanly on its own, so the failure was transient. Run every
# project to the end, then retry what failed.
repo_sync() {
    local attempt
    for attempt in 1 2 3; do
        NETWORK=host in_container "repo sync -c -j$SYNC_JOBS --no-tags --no-clone-bundle --retry-fetches=3" \
            && return 0
        echo ">>> repo sync attempt $attempt failed; retrying" >&2
    done
    die "repo sync failed 3 times"
}

phase_sync() {
    reset_patches
    check_disk "${MIN_FREE_GB:-150}"
    seed_home
    repo_init
    mkdir -p "$WORK/.repo/local_manifests"
    cp "$HERE/local_manifests/"*.xml "$WORK/.repo/local_manifests/"
    # The shallow list comes from the manifest, so read it after the first
    # init and init again with it before anything is fetched.
    in_container "repo manifest -o /aosp/.repo/.merged.xml"
    PARTIAL_EXCLUDE="$(python3 "$HERE/lock.py" shallow "$WORK/.repo/.merged.xml")" repo_init
    repo_sync
    echo ">>> floating sync of $BRANCH complete"
}

# Delete and re-fetch projects whose checkout is incomplete. Only the named
# projects' git dirs and work trees are removed; everything else is kept.
phase_repair() {
    reset_patches
    local manifest="$LOCK_DIR/manifest.xml" broken path name
    broken="$(python3 "$HERE/lock.py" verify "$WORK" "$manifest" 2>&1 >/dev/null \
        | sed -n 's/^FAIL: \([^:]*\): .*/\1/p')" || true
    [ -n "$broken" ] || { echo ">>> nothing to repair"; return; }
    for path in $broken; do
        name="$(python3 -c 'import sys, xml.etree.ElementTree as ET
for p in ET.parse(sys.argv[1]).getroot().findall("project"):
    if p.get("path", p.get("name")) == sys.argv[2]: print(p.get("name"))' "$manifest" "$path")"
        [ -n "$name" ] || die "$path is not in the lock"
        echo ">>> re-fetching $path ($name)"
        rm -rf "${WORK:?}/$path" "$WORK/.repo/projects/$path.git" "$WORK/.repo/project-objects/$name.git"
    done
    PARTIAL_EXCLUDE="$(python3 "$HERE/lock.py" shallow "$manifest")" repo_init -m lindroid-lock.xml
    repo_sync
    python3 "$HERE/lock.py" verify "$WORK" "$manifest"
}

phase_lock() {
    local cut="${1:?usage: lock CUT REASON}" reason="${2:?usage: lock CUT REASON}"
    [ -d "$WORK/.repo/local_manifests" ] || die "lock needs a floating sync (run: $0 sync)"
    in_container "repo manifest -o /aosp/.lock-merged.xml && repo manifest -r -o /aosp/.lock-resolved.xml"
    mkdir -p "$LOCK_DIR"
    python3 "$HERE/lock.py" cut "$WORK" "$WORK/.lock-merged.xml" "$WORK/.lock-resolved.xml" \
        "$cut" "$reason" "$BRANCH" "$LOCK_DIR"
}

phase_checkout() {
    reset_patches
    [ -f "$LOCK_DIR/manifest.xml" ] || die "no lock at $LOCK_DIR"
    seed_home
    # The lock already contains the device projects; leaving the local
    # manifests in place would declare them twice.
    rm -rf "$WORK/.repo/local_manifests"
    cp "$LOCK_DIR/manifest.xml" "$WORK/.repo/manifests/lindroid-lock.xml"
    PARTIAL_EXCLUDE="$(python3 "$HERE/lock.py" shallow "$LOCK_DIR/manifest.xml")" \
        repo_init -m lindroid-lock.xml
    repo_sync
    python3 "$HERE/lock.py" verify "$WORK" "$LOCK_DIR/manifest.xml"
}

# Release keys, generated once with LineageOS's lineage-priv-template, which
# also writes keys.mk so the build signs everything (APKs, APEX containers and
# payloads) itself. The master copy lives outside the disposable tree.
# Generating new keys later forces a userdata wipe on every phone running the
# old ones, so this refuses to overwrite.
KEYS_STORE="${LINDROID_KEYS:-$HOME/.local/share/lindroid/signing/release}"
KEYS_TREE="vendor/lineage-priv/keys"
KEYS_SUBJECT="/C=US/O=ortusnova/OU=lindroid/CN=lindroid release"
KEYS_SUBJECT_CN="CN=lindroid release"

phase_keys() {
    [ ! -e "$KEYS_STORE" ] || die "$KEYS_STORE exists; keys are generated once and never replaced"
    [ ! -e "$WORK/$KEYS_TREE" ] || die "$WORK/$KEYS_TREE exists; remove it only if it is not the master copy"
    mkdir -p "$WORK/vendor/lineage-priv"
    cp -r "$WORK/lineage/scripts/lineage-priv-template" "$WORK/$KEYS_TREE"
    sed -i "s|'/C=US/ST=California[^']*'|'$KEYS_SUBJECT'|" "$WORK/$KEYS_TREE/make_key.sh"
    grep -q "$KEYS_SUBJECT" "$WORK/$KEYS_TREE/make_key.sh" || die "could not set the key subject"
    # make_key always exits 1 (an EXIT trap), so keys.sh's status is
    # meaningless; keys.py checks the output instead.
    in_container "cd $KEYS_TREE && ./keys.sh </dev/null" || true
    python3 "$HERE/keys.py" verify "$WORK/$KEYS_TREE" "$WORK" "$KEYS_SUBJECT_CN"
    mkdir -p "$(dirname "$KEYS_STORE")"
    chmod 700 "$(dirname "$KEYS_STORE")"
    cp -a "$WORK/$KEYS_TREE" "$KEYS_STORE"
    ( cd "$KEYS_STORE" && find . -type f ! -name SHA256SUMS -printf '%P\n' | sort \
        | xargs sha256sum > SHA256SUMS )
    chmod -R go= "$KEYS_STORE"
    find "$KEYS_STORE" -type f -exec chmod 400 {} +
    echo ">>> generated $(ls "$KEYS_STORE"/*.pk8 | wc -l) keys into $KEYS_STORE"
    echo ">>> mirror them now: on p1, run \`lindroid signing fetch\`"
}

# Verify the master copy, install it into the tree, and refuse a lock whose
# template knows an APEX override our keys.mk does not (it would build signed
# with the test key).
install_keys() {
    [ -f "$KEYS_STORE/SHA256SUMS" ] || die "no release keys at $KEYS_STORE (run: $0 keys)"
    ( cd "$KEYS_STORE" && sha256sum --quiet -c SHA256SUMS ) || die "release keys fail their checksums"
    python3 "$HERE/keys.py" verify "$KEYS_STORE" "$WORK" "$KEYS_SUBJECT_CN"
    local missing
    missing="$(comm -23 \
        <(grep -o ':[^ ]*override' "$WORK/lineage/scripts/lineage-priv-template/keys.mk" | sort -u) \
        <(grep -o ':[^ ]*override' "$KEYS_STORE/keys.mk" | sort -u))"
    [ -z "$missing" ] || die "the locked template needs keys we lack: $missing"
    mkdir -p "$WORK/vendor/lineage-priv"
    rsync -a --delete --chmod=Du=rwx,Dgo=,Fu=rw,Fgo= "$KEYS_STORE/" "$WORK/$KEYS_TREE/"
}

# vendor/extra is ours (lineage/vendor-extra); mirror it exactly so a file
# removed here does not linger in the tree.
install_overlay() {
    rsync -a --delete "$HERE/vendor-extra/" "$WORK/vendor/extra/"
}

# MindTheGapps, baked into the product rather than flashed afterwards. A
# flashed package lives inside system/product, which every `lindroid flash`
# rewrites wholesale from super.img, so it would be lost on the next flash.
# Unpacking it into vendor/gapps and copying from there makes it part of the
# image. Verified against a pinned digest so the build is reproducible.
install_gapps() {
    [ -f "$GAPPS_ZIP" ] || die "no GApps zip at $GAPPS_ZIP (set LINDROID_GAPPS_ZIP)"
    echo "$GAPPS_SHA256  $GAPPS_ZIP" | sha256sum -c --quiet - \
        || die "$GAPPS_ZIP does not match the pinned digest"
    local out="$WORK/vendor/gapps"
    rm -rf "$out/payload"
    mkdir -p "$out/payload"
    # Only the partition payload; the installer script, toybox and addon.d
    # hooks belong to the flashable package, not to a baked-in image.
    unzip -q "$GAPPS_ZIP" -d "$out/payload" 'system/*' -x 'system/addon.d/*' \
        || die "could not unpack $GAPPS_ZIP"
    python3 "$HERE/gapps/make_gapps_mk.py" "$out/payload" "$out/gapps.mk" \
        || die "could not generate the GApps copy rules"
    echo ">>> GApps payload $(du -sh "$out/payload" | cut -f1) from $(basename "$GAPPS_ZIP")"
}

# Patches to upstream projects live in lineage/patches/<project path>/, applied
# in name order. A patched project is reset to its locked commit first, so an
# edited or removed patch never lingers and a patch that no longer applies
# fails the build rather than half-applying. The lock check (lock.py verify)
# compares HEAD and the index only, so the patched work tree still verifies.
patched_projects() {
    (cd "$HERE/patches" 2>/dev/null && find . -name '*.patch' -printf '%h\n' | sed 's|^\./||' | sort -u)
}

reset_patches() {
    local project
    for project in $(patched_projects); do
        [ -d "$WORK/$project/.git" ] || [ -L "$WORK/$project/.git" ] || continue
        git -C "$WORK/$project" checkout -q -- .
    done
}

install_patches() {
    local project patch
    reset_patches
    for project in $(patched_projects); do
        for patch in "$HERE/patches/$project"/*.patch; do
            git -C "$WORK/$project" apply --whitespace=nowarn "$patch" \
                || die "$(basename "$patch") does not apply to $project"
            echo ">>> applied $project/$(basename "$patch")"
        done
    done
}

# The make goals `build` runs. A profile may list lineage.build_targets
# (hotdog needs the separate `superimage` goal); without it, or for a device
# with no profile here, the goal is target-files-package.
build_goals() {
    local device="$1"
    python3 - "$HERE/../src/lindroid/devices/$device.toml" <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as f:
    data = tomllib.load(f)
print(" ".join(data.get("lineage", {}).get("build_targets", ["target-files-package"])))
PY
}

phase_build() {
    local device="${1:?usage: build DEVICE [--developer]}" release variant devmode=""
    case "${2:-}" in
        "") ;;
        --developer) devmode=true ;;
        *) die "unknown build option: $2" ;;
    esac
    check_disk "${MIN_FREE_GB:-250}"
    python3 "$HERE/lock.py" verify "$WORK" "$LOCK_DIR/manifest.xml"
    install_keys
    install_overlay
    install_gapps
    install_patches
    # One flag drives the variant and the extras so they cannot disagree.
    # Stock: user, ro.debuggable=0, adb authorised and unrooted.
    # Developer: userdebug plus WITH_ADB_INSECURE (ro.debuggable=1, no adb
    # prompt) plus the developer-mode seed. WITH_ADB_INSECURE is tested with
    # ifdef, so it must be unset, not empty, for a stock build; and
    # LINDROID_DEVELOPER_MODE is exported empty so a value leaking in from the
    # caller cannot turn developer mode on.
    variant=user
    local extra="export LINDROID_DEVELOPER_MODE='' && unset WITH_ADB_INSECURE &&"
    if [ -n "$devmode" ]; then
        variant=userdebug
        extra="export LINDROID_DEVELOPER_MODE=true WITH_ADB_INSECURE=true &&"
    fi
    # Android 15+ lunch takes a release config. LineageOS records its one
    # release in vendor/lineage/vars/aosp_target_release (cp2a on 24.0), which
    # is what breakfast reads.
    release="$(sed -n 's/^aosp_target_release=//p' "$WORK/vendor/lineage/vars/aosp_target_release")"
    [ -n "$release" ] || die "no aosp_target_release in vendor/lineage/vars"
    # lunch, never breakfast: breakfast runs roomservice, which rewrites
    # local manifests with floating branch names and un-pins the tree.
    # ALLOW_MISSING_DEPENDENCIES: LineageOS ships test suites whose tradefed
    # harness it omits; the missing modules are test-only.
    in_container "$extra export ALLOW_MISSING_DEPENDENCIES=true &&
        ccache -M ${CCACHE_GB}G >/dev/null &&
        source build/envsetup.sh &&
        lunch lineage_${device}-${release}-${variant} &&
        m -j$BUILD_JOBS ${BUILD_TARGETS:-$(build_goals "$device")}"
    echo ">>> built lineage_${device}-${release}-${variant}"
}

case "${1:-}" in
    image)    phase_image ;;
    doctor)   phase_doctor ;;
    sync)     single_instance; phase_sync ;;
    lock)     single_instance; shift; phase_lock "$@" ;;
    checkout) single_instance; phase_checkout ;;
    keys)     single_instance; phase_keys ;;
    repair)   single_instance; phase_repair ;;
    build)    single_instance; shift; phase_build "$@" ;;
    *) echo "usage: $0 image|doctor|sync|lock CUT REASON|checkout|repair|keys|build DEVICE" >&2; exit 64 ;;
esac
