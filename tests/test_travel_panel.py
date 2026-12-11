from __future__ import annotations

import ctypes
import queue
import threading
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import chat_vision
import dofus_panel
import travel_clipboard
from test_travel_chat import COMMAND, Game


@pytest.fixture
def panel(monkeypatch):
    panel = object.__new__(dofus_panel.DofusPanel)
    panel.config_data = {"leader": "Silvcra"}
    panel.workflow = panel.pending_activation_handle = panel.capture_input_handler = None
    panel.closing = False
    panel.hotkey_events = queue.Queue()
    panel.broadcast_actions = queue.Queue()
    panel.game_input_lock = threading.Lock()
    panel.travel_clipboard = Mock(sequence=23)
    panel.travel_clipboard.poll.side_effect = ["/travel 21,66", None]
    panel.travel_clipboard.is_current.side_effect = lambda sequence: sequence == 23
    panel.set_status = Mock()
    panel.t = lambda key: key
    windows = [(10, "Silv - Dofus"), (11, "SILVCRA - Dofus")]
    monkeypatch.setattr(dofus_panel, "list_windows_by_executable", Mock(return_value=windows))
    monkeypatch.setattr(dofus_panel, "execute_travel_if_chat_empty", Mock(return_value=True))
    return panel


def test_travel_setting_upgrades_saves_and_reopens_with_balanced_clicks(monkeypatch, tmp_path):
    path = tmp_path / "panel_config.json"
    monkeypatch.setattr(dofus_panel, "CONFIG_PATH", path)
    dofus_panel.save_json(path, {"click_speed": "balanced"})
    panel = object.__new__(dofus_panel.DofusPanel)
    panel.travel_clipboard = Mock()
    master = tk.Tcl()
    panel.config_data = dofus_panel.load_panel_config(path)
    fields = dofus_panel.SettingsVariables.from_panel(master, panel)
    assert fields.travel_enabled.get() is True
    for enabled in (False, True):
        fields.travel_enabled.set(enabled)
        assert panel.config_data["travel_enabled"] is not enabled
        panel.save_settings(fields)
        panel.config_data = dofus_panel.load_panel_config(path)
        fields = dofus_panel.SettingsVariables.from_panel(master, panel)
        assert panel.config_data["travel_enabled"] is enabled
        assert fields.travel_enabled.get() is enabled
        assert panel.config_data["click_speed"] == "balanced"


def test_invalid_travel_setting_keeps_automatic_travel_off(tmp_path):
    path = tmp_path / "panel_config.json"
    dofus_panel.save_json(path, {"travel_enabled": "false"})
    assert dofus_panel.load_panel_config(path)["travel_enabled"] is False


def test_travel_targets_the_unique_online_leader_once_even_with_replication(panel):
    panel.broadcast_enabled = True
    panel.players = [dofus_panel.Player("Silvcra", 10)]
    panel.active_handle = 10
    dispatch = dofus_panel.execute_travel_if_chat_empty

    def simulate_dispatch(handle, command, *, is_current):
        assert (handle, command) == (11, "/travel 21,66")
        assert panel.game_input_lock.locked() and is_current()
        return True

    dispatch.side_effect = simulate_dispatch
    panel.poll_clipboard_travel()
    panel.poll_clipboard_travel()
    dispatch.assert_called_once()
    queries = dofus_panel.list_windows_by_executable.call_args_list
    assert all(call.args == ("Dofus.exe",) for call in queries)
    assert panel.broadcast_actions.empty() and not panel.game_input_lock.locked()
    panel.set_status.assert_not_called()


@pytest.mark.parametrize("leader, titles", [
    ("", ["Silvcra - Dofus"]),
    ("Silv", ["Silvcra - Dofus"]),
    ("Silvcra", ["Silvcra - Dofus", "Silvcra - Other server"]),
    ("Dofus", ["Dofus"]),
])
def test_travel_never_guesses_a_leader(panel, leader, titles):
    panel.config_data["leader"] = leader
    dofus_panel.list_windows_by_executable.return_value = list(enumerate(titles, 10))
    panel.poll_clipboard_travel()
    dofus_panel.execute_travel_if_chat_empty.assert_not_called()
    panel.set_status.assert_called_once_with("travel_not_sent", dofus_panel.GOLD)


@pytest.mark.parametrize("busy", [
    "workflow", "closing", "pending_activation_handle", "capture_input_handler",
])
def test_busy_panel_discards_clipboard_without_reading_or_sending(panel, busy):
    setattr(panel, busy, True)
    panel.poll_clipboard_travel()
    panel.travel_clipboard.discard_current.assert_called_once()
    panel.travel_clipboard.poll.assert_not_called()
    dofus_panel.execute_travel_if_chat_empty.assert_not_called()
    panel.set_status.assert_not_called()


def test_dequeued_broadcast_stays_busy_until_replay_finishes(panel):
    panel.broadcast_actions.put(object())
    panel.broadcast_actions.get_nowait()
    panel.poll_clipboard_travel()
    panel.travel_clipboard.discard_current.assert_called_once()
    panel.travel_clipboard.poll.assert_not_called()
    panel.broadcast_actions.task_done()
    panel.poll_clipboard_travel()
    dofus_panel.execute_travel_if_chat_empty.assert_called_once()


def test_copy_during_last_workflow_poll_does_not_run_on_the_next_tick(panel, monkeypatch, tmp_path):
    panel.workflow = object()
    panel.workflow_cancel_requested = False
    panel.active_handle = 10
    panel.broadcast_replay_active = threading.Event()
    panel.next_window_resolve = float("inf")
    panel.output_queue = queue.Queue()
    panel.output_queue.put(dofus_panel.workflow_done_marker(0))
    panel.build = Mock()
    panel.root = Mock()
    monkeypatch.setattr(dofus_panel, "PLAYERS_PATH", tmp_path / "players.json")
    monkeypatch.setattr(dofus_panel.user32, "GetForegroundWindow", lambda: 10)
    copies = []
    panel.poll_updates = Mock(side_effect=lambda: copies.append("/travel 21,66"))
    panel.travel_clipboard.discard_current.side_effect = copies.clear
    panel.travel_clipboard.poll.side_effect = lambda: copies.pop() if copies else None

    panel.poll()
    assert panel.workflow is None
    panel.poll_updates.side_effect = None
    panel.poll()
    dofus_panel.execute_travel_if_chat_empty.assert_not_called()
    panel.travel_clipboard.poll.assert_called_once()


@pytest.mark.parametrize("interruption", ["clipboard", "character", "physical_input", "replay", "disabled"])
def test_guard_cancels_travel_if_it_stops_being_current(panel, interruption):
    guard_results = []

    def simulate_dispatch(handle, command, *, is_current):
        guard_results.append(is_current())
        if interruption == "clipboard":
            panel.travel_clipboard.is_current.side_effect = lambda sequence: False
        elif interruption == "character":
            dofus_panel.list_windows_by_executable.return_value = [(handle, "Silv - Dofus")]
        elif interruption == "physical_input":
            panel.hotkey_events.put(("input", ("A", 0)))
        elif interruption == "disabled":
            panel.config_data["travel_enabled"] = False
        else:
            panel.broadcast_actions.put(object())
        guard_results.append(is_current())
        return False

    dispatch = dofus_panel.execute_travel_if_chat_empty
    dispatch.side_effect = simulate_dispatch
    panel.poll_clipboard_travel()
    dispatch.assert_called_once()
    assert guard_results == [True, False]
    panel.set_status.assert_called_once_with("travel_not_sent", dofus_panel.GOLD)


@pytest.fixture
def native_clipboard(monkeypatch):
    clipboard = SimpleNamespace(sequence=30, open=Mock(return_value=True))
    buffer = ctypes.create_unicode_buffer(" /TRAVEL 21 , +066 ")
    monkeypatch.setattr(travel_clipboard, "user32", SimpleNamespace(
        GetClipboardSequenceNumber=lambda: clipboard.sequence,
        OpenClipboard=clipboard.open,
        CloseClipboard=lambda: True,
        IsClipboardFormatAvailable=lambda fmt: fmt == travel_clipboard.CF_UNICODETEXT,
        GetClipboardData=lambda _fmt: 100,
    ))
    monkeypatch.setattr(travel_clipboard, "kernel32", SimpleNamespace(
        CreateMutexW=lambda *args: 1,
        WaitForSingleObject=lambda *args: travel_clipboard.WAIT_OBJECT_0,
        ReleaseMutex=lambda _handle: True,
        CloseHandle=lambda _handle: True,
        GlobalSize=lambda _handle: ctypes.sizeof(buffer),
        GlobalLock=lambda _handle: ctypes.addressof(buffer),
        GlobalUnlock=lambda _handle: True,
    ))
    return clipboard


def test_reenabling_skips_pending_and_disabled_copies(panel, monkeypatch, tmp_path, native_clipboard):
    monkeypatch.setattr(dofus_panel, "CONFIG_PATH", tmp_path / "panel_config.json")
    panel.travel_clipboard = travel_clipboard.TravelClipboard()
    fields = Mock()
    native_clipboard.sequence += 1
    native_clipboard.open.return_value = False
    panel.poll_clipboard_travel()
    native_clipboard.open.assert_called_once()

    fields.config_updates.return_value = {"travel_enabled": False}
    panel.save_settings(fields)
    native_clipboard.open.reset_mock()
    native_clipboard.open.return_value = True
    panel.poll_clipboard_travel()
    native_clipboard.sequence += 1
    panel.poll_clipboard_travel()
    # This copy lands between the last disabled poll and saving the new setting.
    native_clipboard.sequence += 1
    fields.config_updates.return_value = {"travel_enabled": True}
    panel.save_settings(fields)
    panel.poll_clipboard_travel()
    native_clipboard.open.assert_not_called()
    dofus_panel.execute_travel_if_chat_empty.assert_not_called()
    dofus_panel.list_windows_by_executable.assert_not_called()

    native_clipboard.sequence += 1
    fields.config_updates.return_value = {"travel_enabled": True, "click_speed": "balanced"}
    panel.save_settings(fields)
    panel.poll_clipboard_travel()
    panel.poll_clipboard_travel()
    native_clipboard.open.assert_called_once()
    dofus_panel.execute_travel_if_chat_empty.assert_called_once()
    assert dofus_panel.execute_travel_if_chat_empty.call_args.args == (11, COMMAND)
    panel.travel_clipboard.close()


def test_clipboard_to_leader_chat_with_two_copies_and_an_existing_draft(panel, monkeypatch, native_clipboard):
    """Run the full panel path with in-memory Win32 clipboard and game surfaces."""
    game = Game(monkeypatch)
    panel.travel_clipboard = travel_clipboard.TravelClipboard()
    monkeypatch.setattr(
        dofus_panel, "execute_travel_if_chat_empty", chat_vision.execute_travel_if_chat_empty,
    )
    submitted = []

    def submit(*events):
        submitted.append((game.foreground, game.events[-1]))
        game.enter(*events)
        game.state = "unfocused"

    monkeypatch.setattr(chat_vision, "send_inputs", submit)
    panel.poll_clipboard_travel()
    assert game.events == []
    for _ in range(2):
        native_clipboard.sequence += 1
        panel.poll_clipboard_travel()
        panel.poll_clipboard_travel()
    assert submitted == [(11, COMMAND), (11, COMMAND)]
    assert game.events.count("submit") == 2
    panel.set_status.assert_not_called()

    game.state = "draft"
    previous_events = len(game.events)
    native_clipboard.sequence += 1
    panel.poll_clipboard_travel()
    assert game.events[previous_events:] == []
    assert game.state == "draft"
    panel.set_status.assert_called_once_with("travel_not_sent", dofus_panel.GOLD)
    panel.travel_clipboard.close()


@pytest.mark.parametrize("draft_or_failure", [False, OSError("capture failed")])
def test_failed_dispatch_is_consumed_and_next_copy_can_run(panel, draft_or_failure):
    dispatch = dofus_panel.execute_travel_if_chat_empty
    dispatch.side_effect = [draft_or_failure, True]
    panel.travel_clipboard.poll.side_effect = ["/travel 21,66", None, "/travel 21,66"]
    panel.poll_clipboard_travel()
    panel.poll_clipboard_travel()
    assert dispatch.call_count == 1
    assert not panel.game_input_lock.locked()
    panel.poll_clipboard_travel()
    assert dispatch.call_count == 2
    panel.set_status.assert_called_once_with("travel_not_sent", dofus_panel.GOLD)
