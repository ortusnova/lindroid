import pytest

from lindroid import devices, guard

GUAC = devices.load("guacamole")


def test_every_profile_protects_keystore_and_modem_efs():
    for d in devices.all_devices():
        assert {"keystore", "persist", "modemst1", "modemst2", "fsg"} <= d.protected


# Firmware images the lineage_guacamole build produces (out/target/product/
# guacamole/*.img, 2026-11-28). Firmware is the same on every phone and must
# stay writable; storsec was once misfiled as identity.
SM8150_FIRMWARE = {
    "LOGO", "abl", "aop", "bluetooth", "cmnlib", "cmnlib64", "devcfg", "dsp",
    "hyp", "keymaster", "modem", "qupfw", "storsec", "tz", "xbl", "xbl_config",
}


def test_no_firmware_partition_is_listed_as_identity():
    for d in devices.all_devices():
        firmware = {f"{n}{s}" for n in SM8150_FIRMWARE for s in ("", "_a", "_b")}
        assert not d.protected & firmware, d.codename


def test_static_and_live_classes_do_not_overlap():
    for d in devices.all_devices():
        assert not set(d.identity["static"]) & set(d.identity["live"])


@pytest.mark.parametrize("label", ["keystore", "persist", "modemst1", "devinfo"])
def test_protected_partition_write_is_refused(label):
    with pytest.raises(guard.ProtectedPartition):
        guard.check_write(GUAC, label)


@pytest.mark.parametrize("label", ["boot_a", "boot_b", "dtbo_a", "vbmeta_a", "linuxroot"])
def test_os_partition_write_is_allowed(label):
    guard.check_write(GUAC, label)


def write_rawprogram(tmp_path, body):
    (tmp_path / "rawprogram0.xml").write_text(f"<?xml version='1.0'?><data>{body}</data>")


def test_msm_package_that_zeroes_keystore_is_refused(tmp_path):
    # The 6T's MSM package declared keystore.bin but shipped no such file.
    write_rawprogram(
        tmp_path,
        '<program filename="boot.img" label="boot_a" start_sector="0"/>'
        '<program filename="keystore.bin" label="keystore" size_in_KB="512.0" '
        'start_sector="8712"/>',
    )
    with pytest.raises(guard.ProtectedPartition, match="keystore"):
        guard.check_edl_package(GUAC, tmp_path)


def test_erase_of_modem_efs_is_refused(tmp_path):
    write_rawprogram(tmp_path, '<erase label="modemst1" start_sector="0"/>')
    with pytest.raises(guard.ProtectedPartition, match="modemst1"):
        guard.check_edl_package(GUAC, tmp_path)


def test_package_writing_only_os_partitions_passes(tmp_path):
    write_rawprogram(tmp_path, '<program filename="boot.img" label="boot_a"/>')
    guard.check_edl_package(GUAC, tmp_path)
