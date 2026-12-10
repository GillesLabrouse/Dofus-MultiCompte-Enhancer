from __future__ import annotations

import json
import sys

import pytest

import dofus_character_login


def test_late_invitation_is_accepted_without_duplicate_command(monkeypatch) -> None:
    leader = dofus_character_login.PlayerWindow("Leader", 0.99, 101, "one", True)
    target = dofus_character_login.PlayerWindow("Late", 0.99, 202, "two", True)
    commands: list[str] = []
    accept_attempts = 0

    monkeypatch.setattr(
        dofus_character_login,
        "execute_chat_commands_on_window",
        lambda _handle, batch, **_kwargs: commands.extend(batch),
    )
    monkeypatch.setattr(
        dofus_character_login,
        "group_roster_is_complete",
        lambda *_args: accept_attempts == 2,
    )

    def accept(_player, **_kwargs):
        nonlocal accept_attempts
        accept_attempts += 1
        if accept_attempts == 1:
            raise TimeoutError("invitation arrived just after the first probe")
        return dofus_character_login.InvitationButton(10, 10, 0.95)

    monkeypatch.setattr(dofus_character_login, "accept_group_invitation", accept)
    monkeypatch.setattr(dofus_character_login.time, "sleep", lambda _seconds: None)

    invitations, _send_seconds, _accept_seconds = (
        dofus_character_login.invite_group_members(
            leader,
            [target],
            ocr=object(),
            chat_timeout=5.0,
            invitation_timeout=10.0,
        )
    )

    assert commands == ["/invite Late"]
    assert accept_attempts == 2
    assert invitations[0]["accepted"] is True
    assert invitations[0]["attempts"] == 1


def test_only_missing_character_is_reinvited(monkeypatch, tmp_path) -> None:
    accept_attempts: dict[str, int] = {}
    activations: list[int] = []
    invitation_actions: list[tuple[str, str]] = []
    sleeps: list[float] = []
    windows = [(101, "Leader - Cra"), (202, "Ready - Feca"), (303, "Late - Cra")]
    monkeypatch.setattr(
        dofus_character_login,
        "wait_for_dofus_windows",
        lambda **_kwargs: [(handle, "Dofus") for handle, _ in windows],
    )
    monkeypatch.setattr(dofus_character_login, "list_dofus_windows", lambda: windows)

    def unexpected_selection(*_args, **_kwargs):
        pytest.fail("the workflow attempted character selection")

    monkeypatch.setattr(dofus_character_login, "capture_window", unexpected_selection)
    monkeypatch.setattr(dofus_character_login, "click_screen", unexpected_selection)

    def send(_handle, batch, **_kwargs):
        invitation_actions.extend(("send", command) for command in batch)

    monkeypatch.setattr(dofus_character_login, "execute_chat_commands_on_window", send)

    def accept(player, **_kwargs):
        invitation_actions.append(("accept", player.pseudo))
        attempt = accept_attempts.get(player.pseudo, 0) + 1
        accept_attempts[player.pseudo] = attempt
        if player.pseudo == "Late" and attempt <= 2:
            raise TimeoutError("invitation was not received")
        return dofus_character_login.InvitationButton(10, 10, 0.95)

    monkeypatch.setattr(dofus_character_login, "accept_group_invitation", accept)
    monkeypatch.setattr(dofus_character_login, "activate_window", activations.append)
    monkeypatch.setattr(
        dofus_character_login,
        "group_roster_is_complete",
        lambda *_args: accept_attempts.get("Late") == 3,
    )
    monkeypatch.setattr(dofus_character_login.time, "sleep", sleeps.append)

    output = tmp_path / "players.json"
    dofus_character_login.login_characters(
        output_path=output,
        leader="Leader",
        invitation_timeout=10.0,
    )

    assert invitation_actions == [
        ("send", "/invite Ready"),
        ("send", "/invite Late"),
        ("accept", "Ready"),
        ("accept", "Late"),
        ("accept", "Late"),
        ("send", "/invite Late"),
        ("accept", "Late"),
    ]
    assert sleeps == [0.5, 0.75]  # Wait for the titles, then retry the missing invitation.
    assert accept_attempts == {"Ready": 1, "Late": 3}
    assert activations[-1] == 101
    payload = json.loads(output.read_text(encoding="utf-8"))
    invitations = {item["target"]: item for item in payload["invitations"]}
    assert invitations["Ready"]["attempts"] == 1
    assert invitations["Late"]["attempts"] == 2
    assert all(item["accepted"] for item in invitations.values())


def test_missing_configured_leader_falls_back_to_first_player() -> None:
    players = [
        dofus_character_login.PlayerWindow("First", 0.99, 101, "one", True),
        dofus_character_login.PlayerWindow("Second", 0.99, 202, "two", True),
    ]

    leader, resolved_name = dofus_character_login.resolve_group_leader(
        players,
        "Unknown",
    )

    assert leader is players[0]
    assert resolved_name == "First"


def test_clicked_invitation_is_not_a_confirmed_group(monkeypatch) -> None:
    leader = dofus_character_login.PlayerWindow("Leader", 1.0, 101, "Leader", False)
    target = dofus_character_login.PlayerWindow("Target", 1.0, 202, "Target", False)
    clicks = []
    now = 0.0

    def advance(delay):
        nonlocal now
        now += delay

    def accept(player, **kwargs):
        clicks.append(player.pseudo)
        return dofus_character_login.InvitationButton(7, 9, 0.92)

    monkeypatch.setattr(dofus_character_login.time, "monotonic", lambda: now)
    monkeypatch.setattr(dofus_character_login.time, "sleep", advance)
    monkeypatch.setattr(dofus_character_login, "execute_chat_commands_on_window", lambda *args, **kw: None)
    monkeypatch.setattr(dofus_character_login, "accept_group_invitation", accept)
    # The leader has a full bar while the recipient is still waiting.
    monkeypatch.setattr(dofus_character_login, "group_roster_is_complete", lambda player, count: player == leader)
    with pytest.raises(TimeoutError, match="verified on every character"):
        dofus_character_login.invite_group_members(leader, [target], chat_timeout=3, invitation_timeout=3)
    assert clicks == ["Target"]


def test_accept_saved_invitations_checks_live_membership_in_a_partially_joined_party(
    monkeypatch, tmp_path,
) -> None:
    names = ("Leader", "Joined", "Pending")
    path = tmp_path / "players.json"
    path.write_text(json.dumps({
        "players": [{"pseudo": name, "window_handle": index} for index, name in enumerate(names)],
        "leader": "Leader",
        "invitations": [{"target": name, "accepted": True} for name in names[1:]],
    }), encoding="utf-8")
    monkeypatch.setattr(dofus_character_login, "list_dofus_windows", lambda: [
        (100 + i, name + " - Game") for i, name in enumerate(names)
    ])
    clicks = []
    readers = []
    focused = []
    checked = []

    def verified(player, count):
        assert count == len(names)
        checked.append(player.pseudo)
        return bool(clicks)

    def accept(player, *, inviter, ocr, **kwargs):
        assert inviter == "Leader"
        readers.append(ocr)
        if player.pseudo == "Joined":
            raise TimeoutError("No outstanding request")
        clicks.append(player.window_handle)
        return dofus_character_login.InvitationButton(50, 25, 0.92)

    monkeypatch.setattr(dofus_character_login, "group_roster_is_complete", verified)
    monkeypatch.setattr(dofus_character_login, "activate_window", focused.append)
    monkeypatch.setattr(dofus_character_login, "accept_group_invitation", accept)
    monkeypatch.setattr(dofus_character_login, "execute_chat_commands_on_window",
                        lambda *args, **kw: pytest.fail("unexpected invitation"))
    assert dofus_character_login.accept_saved_invitations(path, 5) == 0
    result = json.loads(path.read_text(encoding="utf-8"))
    assert clicks == [102]
    assert checked[-3:] == list(names)
    assert readers[0] is readers[1]
    assert focused[-1] == 100
    assert [entry["status"] for entry in result["invitations"]] == ["already_grouped", "confirmed"]


def test_invitation_timeouts_keep_fast_probes_and_safe_final_wait() -> None:
    assert dofus_character_login.invitation_attempt_timeouts(60.0) == (3.0, 7.0)
    assert dofus_character_login.invitation_attempt_timeouts(2.0) == (3.0, 3.0)


@pytest.mark.parametrize(
    ("counts", "expected_complete"),
    [([2], False), ([3, 2], False), ([3, 3], True)],
)
def test_roster_rechecks_only_a_full_first_frame(monkeypatch, counts, expected_complete) -> None:
    frames = iter(counts)

    def capture(hwnd, *, settle_delay, include_overlays):
        assert hwnd == 101
        assert include_overlays is False
        return next(frames), 0, 0

    monkeypatch.setattr(dofus_character_login, "capture_window", capture)
    monkeypatch.setattr(dofus_character_login, "detect_group_member_count", lambda count: count)
    monkeypatch.setattr(dofus_character_login.time, "sleep", lambda _seconds: None)
    leader = dofus_character_login.PlayerWindow("Leader", 1.0, 101, "Leader - Cra", False)
    assert dofus_character_login.group_roster_is_complete(leader, 3) is expected_complete
    assert list(frames) == []


def test_complete_existing_group_skips_all_invitation_commands(monkeypatch) -> None:
    leader = dofus_character_login.PlayerWindow("Leader", 0.99, 101, "one", True)
    targets = [
        dofus_character_login.PlayerWindow("Two", 0.99, 202, "two", True),
        dofus_character_login.PlayerWindow("Three", 0.99, 303, "three", True),
    ]
    commands: list[str] = []
    monkeypatch.setattr(
        dofus_character_login,
        "group_roster_is_complete",
        lambda _leader, expected_count: expected_count == 3,
    )
    monkeypatch.setattr(
        dofus_character_login,
        "execute_chat_commands_on_window",
        lambda _handle, batch, **_kwargs: commands.extend(batch),
    )

    invitations, _send_seconds, _accept_seconds = (
        dofus_character_login.invite_group_members(
            leader,
            targets,
            ocr=object(),
            chat_timeout=5.0,
            invitation_timeout=10.0,
        )
    )

    assert commands == []
    assert all(item["accepted"] for item in invitations)
    assert all(item["status"] == "already_grouped" for item in invitations)
    assert all(item["attempts"] == 0 for item in invitations)


def test_verified_generic_window_proceeds_directly_to_invitation(monkeypatch, tmp_path) -> None:
    output = tmp_path / "players.json"
    output.write_text(json.dumps({"players": [{"pseudo": "Leader"}, {"pseudo": "Second"}]}))
    windows = [(101, "Leader - Cra"), (202, "Dofus 3.6 - Release")]
    monkeypatch.setattr(dofus_character_login, "wait_for_dofus_windows", lambda **kwargs: windows)
    monkeypatch.setattr(dofus_character_login, "window_has_loaded_game_interface", lambda h: h == 202)
    checked = []
    monkeypatch.setattr(dofus_character_login, "group_roster_is_complete", lambda *_args: bool(checked))
    monkeypatch.setattr("rapidocr.RapidOCR", lambda: pytest.fail("unexpected OCR initialization"))
    commands = []
    monkeypatch.setattr(
        dofus_character_login, "execute_chat_commands_on_window",
        lambda handle, batch, **kwargs: commands.extend(batch),
    )
    monkeypatch.setattr(
        dofus_character_login, "accept_group_invitation",
        lambda *_args, **kwargs: checked.append(kwargs["inviter"]) or dofus_character_login.InvitationButton(10, 10, 0.95),
    )
    monkeypatch.setattr(dofus_character_login, "activate_window", lambda _handle: None)
    monkeypatch.setattr(dofus_character_login.time, "sleep", lambda _: pytest.fail("unexpected wait"))
    dofus_character_login.login_characters(output_path=output)
    assert commands == ["/invite Second"]
    assert checked == ["Leader"]


def test_connected_players_require_a_complete_title_match() -> None:
    previous = {
        "players": [
            {"pseudo": "Leader", "ocr_confidence": 0.98},
            {"pseudo": "Second", "ocr_confidence": 0.97},
        ]
    }

    restored = dofus_character_login.restore_connected_players(
        previous,
        [(501, "Leader - Cra"), (502, "Second - Feca")],
    )

    assert restored is not None
    assert [(player.pseudo, player.window_handle) for player in restored] == [
        ("Leader", 501),
        ("Second", 502),
    ]
    assert dofus_character_login.restore_connected_players(
        previous,
        [(501, "Leader - Cra"), (502, "Dofus")],
    ) is None

    checked: list[int] = []
    restored_generic = dofus_character_login.restore_connected_players(
        previous,
        [(501, "Leader - Cra"), (502, "Dofus 3.6 - Release")],
        verify_in_game=lambda handle: checked.append(handle) or True,
    )
    assert restored_generic is not None
    assert [(player.pseudo, player.window_handle) for player in restored_generic] == [
        ("Leader", 501),
        ("Second", 502),
    ]
    assert checked == [502]


def test_already_connected_characters_skip_every_play_step(monkeypatch, tmp_path) -> None:
    output = tmp_path / "players.json"
    output.write_text(
        json.dumps(
            {
                "account_count": 2,
                "leader": "Leader",
                "players": [
                    {"pseudo": "Leader", "ocr_confidence": 0.98},
                    {"pseudo": "Second", "ocr_confidence": 0.97},
                ],
            }
        ),
        encoding="utf-8",
    )
    invitation_calls: list[tuple[list[str], str, float]] = []
    monkeypatch.setattr(
        dofus_character_login,
        "list_dofus_windows",
        lambda: [(501, "Leader - Cra"), (502, "Second - Feca")],
    )
    monkeypatch.setattr(
        dofus_character_login,
        "launch_dofus",
        lambda **_kwargs: pytest.fail("connected characters must bypass both launchers"),
    )
    monkeypatch.setattr(
        dofus_character_login.cv2,
        "imread",
        lambda *_args, **_kwargs: pytest.fail("selection template must not be loaded"),
    )

    def invite(players, *, configured_leader, post_login_delay, **_kwargs):
        invitation_calls.append(
            ([player.pseudo for player in players], configured_leader, post_login_delay)
        )
        return "Leader", [{"target": "Second", "accepted": True}], {"invite": 0.1}

    monkeypatch.setattr(
        dofus_character_login,
        "run_group_invitation_phase",
        invite,
    )

    players = dofus_character_login.login_characters(
        output_path=output,
        leader="Leader",
    )

    assert [(player.pseudo, player.window_handle) for player in players] == [
        ("Leader", 501),
        ("Second", 502),
    ]
    assert invitation_calls == [(["Leader", "Second"], "Leader", 0.0)]
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["timings"]["already_connected"] is True
    assert payload["timings"]["startup_buttons_clicked"] == 0
    assert payload["players"][0]["window_handle"] == 501


@pytest.mark.parametrize("saved_names", [["Former", "Leader"], ["Leader"]])
def test_changed_roster_uses_current_window_titles(monkeypatch, tmp_path, saved_names) -> None:
    output = tmp_path / "players.json"
    previous = {"players": [{"pseudo": name} for name in saved_names]}
    output.write_text(json.dumps(previous), encoding="utf-8")
    windows = [(101, "Leader - Cra"), (202, "Current - Feca")]
    monkeypatch.setattr(dofus_character_login, "wait_for_dofus_windows", lambda **kwargs: windows)
    players = dofus_character_login.login_characters(output_path=output, dry_run=True)
    assert [(p.pseudo, p.window_handle, p.clicked_play) for p in players] == [
        ("Leader", 101, False), ("Current", 202, False)
    ]
    assert json.loads(output.read_text(encoding="utf-8")) == previous


@pytest.mark.parametrize("open_windows", [[], [(101, "Leader - Cra")]])
def test_workflow_dry_run_checks_launcher_without_starting_clients(monkeypatch, tmp_path, open_windows) -> None:
    output = tmp_path / "players.json"
    saved_roster = '{"account_count": 2, "leader": "Leader"}'
    output.write_text(saved_roster, encoding="utf-8")
    checks = []
    monkeypatch.setattr(dofus_character_login, "list_dofus_windows", lambda: open_windows)
    monkeypatch.setattr(
        dofus_character_login, "launch_dofus",
        lambda *, dry_run, **kwargs: checks.append(dry_run),
    )
    monkeypatch.setattr(
        dofus_character_login.time, "sleep", lambda _: pytest.fail("dry run waited for new clients")
    )
    assert dofus_character_login.login_characters(output_path=output, dry_run=True) == []
    assert checks == [True]
    assert output.read_text(encoding="utf-8") == saved_roster


def test_workflow_dry_run_excludes_accepting_live_invitations(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["dofus_character_login.py", "--dry-run", "--accept-pending"])
    with pytest.raises(SystemExit) as error:
        dofus_character_login.parse_arguments()
    assert error.value.code == 2


@pytest.mark.parametrize(
    "refreshed_windows",
    [
        pytest.param([(101, "Leader - Cra"), (202, "LEADER - Feca")], id="duplicate-name"),
        pytest.param([(101, "Leader - Cra")], id="missing-window"),
    ],
)
def test_unresolved_roster_never_sends_partial_invitations(
    monkeypatch, tmp_path, refreshed_windows
) -> None:
    output = tmp_path / "players.json"
    previous = {"players": [{"pseudo": "Former"}]}
    output.write_text(json.dumps(previous), encoding="utf-8")
    monkeypatch.setattr(
        dofus_character_login, "wait_for_dofus_windows",
        lambda **kwargs: [(101, "Leader - Cra"), (202, "Dofus")],
    )
    monkeypatch.setattr(dofus_character_login, "list_dofus_windows", lambda: refreshed_windows)
    now = 0.0

    def advance(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(dofus_character_login.time, "monotonic", lambda: now)
    monkeypatch.setattr(dofus_character_login.time, "sleep", advance)
    monkeypatch.setattr(
        dofus_character_login, "execute_chat_commands_on_window",
        lambda *args, **kwargs: pytest.fail("incomplete group received an invitation"),
    )
    with pytest.raises(RuntimeError, match="identify"):
        dofus_character_login.login_characters(output_path=output, selection_timeout=1.0)
    assert json.loads(output.read_text(encoding="utf-8")) == previous
