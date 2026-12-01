#!/usr/bin/env bash
# Collect the files the SLPI sensor DSP needs from a OnePlus 7 Pro running
# this port, over SSH, into the tarball device-oneplus-guacamole installs.
#
#   pmos/extract-sensor-files.sh [outdir]
#
# Environment:
#   PHONE_SSH       ssh command for the phone (default: ssh user@172.16.42.1)
#   PHONE_PASSWORD  the phone user's sudo password (default: 1234)
#
# From guacamole_nura's scripts/extract_sensor_files.sh, with two changes
# taken from guacamole-linux-kit's scripts/setup-sensors.sh: the stock files
# come from the first Android slot that has them (b, then a), and persist is
# read with debugfs instead of being mounted. Nothing is written to the phone
# outside a temporary directory. The tarball holds:
#   sensors/config/*.json, sensors/sns_reg.conf   from vendor /etc/sensors
#   sdsp/*                                        from dsp    /sdsp
#   registry-default/registry/*                   from persist /sensors/registry
# The registry is this phone's factory calibration, so the tarball never goes
# into git; the package installs it only as the fallback for a phone whose
# persist partition cannot be read.
set -euo pipefail

outdir=${1:-.}
read -r -a phone <<< "${PHONE_SSH:-ssh user@172.16.42.1}"
password=${PHONE_PASSWORD:-1234}
base="guacamole-sensors-$(date +%Y%m%d)"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

"${phone[@]}" "P='$password'"' sh -s' > "$tmp/raw.tar" <<'REMOTE'
set -e
s() { echo "$P" | sudo -S -p "" "$@"; }
t=$(mktemp -d); m=$(mktemp -d)
slot=
for x in b a; do
	if s mount -o ro,noload "/dev/disk/by-partlabel/vendor_$x" "$m" 2>/dev/null; then
		if s test -f "$m/etc/sensors/sns_reg_config" && s test -d "$m/etc/sensors/config"; then
			slot=$x; break
		fi
		s umount "$m"
	fi
done
[ -n "$slot" ] || { echo "no vendor partition with sensor files" >&2; exit 1; }
echo "using the stock files from slot $slot" >&2
s sh -c "mkdir -p $t/sensors && cp -r $m/etc/sensors/config $t/sensors/ && cp $m/etc/sensors/sns_reg_config $t/sensors/sns_reg.conf"
s umount "$m"
s mount -o ro,noload "/dev/disk/by-partlabel/dsp_$slot" "$m"
s sh -c "mkdir -p $t/sdsp && cp $m/sdsp/* $t/sdsp/"
s umount "$m"; rmdir "$m"
s sh -c "mkdir -p $t/registry-default && PATH=\$PATH:/usr/sbin:/sbin debugfs -R 'rdump /sensors/registry/registry $t/registry-default' /dev/disk/by-partlabel/persist >/dev/null 2>&1"
s sh -c "chown -R $(id -u) $t && cd $t && tar cf - ."
s rm -rf "$t"
REMOTE

mkdir -p "$tmp/$base"
tar -xf "$tmp/raw.tar" -C "$tmp/$base"
[ -n "$(ls -A "$tmp/$base/registry-default/registry" 2>/dev/null)" ] || { echo "no registry read from persist" >&2; exit 1; }
n=$(find "$tmp/$base" -type f | wc -l)
mkdir -p "$outdir"
# Deterministic: sorted entries, fixed mtime and owner.
tar --sort=name --mtime='1970-01-01 00:00Z' --owner=0 --group=0 --numeric-owner \
	-C "$tmp" -cf - "$base" | gzip -n > "$outdir/$base.tar.gz"
echo "$outdir/$base.tar.gz ($n files)"
