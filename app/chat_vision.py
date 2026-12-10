"""Visually detect the chat input and type a command into it.

For safety, Enter is pressed only when --send is provided. Moving the pointer
to a screen corner triggers the PyAutoGUI fail-safe.
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from ctypes import wintypes

import cv2
import mss
import numpy as np

from travel_clipboard import parse_travel_command

__all__ = [
    "Detection",
    "CommandResult",
    "activate_window",
    "activate_window_fast",
    "capture_window",
    "click_screen",
    "detect_chat_bar",
    "execute_chat_command",
    "execute_chat_command_on_window",
    "execute_chat_commands_on_window",
    "execute_travel_if_chat_empty",
    "find_unique_window",
    "get_client_geometry",
    "list_matching_windows",
    "list_windows_by_executable",
]


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
PW_CLIENTONLY = 0x01
PW_RENDERFULLCONTENT = 0x02
DIB_RGB_COLORS = 0
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
GA_ROOT = 2
SW_RESTORE = 9
HWND_TOP = 0
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
VK_CONTROL = 0x11
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
FAST_ACTIVATION_TIMEOUT = 0.012
FAST_ACTIVATION_POLL_INTERVAL = 0.001

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]


ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wintypes.DWORD), ("data", INPUT_UNION)]


try:
    # Use physical coordinates on displays with scaling enabled.
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    user32.SetProcessDPIAware()


@dataclass(frozen=True)
class Detection:
    anchor_x: int
    anchor_y: int
    click_x: int
    click_y: int
    confidence: float


@dataclass(frozen=True)
class CommandResult:
    """Structured result returned by execute_chat_command."""

    window_title: str
    detection: Detection
    command: str
    submitted: bool
    dry_run: bool


def detect_chat_bar(image_bgr: np.ndarray) -> Detection | None:
    """Locate the status light and validate the dark input bar to its left."""
    height, width = image_bgr.shape[:2]
    x0, x1 = int(width * 0.08), int(width * 0.30)
    y0 = max(0, height - int(height * 0.06))
    roi = image_bgr[y0:height, x0:x1]

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    # The indicator may be green, orange, or red depending on chat state. Its
    # stable properties are its small size and high saturation; the dark bar to
    # the left then filters out unrelated colored UI pixels.
    mask = cv2.inRange(hsv, np.array([0, 90, 110]), np.array([179, 255, 255]))
    count, _, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=4)

    candidates: list[tuple[float, Detection]] = []
    for index in range(1, count):
        _, _, component_width, component_height, area = stats[index]
        if not (15 <= area <= 180):
            continue
        if not (4 <= component_width <= 18 and 4 <= component_height <= 18):
            continue

        center_x = int(round(x0 + centroids[index][0]))
        center_y = int(round(y0 + centroids[index][1]))
        if center_y < height - 35:
            continue

        bar_left = max(0, int(center_x * 0.05))
        bar_right = max(bar_left + 1, center_x - 12)
        bar_top = max(0, center_y - 7)
        bar_bottom = min(height, center_y + 8)
        bar = image_bgr[bar_top:bar_bottom:2, bar_left:bar_right:4]
        if bar.size == 0:
            continue

        brightness = bar.mean(axis=2)
        dark_ratio = float(np.mean(brightness < 85))
        if dark_ratio < 0.55:
            continue

        area_score = max(0.0, 1.0 - abs(int(area) - 52) / 100.0)
        confidence = min(1.0, dark_ratio * 0.8 + area_score * 0.2)
        click_x = max(20, int(center_x * 0.48))
        detection = Detection(center_x, center_y, click_x, center_y, confidence)
        candidates.append((confidence, detection))

    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def list_matching_windows(title_prefix: str) -> list[tuple[int, str]]:
    matches: list[tuple[int, str]] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value
        if title.casefold().startswith(title_prefix.casefold()):
            matches.append((int(hwnd), title))
        return True

    callback_ref = callback_type(callback)
    if not user32.EnumWindows(callback_ref, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return matches


def find_unique_window(title_prefix: str) -> tuple[int, str]:
    matches = list_matching_windows(title_prefix)
    if not matches:
        raise RuntimeError(f"No window title starts with {title_prefix!r}.")
    if len(matches) != 1:
        titles = "\n  - ".join(title for _, title in matches)
        raise RuntimeError(
            f"Multiple window titles start with {title_prefix!r}:\n  - {titles}"
        )
    return matches[0]


def get_window_process_path(hwnd: int) -> Path | None:
    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
    if not process_id.value:
        return None
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id.value)
    if not process:
        return None
    try:
        capacity = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(capacity.value)
        if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(capacity)):
            return None
        return Path(buffer.value)
    finally:
        kernel32.CloseHandle(process)


def list_windows_by_executable(executable_name: str) -> list[tuple[int, str]]:
    """Return large visible windows owned by an executable."""
    matches: list[tuple[int, str]] = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        path = get_window_process_path(int(hwnd))
        if path is None or path.name.casefold() != executable_name.casefold():
            return True
        rect = RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return True
        if rect.right - rect.left < 400 or rect.bottom - rect.top < 300:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(max(1, length + 1))
        if length:
            user32.GetWindowTextW(hwnd, buffer, length + 1)
        matches.append((int(hwnd), buffer.value))
        return True

    callback_ref = callback_type(callback)
    if not user32.EnumWindows(callback_ref, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return sorted(matches, key=lambda item: item[0])


def _request_window_activation(hwnd: int) -> None:
    """Ask Windows to foreground *hwnd* without waiting for the transition."""
    current_thread = kernel32.GetCurrentThreadId()
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    foreground = user32.GetForegroundWindow()
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached_threads: list[int] = []
    for thread_id in {target_thread, foreground_thread}:
        if thread_id and thread_id != current_thread:
            if user32.AttachThreadInput(current_thread, thread_id, True):
                attached_threads.append(thread_id)
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        for thread_id in reversed(attached_threads):
            user32.AttachThreadInput(current_thread, thread_id, False)


def activate_window_fast(hwnd: int, timeout: float = FAST_ACTIVATION_TIMEOUT) -> None:
    """Foreground a window with a millisecond poll, falling back if refused.

    Replication switches between windows several times for every user action.
    The regular activation helper deliberately polls every 50 ms for maximum
    reliability; that interval is visible when multiplied by all clients.
    Attached input normally makes the switch synchronous, so this fast path
    returns immediately in the common case and retains the robust fallback.
    """
    if user32.GetForegroundWindow() == hwnd:
        return
    _request_window_activation(hwnd)
    deadline = time.monotonic() + max(0.0, timeout)
    while user32.GetForegroundWindow() != hwnd and time.monotonic() < deadline:
        time.sleep(FAST_ACTIVATION_POLL_INTERVAL)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    if user32.GetForegroundWindow() != hwnd:
        activate_window(hwnd)


def activate_window(hwnd: int) -> None:
    _request_window_activation(hwnd)

    deadline = time.monotonic() + 3.0
    while user32.GetForegroundWindow() != hwnd and time.monotonic() < deadline:
        time.sleep(0.05)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    if user32.GetForegroundWindow() != hwnd:
        raise RuntimeError("Windows refused to bring the Dofus window to the foreground.")


def escape_pressed() -> bool:
    return bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


def send_inputs(*events: INPUT) -> None:
    array_type = INPUT * len(events)
    event_array = array_type(*events)
    sent = user32.SendInput(len(events), event_array, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise ctypes.WinError(ctypes.get_last_error())


def keyboard_event(virtual_key: int, key_up: bool = False) -> INPUT:
    flags = KEYEVENTF_KEYUP if key_up else 0
    return INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(virtual_key, 0, flags, 0, 0))


def unicode_events(text: str) -> list[INPUT]:
    events: list[INPUT] = []
    encoded = text.encode("utf-16-le")
    for offset in range(0, len(encoded), 2):
        unit = int.from_bytes(encoded[offset : offset + 2], "little")
        events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0)))
        events.append(
            INPUT(
                type=INPUT_KEYBOARD,
                ki=KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0),
            )
        )
    return events


def click_and_type(screen_x: int, screen_y: int, text: str, send: bool) -> None:
    click_screen(screen_x, screen_y)
    time.sleep(0.15)
    if escape_pressed():
        raise RuntimeError("Action cancelled with Escape after the click.")
    send_inputs(
        keyboard_event(VK_CONTROL),
        keyboard_event(ord("A")),
        keyboard_event(ord("A"), key_up=True),
        keyboard_event(VK_CONTROL, key_up=True),
    )
    send_inputs(*unicode_events(text))
    if send:
        send_inputs(keyboard_event(VK_RETURN), keyboard_event(VK_RETURN, key_up=True))


def window_at_screen_point(screen_x: int, screen_y: int) -> int:
    """Return the top-level window that would receive input at this point."""
    hit = user32.WindowFromPoint(wintypes.POINT(screen_x, screen_y))
    return int(user32.GetAncestor(hit, GA_ROOT) or 0) if hit else 0


def window_owns_screen_point(hwnd: int, screen_x: int, screen_y: int) -> bool:
    """Resolve the actual mouse target, including child controls and overlays."""
    return bool(hwnd) and window_at_screen_point(screen_x, screen_y) == hwnd


def click_screen(screen_x: int, screen_y: int) -> None:
    """Click physical screen coordinates, with Escape as an emergency stop."""
    if escape_pressed():
        raise RuntimeError("Action cancelled: Escape is being held.")
    if not user32.SetCursorPos(screen_x, screen_y):
        raise ctypes.WinError(ctypes.get_last_error())
    send_inputs(
        INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)),
        INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)),
    )


def get_client_geometry(hwnd: int) -> tuple[int, int, int, int]:
    rect = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    origin = POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        raise ctypes.WinError(ctypes.get_last_error())
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width < 400 or height < 300:
        raise RuntimeError(f"Dofus client area is too small: {width}×{height}.")
    return origin.x, origin.y, width, height


def _render_client(hwnd: int, width: int, height: int) -> np.ndarray | None:
    """Render the client alone, including content hidden behind the toolbar."""
    dc = gdi32.CreateCompatibleDC(None)
    if not dc:
        return None
    bitmap = previous = None
    try:
        # A top-down 32-bit RGB DIB has no palette or row padding.
        info = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32)
        address = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(dc, ctypes.byref(info), DIB_RGB_COLORS,
                                        ctypes.byref(address), None, 0)
        if not bitmap or not address.value:
            return None
        previous = gdi32.SelectObject(dc, bitmap)
        if not previous or not user32.PrintWindow(hwnd, dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            return None
        gdi32.GdiFlush()
        buffer = (ctypes.c_ubyte * (width * height * 4)).from_address(address.value)
        bgr = np.ctypeslib.as_array(buffer).reshape(height, width, 4)[:, :, :3]
        # Some renderers report success but only return a uniform bitmap.
        if np.ptp(bgr[::16, ::16]) == 0:
            return None
        return bgr.copy()
    finally:
        if previous:
            gdi32.SelectObject(dc, previous)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(dc)


def capture_window(
    hwnd: int,
    *,
    settle_delay: float = 0.20,
    include_overlays: bool = True,
) -> tuple[np.ndarray, int, int]:
    activate_window(hwnd)
    # Selection scans use a shorter delay for rapid window-to-window clicks;
    # ordinary visual detection retains the safer 200 ms default.
    time.sleep(max(0.0, settle_delay))
    left, top, width, height = get_client_geometry(hwnd)
    if not include_overlays:
        image = _render_client(hwnd, width, height)
        current = get_client_geometry(hwnd)
        if image is not None and current == (left, top, width, height):
            return image, left, top
        left, top, width, height = current
    with mss.MSS() as screen:
        pixels = np.asarray(
            screen.grab({"left": left, "top": top, "width": width, "height": height})
        )
        return pixels[:, :, :3].copy(), left, top


@dataclass(frozen=True)
class _TravelField:
    bounds: tuple[int, int, int, int]
    focused: bool
    ink: np.ndarray

    def caret_at_start(self) -> bool:
        rows, cols = np.nonzero(self.ink)
        if not len(cols):
            return False
        _, top, _, bottom = self.bounds
        height = bottom - top
        width = int(np.ptp(cols)) + 1
        length = int(np.ptp(rows)) + 1
        # The input's left padding scales with the height of the chat bar.
        caret_x = int(cols.min()) + 2
        return (
            self.focused and abs(caret_x - 0.36 * height) <= max(1.0, 0.045 * height)
            and width <= max(2, round(height * 0.09))
            and height * 0.4 <= length <= height * 0.82
            and len(rows) >= width * length * 0.85
        )

    def shows_entry(self, command: str) -> bool:
        # A nonempty Dofus input shows glyphs on the left and a clear (×)
        # button on the right. Check both after our stamped input batch.
        _, top, _, bottom = self.bounds
        height = bottom - top
        button_width = height
        rows, cols = np.nonzero(self.ink[:, :-button_width])
        clear_rows, clear_cols = np.nonzero(self.ink[:, -button_width:])
        if not self.focused or not len(cols) or not len(clear_cols):
            return False
        return bool(
            cols.min() < height * 0.6
            and height * 0.12 * len(command) <= np.ptp(cols) <= height * 0.52 * len(command)
            and np.ptp(rows) >= height * 0.35
            and height * 0.15 <= np.ptp(clear_cols) <= height * 0.65
            and height * 0.15 <= np.ptp(clear_rows) <= height * 0.65
        )


def _travel_field(image: np.ndarray, detection: Detection) -> _TravelField | None:
    """Find all four edges of the actual edit box next to the chat status light."""
    x, y = detection.click_x, detection.click_y
    y0 = max(0, y - 45)
    gray = cv2.cvtColor(image[y0:y + 46, :detection.anchor_x], cv2.COLOR_BGR2GRAY).astype(np.int16)
    y -= y0
    if not (8 <= x < gray.shape[1] - 8 and 5 <= y < gray.shape[0] - 4):
        return None
    # A border is brighter than the field immediately inside it, even when
    # the translucent chat is unfocused. Use the center of the field so a
    # channel label or a draft at the left cannot impersonate a border.
    center = np.median(gray[:, x - 6:x + 7], axis=1)
    tops = np.flatnonzero(center[:y - 2] - center[2:y] > 28)
    bottoms = np.flatnonzero(center[y + 3:] - center[y + 1:-2] > 28) + y + 3
    if not len(tops) or not len(bottoms):
        return None
    top, bottom = int(tops[-1]), int(bottoms[0])
    height = bottom - top
    if not (13 <= height <= 75 and abs((top + bottom) / 2 - y) < height * 0.2):
        return None
    line = gray[top] - gray[top + 2] > 22
    gaps_left = np.flatnonzero(~line[:x])
    gaps_right = np.flatnonzero(~line[x:])
    if not line[x] or not len(gaps_left) or not len(gaps_right):
        return None
    start, end = int(gaps_left[-1]), x + int(gaps_right[0])
    if end - start < 4 * height or not 0 < detection.anchor_x - end <= height:
        return None
    middle = np.median(gray[y - 2:y + 3], axis=0)
    # Rounded corners can shorten the top edge by a few pixels.
    pad = max(2, height // 6)
    lx = max(0, start - pad)
    rx = max(0, end - 2)
    left = lx + int(np.argmax(middle[lx:start + 3]))
    right = rx + int(np.argmax(middle[rx:min(end + pad + 1, len(middle))]))
    if min(middle[left] - middle[left + 2], middle[right] - middle[right - 2]) < 22:
        return None
    trim = max(2, height // 10)
    inside = image[y0 + top + trim:y0 + bottom - trim + 1, left + 2:right - 1]
    # Compare each channel to its local background to catch tiny punctuation,
    # dim/colored text, text selections and the clear button across the box.
    background = np.percentile(inside, 15, axis=0)
    ink = np.max(np.abs(inside.astype(np.int16) - background), axis=2) > 24
    focused = min(center[top], middle[left], middle[right]) >= 175 and np.median(inside) < 70
    return _TravelField((left, y0 + top, right, y0 + bottom), bool(focused), ink)


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _last_input_time() -> int:
    info = _LastInputInfo(cbSize=ctypes.sizeof(_LastInputInfo))
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return info.dwTime


def _send_stamped(events: list[INPUT]) -> int:
    # GetLastInputInfo reports the timestamp supplied to SendInput. A marker
    # just before the current tick distinguishes our batch from actual input.
    stamp = (kernel32.GetTickCount() - 1) & 0xFFFFFFFF
    for event in events:
        event.ki.time = stamp
    send_inputs(*events)
    return stamp


def _travel_keys_down() -> bool:
    # Mouse buttons, Shift, Ctrl, Alt, both Windows keys and Escape.
    keys = (0x01, 0x02, 0x04, 0x05, 0x06, 0x10, VK_CONTROL, 0x12, 0x5B, 0x5C, VK_ESCAPE)
    return any(user32.GetAsyncKeyState(key) & 0x8000 for key in keys)


def execute_travel_if_chat_empty(
    hwnd: int, command: str, *, is_current: Callable[[], bool] | None = None,
) -> bool:
    """Submit one travel command only after positively observing an empty edit box."""
    if parse_travel_command(command) != command:
        return False
    path = get_window_process_path(hwnd)
    if path is None or path.name.casefold() != "dofus.exe":
        return False

    def current() -> bool:
        return not escape_pressed() and (is_current is None or is_current())

    # In particular, allow Ctrl+C to finish in the app where the copy occurred.
    deadline = time.monotonic() + 0.65
    while _travel_keys_down():
        if not current() or time.monotonic() >= deadline:
            return False
        time.sleep(0.02)
    if not current():
        return False
    if user32.GetForegroundWindow() != hwnd:
        activate_window(hwnd)
    geometry = get_client_geometry(hwnd)
    left, top, width, height = geometry

    def safe(detection: Detection | None = None) -> bool:
        return (
            current() and user32.GetForegroundWindow() == hwnd and not _travel_keys_down()
            and get_client_geometry(hwnd) == geometry
            and (detection is None or window_owns_screen_point(hwnd, left + detection.click_x,
                                                               top + detection.click_y))
        )

    with mss.MSS() as screen:
        monitor = {"left": left, "top": top, "width": width, "height": height}

        def read_field() -> tuple[Detection, _TravelField] | None:
            if not safe():
                return None
            frame = np.asarray(screen.grab(monitor))[:, :, :3]
            detection = detect_chat_bar(frame)
            if detection is None or not safe(detection):
                return None
            field = _travel_field(frame, detection)
            return (detection, field) if field is not None else None

        first = read_field()
        if first is None:
            return False
        detection, original = first
        def same_field() -> _TravelField | None:
            result = read_field()
            if result is None:
                return None
            observed, field = result
            if ((observed.click_x, observed.click_y) != (detection.click_x, detection.click_y)
                    or any(abs(a - b) > 1 for a, b in zip(original.bounds, field.bounds))):
                return None
            return field

        focused = original
        if not original.focused:
            if not safe(detection):
                return False
            click_screen(left + detection.click_x, top + detection.click_y)
            deadline = time.monotonic() + 0.45
            while time.monotonic() < deadline:
                time.sleep(0.03)
                focused = same_field()
                if focused is None:
                    return False
                if focused.focused:
                    break
            else:
                return False
        if focused.ink.any() and not focused.caret_at_start():
            return False
        if not safe(detection):
            return False
        # End exposes trailing spaces and horizontally scrolled drafts. A
        # blinking or unrecognized caret is never sufficient proof of emptiness.
        end_key = 0x23
        stamp = _send_stamped([keyboard_event(end_key), keyboard_event(end_key, key_up=True)])
        deadline = time.monotonic() + 0.65
        while time.monotonic() < deadline:
            time.sleep(0.03)
            field = same_field()
            if field is None or not field.focused or _last_input_time() != stamp:
                return False
            if field.caret_at_start():
                break
            if field.ink.any():
                return False
        else:
            return False
        if not safe(detection) or _last_input_time() != stamp:
            return False
        stamp = _send_stamped(unicode_events(command))
        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline:
            time.sleep(0.03)
            field = same_field()
            if field is None or not field.focused or _last_input_time() != stamp:
                return False
            if field.shows_entry(command) and safe(detection) and _last_input_time() == stamp:
                send_inputs(keyboard_event(VK_RETURN), keyboard_event(VK_RETURN, key_up=True))
                return True
    return False


def capture_primary_monitor() -> tuple[np.ndarray, int, int]:
    with mss.MSS() as screen:
        monitor = screen.monitors[1]
        pixels = np.asarray(screen.grab(monitor))
        return pixels[:, :, :3].copy(), monitor["left"], monitor["top"]


def save_diagnostic(image: np.ndarray, detection: Detection, destination: Path) -> None:
    diagnostic = image.copy()
    cv2.rectangle(
        diagnostic,
        (detection.anchor_x - 10, detection.anchor_y - 10),
        (detection.anchor_x + 10, detection.anchor_y + 10),
        (0, 255, 0),
        3,
    )
    cv2.circle(diagnostic, (detection.click_x, detection.click_y), 6, (0, 0, 255), -1)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(destination), diagnostic):
        raise RuntimeError(f"Impossible d'enregistrer {destination}")


def get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(max(1, length + 1))
    if length:
        user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value or f"window {hwnd}"


def execute_chat_command_on_window(
    hwnd: int,
    command: str,
    *,
    submit: bool = False,
    dry_run: bool = False,
    delay: float = 0.0,
    wait_timeout: float = 0.0,
    poll_interval: float = 0.5,
    diagnostic_path: Path | None = None,
    after_path: Path | None = None,
) -> CommandResult:
    """Wait for chat in a known window, then execute a command in it."""
    return execute_chat_commands_on_window(
        hwnd,
        [command],
        submit=submit,
        dry_run=dry_run,
        delay=delay,
        wait_timeout=wait_timeout,
        poll_interval=poll_interval,
        diagnostic_path=diagnostic_path,
        after_path=after_path,
    )[0]


def execute_chat_commands_on_window(
    hwnd: int,
    commands: list[str],
    *,
    submit: bool = False,
    dry_run: bool = False,
    delay: float = 0.0,
    wait_timeout: float = 0.0,
    poll_interval: float = 0.5,
    command_interval: float = 0.12,
    diagnostic_path: Path | None = None,
    after_path: Path | None = None,
) -> list[CommandResult]:
    """Detect chat once, then submit several commands as a tight batch."""
    if not commands or any(not command for command in commands):
        raise ValueError("Commands cannot be empty.")

    deadline = time.monotonic() + max(0.0, wait_timeout)
    while True:
        image, _, _ = capture_window(hwnd)
        detection = detect_chat_bar(image)
        if detection is not None:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"Chat input was not detected in {get_window_title(hwnd)!r}."
            )
        time.sleep(max(0.05, poll_interval))

    if diagnostic_path is not None:
        save_diagnostic(image, detection, diagnostic_path)

    if not dry_run:
        if delay > 0:
            time.sleep(delay)
        activate_window(hwnd)
        origin_x, origin_y, _, _ = get_client_geometry(hwnd)
        for index, command in enumerate(commands):
            click_and_type(
                origin_x + detection.click_x,
                origin_y + detection.click_y,
                command,
                submit,
            )
            # Keep the interval short while still allowing the client to consume
            # Enter before the next command replaces the input contents.
            if submit and index < len(commands) - 1:
                time.sleep(max(0.04, command_interval))
        if submit:
            # Keep the leader focused long enough for the client to consume the
            # final Enter before another Dofus window is activated.
            time.sleep(0.20)
        if after_path is not None:
            time.sleep(0.25)
            after_image, _, _ = capture_window(hwnd)
            after_path.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(after_path), after_image):
                raise RuntimeError(f"Impossible d'enregistrer {after_path}")

    window_title = get_window_title(hwnd)
    return [
        CommandResult(
            window_title=window_title,
            detection=detection,
            command=command,
            submitted=submit and not dry_run,
            dry_run=dry_run,
        )
        for command in commands
    ]


def execute_chat_command(
    command: str,
    *,
    window_prefix: str = "Silvcra",
    submit: bool = False,
    dry_run: bool = False,
    delay: float = 0.5,
    diagnostic_path: Path | None = None,
    after_path: Path | None = None,
) -> CommandResult:
    """Detect a Dofus chat input and execute a command in it.

    Args:
        command: Text to type, for example ``/help``.
        window_prefix: Start of the target Dofus window title.
        submit: Press Enter after typing when true.
        dry_run: Perform detection only when true.
        delay: Safety delay between detection and action.
        diagnostic_path: Optional annotated screenshot before the action.
        after_path: Optional screenshot after the action.

    Returns:
        The exact window title, detection result, and submission state.

    Raises:
        RuntimeError: If the window is not unique or the chat input is missing.
    """
    if not command:
        raise ValueError("The command cannot be empty.")

    hwnd, window_title = find_unique_window(window_prefix)
    image, origin_x, origin_y = capture_window(hwnd)
    detection = detect_chat_bar(image)
    if detection is None:
        raise RuntimeError(f"Chat input was not detected in {window_title!r}.")

    if diagnostic_path is not None:
        save_diagnostic(image, detection, diagnostic_path)

    if not dry_run:
        if delay > 0:
            time.sleep(delay)
        activate_window(hwnd)
        origin_x, origin_y, _, _ = get_client_geometry(hwnd)
        click_and_type(
            origin_x + detection.click_x,
            origin_y + detection.click_y,
            command,
            submit,
        )

        if after_path is not None:
            time.sleep(0.25)
            after_image, _, _ = capture_window(hwnd)
            after_path.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(after_path), after_image):
                raise RuntimeError(f"Impossible d'enregistrer {after_path}")

    return CommandResult(
        window_title=window_title,
        detection=detection,
        command=command,
        submitted=submit and not dry_run,
        dry_run=dry_run,
    )


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text", nargs="?", default="/help", help="text to type")
    parser.add_argument("--send", action="store_true", help="press Enter after typing")
    parser.add_argument("--dry-run", action="store_true", help="detect without clicking or typing")
    parser.add_argument("--delay", type=float, default=2.0, help="delay before the real click")
    parser.add_argument("--image", type=Path, help="analyze a screenshot instead of the desktop")
    parser.add_argument("--screen", action="store_true", help="analyze the primary display instead of a window")
    parser.add_argument(
        "--window-prefix",
        default="Silvcra",
        help="exact start of the target window title (default: Silvcra)",
    )
    parser.add_argument("--diagnostic", type=Path, help="save the annotated image")
    parser.add_argument("--after", type=Path, help="save a screenshot after typing")
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()

    # The normal path uses the reusable public API. The --image and --screen
    # modes remain independent diagnostic tools.
    if not args.image and not args.screen:
        try:
            result = execute_chat_command(
                args.text,
                window_prefix=args.window_prefix,
                submit=args.send,
                dry_run=args.dry_run,
                delay=args.delay,
                diagnostic_path=args.diagnostic,
                after_path=args.after,
            )
        except (RuntimeError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 3

        detection = result.detection
        print(f"Selected window: {result.window_title}")
        print(
            f"Chat detected: indicator=({detection.anchor_x},{detection.anchor_y}), "
            f"clic=({detection.click_x},{detection.click_y}), "
            f"confiance={detection.confidence:.0%}"
        )
        if args.diagnostic:
            print(f"Diagnostic saved: {args.diagnostic}")
        if result.dry_run:
            print("Diagnostic mode: no mouse or keyboard action was performed.")
        elif result.submitted:
            print("Text typed and submitted.")
        else:
            print("Text typed without pressing Enter.")
        if args.after and not result.dry_run:
            print(f"Post-action screenshot: {args.after}")
        return 0

    hwnd: int | None = None
    window_title: str | None = None
    if args.image:
        image = cv2.imread(str(args.image), cv2.IMREAD_COLOR)
        if image is None:
            print(f"Image illisible : {args.image}", file=sys.stderr)
            return 2
        origin_x = origin_y = 0
        args.dry_run = True
    elif args.screen:
        image, origin_x, origin_y = capture_primary_monitor()

    detection = detect_chat_bar(image)
    if detection is None:
        print("Chat input was not detected.", file=sys.stderr)
        return 1

    print(
        f"Chat detected: indicator=({detection.anchor_x},{detection.anchor_y}), "
        f"clic=({detection.click_x},{detection.click_y}), "
        f"confiance={detection.confidence:.0%}"
    )
    if args.diagnostic:
        save_diagnostic(image, detection, args.diagnostic)
        print(f"Diagnostic saved: {args.diagnostic}")

    if args.dry_run:
        print("Diagnostic mode: no mouse or keyboard action was performed.")
        return 0

    if args.delay > 0:
        print(f"Saisie dans {args.delay:g} seconde(s)...")
        time.sleep(args.delay)

    # Bring the same window forward immediately before the action and recompute
    # its origin in case it moved after capture.
    if hwnd is not None:
        activate_window(hwnd)
        origin_x, origin_y, _, _ = get_client_geometry(hwnd)

    click_and_type(
        origin_x + detection.click_x,
        origin_y + detection.click_y,
        args.text,
        args.send,
    )
    if args.send:
        print("Text typed and submitted.")
    else:
        print("Text typed without pressing Enter.")

    if args.after:
        time.sleep(0.25)
        if hwnd is not None:
            after_image, _, _ = capture_window(hwnd)
        else:
            after_image, _, _ = capture_primary_monitor()
        args.after.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(args.after), after_image):
            raise RuntimeError(f"Impossible d'enregistrer {args.after}")
        print(f"Post-action screenshot: {args.after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
