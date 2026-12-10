from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import chat_vision as chat


COMMAND = "/travel 21,66"


def frame(state, scale=1):
    """Model the bordered Dofus chat, its status light and its separate channel tab."""
    image = np.full((400, 1100, 3), 88, np.uint8)
    left, top, right, bottom = 25, 371, 215, 396
    center_y = (top + bottom) // 2
    focused = state != "unfocused"
    border = (245,) * 3 if focused else (136,) * 3
    background = (27,) * 3 if focused else (64,) * 3
    cv2.rectangle(image, (left, top), (right, bottom), background, -1)
    cv2.rectangle(image, (left, top), (right, bottom), border, 1)
    cv2.circle(image, (right + 12, center_y), 4, (45, 70, 180), -1)
    if state in ("empty", "space"):
        x = left + (9 if state == "empty" else 13)
        cv2.line(image, (x, center_y - 6), (x, center_y + 7), (250,) * 3)
    elif state == "punctuation":
        image[center_y + 5, left + 9] = (125, 85, 100)
    elif state in ("draft", "command", "no_button"):
        text = COMMAND if state != "draft" else "my draft"
        cv2.putText(image, text, (left + 8, center_y + 5), cv2.FONT_HERSHEY_SIMPLEX,
                    0.43, (240,) * 3, 1, cv2.LINE_AA)
        if state != "no_button":
            x = right - 12
            cv2.line(image, (x - 3, center_y - 3), (x + 3, center_y + 3), (210,) * 3)
            cv2.line(image, (x - 3, center_y + 3), (x + 3, center_y - 3), (210,) * 3)
    if scale != 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    return image


@pytest.mark.parametrize("scale", [1, 0.85, 1.2])
def test_only_caret_at_start_proves_empty(scale):
    for state in ("empty", "unfocused", "blink", "space", "draft", "punctuation", "command"):
        image = frame(state, scale)
        detection = chat.detect_chat_bar(image)
        assert detection is not None, (state, scale)
        field = chat._travel_field(image, detection)
        assert field is not None, (state, scale)
        assert bool(field.caret_at_start()) == (state == "empty"), (state, scale)
        if state == "command":
            assert field.shows_entry(COMMAND)


def test_no_input_border_or_missing_clear_button():
    image = frame("empty")
    detection = chat.detect_chat_bar(image)
    image[370:398, 20:217] = 45
    assert chat._travel_field(image, detection) is None
    no_button = frame("no_button")
    assert not chat._travel_field(no_button, detection).shows_entry(COMMAND)


class Game:
    """In-memory client and input events, with no access to the actual desktop."""

    def __init__(self, monkeypatch):
        self.state = "unfocused"
        self.events = []
        self.time = 0.0
        self.last_input = 40
        self.foreground = 2
        self.owns = True
        self.current = True
        self.geometry = (0, 0, 1100, 400)
        self.held = False
        self.after = lambda event: None
        monkeypatch.setattr(chat, "get_window_process_path", lambda hwnd: Path("Dofus.exe"))
        monkeypatch.setattr(chat, "escape_pressed", lambda: False)
        monkeypatch.setattr(chat, "_travel_keys_down", lambda: self.held)
        monkeypatch.setattr(chat.user32, "GetForegroundWindow", lambda: self.foreground)
        monkeypatch.setattr(chat, "activate_window", self.activate)
        monkeypatch.setattr(chat, "get_client_geometry", lambda hwnd: self.geometry)
        monkeypatch.setattr(chat, "window_owns_screen_point", lambda *args: self.owns)
        monkeypatch.setattr(chat, "click_screen", self.click)
        monkeypatch.setattr(chat, "_last_input_time", lambda: self.last_input)
        monkeypatch.setattr(chat, "_send_stamped", self.keys)
        monkeypatch.setattr(chat, "send_inputs", self.enter)
        monkeypatch.setattr(chat, "mss", SimpleNamespace(MSS=lambda: self))
        monkeypatch.setattr(chat, "time", SimpleNamespace(
            sleep=self.advance, monotonic=lambda: self.time,
        ))

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        pass

    def grab(self, _monitor):
        return frame(self.state)

    def advance(self, seconds):
        self.time += seconds
        self.after("wait")

    def activate(self, hwnd):
        self.foreground = hwnd
        self.events.append("activate")

    def click(self, _x, _y):
        self.events.append("click")
        self.state = "empty"
        self.after("click")

    def keys(self, events):
        stamp = self.last_input = self.last_input + 1
        if events[0].ki.wVk == 0x23:
            action = "end"
        else:
            action = "".join(chr(event.ki.wScan) for event in events[::2])
            assert action == COMMAND
            self.state = "command"
        self.events.append(action)
        self.after(action)
        return stamp

    def enter(self, *events):
        assert [event.ki.wVk for event in events] == [chat.VK_RETURN] * 2
        self.events.append("submit")

    def run(self, command=COMMAND):
        return chat.execute_travel_if_chat_empty(7, command, is_current=lambda: self.current)


def test_travel_executes_after_copy_modifier_released(monkeypatch):
    game = Game(monkeypatch)
    game.held = True

    def release(event):
        if event == "wait":
            game.held = False

    game.after = release
    assert game.run()
    assert game.events == ["activate", "click", "end", COMMAND, "submit"]


def test_focused_chat_needs_no_click(monkeypatch):
    game = Game(monkeypatch)
    game.state = "empty"
    assert game.run()
    assert game.events == ["activate", "end", COMMAND, "submit"]


@pytest.mark.parametrize("final_state", ["empty", "draft", "unfocused"])
def test_delayed_focus_and_draft_reveal(monkeypatch, final_state):
    game = Game(monkeypatch)

    def redraw(event):
        if event == "click":
            game.state = "unfocused"
        if event == "wait" and game.events[-1] == "click" and game.time >= 0.18:
            game.state = final_state

    game.after = redraw
    assert game.run() == (final_state == "empty")
    if final_state != "empty":
        assert game.events == ["activate", "click"]


@pytest.mark.parametrize("state", ["draft", "space", "punctuation"])
def test_preserves_existing_draft_without_a_click(monkeypatch, state):
    game = Game(monkeypatch)
    game.state = state
    assert not game.run()
    assert game.events == ["activate"]


@pytest.mark.parametrize("stage", ["click", "end", COMMAND])
@pytest.mark.parametrize("change", ["foreground", "owns", "current", "geometry", "held"])
def test_interruptions_abort_at_every_stage(monkeypatch, stage, change):
    game = Game(monkeypatch)

    def interrupt(event):
        if event == stage:
            value = {"foreground": 42, "geometry": (3, 3, 1100, 400), "held": True}
            setattr(game, change, value.get(change, False))

    game.after = interrupt
    assert not game.run()
    assert game.events[-1] == stage


@pytest.mark.parametrize("stage", ["end", COMMAND])
def test_external_input_cancels_the_batch(monkeypatch, stage):
    game = Game(monkeypatch)

    def interfere(event):
        if event == stage:
            game.last_input += 20

    game.after = interfere
    assert not game.run()
    assert game.events[-1] == stage


def test_requires_caret_before_typing_and_visible_result_before_enter(monkeypatch):
    game = Game(monkeypatch)
    game.after = lambda event: setattr(game, "state", "blink") if event == "end" else None
    assert not game.run()
    assert game.events[-1] == "end"
    game.state = "empty"
    game.after = lambda event: setattr(game, "state", "no_button") if event == COMMAND else None
    assert not game.run()
    assert game.events[-1] == COMMAND


def test_invalid_command_and_stuck_modifier_never_activate(monkeypatch):
    game = Game(monkeypatch)
    assert not game.run("/invite Other")
    game.held = True
    assert not game.run()
    assert game.events == []
