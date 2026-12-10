"""Read newly copied Dofus travel commands from the Windows clipboard."""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from time import monotonic


CF_UNICODETEXT = 13
MAX_COMMAND_LENGTH = 128
CLIPBOARD_RETRY_SECONDS = 1.0
WATCHER_MUTEX = r"Local\DofusMultiCompteEnhancer.TravelClipboard"
WAIT_OBJECT_0 = 0
WAIT_ABANDONED = 0x80
TRAVEL_COMMAND = re.compile(
    r"[ \t]*/travel[ \t]+([+-]?[0-9]+)[ \t]*,[ \t]*([+-]?[0-9]+)[ \t]*",
    re.ASCII | re.IGNORECASE,
)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
kernel32.ReleaseMutex.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


def parse_travel_command(text: str) -> str | None:
    """Return one normalized /travel command with two integer coordinates."""
    if len(text) > MAX_COMMAND_LENGTH:
        return None
    match = TRAVEL_COMMAND.fullmatch(text)
    if match is None:
        return None
    return f"/travel {int(match[1])},{int(match[2])}"


def _read_travel_command() -> str | None:
    """Read only enough UTF-16 text to recognize a complete command."""
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    handle = user32.GetClipboardData(CF_UNICODETEXT)
    if not handle:
        return None
    capacity = kernel32.GlobalSize(handle) // ctypes.sizeof(ctypes.c_wchar)
    length = min(capacity, MAX_COMMAND_LENGTH + 1)
    if not length:
        return None
    address = kernel32.GlobalLock(handle)
    if not address:
        return None
    try:
        text, terminator, _ = ctypes.wstring_at(address, length).partition("\0")
        return parse_travel_command(text) if terminator else None
    finally:
        kernel32.GlobalUnlock(handle)


class TravelClipboard:
    """Consume new copies in a single toolbar instance per Windows session."""

    def __init__(self) -> None:
        self._sequence = 0
        self._pending_sequence = 0
        self._read_deadline = 0.0
        self._owns_mutex = False
        self._mutex = kernel32.CreateMutexW(None, False, WATCHER_MUTEX)
        self._try_claim()

    def _try_claim(self) -> None:
        if not self._mutex:
            return
        result = kernel32.WaitForSingleObject(self._mutex, 0)
        if result in (WAIT_OBJECT_0, WAIT_ABANDONED):
            self._owns_mutex = True
            self.discard_current()

    @property
    def sequence(self) -> int:
        return self._sequence

    def is_current(self, sequence: int) -> bool:
        """Check that the copy selected for dispatch is still current."""
        return (
            self._owns_mutex
            and sequence != 0
            and sequence == self._sequence == user32.GetClipboardSequenceNumber()
        )

    def discard_current(self) -> None:
        """Skip content that already exists without opening the clipboard."""
        if self._owns_mutex:
            self._sequence = user32.GetClipboardSequenceNumber()
            self._pending_sequence = 0

    def poll(self) -> str | None:
        if not self._owns_mutex:
            # A second toolbar takes over at the current clipboard state when
            # the previous owner exits. An earlier command must not be replayed.
            self._try_claim()
            return None
        current = user32.GetClipboardSequenceNumber()
        if not current or current == self._sequence:
            return None
        if not self._sequence:
            # The clipboard was unavailable when the monitor started.
            self._sequence = current
            return None
        if self._pending_sequence != current:
            self._pending_sequence = current
            self._read_deadline = monotonic() + CLIPBOARD_RETRY_SECONDS
        if monotonic() >= self._read_deadline:
            self._sequence = current
            return None
        if not user32.OpenClipboard(None):
            # The copying application can still hold the clipboard open.
            return None
        try:
            try:
                command = _read_travel_command()
            except (OSError, ValueError):
                # Another application may have supplied malformed text or an
                # unreadable handle. Consume this copy and keep polling.
                command = None
            if user32.GetClipboardSequenceNumber() != current:
                # The content changed before we acquired it, or during rendering.
                return None
            self._sequence = current
            return command if monotonic() < self._read_deadline else None
        finally:
            user32.CloseClipboard()

    def close(self) -> None:
        """Release ownership on the same thread that polls the clipboard."""
        if self._owns_mutex:
            self._owns_mutex = False
            kernel32.ReleaseMutex(self._mutex)
        if self._mutex:
            kernel32.CloseHandle(self._mutex)
            self._mutex = None
