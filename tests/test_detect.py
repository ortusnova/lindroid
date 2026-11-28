from lindroid.detect import (
    Attached,
    parse_adb_devices,
    parse_fastboot_devices,
    resolve_codename,
)


def test_marketing_name_is_replaced_by_lineage_codename():
    phone = Attached("56c40c48", "device", "OnePlus7Pro")
    run = lambda *cmd: "guacamole\r\n" if cmd[-1] == "ro.lineage.device" else ""
    assert resolve_codename(phone, run) == Attached("56c40c48", "device", "guacamole")


def test_sideload_mode_is_not_queried():
    phone = Attached("56c40c48", "sideload", None)
    def run(*cmd):
        raise AssertionError("adb shell is not available in sideload")
    assert resolve_codename(phone, run) == phone


def test_adb_reports_codename_from_device_field():
    out = (
        "List of devices attached\n"
        "56c40c48               recovery usb:1-2 product:lineage_guacamole "
        "model:GM1917 device:guacamole transport_id:3\n"
        "\n"
    )
    assert parse_adb_devices(out) == [Attached("56c40c48", "recovery", "guacamole")]


def test_adb_unauthorized_phone_has_no_codename():
    out = "List of devices attached\nabc123   unauthorized usb:1-2 transport_id:1\n"
    assert parse_adb_devices(out) == [Attached("abc123", "unauthorized", None)]


def test_fastboot_never_guesses_codename():
    assert parse_fastboot_devices("56c40c48\tfastboot\n") == [
        Attached("56c40c48", "fastboot", None)
    ]
