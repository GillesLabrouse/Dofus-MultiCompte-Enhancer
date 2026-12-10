from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path

import pytest

import launcher_discovery as discovery
from launcher_discovery import LauncherKind


OLD = LauncherKind.LEGACY
NEW = LauncherKind.MODERN


class WindowsDesktop:
    """Simulate installed files and Electron windows sharing a display title."""

    def __init__(self, programs: Path, monkeypatch: pytest.MonkeyPatch):
        self.programs = programs
        self.windows: dict[int, tuple[str, Path | None]] = {}
        self.starts: list[Path] = []
        self.args: list[list[str]] = []
        self.closes: list[int] = []
        self.activations: list[int] = []
        monkeypatch.setattr(discovery, "PROGRAMS", programs)
        monkeypatch.setattr(discovery.winreg, "OpenKey", self.missing_key)
        monkeypatch.setattr(discovery, "list_matching_windows", self.list_windows)
        monkeypatch.setattr(
            discovery, "get_window_process_path", lambda hwnd: self.windows[hwnd][1]
        )
        monkeypatch.setattr(discovery, "activate_window", self.activations.append)
        monkeypatch.setattr(discovery.subprocess, "Popen", self.start)
        monkeypatch.setattr(discovery, "_legacy_tray_executable", lambda: None)
        monkeypatch.setattr(discovery, "_close_window_and_wait", self.close)

    @staticmethod
    def missing_key(*_args):
        raise FileNotFoundError

    def install(self, kind: LauncherKind) -> Path:
        executable = self.programs / kind.value / kind.filename
        executable.parent.mkdir()
        executable.touch()
        return executable

    def show(self, path: Path | None, title: str = "Ankama Launcher") -> int:
        hwnd = max([*self.windows, *self.closes, 0]) + 1
        self.windows[hwnd] = (title, path)
        return hwnd

    def list_windows(self, prefix: str) -> list[tuple[int, str]]:
        return [(hwnd, title) for hwnd, (title, _) in self.windows.items()
                if title.startswith(prefix)]

    def start(self, args: list[str], **_kwargs) -> None:
        path = Path(args[0])
        self.starts.append(path)
        self.args.append(args[1:])
        self.show(path)

    def close(self, window):
        assert discovery.is_launcher_window(window)
        self.closes.append(window.hwnd)
        del self.windows[window.hwnd]


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    return WindowsDesktop(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    "installed, already_open, selected, should_start",
    [
        ((OLD,), (), OLD, True),
        ((OLD,), (OLD,), OLD, False),
        ((NEW,), (), NEW, True),
        ((NEW,), (NEW,), NEW, False),
        ((OLD, NEW), (), NEW, True),
        ((OLD, NEW), (OLD,), NEW, True),
        ((OLD, NEW), (NEW,), NEW, False),
        ((OLD, NEW), (OLD, NEW), NEW, False),
    ],
)
def test_automatic_selection(desktop, installed, already_open, selected, should_start):
    paths = {kind: desktop.install(kind) for kind in installed}
    for kind in already_open:
        desktop.show(paths[kind])
    # A browser with the same title, an inaccessible process and a launcher
    # DevTools window must all be ignored.
    desktop.show(desktop.programs / "browser.exe")
    desktop.show(None)
    desktop.show(paths[selected], "Ankama Launcher DevTools")

    window = discovery.ensure_launcher_window()

    assert window.kind is selected
    assert window.executable == paths[selected]
    assert desktop.starts == ([paths[selected]] if should_start else [])
    if should_start:
        assert desktop.args == ([[discovery.MODERN_DOFUS_PAGE]] if selected is NEW else [[]])
    assert len(desktop.closes) == int(OLD in already_open and selected is NEW and should_start)
    assert desktop.activations == [window.hwnd]


def test_tray_only_legacy_is_restored_and_closed_before_modern(desktop, monkeypatch):
    old = desktop.install(OLD)
    modern = desktop.install(NEW)
    monkeypatch.setattr(discovery, "_legacy_tray_executable", lambda: old)

    window = discovery.ensure_launcher_window()

    assert desktop.starts == [old, modern]
    assert desktop.args == [[], [discovery.MODERN_DOFUS_PAGE]]
    assert len(desktop.closes) == 1
    assert window.executable == modern


def test_legacy_requiring_confirmation_aborts_handoff(desktop, monkeypatch):
    desktop.show(desktop.install(OLD))
    desktop.install(NEW)

    def retain_legacy(window):
        assert window.kind is OLD
        raise RuntimeError("Still running")

    monkeypatch.setattr(discovery, "_close_window_and_wait", retain_legacy)
    with pytest.raises(RuntimeError, match="Still running"):
        discovery.ensure_launcher_window()

    assert desktop.starts == []


@pytest.mark.parametrize("wait_result", [0, 258])
def test_normal_close_waits_on_the_process_even_if_window_disappears(monkeypatch, wait_result):
    window = discovery.LauncherWindow(101, "Ankama Launcher", OLD, Path(OLD.filename))
    messages = []
    waits = []
    released = []
    monkeypatch.setattr(discovery, "is_launcher_window", lambda candidate: candidate == window)
    monkeypatch.setattr(discovery.user32, "GetWindowThreadProcessId",
                        lambda _hwnd, pid: setattr(pid._obj, "value", 201))
    monkeypatch.setattr(discovery.kernel32, "OpenProcess",
                        lambda rights, _inherit, pid: 301 if (rights, pid) == (0x100000, 201) else 0)
    monkeypatch.setattr(discovery.user32, "PostMessageW",
                        lambda *args: messages.append(args) or True)
    monkeypatch.setattr(discovery.kernel32, "WaitForSingleObject",
                        lambda *args: waits.append(args) or wait_result)
    monkeypatch.setattr(discovery.kernel32, "CloseHandle", released.append)

    if wait_result:
        with pytest.raises(RuntimeError, match="still running"):
            discovery._close_window_and_wait(window)
    else:
        discovery._close_window_and_wait(window)

    assert messages == [(101, 0x0010, 0, 0)]
    assert waits == [(301, int(discovery.HANDOFF_TIMEOUT * 1000))]
    assert released == [301]


def test_confirmed_modern_conflict_restarts_only_the_two_launchers(desktop):
    legacy = desktop.show(desktop.install(OLD))
    modern = desktop.install(NEW)
    blocked = desktop.show(modern)
    other = desktop.show(desktop.programs / "Dofus.exe", "Ankama Launcher")
    selected = discovery.ensure_launcher_window()
    assert desktop.closes == []

    window = discovery.restart_after_instance_conflict(selected)

    assert desktop.closes == [legacy, blocked]
    assert desktop.starts == [modern]
    assert desktop.args == [["zaap://Krosmoz/game/dofus/dofus3/windows"]]
    assert window.hwnd not in (legacy, blocked, other)
    assert other in desktop.windows


def test_conflict_without_legacy_leaves_modern_running(desktop):
    desktop.show(desktop.install(NEW))
    window = discovery.ensure_launcher_window()

    with pytest.raises(RuntimeError, match="old launcher was not found"):
        discovery.restart_after_instance_conflict(window)

    assert desktop.closes == []
    assert desktop.starts == []
    assert discovery.is_launcher_window(window)


def test_explicit_path_is_honored_with_both_launchers_open(desktop):
    old = desktop.install(OLD)
    desktop.show(desktop.install(NEW))
    desktop.show(old)
    custom = desktop.programs / "custom" / OLD.filename
    custom.parent.mkdir()
    custom.touch()

    window = discovery.ensure_launcher_window(custom)

    assert (window.kind, window.executable) == (OLD, custom)
    assert desktop.starts == [custom]
    assert desktop.activations == [window.hwnd]


def test_ambiguous_windows_abort_before_activation(desktop):
    modern = desktop.install(NEW)
    desktop.show(modern)
    desktop.show(modern)

    with pytest.raises(RuntimeError, match="Multiple Ankama Launcher 2"):
        discovery.ensure_launcher_window()

    assert desktop.activations == []
    assert desktop.starts == []


def test_handle_reused_by_other_process_is_rejected(desktop):
    modern = desktop.install(NEW)
    hwnd = desktop.show(modern)
    selected = discovery.ensure_launcher_window()
    desktop.windows[hwnd] = ("Ankama Launcher", desktop.programs / OLD.filename)

    assert not discovery.is_launcher_window(selected)


def test_timeout_never_falls_back_to_open_legacy_window(desktop, monkeypatch):
    desktop.show(desktop.install(OLD))
    modern = desktop.install(NEW)
    monkeypatch.setattr(discovery.subprocess, "Popen",
                        lambda args, **_: desktop.starts.append(Path(args[0])))

    with pytest.raises(TimeoutError, match="Ankama Launcher 2"):
        discovery.ensure_launcher_window(launch_timeout=0)

    assert desktop.starts == [modern]
    assert desktop.activations == []


def test_nonstandard_install_recognized_from_uninstaller_icon(desktop, monkeypatch):
    desktop.show(desktop.install(OLD))
    modern = desktop.programs / "Custom Install" / NEW.filename
    modern.parent.mkdir()
    modern.touch()

    def open_key(_hive, key, *_args):
        if key.endswith(discovery.UNINSTALL_KEYS[NEW]):
            return nullcontext(key)
        raise FileNotFoundError

    def query_value(_key, name):
        if name == "DisplayIcon":
            return f'"{modern.parent / "uninstallerIcon.ico"}",0', discovery.winreg.REG_SZ
        return "", discovery.winreg.REG_SZ

    monkeypatch.setattr(discovery.winreg, "OpenKey", open_key)
    monkeypatch.setattr(discovery.winreg, "QueryValueEx", query_value)

    window = discovery.ensure_launcher_window()

    assert window.executable == modern
    assert desktop.starts == [modern]
    assert desktop.activations == [window.hwnd]
