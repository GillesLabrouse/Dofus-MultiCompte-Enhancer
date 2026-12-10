from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from group_vision import detect_invitation_accept_button


def _notification():
    image = np.full((600, 1000, 3), 250, dtype=np.uint8)
    cv2.rectangle(image, (430, 165), (568, 231), (155, 125, 125), -1)
    cv2.rectangle(image, (435, 205), (497, 218), (195, 160, 160), -1)
    cv2.rectangle(image, (500, 205), (562, 218), (12, 208, 225), -1)
    return image


def _panel_ocr(header, action="ACCEPTER", *, on_right=True, header_score=0.98):
    def read(panel):
        height, width = panel.shape[:2]

        def box(x, y):
            return np.array([[x - 1, y - 1], [x + 1, y - 1],
                             [x + 1, y + 1], [x - 1, y + 1]])

        return SimpleNamespace(
            txts=(header, action),
            scores=(header_score, 0.99),
            boxes=(box(width * 0.5, height * 0.25),
                   box(width * (0.75 if on_right else 0.25), height * 0.85)),
        )

    return read


@pytest.mark.parametrize("header", [
    "Leader vous invite à rejoindre son groupe.",
    "Leader has invited you to join their party.",
])
def test_recognizes_the_expected_group_invitation_in_a_bright_panel(header):
    button = detect_invitation_accept_button(_notification(), _panel_ocr(header), inviter="Leader")
    assert button is not None
    assert (button.click_x, button.click_y) == (531, 212)


@pytest.mark.parametrize("ocr", [
    _panel_ocr("Other-Leader vous invite à rejoindre son groupe."),
    _panel_ocr("Leader vous invite à rejoindre sa guilde."),
    _panel_ocr("Leader vous invite à rejoindre son groupe.", "ACHETER"),
    _panel_ocr("Leader vous invite à rejoindre son groupe.", on_right=False),
    _panel_ocr("Leader vous invite à rejoindre son groupe.", header_score=0.6),
    None,
])
def test_action_requires_a_readable_group_invitation_and_matching_accept_control(ocr):
    assert detect_invitation_accept_button(_notification(), ocr, inviter="Leader") is None


def test_two_matching_notifications_do_not_produce_an_ambiguous_click():
    image = _notification()
    image[365:432, 430:569] = image[165:232, 430:569]
    ocr = _panel_ocr("Leader vous invite à rejoindre son groupe.")
    assert detect_invitation_accept_button(image, ocr, inviter="Leader") is None
