import pytest

from lindroid import devices


def test_all_three_phones_have_profiles():
    assert [d.codename for d in devices.all_devices()] == ["fajita", "guacamole", "hotdog"]


def test_seven_series_run_lineage_24_and_postmarketos():
    for codename in ("guacamole", "hotdog"):
        d = devices.load(codename)
        assert d.lineage["branch"] == "lineage-24.0"
        assert d.linux["distro"] == "postmarketos"


def test_seven_pro_runs_plasma_mobile():
    assert devices.load("guacamole").linux["pmos_ui"] == "plasma-mobile"


def test_every_profile_puts_lineage_and_linux_on_different_slots():
    for d in devices.all_devices():
        assert {d.lineage["slot"], d.linux["slot"]} == {"a", "b"}


def test_unknown_codename_is_rejected():
    with pytest.raises(devices.UnknownDevice):
        devices.load("enchilada")


def test_seven_pro_has_a_default_pin():
    assert devices.load("guacamole").linux["pmos_password"] == "1234"


def test_hotdog_build_assembles_super():
    """target-files-package alone leaves super.img unmade; the profile has to
    ask build.sh for the separate `superimage` goal."""
    assert devices.load("hotdog").lineage["build_targets"] == [
        "target-files-package", "superimage"
    ]


def test_a_pin_never_opens_ssh():
    """A profile may set a short PIN as the login password, so the image must
    refuse SSH password logins."""
    from pathlib import Path

    conf = Path(__file__).resolve().parents[1] / "pmos/overlay/etc/ssh/sshd_config.d/50-lindroid.conf"
    settings = dict(
        line.split(None, 1) for line in conf.read_text().splitlines()
        if line and not line.startswith("#")
    )
    assert settings["PasswordAuthentication"] == "no"
    assert settings["KbdInteractiveAuthentication"] == "no"
