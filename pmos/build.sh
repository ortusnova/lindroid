#!/usr/bin/env bash
#
# Build postmarketOS for one device into a single ext4 for the dual-boot
# linuxroot partition, plus a boot image, using pmbootstrap in a rootless
# podman container (no sudo on the build host).
#
#   pmos/build.sh image                build the pmbootstrap container
#   pmos/build.sh build DEVICE PKG... build pmaports packages only
#   pmos/build.sh install DEVICE      pmbootstrap install --no-image
#   pmos/build.sh assemble DEVICE     rootfs -> linuxroot.img + boot.img
#
# Why not pmbootstrap's own image: it writes a whole-disk image (or split
# boot and root images) through loop devices, which rootless containers
# cannot use, and its layout expects to own a disk. lindroid wants one
# filesystem that fills linuxroot with /boot inside it, which is what
# pmbootstrap calls --single-partition. `assemble` does the steps pmbootstrap
# runs after creating the rootfs (pmb/install/_install.py: create_fstab,
# mkinitfs, copy_files_from_chroot, create_home_from_skel, configure_apk,
# copy_ssh_keys) and then `mkfs.ext4 -d`, which needs no mount.
#
# Environment:
#   LINDROID_PMOS  work, outputs and secrets (default /mnt/nvme/lindroid/pmos)
#   SSH_KEYS       public keys for the device user (default $LINDROID_PMOS/ssh/*.pub)

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${LINDROID_PMOS:-/mnt/nvme/lindroid/pmos}"
IMAGE_TAG="localhost/lindroid-pmbootstrap:$(cat "$HERE/Containerfile" "$HERE"/patches/*.patch | sha256sum | cut -c1-12)"
PMAPORTS_URL="https://gitlab.postmarketos.org/postmarketOS/pmaports.git"

die() { echo "build.sh: $*" >&2; exit 1; }

# Read one value from the device profile (src/lindroid/devices/<codename>.toml).
profile() {
    python3 - "$HERE/../src/lindroid/devices/$1.toml" "$2" <<'PY'
import sys, tomllib
data = tomllib.load(open(sys.argv[1], "rb"))
value = data
for key in sys.argv[2].split("."):
    value = value[key]
print(",".join(value) if isinstance(value, list) else value)
PY
}

# --privileged in a rootless container grants capabilities only inside its
# user namespace; pmbootstrap needs them for its chroot bind mounts.
in_container() {
    mkdir -p "$ROOT/work" "$ROOT/out" "$ROOT/ssh"
    podman run --rm --pull=never -i --privileged \
        --userns=keep-id \
        -v "$ROOT/work":/work:z \
        -v "$ROOT/out":/out:z \
        -v "$ROOT/ssh":/ssh:ro,z \
        -v "$HERE":/port:ro,z \
        "$IMAGE_TAG" bash -euo pipefail -c "$1"
}

phase_image() {
    podman image exists "$IMAGE_TAG" && { echo ">>> $IMAGE_TAG already built"; return; }
    podman build --build-arg UID="$(id -u)" -t "$IMAGE_TAG" -f "$HERE/Containerfile" "$HERE"
}

# pmaports pinned to a commit on its release branch. pmbootstrap derives the
# channel from the checked-out branch name, so the commit is checked out on a
# local branch of that name rather than as a detached HEAD.
pmaports() {
    local branch commit dir="$ROOT/work/pmaports"
    branch="$(sed -n 's/^branch = "\(.*\)"/\1/p' "$HERE/lock.toml")"
    commit="$(sed -n 's/^commit = "\(.*\)"/\1/p' "$HERE/lock.toml")"
    [ -d "$dir/.git" ] || git clone -q --filter=blob:none "$PMAPORTS_URL" "$dir"
    git -C "$dir" fetch -q origin "$branch"
    # Reset first: `checkout -B` keeps local edits, and a patch dropped from
    # pmos/pmaports-patches must not linger.
    git -C "$dir" reset -q --hard
    # Patches add files (a kernel patch inside a package); a leftover copy
    # would make the next `git apply` refuse to create it.
    git -C "$dir" clean -qfd
    git -C "$dir" checkout -q -B "$branch" "$commit"
    [ "$(git -C "$dir" rev-parse HEAD)" = "$commit" ] || die "pmaports is not at $commit"
    local patch
    for patch in "$HERE"/pmaports-patches/*.patch; do
        [ -e "$patch" ] || continue
        git -C "$dir" apply "$patch" || die "$(basename "$patch") does not apply to pmaports"
        echo ">>> applied pmaports $(basename "$patch")"
    done
    # pmos/aports mirrors pmaports' layout. Each package directory in it
    # replaces the pmaports one whole (see pmos/aports/README.md).
    local apkbuild rel
    while IFS= read -r apkbuild; do
        rel="$(dirname "${apkbuild#"$HERE"/aports/}")"
        mkdir -p "$dir/$rel"
        rsync -a --delete "$HERE/aports/$rel/" "$dir/$rel/"
        echo ">>> replaced pmaports $rel"
    done < <(find "$HERE/aports" -name APKBUILD | sort)
    # Sources that cannot be downloaded or stored in git (proprietary
    # firmware extracted from a LineageOS build) wait in $ROOT/blobs, in the
    # same layout. pmos/aports/README.md says how to make them.
    if [ -d "$ROOT/blobs" ]; then
        rsync -a "$ROOT/blobs/" "$dir/"
    fi
}

write_config() {
    local device=$1 pmos_device ui user packages
    pmos_device="$(profile "$device" linux.pmos_device)"
    ui="$(profile "$device" linux.pmos_ui)"
    user="$(profile "$device" linux.pmos_user)"
    packages="$(profile "$device" linux.pmos_packages)"
    cat > "$ROOT/work/pmbootstrap_v3.cfg" <<EOF
[pmbootstrap]
aports = /work/pmaports
work = /work/pmb
device = $pmos_device
ui = $ui
user = $user
hostname = $device
timezone = America/Denver
locale = en_US.UTF-8
service_manager = systemd
extra_packages = $packages
ssh_keys = True
ssh_key_glob = /ssh/*.pub
jobs = $(nproc)
sudo_timer = False
build_pkgs_on_install = True
is_default_channel = False

[providers]

[mirrors]
EOF
}

# Print the device user's login password. It is also the lock screen PIN and
# the sudo password. A profile may set one (linux.pmos_password); without it
# a random one is generated once and kept owner-only in $ROOT/secrets.
password() {
    local device=$1 pin
    pin="$(profile "$device" linux.pmos_password 2>/dev/null || true)"
    if [ -n "$pin" ]; then
        printf '%s\n' "$pin"
        return
    fi
    mkdir -p "$ROOT/secrets"
    chmod 700 "$ROOT/secrets"
    [ -s "$ROOT/secrets/password" ] || (umask 077; openssl rand -base64 12 | tr -d '/+=' > "$ROOT/secrets/password")
    cat "$ROOT/secrets/password"
}

phase_install() {
    local device="${1:?usage: install DEVICE}"
    ls "$ROOT/ssh/"*.pub >/dev/null 2>&1 || die "no public keys in $ROOT/ssh"
    pmaports
    write_config "$device"
    # What `pmbootstrap init` would create: the work dir and its format
    # version, read from the pinned pmbootstrap rather than hard-coded.
    in_container "mkdir -p /work/pmb && [ -f /work/pmb/version ] ||
        python3 -c 'import sys; sys.path.insert(0, \"/opt/pmbootstrap\"); import pmb.config; print(pmb.config.work_version)' > /work/pmb/version"
    password "$device" | in_container "pmbootstrap -c /work/pmbootstrap_v3.cfg -y --details-to-stdout install \
        --no-image --password \"\$(cat /dev/stdin)\""
}

# Build packages on their own, ahead of `install` (the kernel takes the
# longest and nothing else has to wait for it).
phase_build() {
    local device="${1:?usage: build DEVICE PACKAGE...}"
    shift
    [ $# -gt 0 ] || die "usage: build DEVICE PACKAGE..."
    pmaports
    write_config "$device"
    in_container "mkdir -p /work/pmb && [ -f /work/pmb/version ] ||
        python3 -c 'import sys; sys.path.insert(0, \"/opt/pmbootstrap\"); import pmb.config; print(pmb.config.work_version)' > /work/pmb/version"
    in_container "pmbootstrap -c /work/pmbootstrap_v3.cfg -y --details-to-stdout build --arch aarch64 $*"
}

phase_assemble() {
    local device="${1:?usage: assemble DEVICE}" pmos_device ui user bytes
    pmos_device="$(profile "$device" linux.pmos_device)"
    ui="$(profile "$device" linux.pmos_ui)"
    user="$(profile "$device" linux.pmos_user)"
    bytes="$(profile "$device" linux.rootfs_bytes)"
    [ -s "$ROOT/out/$device.root-uuid" ] || uuidgen > "$ROOT/out/$device.root-uuid"
    in_container "
        set -x
        R=/work/pmb/chroot_rootfs_$pmos_device
        S=/work/stage-$device
        UUID=\$(cat /out/$device.root-uuid)
        CFG=/work/pmbootstrap_v3.cfg
        [ -d \$R/etc ] || { echo 'no rootfs: run install first' >&2; exit 1; }

        # create_fstab: one ext4, mounted by UUID.
        printf '# <file system> <mount point> <type> <options> <dump> <pass>\nUUID=%s / ext4 defaults 0 0\n' \$UUID \
            | sudo tee \$R/etc/fstab >/dev/null
        # mkinitfs reads fstab and puts the root UUID on the kernel cmdline.
        pmbootstrap -c \$CFG chroot -r -- mkinitfs
        pmbootstrap -c \$CFG shutdown

        # copy_files_from_chroot: everything but /home, the qemu stub and the
        # apk progress fifo.
        sudo rm -rf \$S && sudo mkdir -p \$S
        sudo rsync -aHAX --exclude=/home --exclude=/usr/bin/qemu-aarch64-static \
            --exclude=/tmp/apk_progress_fifo \$R/ \$S/
        # create_home_from_skel
        sudo mkdir -p \$S/home
        sudo cp -a \$S/etc/skel \$S/home/$user
        sudo chown -R 10000 \$S/home/$user
        # configure_apk: official keys and the cached indexes; drop the
        # pmbootstrap-local repository line.
        sudo cp /opt/pmbootstrap/pmb/data/keys/*.pub \$S/etc/apk/keys/
        sudo cp /work/pmb/cache_apk_aarch64/APKINDEX.*.tar.gz \$S/var/cache/apk/ 2>/dev/null || true
        sudo sed -i '/\/mnt\/pmbootstrap\/packages/d' \$S/etc/apk/repositories
        # lindroid's own files: pmos/overlay for every phone (the OS switch
        # and its launcher), pmos/ui/<ui> for this phone's user interface,
        # then pmos/overlays/<codename> for this phone.
        sudo rsync -a --chown=root:root /port/overlay/ \$S/
        if [ -d /port/ui/$ui ]; then
            sudo rsync -a --chown=root:root /port/ui/$ui/ \$S/
        fi
        if [ -d /port/overlays/$device ]; then
            sudo rsync -a --chown=root:root /port/overlays/$device/ \$S/
        fi
        sudo chmod 755 \$S/usr/libexec/lindroid/*
        # copy_ssh_keys
        sudo mkdir -p \$S/home/$user/.ssh
        cat /ssh/*.pub | sudo tee \$S/home/$user/.ssh/authorized_keys >/dev/null
        sudo chmod 700 \$S/home/$user/.ssh
        sudo chown -R 10000:10000 \$S/home/$user/.ssh

        # One ext4 exactly the size of linuxroot, filled without mounting.
        sudo cp \$S/boot/boot.img /out/$device-boot.img
        rm -f /out/$device-linuxroot.raw
        truncate -s $bytes /out/$device-linuxroot.raw
        sudo mkfs.ext4 -q -F -L pmOS_root -U \$UUID -b 4096 -d \$S /out/$device-linuxroot.raw
        img2simg /out/$device-linuxroot.raw /out/$device-linuxroot.img
        rm -f /out/$device-linuxroot.raw
        sudo chown \$(id -u):\$(id -g) /out/$device-boot.img
        cd /out && sha256sum $device-boot.img $device-linuxroot.img > $device-SHA256SUMS
    "
    echo ">>> $ROOT/out/$device-boot.img and $device-linuxroot.img ready"
}

case "${1:-}" in
    image)    phase_image ;;
    build)    shift; phase_build "$@" ;;
    install)  shift; phase_install "$@" ;;
    assemble) shift; phase_assemble "$@" ;;
    *) echo "usage: $0 image|build DEVICE PKG...|install DEVICE|assemble DEVICE" >&2; exit 64 ;;
esac
