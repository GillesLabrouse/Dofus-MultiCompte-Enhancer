"""Recognize group invitations and party portraits in Dofus screenshots."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from rapidocr import RapidOCR


@dataclass(frozen=True)
class InvitationButton:
    click_x: int
    click_y: int
    confidence: float


def _read_invitation(
    panel: np.ndarray,
    ocr: RapidOCR,
    inviter: str,
    button_x: int,
    button_y: int,
) -> float:
    """Verify the sender's group invitation and the label inside the right button."""
    scale = 3
    result = ocr(cv2.resize(panel, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
    if result.boxes is None:
        return 0.0
    header = []
    accept_score = 0.0
    for label, score, box in zip(result.txts or (), result.scores or (), result.boxes, strict=True):
        if score < 0.80:
            continue
        x, y = np.mean(box, axis=0) / scale
        text = str(label).strip().casefold()
        if y < button_y:
            header.append(text)
        elif x >= button_x and re.fullmatch(r"[✓✔√\s]*(?:accepter|accept)", text):
            accept_score = float(score)

    sender = re.escape(inviter.strip().casefold())
    invitation = (
        rf"(?<![\w'-]){sender}\s+(?:vous invite [àa] rejoindre (?:son|le) groupe"
        r"|(?:invites|is inviting) you to join (?:their|his|her|the|a) (?:group|party)"
        r"|has invited you to (?:join )?(?:their|his|her|the|a) (?:group|party))\b"
    )
    return accept_score if sender and re.search(invitation, " ".join(header)) else 0.0


def detect_invitation_accept_button(
    image: np.ndarray,
    ocr: RapidOCR | None = None,
    *,
    inviter: str | None = None,
) -> InvitationButton | None:
    """Locate ACCEPT and, when an inviter is given, verify the addressed invitation."""
    if inviter is not None and (not inviter.strip() or ocr is None):
        return None
    height, width = image.shape[:2]
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

    # The button is saturated, yellow-green, and horizontal. A light closing
    # operation combines its bright letters and background variations.
    mask = cv2.inRange(hsv, np.array([28, 70, 90]), np.array([78, 255, 255]))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    # Connected components are intentional here. On bright outdoor maps the
    # scenery can form one large outer contour surrounding the dark invitation
    # panel. RETR_EXTERNAL then hides the green button as an island inside that
    # contour, even though it is a separate foreground component.
    component_count, _labels, component_stats, _centroids = (
        cv2.connectedComponentsWithStats(mask)
    )

    candidates: list[tuple[float, InvitationButton]] = []
    for component_index in range(1, component_count):
        x, y, candidate_width, candidate_height, _area = map(
            int,
            component_stats[component_index],
        )
        relative_width = candidate_width / width
        relative_height = candidate_height / height
        aspect = candidate_width / max(1, candidate_height)
        center_x = x + candidate_width // 2
        center_y = y + candidate_height // 2

        if not (0.035 <= relative_width <= 0.080):
            continue
        if not (0.010 <= relative_height <= 0.040 and 2.5 <= aspect <= 9.0):
            continue
        # Game skins include a dark notification and a brighter blue-gray panel.
        panel_x0 = max(0, x - int(candidate_width * 1.15))
        panel_x1 = min(width, x + int(candidate_width * 1.10))
        panel_y0 = max(0, y - int(candidate_height * 3.40))
        panel_y1 = min(height, y + candidate_height + 2)
        panel = image[panel_y0:panel_y1, panel_x0:panel_x1]
        dark_ratio = float(np.mean(panel.mean(axis=2) < 105)) if panel.size else 0.0
        panel_hsv = hsv[panel_y0:panel_y1, panel_x0:panel_x1]
        blue_gray = cv2.inRange(panel_hsv, (95, 12, 45), (147, 120, 246))
        panel_ratio = max(dark_ratio, float(np.mean(blue_gray > 0)))
        if panel_ratio < 0.55:
            continue

        # The ACCEPT button is the right-hand control of a two-button row. The
        # neutral REFUSE button immediately to its left is a much stronger cue
        # than green alone and prevents clicks on vegetation or action buttons.
        sibling_gap = max(2, int(candidate_width * 0.05))
        sibling_x1 = x - sibling_gap
        sibling_x0 = max(0, sibling_x1 - candidate_width)
        sibling = hsv[y:y + candidate_height, sibling_x0:sibling_x1]
        if sibling.shape[:2] != (candidate_height, candidate_width):
            continue
        neutral = cv2.inRange(sibling, (0, 0, 56), (179, 89, 174))
        blue_gray = cv2.inRange(sibling, (95, 12, 55), (147, 95, 230))
        sibling_neutral_ratio = float(np.mean((neutral | blue_gray) > 0))
        if sibling_neutral_ratio < 0.60:
            continue

        text_score = 0.0
        if inviter is not None:
            text_score = _read_invitation(panel, ocr, inviter, x - panel_x0, y - panel_y0)
            if text_score == 0.0:
                continue
        elif ocr is not None:
            candidate = image[y:y + candidate_height, x:x + candidate_width]
            enlarged = cv2.resize(
                candidate, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC
            )
            result = ocr(enlarged)
            recognized = [
                (re.sub(r"[^A-Z]", "", str(text).upper()), float(score))
                for text, score in zip(
                    result.txts or [], result.scores or [], strict=True
                )
            ]
            text_score = max(
                (
                    score
                    for text, score in recognized
                    if text in {"ACCEPTER", "ACCEPT"}
                ),
                default=0.0,
            )
            # Reject a clearly readable unrelated action, but retain the visual
            # fallback when the small stylized label cannot be read at all.
            if text_score < 0.55 and any(score >= 0.70 for _text, score in recognized):
                continue

        shape_score = max(0.0, 1.0 - abs(aspect - 5.0) / 5.0)
        green_ratio = float(
            np.mean(mask[y:y + candidate_height, x:x + candidate_width] > 0)
        )
        confidence = float(
            min(
                1.0,
                0.35 * panel_ratio
                + 0.20 * sibling_neutral_ratio
                + 0.20 * shape_score
                + 0.15 * min(1.0, green_ratio / 0.55)
                + 0.10 * text_score,
            )
        )
        candidates.append(
            (confidence, InvitationButton(center_x, center_y, confidence))
        )

    if inviter is not None and len(candidates) != 1:
        return None
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


@lru_cache(maxsize=3)
def _group_icon(name: str) -> np.ndarray:
    path = Path(__file__).with_name("assets") / f"group-{name}.png"
    icon = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if icon is None:
        raise RuntimeError(f"Missing group status icon: {path}")
    return icon


def _match_group_icon(channel: np.ndarray, name: str, scale: float) -> tuple[float, int, int]:
    icon = _group_icon(name)
    size = (max(1, round(icon.shape[1] * scale)), max(1, round(icon.shape[0] * scale)))
    if min(size) < 5 or size[0] > channel.shape[1] or size[1] > channel.shape[0]:
        return 0.0, 0, 0
    icon = cv2.resize(icon, size, interpolation=cv2.INTER_AREA)
    matches = cv2.matchTemplate(channel, icon, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(matches)
    return score, x + size[0] // 2, y + size[1] // 2


def _card_border(pink: np.ndarray, predicted_x: float, y: int, pitch: float) -> int | None:
    """Find the tall, narrow pink strip at the left of the next portrait."""
    left = max(0, round(predicted_x - pitch * 0.18))
    right = round(predicted_x + pitch * 0.18)
    strip = pink[y : y + max(3, round(pitch * 0.50)), left:right]
    if not strip.size:
        return None
    columns = np.flatnonzero(np.mean(strip, axis=0) >= 0.90)
    if not columns.size:
        return None
    runs = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    centers = [
        left + int(np.mean(run))
        for run in runs if pitch * 0.02 <= len(run) <= pitch * 0.15
    ]
    return min(centers, key=lambda x: abs(x - predicted_x)) if centers else None


def _pending_hourglass(white: np.ndarray, scale: float) -> bool:
    """The rotating hourglass has two small enclosed chambers of similar size."""
    if white.size == 0:
        return False
    patch = cv2.resize(white, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_LINEAR)
    for threshold in (150, 185, 210):
        mask = cv2.inRange(patch, threshold, 255)
        contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None:
            continue
        for index, (_, _, first, parent) in enumerate(hierarchy[0]):
            if parent != -1 or first == -1:
                continue
            second = hierarchy[0, first, 0]
            if second == -1 or hierarchy[0, second, 0] != -1:
                continue
            _, _, width, height = cv2.boundingRect(contours[index])
            small, large = sorted(cv2.contourArea(contours[hole]) for hole in (first, second))
            if (
                8 <= min(width, height) and max(width, height) <= 23
                and 4 <= small <= large <= 35 and small >= large * 0.36
            ):
                return True
    return False


def detect_group_member_count(image: np.ndarray) -> int:
    """Identify the local client's active group and exclude pending portraits.

    Remote characters' controls can be hidden behind artwork or disabled. On
    every joined client, its own card has gold action controls under the status
    icon. Pending invitations have an animated hourglass in that column. The
    caller confirms the result independently on each intended recipient.
    """
    height, width = image.shape[:2]
    bar = image[int(height * 0.78):, :int(width * 0.55)]
    if not bar.size:
        return 0
    blue, green, red = cv2.split(bar)
    common = cv2.min(green, red)
    gold = cv2.subtract(common, blue)
    white = cv2.min(common, blue)
    pink = (white > 145) & (cv2.subtract(red, green) > 6) & (blue >= green)

    # The reference icons were sampled at a 75 px card pitch on a 2560 px
    # client. Use the actual crown match to select the scale for this row.
    scales = [width / 2560 * zoom for zoom in (0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.4)]
    (score, x, y), scale = max(
        (_match_group_icon(gold, "leader-crown", scale), scale) for scale in scales
    )
    if score < 0.83:
        return 0

    pitch = 75 * scale
    border = _card_border(pink, x - pitch * 0.74, y, pitch)
    count = 0
    own_card = False
    while border is not None:
        left = round(border + pitch * 0.50)
        right = round(border + pitch * 0.97)
        top = max(0, round(y - pitch * 0.21))
        status = white[top : round(y + pitch * 0.21), left:right]
        if not _pending_hourglass(status, scale):
            count += 1
            controls = gold[round(y + pitch * 0.10) : round(y + pitch * 0.80), left:right]
            if not own_card:
                own_card = any(
                    _match_group_icon(controls, name, scale)[0] >= 0.83
                    for name in ("own-sword", "own-crossed-swords")
                )
        next_border = _card_border(pink, border + pitch, y, pitch)
        if next_border is not None:
            pitch = next_border - border
        border = next_border
    return count if own_card else 0
