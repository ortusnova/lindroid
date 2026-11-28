#!/system/bin/sh
# developer-mode-seed: turn on Developer options, USB debugging, Rooted
# debugging and Stay awake the first time this /data boots. Runs from init in
# the userdebug-only `su` domain, so it needs no sepolicy of its own.
#
# Does NOT wait for sys.boot_completed: the setup wizard holds that back until
# it is dismissed, so waiting on it (as the first 6T version did) times out on
# every fresh /data. The settings provider is up well before the wizard;
# probing it directly is the right wait.

MARKER=/data/adbroot/.developer-mode-seeded
[ -f "$MARKER" ] && exit 0

# The adbroot flag needs no framework state, so set it first: rooted debugging
# works even if the settings provider never answers.
mkdir -p /data/adbroot
chmod 0700 /data/adbroot
echo -n 1 > /data/adbroot/enabled
setprop service.adb.root 1

i=0
until [ "$(settings get global device_provisioned 2>/dev/null)" != "" ]; do
    i=$((i + 1))
    [ "$i" -ge 90 ] && { echo "developer-mode-seed: settings provider not up after 90s" >&2; exit 1; }
    sleep 1
done

settings put global development_settings_enabled 1
settings put global adb_enabled 1
settings put global stay_on_while_plugged_in 7

# adbd started before these were set; restart it so debugging and root are
# live now rather than after a reboot.
setprop ctl.restart adbd

touch "$MARKER"
