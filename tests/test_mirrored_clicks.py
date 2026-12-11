import ctypes
import math
import queue
import threading
from collections import Counter
from types import SimpleNamespace

import pytest

import dofus_panel as panel_app


SOURCE = 101
TARGETS = (202, 303, 404)
MOVE = 0x0001
VIRTUAL_DESKTOP = 0x4000
ABSOLUTE = 0x8000
NO_COALESCE = 0x2000


class Desktop:
    """Four foreground-switched clients. Scene objects sample input once per frame."""

    def __init__(self):
        self.windows = {
            SOURCE: (0, 0, 1280, 720),
            202: (0, 0, 1280, 720),  # Stacked at exactly the original cursor position.
            303: (-1600, 80, 800, 600),
            404: (160, 100, 1600, 900),
        }
        self.metrics = {76: -1920, 77: 0, 78: 3840, 79: 1080}
        self.foreground = SOURCE
        self.cursor = (320, 360)
        self.covered = set()
        self.now = 0.0
        self.frame_rate = 30
        self.hover = False
        self.down = False
        self.stage = 0
        self.clicks = Counter()
        self.input = []

    def activate(self, handle):
        self.foreground = handle
        self.hover = False
        self.stage = 0

    def sleep(self, duration):
        # Different frame phases prevent a coincidental alignment between
        # activation and the exact instant a native mouse event is submitted.
        phase = (self.foreground % 7) * 0.001
        frames = math.floor((self.now + duration + phase) * self.frame_rate)
        frames -= math.floor((self.now + phase) * self.frame_rate)
        for _ in range(frames):
            if self.hover and self.stage == 0 and not self.down:
                self.stage = 1
            elif self.stage == 1 and self.down:
                self.stage = 2
            elif self.stage == 2 and not self.down:
                self.clicks[self.foreground] += 1
                self.stage = 3
        self.now += duration

    def window_at(self, x, y):
        target = self.foreground
        left, top, width, height = self.windows[target]
        if target in self.covered or not (left <= x < left + width and top <= y < top + height):
            return 999
        return target

    def GetClientRect(self, handle, pointer):
        rect = ctypes.cast(pointer, ctypes.POINTER(panel_app.wintypes.RECT)).contents
        rect.right, rect.bottom = self.windows[handle][2:]
        return True

    def GetCursorPos(self, pointer):
        point = ctypes.cast(pointer, ctypes.POINTER(panel_app.POINT)).contents
        point.x, point.y = self.cursor
        return True

    def SetCursorPos(self, x, y):
        self.cursor = (x, y)
        return True

    def ClientToScreen(self, handle, pointer):
        point = ctypes.cast(pointer, ctypes.POINTER(panel_app.POINT)).contents
        point.x += self.windows[handle][0]
        point.y += self.windows[handle][1]
        return True

    def ScreenToClient(self, handle, pointer):
        point = ctypes.cast(pointer, ctypes.POINTER(panel_app.POINT)).contents
        point.x -= self.windows[handle][0]
        point.y -= self.windows[handle][1]
        return True

    def GetForegroundWindow(self):
        return self.foreground

    def GetSystemMetrics(self, index):
        return self.metrics[index]

    def IsWindow(self, handle):
        return handle in self.windows

    def mouse_event(self, flags, x, y, data, _extra):
        if flags & MOVE:
            assert flags & (ABSOLUTE | VIRTUAL_DESKTOP | NO_COALESCE) == (
                ABSOLUTE | VIRTUAL_DESKTOP | NO_COALESCE
            )
            self.cursor = (self.metrics[76] + x * self.metrics[78] // 65536,
                           self.metrics[77] + y * self.metrics[79] // 65536)
            self.hover = self.window_at(*self.cursor) == self.foreground
        elif flags in (panel_app.MOUSEEVENTF_LEFTDOWN, panel_app.MOUSEEVENTF_RIGHTDOWN,
                       panel_app.MOUSEEVENTF_MIDDLEDOWN, panel_app.MOUSEEVENTF_XDOWN):
            self.down = True
        elif flags in (panel_app.MOUSEEVENTF_LEFTUP, panel_app.MOUSEEVENTF_RIGHTUP,
                       panel_app.MOUSEEVENTF_MIDDLEUP, panel_app.MOUSEEVENTF_XUP):
            self.down = False
        self.input.append((self.foreground, flags, self.cursor, data))


@pytest.fixture
def team(monkeypatch):
    desktop = Desktop()
    monkeypatch.setattr(panel_app, "user32", desktop)
    monkeypatch.setattr(panel_app, "time", SimpleNamespace(sleep=desktop.sleep,
                                                         monotonic=lambda: desktop.now))
    monkeypatch.setattr(panel_app, "activate_window_fast", desktop.activate)
    monkeypatch.setattr(panel_app, "window_at_screen_point", desktop.window_at)
    monkeypatch.setattr(panel_app, "window_owns_screen_point",
                        lambda hwnd, x, y: desktop.window_at(x, y) == hwnd)
    panel = object.__new__(panel_app.DofusPanel)
    panel.broadcast_enabled = True
    panel.players = [SimpleNamespace(handle=handle) for handle in desktop.windows]
    panel.config_data = {"previous_key": "A", "next_key": "B", "broadcast_key": "C"}
    panel.broadcast_presses = {}
    panel.broadcast_actions = queue.Queue()
    panel.broadcast_replay_active = threading.Event()
    return panel, desktop


@pytest.mark.parametrize("fps", [15, 30, 60])
@pytest.mark.parametrize("down, up, native_down, native_up, name, extra", [
    (panel_app.WM_LBUTTONDOWN, panel_app.WM_LBUTTONUP, 2, 4, "SOURIS GAUCHE", 0),
    (panel_app.WM_RBUTTONDOWN, panel_app.WM_RBUTTONUP, 8, 16, "SOURIS DROITE", 0),
    (panel_app.WM_MBUTTONDOWN, panel_app.WM_MBUTTONUP, 32, 64, "SOURIS MILIEU", 0),
    (panel_app.WM_XBUTTONDOWN, panel_app.WM_XBUTTONUP, 128, 256, "SOURIS 4", 1),
    (panel_app.WM_XBUTTONDOWN, panel_app.WM_XBUTTONUP, 128, 256, "SOURIS 5", 2),
])
def test_each_scene_object_receives_one_complete_click(team, fps, down, up, native_down,
                                                       native_up, name, extra):
    panel, desktop = team
    desktop.frame_rate = fps
    for msg in (down, up):
        panel.mirror_mouse_event(name, msg, *desktop.cursor, extra << 16)
    panel.replay_mouse_action(panel.broadcast_actions.get_nowait())

    assert panel.broadcast_actions.empty()
    assert desktop.clicks == {handle: 1 for handle in TARGETS}
    expected_points = [(320, 360), (-1400, 380), (560, 550)]
    expected = [(handle, flag, point, extra)
                for handle, point in zip(TARGETS, expected_points)
                for flag in (native_down, native_up)]
    assert [event for event in desktop.input if not event[1] & MOVE] == expected
    assert desktop.foreground == SOURCE and desktop.cursor == (320, 360)
    assert not panel.broadcast_replay_active.is_set() and not desktop.down


@pytest.mark.parametrize("msg, flag, delta", [
    (panel_app.WM_MOUSEWHEEL, panel_app.MOUSEEVENTF_WHEEL, 120),
    (panel_app.WM_MOUSEHWHEEL, panel_app.MOUSEEVENTF_HWHEEL, -120),
])
def test_wheel_keeps_its_signed_delta_without_button_delay(team, msg, flag, delta):
    panel, desktop = team
    panel.mirror_mouse_event("wheel", msg, *desktop.cursor, (delta & 0xFFFF) << 16)
    panel.replay_mouse_action(panel.broadcast_actions.get_nowait())
    assert [(h, f, ctypes.c_int32(data).value) for h, f, _, data in desktop.input if not f & MOVE] == [
        (handle, flag, delta) for handle in TARGETS
    ]
    assert desktop.now < 0.1
    assert desktop.foreground == SOURCE and desktop.cursor == (320, 360)


@pytest.mark.parametrize("speed, fps, interval", [
    ("fast", 60, 0.075), ("balanced", 30, 0.120), ("stable", 15, 0.210),
])
def test_click_speed_sets_the_interval_between_successful_replicas(team, monkeypatch, speed, fps, interval):
    panel, desktop = team
    panel.config_data["click_speed"] = speed
    desktop.frame_rate = fps
    releases = []
    emit = desktop.mouse_event

    def record_release(flags, x, y, data, extra):
        emit(flags, x, y, data, extra)
        if flags == panel_app.MOUSEEVENTF_LEFTUP:
            releases.append(desktop.now)

    monkeypatch.setattr(desktop, "mouse_event", record_release)
    for msg in (panel_app.WM_LBUTTONDOWN, panel_app.WM_LBUTTONUP):
        panel.mirror_mouse_event("left", msg, *desktop.cursor, 0)
    panel.replay_mouse_action(panel.broadcast_actions.get_nowait())
    assert desktop.clicks == {handle: 1 for handle in TARGETS}
    assert releases == pytest.approx([interval, 2 * interval, 3 * interval])
    assert desktop.foreground == SOURCE and desktop.cursor == (320, 360)


@pytest.mark.parametrize("scenario", ["overlay_at_press", "overlay_at_release", "outside",
                                      "no_press", "replay_in_progress", "control"])
def test_unowned_or_incomplete_click_never_enters_replay_queue(team, scenario):
    panel, desktop = team
    if scenario == "overlay_at_press":
        desktop.covered.add(SOURCE)
    if scenario == "replay_in_progress":
        panel.broadcast_replay_active.set()
    name = "C" if scenario == "control" else "SOURIS GAUCHE"
    if scenario != "no_press":
        panel.mirror_mouse_event(name, panel_app.WM_LBUTTONDOWN, *desktop.cursor, 0)
    desktop.covered.clear()
    if scenario == "overlay_at_release":
        desktop.covered.add(SOURCE)
    point = (-10, 360) if scenario == "outside" else desktop.cursor
    panel.mirror_mouse_event(name, panel_app.WM_LBUTTONUP, *point, 0)
    assert panel.broadcast_actions.empty()


def test_target_hidden_by_overlay_is_skipped(team):
    panel, desktop = team
    desktop.covered.add(303)
    for msg in (panel_app.WM_LBUTTONDOWN, panel_app.WM_LBUTTONUP):
        panel.mirror_mouse_event("SOURIS GAUCHE", msg, *desktop.cursor, 0)
    panel.replay_mouse_action(panel.broadcast_actions.get_nowait())
    assert desktop.clicks == {202: 1, 404: 1}
    assert not any(h == 303 and not f & MOVE for h, f, _, _ in desktop.input)
    assert desktop.foreground == SOURCE


@pytest.mark.parametrize("interrupt", ["cursor", "foreground"])
def test_native_input_interruption_before_press_is_respected(team, monkeypatch, interrupt):
    panel, desktop = team

    def interrupt_hover(duration):
        desktop.sleep(duration)
        if desktop.foreground == 202:
            if interrupt == "foreground":
                desktop.activate(404)
            desktop.cursor = (420, 400)

    monkeypatch.setattr(panel_app.time, "sleep", interrupt_hover)
    for msg in (panel_app.WM_LBUTTONDOWN, panel_app.WM_LBUTTONUP):
        panel.mirror_mouse_event("SOURIS GAUCHE", msg, *desktop.cursor, 0)
    panel.replay_mouse_action(panel.broadcast_actions.get_nowait())
    assert not any(not f & MOVE for _, f, _, _ in desktop.input)
    assert desktop.cursor == (420, 400)
    if interrupt == "foreground":
        assert desktop.foreground == 404
    assert not panel.broadcast_replay_active.is_set()


def test_pressed_button_is_released_if_replay_raises(team, monkeypatch):
    panel, desktop = team

    def fail_while_held(duration):
        if desktop.down:
            raise RuntimeError("interrupted")
        desktop.sleep(duration)

    monkeypatch.setattr(panel_app.time, "sleep", fail_while_held)
    for msg in (panel_app.WM_LBUTTONDOWN, panel_app.WM_LBUTTONUP):
        panel.mirror_mouse_event("SOURIS GAUCHE", msg, *desktop.cursor, 0)
    with pytest.raises(RuntimeError, match="interrupted"):
        panel.replay_mouse_action(panel.broadcast_actions.get_nowait())
    assert [f for _, f, _, _ in desktop.input if not f & MOVE] == [
        panel_app.MOUSEEVENTF_LEFTDOWN, panel_app.MOUSEEVENTF_LEFTUP
    ]
    assert desktop.foreground == SOURCE and not desktop.down
    assert not panel.broadcast_replay_active.is_set()


def test_release_on_window_decoration_does_not_click_client_edge(team, monkeypatch):
    panel, desktop = team
    # The non-client border still belongs to the source's top-level window.
    monkeypatch.setattr(panel_app, "window_owns_screen_point", lambda *_args: True)
    panel.mirror_mouse_event("SOURIS GAUCHE", panel_app.WM_LBUTTONDOWN, *desktop.cursor, 0)
    panel.mirror_mouse_event("SOURIS GAUCHE", panel_app.WM_LBUTTONUP, 320, -1, 0)
    assert panel.broadcast_actions.empty()
