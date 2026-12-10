"""Locate the ready-to-play action on Ankama Launcher 2's Dofus page."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class Launcher2Button:
    click_x: int
    click_y: int
    play_score: float
    game_score: float
    account_score: float
    scale: float

    @property
    def confidence(self) -> float:
        return min(self.play_score, self.game_score, self.account_score)


def _read_variants(path: Path) -> tuple[np.ndarray, ...]:
    template = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if template is None:
        raise RuntimeError(f"Visual template is missing or unreadable: {path}")
    # Allow for differences in font rasterization and the height of the glow.
    return tuple(
        cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        for scale in (1.0, 0.94, 1.06, 0.88, 1.12)
    )


def _match(
    region: np.ndarray, variants: tuple[np.ndarray, ...], *, verify_words: bool = False
) -> tuple[float, int, int]:
    best = (0.0, 0, 0)
    for template in variants:
        height, width = template.shape
        if height > region.shape[0] or width > region.shape[1]:
            continue
        response = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(response)
        if verify_words and score > best[0]:
            # A matching prefix (e.g. "Dofus" on the Retro page) must not
            # compensate for a missing or different version or action label.
            patch = region[y : y + height, x : x + width]
            for segment in (slice(0, width // 3), slice(2 * width // 3, width)):
                local_score = cv2.matchTemplate(
                    patch[:, segment], template[:, segment], cv2.TM_CCOEFF_NORMED
                )
                score = min(score, float(local_score[0, 0]))
        if score > best[0]:
            best = (score, x + width // 2, y + height // 2)
    return best


class Launcher2Detector:
    def __init__(self, assets_dir: Path) -> None:
        self.play = _read_variants(assets_dir / "ankama2-play.png")
        self.game = _read_variants(assets_dir / "ankama2-dofus.png")
        self.account = _read_variants(assets_dir / "ankama2-account-arrow.png")
        self.warning = cv2.imread(str(assets_dir / "ankama2-warning.png"), cv2.IMREAD_GRAYSCALE)
        if self.warning is None:
            raise RuntimeError(f"Missing warning icon in {assets_dir}")
        self.ocr = None

    def has_instance_conflict(self, image: np.ndarray) -> bool:
        """Recognize the launcher's own 'already open' warning."""
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, (165, 100, 80), (179, 255, 255))
        red |= cv2.inRange(hsv, (0, 100, 80), (22, 255, 255))
        contours, _ = cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if h < 20 or not 1.10 < w / h < 1.40:
                continue
            if not 0.46 < cv2.contourArea(contour) / (w * h) < 0.74:
                continue
            icon = cv2.cvtColor(image[y : y + h, x : x + w], cv2.COLOR_BGR2GRAY)
            icon = cv2.resize(icon, self.warning.shape[::-1])
            if cv2.matchTemplate(icon, self.warning, cv2.TM_CCOEFF_NORMED)[0, 0] < 0.78:
                continue
            # The heading sits below the warning icon, above the explanation.
            title = image[
                y + int(1.70 * h) : y + int(2.35 * h),
                max(0, x - 4 * w) : x + 5 * w,
            ]
            if title.size and self._is_conflict_title(title):
                return True
        return False

    def _is_conflict_title(self, title: np.ndarray) -> bool:
        if self.ocr is None:
            from rapidocr import RapidOCR

            self.ocr = RapidOCR()
        enlarged = cv2.resize(title, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        result = self.ocr(enlarged)
        if not result.txts or not result.scores or min(result.scores) < 0.90:
            return False
        text = unicodedata.normalize("NFKD", " ".join(result.txts).casefold())
        text = "".join(c for c in text if not unicodedata.combining(c))
        title_text = " ".join(text.split()).strip(".! ")
        if title_text == "un launcher ankama est deja ouvert":
            return True
        pattern = r"(?:(?:an|another|the) )?ankama launcher is already (?:open|running)"
        return re.fullmatch(pattern, title_text) is not None

    def detect(self, image: np.ndarray) -> Launcher2Button | None:
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, (30, 18, 211), (63, 255, 255))
        contours, _ = cv2.findContours(green, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        found = None
        for contour in contours:
            x, y, width, height = cv2.boundingRect(contour)
            if height < 18 or not 2.2 <= width / height <= 6.0:
                continue
            if cv2.contourArea(contour) < 0.60 * width * height:
                continue
            button = self._check_controls(image, x, y, width, height)
            if button is not None:
                if found is not None:
                    return None
                found = button
        return found

    def _check_controls(
        self, image: np.ndarray, x: int, y: int, width: int, height: int
    ) -> Launcher2Button | None:
        # Normalize this candidate and its two neighbors to the reference
        # button height. All search regions are relative to the detected shape.
        scale = height / 93
        crop = image[y : y + 2 * height, x : x + int(2.5 * width)]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        context = cv2.resize(gray, None, fx=1 / scale, fy=1 / scale)
        w, h = round(width / scale), round(height / scale)
        left, top = int(0.20 * w), int(0.16 * h)
        label = context[top : int(0.84 * h), left : int(0.80 * w)]
        play_score, label_x, label_y = _match(label, self.play, verify_words=True)
        if play_score < 0.76:
            return None

        selector = context[h : 2 * h, : int(0.70 * w)]
        game_score, _, _ = _match(selector, self.game, verify_words=True)
        if game_score < 0.75:
            return None

        # The account selector's arrow is stable across accounts and teams.
        # The nearby account name and avatar are personalized.
        account = context[int(0.15 * h) : int(0.85 * h), int(1.20 * w) :]
        account_score, _, _ = _match(account, self.account)
        if account_score < 0.84:
            return None
        return Launcher2Button(
            x + round((left + label_x) * scale),
            y + round((top + label_y) * scale),
            play_score,
            game_score,
            account_score,
            scale,
        )
