from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from launcher2_vision import Launcher2Detector


ASSETS = Path(__file__).resolve().parents[1] / "app" / "assets"


def _label(name: str) -> np.ndarray:
    return cv2.imread(str(ASSETS / f"ankama2-{name}.png"), cv2.IMREAD_GRAYSCALE)


def _controls() -> np.ndarray:
    """Build a game card with generic labels and an empty account selector."""
    card = np.full((154, 630, 3), 30, dtype=np.uint8)
    button = card[:93, :306]
    button[:] = (157, 250, 198)
    play = _label("play")
    # Apply the reference lettering to the synthetic button background.
    ink = play / np.maximum(1, play.max(axis=1, keepdims=True))
    button[30:64, 107:198] = np.round(ink[:, :, None] * button[30:64, 107:198])
    game = _label("dofus")
    card[112:139, 11:99] = game[:, :, None]
    arrow = _label("account-arrow")
    card[37:57, 589:617] = arrow[:, :, None]
    return card


@pytest.mark.parametrize(("scale", "x", "y"), [(1.0, 20, 75), (0.65, 570, 32), (1.50, 80, 320)])
def test_finds_ready_button_at_different_positions_and_scales(scale, x, y):
    controls = cv2.resize(_controls(), None, fx=scale, fy=scale)
    height, width = controls.shape[:2]
    window = np.zeros((y + height + 10, x + width + 10, 3), dtype=np.uint8)
    window[y : y + height, x : x + width] = controls
    button = Launcher2Detector(ASSETS).detect(window)
    assert button is not None
    assert abs(button.click_x - (x + 152 * scale)) <= 2
    assert abs(button.click_y - (y + 47 * scale)) <= 2


@pytest.mark.parametrize("missing", ["ready_color", "action", "version", "account", "layout"])
def test_requires_ready_action_and_both_neighboring_controls(missing):
    image = _controls()
    if missing == "ready_color":
        image = cv2.cvtColor(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    elif missing == "action":
        image[30:64, 107:198] = image[30, 0]
    elif missing == "version":
        image[112:139, 69:99] = 30  # Keep the word Dofus but remove the version.
    elif missing == "account":
        image[37:57, 589:617] = 30
    else:
        image[112:139, 370:458] = image[112:139, 11:99]
        image[112:139, 11:99] = 30
    assert Launcher2Detector(ASSETS).detect(image) is None


def test_rejects_multiple_complete_candidates():
    gap = np.zeros((90, 630, 3), dtype=np.uint8)
    image = np.vstack((_controls(), gap, _controls()))
    assert Launcher2Detector(ASSETS).detect(image) is None


@pytest.mark.parametrize(("title", "confidence", "expected"), [
    ("UN LAUNCHER ANKAMA EST DÉJÀ OUVERT", 0.97, True),
    ("An Ankama Launcher is already open!", 0.98, True),
    ("AN ANKAMA LAUNCHER UPDATE IS ALREADY RUNNING", 0.98, False),
    ("ANKAMA LAUNCHER IS ALREADY RUNNING", 0.72, False),
])
def test_recognizes_only_the_instance_conflict_warning(title, confidence, expected):
    image = np.full((210, 900, 3), 23, dtype=np.uint8)
    icon = cv2.imread(str(ASSETS / "ankama2-warning.png"))
    height, width = icon.shape[:2]
    image[18 : 18 + height, 400 : 400 + width] = icon
    detector = Launcher2Detector(ASSETS)
    detector.ocr = lambda _heading: SimpleNamespace(txts=(title,), scores=(confidence,))
    assert detector.has_instance_conflict(image) is expected


def test_does_not_run_conflict_ocr_on_the_game_page():
    detector = Launcher2Detector(ASSETS)
    assert not detector.has_instance_conflict(_controls())
    assert detector.ocr is None
