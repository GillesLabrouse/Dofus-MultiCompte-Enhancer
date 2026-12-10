from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

import ankama_launcher
from launcher2_vision import Launcher2Button
from launcher_discovery import LauncherKind, LauncherWindow


WINDOW = LauncherWindow(81, "Ankama Launcher", LauncherKind.MODERN, Path("Ankama Launcher 2.exe"))
FRAME = np.zeros((400, 640, 3), dtype=np.uint8)
ORIGIN = (-600, 40)


@pytest.fixture
def click(monkeypatch):
    # Give both launchers the same window title. Only the executable identity
    # should select the detector, and no Windows input should reach the desktop.
    monkeypatch.setattr(ankama_launcher, "ensure_launcher_window", lambda path: WINDOW)
    monkeypatch.setattr(ankama_launcher, "capture_window", lambda *args, **kwargs: (FRAME, *ORIGIN))
    monkeypatch.setattr(ankama_launcher, "get_client_geometry", lambda hwnd: (*ORIGIN, 640, 400))
    monkeypatch.setattr(ankama_launcher, "is_launcher_window", lambda window: window == WINDOW)
    monkeypatch.setattr(ankama_launcher, "window_owns_screen_point", lambda *args: True)
    monkeypatch.setattr(
        ankama_launcher, "LegacyDetector", lambda path: pytest.fail("used the legacy detector")
    )

    def detect(_self, frame):
        height, width = frame.shape[:2]
        return Launcher2Button(width // 2, height // 2, 0.97, 0.96, 0.98, 1.0)

    monkeypatch.setattr(ankama_launcher.Launcher2Detector, "detect", detect)
    mouse = Mock()
    monkeypatch.setattr(ankama_launcher, "click_screen", mouse)
    return mouse


@pytest.mark.parametrize("dry_run", [True, False], ids=["dry-run", "click"])
def test_modern_launcher_dispatches_the_detected_button(monkeypatch, click, dry_run) -> None:
    hit_test = Mock(return_value=True)
    monkeypatch.setattr(ankama_launcher, "window_owns_screen_point", hit_test)
    result = ankama_launcher.launch_dofus(dry_run=dry_run)

    assert result.executable == WINDOW.executable
    assert isinstance(result.button, Launcher2Button)
    assert (result.button.click_x, result.button.click_y) == (320, 200)
    assert result.clicked is (not dry_run)
    hit_test.assert_called_with(WINDOW.hwnd, -280, 240)
    if dry_run:
        click.assert_not_called()
    else:
        click.assert_called_once_with(-280, 240)


@pytest.mark.parametrize(
    ("guard", "message"),
    [
        ("is_launcher_window", "window changed"),
        ("window_owns_screen_point", "covering"),
    ],
)
def test_modern_launcher_refuses_input_after_losing_its_target(monkeypatch, click, guard, message) -> None:
    monkeypatch.setattr(ankama_launcher, guard, lambda *args: False)
    with pytest.raises(RuntimeError, match=message):
        ankama_launcher.launch_dofus()
    click.assert_not_called()


def test_resized_client_requires_a_new_detection_before_clicking(monkeypatch, click) -> None:
    new_frame = np.zeros((500, 800, 3), dtype=np.uint8)
    new_origin = (-700, 20)
    captures = Mock(side_effect=[(FRAME, *ORIGIN), (new_frame, *new_origin), (new_frame, *new_origin)])
    monkeypatch.setattr(ankama_launcher, "capture_window", captures)
    monkeypatch.setattr(ankama_launcher, "get_client_geometry", lambda hwnd: (*new_origin, 800, 500))

    result = ankama_launcher.launch_dofus()

    assert captures.call_count == 3
    assert (result.button.click_x, result.button.click_y) == (400, 250)
    click.assert_called_once_with(-300, 270)


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 0.0

        def monotonic(self):
            return self.now

        def sleep(self, seconds):
            self.now += seconds

    timer = Clock()
    monkeypatch.setattr(ankama_launcher, "time", timer)
    return timer


def test_dry_run_requests_other_page_once_then_waits_for_play(monkeypatch, click, clock):
    navigate = Mock()
    restart = Mock(side_effect=AssertionError("A different game page is not a conflict"))
    button = Launcher2Button(320, 200, 0.97, 0.96, 0.98, 1.0)

    def detect(_detector, _frame):
        # Leave several unsuccessful polls after the page request, as during loading.
        return button if navigate.called and clock.now >= 12 else None

    monkeypatch.setattr(ankama_launcher, "show_dofus_page", navigate)
    monkeypatch.setattr(ankama_launcher, "restart_after_instance_conflict", restart)
    monkeypatch.setattr(ankama_launcher.Launcher2Detector, "detect", detect)
    monkeypatch.setattr(ankama_launcher.Launcher2Detector, "has_instance_conflict",
                        lambda _self, _frame: False)

    result = ankama_launcher.launch_dofus(dry_run=True, poll_interval=2, wait_timeout=20)

    navigate.assert_called_once_with(WINDOW)
    restart.assert_not_called()
    assert result.button == button
    assert not result.clicked
    click.assert_not_called()


@pytest.mark.parametrize("conflict_persists", [False, True], ids=["recovers", "still-blocked"])
def test_dry_run_restarts_a_confirmed_conflict_at_most_once(
    monkeypatch, click, clock, conflict_persists
):
    reopened = LauncherWindow(102, WINDOW.title, WINDOW.kind, WINDOW.executable)
    loading = np.zeros_like(FRAME)
    restart = Mock(return_value=reopened)
    navigate = Mock()
    captures = Mock(side_effect=lambda hwnd, **kwargs: (
        FRAME if hwnd == WINDOW.hwnd else loading, *ORIGIN,
    ))
    button = Launcher2Button(320, 200, 0.97, 0.96, 0.98, 1.0)

    def detect(_detector, frame):
        if frame is loading and not conflict_persists and clock.now >= 8:
            return button
        return None

    def has_conflict(_detector, frame):
        return frame is FRAME or conflict_persists

    monkeypatch.setattr(ankama_launcher, "capture_window", captures)
    monkeypatch.setattr(ankama_launcher.Launcher2Detector, "detect", detect)
    monkeypatch.setattr(ankama_launcher.Launcher2Detector, "has_instance_conflict", has_conflict)
    monkeypatch.setattr(ankama_launcher, "restart_after_instance_conflict", restart)
    monkeypatch.setattr(ankama_launcher, "show_dofus_page", navigate)
    monkeypatch.setattr(ankama_launcher, "is_launcher_window", lambda w: w == reopened)

    if conflict_persists:
        with pytest.raises(RuntimeError, match="still reports another launcher"):
            ankama_launcher.launch_dofus(dry_run=True, poll_interval=2, wait_timeout=20)
    else:
        result = ankama_launcher.launch_dofus(dry_run=True, poll_interval=2, wait_timeout=20)
        assert result.button == button
        assert not result.clicked

    handles = [capture.args[0] for capture in captures.call_args_list]
    assert handles[0] == WINDOW.hwnd
    assert set(handles[1:]) == {reopened.hwnd}
    restart.assert_called_once_with(WINDOW)
    navigate.assert_not_called()
    click.assert_not_called()
