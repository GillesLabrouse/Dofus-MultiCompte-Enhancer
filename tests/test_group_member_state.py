from pathlib import Path

import cv2
import numpy as np
import pytest

from group_vision import detect_group_member_count


# Generic icons cropped from the pending, partial and complete party frames.
CROWN, BOOT, OWN_BOOT, TILTED_HOURGLASS, UPRIGHT_HOURGLASS = range(5)
SWORD, CROSSED_SWORDS, COVERED_SWORD, COVERED_CROSSED_SWORDS = range(5, 9)


def party_window(statuses: list[int | None], own_index: int | None, scale: float) -> np.ndarray:
    icons = cv2.imread(str(Path(__file__).with_name("fixtures") / "party-status-icons.png"))
    window = np.full((1440, 2560, 3), 34, dtype=np.uint8)
    for index, status in enumerate(statuses):
        x = 642 + index * 75
        window[1287:1357, x - 45 : x - 39] = (231, 217, 255)
        if status is not None:
            window[1287:1311, x : x + 24] = icons[:, status * 24 : (status + 1) * 24]
        if index == own_index:
            # The artwork partly covers the last member's active buttons.
            sword, crossed = (COVERED_SWORD, COVERED_CROSSED_SWORDS) if index == 3 else (SWORD, CROSSED_SWORDS)
            window[1310:1334, x : x + 24] = icons[:, sword * 24 : (sword + 1) * 24]
            window[1333:1357, x : x + 24] = icons[:, crossed * 24 : (crossed + 1) * 24]
    return cv2.resize(window, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("scale", [1.0, 0.75])
@pytest.mark.parametrize(
    ("statuses", "own_index", "joined"),
    [
        ([CROWN, TILTED_HOURGLASS, UPRIGHT_HOURGLASS, TILTED_HOURGLASS], 0, 1),
        ([CROWN, BOOT, TILTED_HOURGLASS, UPRIGHT_HOURGLASS], 0, 2),
        ([CROWN, OWN_BOOT, UPRIGHT_HOURGLASS, TILTED_HOURGLASS], 1, 2),
        ([CROWN, BOOT, OWN_BOOT, BOOT], 2, 4),
        ([CROWN, None, OWN_BOOT, None], 2, 4),
        ([CROWN, None, BOOT, None], 3, 4),
        ([CROWN, BOOT, BOOT, BOOT], None, 0),
        ([BOOT, OWN_BOOT, BOOT], 1, 0),
    ],
)
def test_counts_only_confirmed_party_members(statuses, own_index, joined, scale) -> None:
    assert detect_group_member_count(party_window(statuses, own_index, scale)) == joined
