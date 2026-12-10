"""Identify the characters in the open Dofus clients and form their group."""

from __future__ import annotations

import argparse
from collections.abc import Callable
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from ankama_launcher import DEFAULT_ASSETS, best_multiscale_match, launch_dofus
from chat_vision import (
    activate_window,
    capture_window,
    click_screen,
    detect_chat_bar,
    execute_chat_commands_on_window,
    get_client_geometry,
    list_windows_by_executable,
    window_owns_screen_point,
)
from group_vision import InvitationButton, detect_group_member_count, detect_invitation_accept_button
from panel_settings import load_json

if TYPE_CHECKING:
    from rapidocr import RapidOCR


PLAYER_NAME_PATTERN = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'-]{1,24}$")


@dataclass(frozen=True)
class CharacterButton:
    click_x: int
    click_y: int
    confidence: float


@dataclass(frozen=True)
class PlayerWindow:
    pseudo: str
    ocr_confidence: float
    window_handle: int
    window_title_before: str
    clicked_play: bool


def read_selected_pseudo(image: np.ndarray, ocr: RapidOCR) -> tuple[str, float] | None:
    """Read only the proportional name area above the character."""
    height, width = image.shape[:2]
    x0, x1 = int(width * 0.53), int(width * 0.68)
    y0, y1 = int(height * 0.25), int(height * 0.36)
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    result = ocr(enlarged)
    if not result.txts:
        return None

    candidates: list[tuple[float, str]] = []
    for raw_text, raw_score in zip(result.txts, result.scores, strict=True):
        text = str(raw_text).strip().replace(" ", "")
        if text and text[0].islower():
            text = text[0].upper() + text[1:]
        score = float(raw_score)
        if score >= 0.70 and PLAYER_NAME_PATTERN.fullmatch(text):
            candidates.append((score, text))
    if not candidates:
        return None
    score, pseudo = max(candidates, key=lambda item: item[0])
    return pseudo, score


def detect_character_play_button(
    image: np.ndarray,
    template: np.ndarray,
    *,
    threshold: float = 0.70,
) -> CharacterButton | None:
    """Validate the PLAY button in its fixed proportional region."""
    height, width = image.shape[:2]
    x0, x1 = int(width * 0.53), int(width * 0.67)
    y0, y1 = int(height * 0.65), int(height * 0.78)
    roi = image[y0:y1, x0:x1]
    scales = tuple(float(value) for value in np.linspace(0.70, 1.30, 13))
    match = best_multiscale_match(roi, template, scales=scales)
    if match is None or match.score < threshold:
        return None
    center_x, center_y = match.center
    return CharacterButton(x0 + center_x, y0 + center_y, match.score)


def detect_start_play_button(
    image: np.ndarray,
    ocr: RapidOCR | None,
) -> CharacterButton | None:
    """Locate the large central PLAY button on the Dofus landing screen."""
    height, width = image.shape[:2]
    x0, x1 = int(width * 0.42), int(width * 0.58)
    y0, y1 = int(height * 0.25), int(height * 0.42)
    roi = image[y0:y1, x0:x1]
    if roi.size == 0:
        return None

    # Filter the yellow-green button shape first. The more expensive OCR pass
    # runs only when a plausible shape exists in the expected area.
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([25, 80, 70]), np.array([85, 255, 255]))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    candidates: list[tuple[float, CharacterButton]] = []
    for contour in contours:
        x, y, candidate_width, candidate_height = cv2.boundingRect(contour)
        relative_width = candidate_width / width
        relative_height = candidate_height / height
        aspect = candidate_width / max(1, candidate_height)
        center_x = x0 + x + candidate_width // 2
        center_y = y0 + y + candidate_height // 2
        center_x_ratio = center_x / width
        center_y_ratio = center_y / height

        if not (0.050 <= relative_width <= 0.110):
            continue
        if not (0.035 <= relative_height <= 0.090 and 1.5 <= aspect <= 3.5):
            continue
        if not (0.46 <= center_x_ratio <= 0.54 and 0.29 <= center_y_ratio <= 0.38):
            continue

        # The loading state keeps the PLAY label but turns the button grey.
        # Require a genuinely green, saturated fill instead of accepting a
        # small nearby green ornament.
        candidate_hsv = hsv[y:y + candidate_height, x:x + candidate_width]
        candidate_green = cv2.inRange(
            candidate_hsv,
            np.array([25, 80, 70]),
            np.array([85, 255, 255]),
        )
        green_ratio = float(np.mean(candidate_green > 0))
        gray_ratio = float(
            np.mean(
                (candidate_hsv[:, :, 1] < 55)
                & (candidate_hsv[:, :, 2] >= 55)
                & (candidate_hsv[:, :, 2] <= 220)
            )
        )
        if green_ratio < 0.40 or gray_ratio > 0.30:
            continue

        center_score = max(
            0.0,
            1.0 - abs(center_x_ratio - 0.50) / 0.04
            - abs(center_y_ratio - 0.333) / 0.06,
        )
        shape_score = max(0.0, 1.0 - abs(aspect - 2.05) / 1.5)
        color_score = min(1.0, green_ratio / 0.60)
        confidence = 0.45 * center_score + 0.25 * shape_score + 0.30 * color_score
        candidates.append(
            (confidence, CharacterButton(center_x, center_y, confidence))
        )

    if not candidates:
        return None

    _, button = max(candidates, key=lambda item: item[0])
    if ocr is None:
        return button

    enlarged = cv2.resize(roi, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    result = ocr(enlarged)
    text_confidence = max(
        (
            float(score)
            for text, score in zip(result.txts or [], result.scores or [], strict=True)
            if re.sub(r"[^A-Z]", "", str(text).upper()) == "JOUER"
        ),
        default=0.0,
    )
    if text_confidence < 0.85:
        return None

    return CharacterButton(
        button.click_x,
        button.click_y,
        min(1.0, 0.55 * button.confidence + 0.45 * text_confidence),
    )


def group_roster_is_complete(
    leader: PlayerWindow,
    expected_count: int,
) -> bool:
    """Confirm membership on two client frames, clear of the toolbar's status popup."""
    if expected_count <= 1:
        return True
    image, _, _ = capture_window(leader.window_handle, settle_delay=0.04, include_overlays=False)
    if detect_group_member_count(image) < expected_count:
        return False
    time.sleep(0.06)
    image, _, _ = capture_window(leader.window_handle, settle_delay=0.02, include_overlays=False)
    return detect_group_member_count(image) >= expected_count



def _invitation_text_reader() -> Callable:
    engine = None

    def read(image: np.ndarray):
        nonlocal engine
        if engine is None:
            from rapidocr import RapidOCR

            engine = RapidOCR()
        return engine(image)

    return read


def _current_player_window(player: PlayerWindow) -> tuple[int, str]:
    windows = list_dofus_windows()
    matches = [
        (hwnd, title) for hwnd, title in windows
        if character_title_prefix(title).casefold() == player.pseudo.casefold()
    ]
    if len(matches) == 1:
        return matches[0]
    # A client previously identified by its in-game interface can retain a
    # generic title. Only reuse that exact title and original Dofus handle.
    original = (player.window_handle, player.window_title_before)
    if not matches and original in windows and original[1].casefold().startswith("dofus"):
        return original
    raise RuntimeError(f"Could not identify the current Dofus window for {player.pseudo}.")


def accept_group_invitation(
    player: PlayerWindow,
    *,
    inviter: str,
    ocr: RapidOCR | None = None,
    timeout: float = 60.0,
    poll_interval: float = 0.35,
) -> InvitationButton:
    """Click a stable invitation from the intended leader exactly once."""
    if not inviter.strip():
        raise ValueError("The group leader is required to accept an invitation.")
    hwnd, title = _current_player_window(player)
    if ocr is None:
        ocr = _invitation_text_reader()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        image, _, _ = capture_window(hwnd, settle_delay=0.08)
        button = detect_invitation_accept_button(image, ocr, inviter=inviter)
        if button is not None:
            # Confirm the exact same control in a second frame before clicking.
            # Animated scenery can briefly resemble a green action button; a
            # real invitation stays at a stable client-relative position.
            time.sleep(0.08)
            stable_image, left, top = capture_window(hwnd, settle_delay=0.02)
            stable_button = detect_invitation_accept_button(stable_image, ocr, inviter=inviter)
            stability_tolerance = max(6, int(stable_image.shape[1] * 0.006))
            if (
                stable_button is None
                or abs(stable_button.click_x - button.click_x) > stability_tolerance
                or abs(stable_button.click_y - button.click_y) > stability_tolerance
            ):
                time.sleep(max(0.05, poll_interval))
                continue

            if (hwnd, title) not in list_dofus_windows():
                raise RuntimeError(f"The Dofus window for {player.pseudo} changed.")
            if get_client_geometry(hwnd) != (left, top, stable_image.shape[1], stable_image.shape[0]):
                continue
            screen_x = left + stable_button.click_x
            screen_y = top + stable_button.click_y
            if not window_owns_screen_point(hwnd, screen_x, screen_y):
                raise RuntimeError(f"Another window covers the invitation for {player.pseudo}.")
            click_screen(screen_x, screen_y)
            return stable_button
        time.sleep(max(0.05, poll_interval))
    raise TimeoutError(
        f"ACCEPT button was not found for {player.pseudo} within {timeout:.0f}s."
    )


def list_dofus_windows() -> list[tuple[int, str]]:
    return list_windows_by_executable("Dofus.exe")


def wait_for_dofus_windows(
    *,
    initial_wait: float = 0.0,
    launch_wait: float = 180.0,
    stability_wait: float = 2.0,
    expected_count: int | None = None,
    dry_run: bool = False,
) -> list[tuple[int, str]]:
    """Detect the selected account count from the windows Ankama launches.

    Ankama Launcher already knows which accounts are selected. The application
    therefore clicks PLAY once and treats the window count as final after it has
    remained unchanged for ``stability_wait`` seconds.
    """
    poll_interval = 0.5
    last_count: int | None = None

    def observe() -> list[tuple[int, str]]:
        nonlocal last_count
        current = list_dofus_windows()
        if len(current) != last_count:
            print(f"Visible Dofus windows: {len(current)}", flush=True)
            last_count = len(current)
        return current

    initial_deadline = time.monotonic() + max(0.0, initial_wait)
    while time.monotonic() < initial_deadline:
        windows = observe()
        if windows:
            break
        time.sleep(poll_interval)
    else:
        windows = observe()

    expected_count = expected_count if expected_count and expected_count > 0 else None
    if windows and expected_count is not None and len(windows) >= expected_count:
        print(f"Detected {len(windows)} known account(s).", flush=True)
        return windows

    should_launch = not windows or (
        expected_count is not None and len(windows) < expected_count
    )
    if should_launch:
        print("Looking for PLAY in Ankama Launcher.", flush=True)
        launch_dofus(poll_interval=0.15, dry_run=dry_run)
        if dry_run:
            print("Launcher PLAY detected. The dry run ends before starting any clients.", flush=True)
            return []
        print("Launcher clicked; waiting for Dofus windows...", flush=True)

    deadline = time.monotonic() + launch_wait
    stable_since: float | None = None
    last_handles: tuple[int, ...] = ()
    while time.monotonic() < deadline:
        windows = observe()
        handles = tuple(sorted(hwnd for hwnd, _title in windows))
        now = time.monotonic()
        if handles and handles != last_handles:
            last_handles = handles
            stable_since = now
        elif handles and stable_since is not None:
            if now - stable_since >= max(0.5, stability_wait):
                print(f"Detected {len(windows)} selected account(s).", flush=True)
                return windows
        time.sleep(poll_interval)

    raise RuntimeError("No stable set of Dofus windows was detected before the timeout.")


def save_character_diagnostic(
    image: np.ndarray,
    pseudo: str,
    ocr_confidence: float,
    button: CharacterButton,
    path: Path,
) -> None:
    diagnostic = image.copy()
    height, width = image.shape[:2]
    cv2.rectangle(
        diagnostic,
        (int(width * 0.53), int(height * 0.25)),
        (int(width * 0.68), int(height * 0.36)),
        (255, 200, 0),
        3,
    )
    cv2.circle(diagnostic, (button.click_x, button.click_y), 16, (0, 0, 255), 4)
    cv2.putText(
        diagnostic,
        f"{pseudo} OCR={ocr_confidence:.0%} PLAY={button.confidence:.0%}",
        (max(10, button.click_x - 180), max(30, button.click_y - 45)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.75,
        (0, 255, 0),
        2,
        cv2.LINE_AA,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), diagnostic):
        raise RuntimeError(f"Impossible d'enregistrer {path}")


def resolve_group_leader(
    players: list[PlayerWindow],
    configured_leader: str,
) -> tuple[PlayerWindow, str]:
    """Resolve the configured leader, falling back to the first character."""
    leader = next(
        (
            player
            for player in players
            if player.pseudo.casefold() == configured_leader.casefold()
        ),
        None,
    )
    if leader is not None:
        return leader, leader.pseudo
    if not players:
        raise RuntimeError("No character was detected.")
    return players[0], players[0].pseudo


def character_title_prefix(title: str) -> str:
    return title.partition(" - ")[0].strip()


def restore_connected_players(
    previous_payload: dict[str, object],
    windows: list[tuple[int, str]],
    *,
    verify_in_game: Callable[[int], bool] | None = None,
) -> list[PlayerWindow] | None:
    """Restore the saved order when every window can be matched."""
    saved_players = previous_payload.get("players")
    if not isinstance(saved_players, list) or not saved_players:
        return None
    if len(saved_players) != len(windows):
        return None

    saved_entries: dict[str, tuple[str, float]] = {}
    for saved in saved_players:
        if not isinstance(saved, dict):
            return None
        pseudo = str(saved.get("pseudo", "")).strip()
        name = pseudo.casefold()
        if not pseudo or name in saved_entries:
            return None
        try:
            confidence = float(saved.get("ocr_confidence", 1.0))
        except (TypeError, ValueError):
            confidence = 1.0
        saved_entries[name] = (pseudo, confidence)

    matches: dict[str, tuple[int, str]] = {}
    generic_window: tuple[int, str] | None = None
    for handle, title in dict(windows).items():
        name = character_title_prefix(title).casefold()
        if name in saved_entries:
            if name in matches:
                return None
            matches[name] = (handle, title)
        elif generic_window is None and (name == "dofus" or name.startswith("dofus ")):
            generic_window = (handle, title)
        else:
            return None

    missing_names = saved_entries.keys() - matches.keys()
    if missing_names:
        if len(missing_names) != 1 or generic_window is None or verify_in_game is None:
            return None
        if not verify_in_game(generic_window[0]):
            return None
        matches[missing_names.pop()] = generic_window

    return [
        PlayerWindow(pseudo, confidence, *matches[name], clicked_play=False)
        for name, (pseudo, confidence) in saved_entries.items()
    ]


def players_from_window_titles(windows: list[tuple[int, str]]) -> list[PlayerWindow] | None:
    """Identify a fresh roster only when all titles have distinct character names."""
    players = []
    names = set()
    for handle, title in windows:
        pseudo = character_title_prefix(title)
        name = pseudo.casefold()
        if not PLAYER_NAME_PATTERN.fullmatch(pseudo) or name == "dofus" or name in names:
            return None
        names.add(name)
        players.append(PlayerWindow(pseudo, 1.0, handle, title, clicked_play=False))
    return players


def wait_for_connected_players(
    previous_payload: dict[str, object],
    windows: list[tuple[int, str]],
    *,
    deadline: float,
) -> list[PlayerWindow]:
    """Keep the original handles and order while waiting for their in-game titles."""
    handles = [handle for handle, _ in windows]
    while True:
        if windows and len(windows) == len(handles):
            players = restore_connected_players(
                previous_payload, windows, verify_in_game=window_has_loaded_game_interface
            )
            if players is None:
                players = players_from_window_titles(windows)
            if players is not None:
                return players
        if time.monotonic() >= deadline:
            raise RuntimeError("Could not identify every character from its in-game window title.")
        time.sleep(0.5)
        titles = dict(list_dofus_windows())
        windows = [(handle, titles[handle]) for handle in handles if handle in titles]


def window_has_loaded_game_interface(hwnd: int) -> bool:
    """Confirm the in-game UI through its chat bar without clicking anything."""
    image, _, _ = capture_window(hwnd, settle_delay=0.06)
    return detect_chat_bar(image) is not None


def invitation_attempt_timeouts(final_timeout: float) -> tuple[float, ...]:
    """Return one fast probe and one bounded retry."""
    return 3.0, max(3.0, min(7.0, float(final_timeout)))


def _accept_pending_invitations(
    targets: list[PlayerWindow],
    invitations_by_handle: dict[int, dict[str, object]],
    *,
    inviter: str,
    timeout: float,
    poll_interval: float,
    ocr: RapidOCR | None,
) -> tuple[list[PlayerWindow], float]:
    """Record confirmed clicks and return the targets still awaiting an invitation."""
    missing = []
    elapsed = 0.0
    for target in targets:
        started = time.monotonic()
        try:
            button = accept_group_invitation(
                target, inviter=inviter, timeout=timeout, poll_interval=poll_interval, ocr=ocr
            )
        except TimeoutError:
            missing.append(target)
        else:
            invitation = invitations_by_handle[target.window_handle]
            invitation["accept_confidence"] = round(button.confidence, 5)
            print(f"  Clicked ACCEPT for {target.pseudo} ({button.confidence:.0%}).", flush=True)
        elapsed += time.monotonic() - started
    return missing, elapsed


def _party_is_confirmed(leader: PlayerWindow, targets: list[PlayerWindow]) -> bool:
    """Require a full accepted roster on both sides of the invitations."""
    expected_count = len(targets) + 1
    return all(group_roster_is_complete(player, expected_count) for player in [leader, *targets])


def _await_party_confirmation(leader: PlayerWindow, targets: list[PlayerWindow]) -> None:
    deadline = time.monotonic() + 3.0
    while not _party_is_confirmed(leader, targets):
        if time.monotonic() >= deadline:
            raise TimeoutError("The accepted party could not be verified on every character window.")
        time.sleep(0.20)


def _record_confirmed_invitations(invitations: list[dict[str, object]]) -> None:
    for invitation in invitations:
        invitation["accepted"] = True
        invitation["status"] = "confirmed" if "accept_confidence" in invitation else "already_grouped"


def invite_group_members(
    leader: PlayerWindow,
    targets: list[PlayerWindow],
    *,
    ocr: RapidOCR | None = None,
    chat_timeout: float,
    invitation_timeout: float,
) -> tuple[list[dict[str, object]], float, float]:
    """Invite every target and retry only characters still missing."""
    invitations: list[dict[str, object]] = [
        {
            "target": target.pseudo,
            "command": f"/invite {target.pseudo}",
            "sent": False,
            "accepted": False,
            "attempts": 0,
        }
        for target in targets
    ]
    invitations_by_handle = {
        target.window_handle: invitation
        for target, invitation in zip(targets, invitations, strict=True)
    }
    send_seconds = 0.0
    accept_seconds = 0.0
    pending_targets = list(targets)
    timeouts = invitation_attempt_timeouts(invitation_timeout)

    if _party_is_confirmed(leader, targets):
        _record_confirmed_invitations(invitations)
        print(
            f"Group roster already contains all {len(targets) + 1} characters; "
            "invitations skipped.",
            flush=True,
        )
        return invitations, send_seconds, accept_seconds

    if ocr is None:
        ocr = _invitation_text_reader()
    for attempt, accept_timeout in enumerate(timeouts, start=1):
        if not pending_targets:
            break

        # Before resending a command, give a late-arriving invitation one last
        # short visual check. This avoids duplicate /invite commands when the
        # panel appeared just after the previous probe ended.
        if attempt > 1:
            pending_targets, elapsed = _accept_pending_invitations(
                pending_targets, invitations_by_handle,
                inviter=leader.pseudo, timeout=min(1.25, accept_timeout), poll_interval=0.18, ocr=ocr,
            )
            accept_seconds += elapsed
            if not pending_targets:
                break

        commands = [
            str(invitations_by_handle[target.window_handle]["command"])
            for target in pending_targets
        ]
        send_started = time.monotonic()
        execute_chat_commands_on_window(
            leader.window_handle,
            commands,
            submit=True,
            wait_timeout=(chat_timeout if attempt == 1 else 8.0),
            poll_interval=0.25,
            command_interval=0.14,
        )
        send_seconds += time.monotonic() - send_started
        for target in pending_targets:
            invitation = invitations_by_handle[target.window_handle]
            invitation["sent"] = True
            invitation["attempts"] = attempt
            print(
                f"  Invitation sent to {target.pseudo} "
                f"(attempt {attempt}/{len(timeouts)}).",
                flush=True,
            )

        # All invitations now exist before focus leaves the leader. Walk the
        # target windows only after the complete command batch was submitted.
        pending_targets, elapsed = _accept_pending_invitations(
            pending_targets, invitations_by_handle,
            inviter=leader.pseudo, timeout=accept_timeout, poll_interval=0.35, ocr=ocr,
        )
        accept_seconds += elapsed
        if pending_targets and _party_is_confirmed(leader, targets):
            print(
                "Complete group roster detected; remaining invitation retries skipped.",
                flush=True,
            )
            _record_confirmed_invitations(invitations)
            return invitations, send_seconds, accept_seconds
        if pending_targets and attempt < len(timeouts):
            missing_names = ", ".join(target.pseudo for target in pending_targets)
            print(f"Reinviting missing character(s): {missing_names}.", flush=True)
            time.sleep(0.75)

    if pending_targets:
        missing_names = ", ".join(target.pseudo for target in pending_targets)
        raise TimeoutError(
            "Group invitation could not be confirmed after "
            f"{len(timeouts)} attempts for: {missing_names}."
        )

    started = time.monotonic()
    _await_party_confirmation(leader, targets)
    accept_seconds += time.monotonic() - started
    _record_confirmed_invitations(invitations)
    return invitations, send_seconds, accept_seconds


def run_group_invitation_phase(
    players: list[PlayerWindow],
    *,
    configured_leader: str,
    ocr: RapidOCR | None = None,
    chat_timeout: float,
    invitation_timeout: float,
    post_login_delay: float,
) -> tuple[str, list[dict[str, object]], dict[str, object]]:
    """Settle the clients, form the group, and return focus to its leader."""
    leader, resolved_name = resolve_group_leader(players, configured_leader)
    if configured_leader and resolved_name.casefold() != configured_leader.casefold():
        print(
            f"Configured leader was not found; using {resolved_name}.",
            flush=True,
        )
    targets = [
        player for player in players if player.window_handle != leader.window_handle
    ]
    phase_started = time.monotonic()
    phase_timings: dict[str, object] = {}
    settle_delay = max(0.0, float(post_login_delay))
    if settle_delay:
        print(
            f"Stabilizing loaded interfaces for {settle_delay:.2f}s...",
            flush=True,
        )
        settle_started = time.monotonic()
        time.sleep(settle_delay)
        phase_timings["post_login_settle_seconds"] = round(
            time.monotonic() - settle_started,
            3,
        )

    print(f"Forming the group with {leader.pseudo} as leader...", flush=True)
    try:
        invitations, send_seconds, accept_seconds = invite_group_members(
            leader,
            targets,
            ocr=ocr,
            chat_timeout=chat_timeout,
            invitation_timeout=invitation_timeout,
        )
    finally:
        activate_window(leader.window_handle)
    phase_timings.update(
        {
            "invitations_sent_seconds": round(send_seconds, 3),
            "invitations_accepted_seconds": round(accept_seconds, 3),
            "invitation_phase_total_seconds": round(
                time.monotonic() - phase_started,
                3,
            ),
        }
    )

    print(f"Returned to group leader {leader.pseudo}.", flush=True)
    return resolved_name, invitations, phase_timings


def save_workflow_result(
    output_path: Path,
    *,
    players: list[PlayerWindow],
    leader: str,
    invitations: list[dict[str, object]],
    timings: dict[str, object],
    workflow_started: float,
) -> None:
    timings["workflow_total_seconds"] = round(
        time.monotonic() - workflow_started,
        3,
    )
    payload = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "account_count": len(players),
        "leader": leader,
        "players": [asdict(player) for player in players],
        "invitations": invitations,
        "timings": timings,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def login_characters(
    *,
    output_path: Path,
    assets_dir: Path = DEFAULT_ASSETS,
    dry_run: bool = False,
    diagnostics_dir: Path | None = None,
    initial_wait: float = 0.0,
    selection_timeout: float = 120.0,
    leader: str = "",
    invite_others: bool = True,
    chat_timeout: float = 180.0,
    invitation_timeout: float = 60.0,
    post_login_delay: float = 0.0,
) -> list[PlayerWindow]:
    """Identify in-game clients and form their group.

    assets_dir and diagnostics_dir are accepted for older workflow callers.
    """
    workflow_started = time.monotonic()
    timings: dict[str, object] = {}
    previous_payload = load_json(output_path, {})
    saved_count = previous_payload.get("account_count")
    expected_count = int(saved_count) if isinstance(saved_count, int) and saved_count > 0 else None
    windows = wait_for_dofus_windows(
        initial_wait=initial_wait, expected_count=expected_count, dry_run=dry_run
    )
    if dry_run and not windows:
        return []
    timings["windows_ready_seconds"] = round(time.monotonic() - workflow_started, 3)
    identification_started = time.monotonic()
    players = wait_for_connected_players(
        previous_payload, windows, deadline=identification_started + selection_timeout
    )
    if dry_run:
        return players
    timings["game_interfaces_ready_seconds"] = round(time.monotonic() - identification_started, 3)
    timings.update(already_connected=True, startup_buttons_clicked=0)
    invitations: list[dict[str, object]] = []
    if invite_others:
        leader, invitations, invitation_timings = run_group_invitation_phase(
            players,
            configured_leader=leader,
            chat_timeout=chat_timeout,
            invitation_timeout=invitation_timeout,
            post_login_delay=post_login_delay,
        )
        timings.update(invitation_timings)

    save_workflow_result(
        output_path,
        players=players,
        leader=leader,
        invitations=invitations,
        timings=timings,
        workflow_started=workflow_started,
    )
    return players


def test_saved_image(
    image_path: Path,
    *,
    assets_dir: Path,
    diagnostic_path: Path | None,
) -> int:
    image = cv2.imread(str(image_path))
    template = cv2.imread(str(assets_dir / "dofus-character-play-button.png"))
    if image is None or template is None:
        print("Screenshot or template is unreadable.")
        return 2
    from rapidocr import RapidOCR

    pseudo_data = read_selected_pseudo(image, RapidOCR())
    button = detect_character_play_button(image, template)
    if pseudo_data is None or button is None:
        print(f"Failure: character_name={pseudo_data}, button={button}")
        return 1
    pseudo, confidence = pseudo_data
    if diagnostic_path is not None:
        save_character_diagnostic(image, pseudo, confidence, button, diagnostic_path)
    print(
        f"Character={pseudo!r} ({confidence:.0%}), button=({button.click_x},{button.click_y}) "
        f"({button.confidence:.0%}). No action was performed."
    )
    return 0


def test_invitation_image(image_path: Path) -> int:
    """Test ACCEPT detection on a saved screenshot without clicking."""
    image = cv2.imread(str(image_path))
    if image is None:
        print(f"Capture illisible : {image_path}")
        return 2
    button = detect_invitation_accept_button(image)
    if button is None:
        print("ACCEPT button was not detected.")
        return 1
    print(
        f"ACCEPT button detected at ({button.click_x}, {button.click_y}), "
        f"confidence {button.confidence:.0%}. No click was performed."
    )
    return 0


def test_start_image(image_path: Path) -> int:
    """Test the large central PLAY button on a screenshot without clicking."""
    image = cv2.imread(str(image_path))
    if image is None:
        print(f"Capture illisible : {image_path}")
        return 2
    from rapidocr import RapidOCR

    button = detect_start_play_button(image, RapidOCR())
    if button is None:
        print("Central PLAY button was not detected.")
        return 1
    print(
        f"Central PLAY button detected at ({button.click_x}, {button.click_y}), "
        f"confidence {button.confidence:.0%}. No click was performed."
    )
    return 0


def accept_saved_invitations(output_path: Path, timeout: float) -> int:
    """Accept pending requests from the saved leader without sending invitations."""
    if not output_path.is_file():
        raise RuntimeError(f"Player file was not found: {output_path}")
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    players = restore_connected_players(
        payload, list_dofus_windows(), verify_in_game=window_has_loaded_game_interface,
    )
    if not players:
        raise RuntimeError("The saved characters could not all be matched to current Dofus windows.")
    leader_name = str(payload.get("leader", "")).casefold()
    leader = next((p for p in players if p.pseudo.casefold() == leader_name), None)
    if leader is None:
        raise RuntimeError("The saved group leader could not be identified.")
    targets = [p for p in players if p != leader]
    saved = {str(item.get("target", "")).casefold(): item for item in payload.get("invitations", [])}
    by_handle = {}
    for target in targets:
        invitation = dict(saved.get(target.pseudo.casefold(), {"target": target.pseudo}))
        invitation.pop("accept_confidence", None)
        by_handle[target.window_handle] = invitation

    pending = list(targets)
    ocr = _invitation_text_reader()
    deadline = time.monotonic() + timeout
    try:
        while not _party_is_confirmed(leader, targets):
            if not pending or time.monotonic() >= deadline:
                _await_party_confirmation(leader, targets)
                break
            # Inspect every recipient before waiting longer on one that has
            # already joined. Do not click a previously accepted prompt twice.
            pending, _ = _accept_pending_invitations(
                pending, by_handle, inviter=leader.pseudo, timeout=0.35, poll_interval=0.12, ocr=ocr,
            )
    finally:
        activate_window(leader.window_handle)

    invitations = list(by_handle.values())
    _record_confirmed_invitations(invitations)
    payload["invitations"] = invitations
    payload["players"] = [asdict(player) for player in players]
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Confirmed {len(players)} accepted party members and returned to {leader.pseudo}.", flush=True)
    return 0


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("players.json"))
    parser.add_argument("--assets-dir", type=Path, default=DEFAULT_ASSETS)
    # Older toolbar versions passed this option for character-selection captures.
    parser.add_argument("--diagnostics-dir", type=Path, help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="read and validate without clicking")
    parser.add_argument("--initial-wait", type=float, default=0.0)
    parser.add_argument(
        "--identification-timeout", "--selection-timeout", type=float, default=120.0,
        help="seconds to wait for the in-game character names",
    )
    parser.add_argument(
        "--leader",
        default="",
        help="character that invites the group (first detected character by default)",
    )
    parser.add_argument("--skip-invites", action="store_true", help="do not send invitations")
    parser.add_argument("--chat-timeout", type=float, default=180.0)
    parser.add_argument("--invitation-timeout", type=float, default=60.0)
    parser.add_argument("--post-login-delay", type=float, default=0.0)
    parser.add_argument("--image", type=Path, help="test a screenshot without controlling Windows")
    parser.add_argument("--start-image", type=Path, help="test central PLAY on a screenshot")
    parser.add_argument("--invitation-image", type=Path, help="test ACCEPT on a screenshot")
    mode.add_argument("--accept-pending", action="store_true", help="accept invitations already received")
    parser.add_argument("--diagnostic", type=Path, help="diagnostic output for --image")
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()
    if args.start_image is not None:
        return test_start_image(args.start_image)
    if args.invitation_image is not None:
        return test_invitation_image(args.invitation_image)
    if args.accept_pending:
        try:
            return accept_saved_invitations(args.output, args.invitation_timeout)
        except (RuntimeError, TimeoutError) as error:
            print(str(error))
            return 1
    if args.image is not None:
        return test_saved_image(
            args.image,
            assets_dir=args.assets_dir,
            diagnostic_path=args.diagnostic,
        )
    try:
        players = login_characters(
            output_path=args.output,
            dry_run=args.dry_run,
            initial_wait=args.initial_wait,
            selection_timeout=args.identification_timeout,
            leader=args.leader,
            invite_others=not args.skip_invites,
            chat_timeout=args.chat_timeout,
            invitation_timeout=args.invitation_timeout,
            post_login_delay=args.post_login_delay,
        )
    except (RuntimeError, TimeoutError) as error:
        print(str(error))
        return 1
    if args.dry_run:
        print(f"Dry run complete ({len(players)} in-game characters identified).")
    else:
        print(f"Done: {len(players)} character names saved to {args.output}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
