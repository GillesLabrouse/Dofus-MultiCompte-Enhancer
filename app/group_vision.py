"""Recognize group invitations and party portraits in Dofus screenshots."""

from __future__ import annotations

import re
from dataclasses import dataclass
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


def detect_invitation_accept_button(
    image: np.ndarray,
    ocr: RapidOCR | None = None,
) -> InvitationButton | None:
    """Locate an invitation ACCEPT button anywhere in the client area."""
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
        # The button must belong to a dark invitation panel, regardless of where
        # that panel was moved by the user.
        panel_x0 = max(0, x - int(candidate_width * 1.15))
        panel_x1 = min(width, x + int(candidate_width * 1.10))
        panel_y0 = max(0, y - int(candidate_height * 3.40))
        panel_y1 = min(height, y + candidate_height + 2)
        panel = image[panel_y0:panel_y1, panel_x0:panel_x1]
        dark_ratio = float(np.mean(panel.mean(axis=2) < 105)) if panel.size else 0.0
        if dark_ratio < 0.55:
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
        sibling_neutral_ratio = float(
            np.mean(
                (sibling[:, :, 1] < 90)
                & (sibling[:, :, 2] > 55)
                & (sibling[:, :, 2] < 175)
            )
        )
        if sibling_neutral_ratio < 0.60:
            continue

        text_score = 0.0
        if ocr is not None:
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
                0.35 * dark_ratio
                + 0.20 * sibling_neutral_ratio
                + 0.20 * shape_score
                + 0.15 * min(1.0, green_ratio / 0.55)
                + 0.10 * text_score,
            )
        )
        candidates.append(
            (confidence, InvitationButton(center_x, center_y, confidence))
        )

    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def detect_group_member_count(image: np.ndarray) -> int:
    """Count the portrait cards in the proportional Dofus group bar.

    Group cards form a short row of regularly spaced vertical separators just
    left of the health controls. Requiring a complete regular sequence avoids
    interpreting isolated spell or chat edges as a party roster.
    """
    height, width = image.shape[:2]
    x0, x1 = int(width * 0.20), int(width * 0.39)
    y0, y1 = int(height * 0.875), int(height * 0.98)
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return 0

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 120)
    column_scores = np.mean(edges > 0, axis=0)
    strong_columns = np.flatnonzero(column_scores >= 0.45)

    peak_columns: list[int] = []
    cluster: list[int] = []
    for column in strong_columns.tolist():
        if cluster and column - cluster[-1] > 5:
            peak_columns.append(
                max(cluster, key=lambda item: column_scores[item])
            )
            cluster = []
        cluster.append(column)
    if cluster:
        peak_columns.append(max(cluster, key=lambda item: column_scores[item]))

    minimum_spacing = width * 0.022
    maximum_spacing = width * 0.034
    best_card_count = 0
    for start_index in range(len(peak_columns)):
        card_count = 0
        previous = peak_columns[start_index]
        for column in peak_columns[start_index + 1:]:
            spacing = column - previous
            if minimum_spacing <= spacing <= maximum_spacing:
                card_count += 1
                previous = column
                best_card_count = max(best_card_count, card_count)
            elif spacing > maximum_spacing:
                break
    return best_card_count
