"""Discover the preferred Ankama installation and bind it to its Windows process."""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import time
import winreg
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from chat_vision import (
    activate_window, get_window_process_path, kernel32, list_matching_windows, user32,
)


class LauncherKind(Enum):
    MODERN = "Ankama Launcher 2"
    LEGACY = "Ankama Launcher"

    @property
    def filename(self) -> str:
        return f"{self.value}.exe"


PROGRAMS = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Programs"
DEFAULT_LAUNCHER = PROGRAMS / LauncherKind.LEGACY.value / LauncherKind.LEGACY.filename
UNINSTALL_ROOT = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
UNINSTALL_KEYS = {
    LauncherKind.MODERN: "a52ac32a-b930-5239-ad17-cf0fcae47e97",
    LauncherKind.LEGACY: "410fcd79-1be8-5bf1-986e-ea09c55f7edf",
}
MODERN_DOFUS_PAGE = "zaap://Krosmoz/game/dofus/dofus3/windows"
HANDOFF_TIMEOUT = 10.0
WM_CLOSE = 0x0010
SYNCHRONIZE = 0x00100000

user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD


@dataclass(frozen=True)
class LauncherWindow:
    hwnd: int
    title: str
    kind: LauncherKind
    executable: Path


def _installed_executable(kind: LauncherKind) -> Path | None:
    default = PROGRAMS / kind.value / kind.filename
    if default.is_file():
        return default

    # Both Electron installers register an icon in their installation directory
    # even when InstallLocation is blank (including on custom drives).
    key_path = f"{UNINSTALL_ROOT}\\{UNINSTALL_KEYS[kind]}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                key = winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with key:
                for name in ("InstallLocation", "DisplayIcon"):
                    try:
                        raw, _ = winreg.QueryValueEx(key, name)
                    except OSError:
                        continue
                    if not isinstance(raw, str) or not raw.strip():
                        continue
                    value = os.path.expandvars(raw.strip())
                    if name == "DisplayIcon":
                        value = re.sub(r",\s*-?\d+$", "", value)
                        directory = Path(value.strip('"')).parent
                    else:
                        directory = Path(value.strip('"'))
                    candidate = directory / kind.filename
                    if directory.is_absolute() and candidate.is_file():
                        return candidate
    return None


def _find_window(kind: LauncherKind, executable: Path | None = None) -> LauncherWindow | None:
    matches = []
    for hwnd, title in list_matching_windows("Ankama Launcher"):
        if title.casefold() not in ("ankama launcher", "ankama launcher 2"):
            continue
        path = get_window_process_path(hwnd)
        if path is None:
            continue
        if executable is not None:
            if path != executable:
                continue
        elif path.name.casefold() != kind.filename.casefold():
            continue
        matches.append(LauncherWindow(hwnd, title, kind, path))
    if len(matches) > 1:
        raise RuntimeError(f"Multiple {kind.value} windows match the selected executable.")
    return matches[0] if matches else None


def is_launcher_window(window: LauncherWindow) -> bool:
    """Recheck the captured handle, title and owning executable before input."""
    return (
        (window.hwnd, window.title) in list_matching_windows("Ankama Launcher")
        and get_window_process_path(window.hwnd) == window.executable
    )


def _legacy_tray_executable() -> Path | None:
    """Find Electron's notification icon host even when its main window is closed."""
    host = None
    while host := user32.FindWindowExW(None, host, "Electron_NotifyIconHostWindow", None):
        executable = get_window_process_path(host)
        if executable and executable.name.casefold() == LauncherKind.LEGACY.filename.casefold():
            return executable
    return None


def _close_window_and_wait(window: LauncherWindow) -> None:
    """Post the ordinary title-bar close request and wait for its owning process."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window.hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(SYNCHRONIZE, False, pid.value)
    if not process:
        raise RuntimeError(f"Could not identify the running {window.kind.value} process.")
    try:
        if not is_launcher_window(window) or not user32.PostMessageW(window.hwnd, WM_CLOSE, 0, 0):
            raise RuntimeError(f"Could not close the selected {window.kind.value} window.")
        status = kernel32.WaitForSingleObject(process, int(HANDOFF_TIMEOUT * 1000))
        if status == 0xFFFFFFFF:  # WAIT_FAILED
            raise RuntimeError(f"Could not verify that {window.kind.value} exited.")
        if status != 0:
            raise RuntimeError(
                f"{window.kind.value} is still running. Check its window for a confirmation "
                "or quit from its notification-area menu, then press Play again."
            )
    finally:
        kernel32.CloseHandle(process)


def _release_legacy_launcher() -> bool:
    window = _find_window(LauncherKind.LEGACY)
    if window is None:
        executable = _legacy_tray_executable()
        if executable is None:
            return False
        # A second launch of the same Electron installation restores its main window.
        window = _start_window(LauncherKind.LEGACY, executable, HANDOFF_TIMEOUT)
    _close_window_and_wait(window)
    return True


def restart_after_instance_conflict(window: LauncherWindow) -> LauncherWindow:
    """Restart only the confirmed blocked modern window after releasing the old one."""
    if window.kind is not LauncherKind.MODERN or not is_launcher_window(window):
        raise RuntimeError("The blocked Ankama Launcher 2 window changed.")
    if not _release_legacy_launcher():
        raise RuntimeError("Ankama Launcher 2 reports a conflict, but the old launcher was not found.")
    _close_window_and_wait(window)
    return _start_window(LauncherKind.MODERN, window.executable, 120.0)


def show_dofus_page(window: LauncherWindow) -> None:
    """Ask the selected running launcher to navigate without starting accounts."""
    if window.kind is not LauncherKind.MODERN or not is_launcher_window(window):
        raise RuntimeError("The selected Ankama Launcher 2 window changed.")
    _open_executable(window.kind, window.executable)


def ensure_launcher_window(
    executable: Path | None = None,
    *,
    launch_timeout: float = 120.0,
) -> LauncherWindow:
    """Prefer Launcher 2 even when only the old launcher has an open window."""
    kinds = (LauncherKind.MODERN, LauncherKind.LEGACY)
    if executable is not None:
        executable = executable.expanduser().resolve()
        # Older callers may specify a renamed copy of the original executable.
        modern = executable.name.casefold() == LauncherKind.MODERN.filename.casefold()
        kinds = (LauncherKind.MODERN,) if modern else (LauncherKind.LEGACY,)

    for kind in kinds:
        window = _find_window(kind, executable)
        if window is not None:
            activate_window(window.hwnd)
            return window
        candidate = executable or _installed_executable(kind)
        if candidate is not None:
            break
    else:
        raise RuntimeError("Neither Ankama Launcher 2 nor Ankama Launcher was found.")

    if not candidate.is_file():
        raise RuntimeError(f"Ankama Launcher was not found: {candidate}")
    if kind is LauncherKind.MODERN:
        _release_legacy_launcher()
    return _start_window(kind, candidate, launch_timeout)


def _open_executable(kind: LauncherKind, candidate: Path) -> None:
    command = [str(candidate)]
    if kind is LauncherKind.MODERN:
        # Open the game page. Only the separately verified PLAY button starts Dofus.
        command.append(MODERN_DOFUS_PAGE)
    try:
        subprocess.Popen(
            command,
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        raise RuntimeError(f"Could not open {candidate}: {error}") from error


def _start_window(kind: LauncherKind, candidate: Path, launch_timeout: float) -> LauncherWindow:
    _open_executable(kind, candidate)
    deadline = time.monotonic() + launch_timeout
    while time.monotonic() < deadline:
        window = _find_window(kind, candidate)
        if window is not None:
            activate_window(window.hwnd)
            return window
        time.sleep(0.20)
    raise TimeoutError(f"{candidate} did not expose a window before the timeout.")
