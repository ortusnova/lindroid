import importlib.machinery
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "pmos/ui/plasma-mobile/usr/libexec/lindroid/app-id-check"

# No bytecode cache: it would land next to the script and be copied into images.
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("app_id_check", str(SCRIPT))
spec = importlib.util.spec_from_loader("app_id_check", loader)
check = importlib.util.module_from_spec(spec)
loader.exec_module(check)
sys.dont_write_bytecode = False


def entry(directory, name, body):
    path = directory / "applications" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[Desktop Entry]\n" + body)
    return path


def window(app_id, program="", title=""):
    return {"uuid": app_id, "app_id": app_id, "program": program, "title": title}


def test_desktop_ids_follow_the_specification(tmp_path):
    """Subdirectories join with '-', and the first data directory wins."""
    user, system = tmp_path / "user", tmp_path / "system"
    mine = entry(user, "org.example.App.desktop", "Type=Application\n")
    entry(system, "org.example.App.desktop", "Type=Application\n")
    entry(system, "kde/tool.desktop", "Type=Application\n")
    found = check.desktop_entries([user, system, tmp_path / "missing"])
    assert set(found) == {"org.example.App.desktop", "kde-tool.desktop"}
    assert found["org.example.App.desktop"] == mine


def test_a_window_named_differently_from_its_entry_is_reported(tmp_path):
    """The Plasma Camera case: a hyphen where the desktop file has a dot."""
    entry(tmp_path, "org.kde.plasma.camera.desktop", "Type=Application\nExec=plasma-camera\n")
    entries = check.desktop_entries([tmp_path])
    bad = window("org.kde.plasma-camera", program="plasma-camera")
    good = window("org.kde.plasma.camera", program="plasma-camera")
    assert check.unmatched([bad, good], entries) == [bad]
    assert check.likely_entry(bad, entries) == "org.kde.plasma.camera.desktop"


def test_shell_windows_are_left_out(tmp_path):
    windows = [window(""), window("org.kde.plasmashell")]
    assert check.unmatched(windows, {}) == []


def test_exec_field_codes_are_dropped():
    assert check.exec_argv('app --open %U "two words" 100%%') == ["app", "--open", "two words", "100%"]


def test_only_launcher_entries_are_started(tmp_path):
    def keys(body):
        return check.parse_entry(entry(tmp_path, "x.desktop", body))

    assert check.launchable(keys("Type=Application\nExec=app\n"))
    assert not check.launchable(keys("Type=Application\nExec=app\nNoDisplay=true\n"))
    assert not check.launchable(keys("Type=Application\nExec=app\nTerminal=true\n"))
    assert not check.launchable(keys("Type=Application\nExec=app\nOnlyShowIn=GNOME;\n"))
    assert not check.launchable(keys("Type=Application\nExec=app\nNotShowIn=KDE;\n"))
    assert not check.launchable(keys("Type=Link\nExec=app\n"))
    assert not check.launchable(keys("Type=Application\n[Desktop Action x]\nExec=app\n"))


def test_the_os_switch_is_never_started_by_the_sweep():
    """It asks to restart into LineageOS; a stray tap during --all would do it."""
    path = ROOT / "pmos/overlay/usr/share/applications/org.lindroid.RestartLineageOS.desktop"
    assert not check.launchable(check.parse_entry(path))


def test_the_timer_is_enabled_in_the_image():
    units = ROOT / "pmos/ui/plasma-mobile/usr/lib/systemd/user"
    link = units / "timers.target.wants/lindroid-app-id-check.timer"
    assert link.is_symlink() and link.resolve() == (units / "lindroid-app-id-check.timer").resolve()
    assert "/usr/libexec/lindroid/app-id-check --notify" in (units / "lindroid-app-id-check.service").read_text()


def test_no_bytecode_cache_ships_in_the_image():
    assert not list((ROOT / "pmos").rglob("__pycache__/app-id-check*"))
