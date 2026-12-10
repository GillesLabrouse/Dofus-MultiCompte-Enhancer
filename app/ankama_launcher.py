"""Start Dofus using the preferred installed Ankama launcher."""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from chat_vision import (
    capture_window,
    click_screen,
    get_client_geometry,
    window_owns_screen_point,
)
from launcher_discovery import (
    DEFAULT_LAUNCHER as DEFAULT_LAUNCHER,
    LauncherKind,
    ensure_launcher_window,
    is_launcher_window,
    restart_after_instance_conflict,
    show_dofus_page,
)
from launcher2_vision import Launcher2Button, Launcher2Detector


DEFAULT_ASSETS = Path(__file__).with_name("assets")
PLAY_BUTTON_SCALES = tuple(float(value) for value in np.linspace(0.65, 1.45, 17))
FAST_PLAY_BUTTON_SCALES = (1.0, 0.9, 1.1, 0.8, 1.25)
LAUNCHER_CAPTURE_SETTLE = 0.04
MINIMUM_POLL_INTERVAL = 0.12
FULL_SCALE_SCAN_INTERVAL = 1.0


@dataclass(frozen=True)
class TemplateMatch:
    x: int
    y: int
    width: int
    height: int
    score: float
    scale: float

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2


@dataclass(frozen=True)
class PlayButton:
    click_x: int
    click_y: int
    text_score: float
    people_score: float
    scale: float

    @property
    def confidence(self) -> float:
        return min(self.text_score, self.people_score)


@dataclass(frozen=True)
class LaunchResult:
    window_title: str
    button: PlayButton | Launcher2Button
    clicked: bool
    waited_seconds: float
    executable: Path


def load_template(path: Path) -> np.ndarray:
    template = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if template is None:
        raise RuntimeError(f"Visual template is missing or unreadable: {path}")
    return template


def prepare_multiscale_template(
    template: np.ndarray,
    scales: tuple[float, ...],
) -> tuple[tuple[np.ndarray, float], ...]:
    """Resize and edge-filter a template once for repeated live scans."""
    prepared: list[tuple[np.ndarray, float]] = []
    for scale in scales:
        width = max(8, int(round(template.shape[1] * scale)))
        height = max(8, int(round(template.shape[0] * scale)))
        interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        resized = cv2.resize(template, (width, height), interpolation=interpolation)
        edges = cv2.Canny(cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY), 60, 160)
        prepared.append((edges, scale))
    return tuple(prepared)


def select_prepared_scales(
    prepared: tuple[tuple[np.ndarray, float], ...],
    scales: tuple[float, ...],
) -> tuple[tuple[np.ndarray, float], ...]:
    """Select cached variants without resizing or edge-filtering them again."""
    return tuple(
        variant
        for variant in prepared
        if any(abs(variant[1] - scale) < 0.001 for scale in scales)
    )


def best_multiscale_match(
    image: np.ndarray,
    template: np.ndarray,
    *,
    scales: tuple[float, ...],
    image_edges: np.ndarray | None = None,
    prepared_template: tuple[tuple[np.ndarray, float], ...] | None = None,
) -> TemplateMatch | None:
    if image_edges is None:
        image_gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        image_edges = cv2.Canny(image_gray, 60, 160)
    prepared = prepared_template or prepare_multiscale_template(template, scales)
    best: TemplateMatch | None = None

    for edges, scale in prepared:
        height, width = edges.shape[:2]
        if width >= image.shape[1] or height >= image.shape[0]:
            continue
        response = cv2.matchTemplate(image_edges, edges, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(response)
        match = TemplateMatch(location[0], location[1], width, height, float(score), scale)
        if best is None or match.score > best.score:
            best = match
    return best


def detect_play_button(
    image: np.ndarray,
    people_template: np.ndarray,
    text_template: np.ndarray,
    *,
    threshold: float = 0.68,
    prepared_people: tuple[tuple[np.ndarray, float], ...] | None = None,
    prepared_text: tuple[tuple[np.ndarray, float], ...] | None = None,
) -> PlayButton | None:
    height, width = image.shape[:2]
    # The game card and its button are in the upper-left area.
    search = image[: int(height * 0.58), : int(width * 0.40)]
    search_edges = cv2.Canny(cv2.cvtColor(search, cv2.COLOR_BGR2GRAY), 60, 160)
    text = best_multiscale_match(
        search,
        text_template,
        scales=PLAY_BUTTON_SCALES,
        image_edges=search_edges,
        prepared_template=prepared_text,
    )
    people = best_multiscale_match(
        search,
        people_template,
        scales=PLAY_BUTTON_SCALES,
        image_edges=search_edges,
        prepared_template=prepared_people,
    )
    if text is None or people is None:
        return None
    if text.score < threshold or people.score < threshold:
        return None

    text_x, text_y = text.center
    people_x, people_y = people.center
    average_scale = (text.scale + people.scale) / 2.0

    # The character icon must be on the left, inside the same button.
    horizontal_gap = text_x - people_x
    vertical_gap = abs(text_y - people_y)
    if not (70 * average_scale <= horizontal_gap <= 220 * average_scale):
        return None
    if vertical_gap > 35 * average_scale:
        return None

    # Validate the white button background around the label.
    radius_x = max(12, int(32 * text.scale))
    radius_y = max(8, int(18 * text.scale))
    x0, x1 = max(0, text_x - radius_x), min(search.shape[1], text_x + radius_x)
    y0, y1 = max(0, text_y - radius_y), min(search.shape[0], text_y + radius_y)
    patch = search[y0:y1, x0:x1]
    if patch.size == 0 or float(np.mean(patch)) < 175:
        return None

    return PlayButton(
        click_x=text_x,
        click_y=text_y,
        text_score=text.score,
        people_score=people.score,
        scale=average_scale,
    )


class LegacyDetector:
    def __init__(self, assets_dir: Path) -> None:
        self.people = load_template(assets_dir / "ankama-play-people.png")
        self.text = load_template(assets_dir / "ankama-play-text.png")
        self.people_scales = prepare_multiscale_template(self.people, PLAY_BUTTON_SCALES)
        self.text_scales = prepare_multiscale_template(self.text, PLAY_BUTTON_SCALES)
        self.fast_people = select_prepared_scales(self.people_scales, FAST_PLAY_BUTTON_SCALES)
        self.fast_text = select_prepared_scales(self.text_scales, FAST_PLAY_BUTTON_SCALES)
        self.last_full_scan = float("-inf")

    def detect(self, image: np.ndarray) -> PlayButton | None:
        button = detect_play_button(
            image, self.people, self.text,
            prepared_people=self.fast_people,
            prepared_text=self.fast_text,
        )
        now = time.monotonic()
        if button is None and now - self.last_full_scan >= FULL_SCALE_SCAN_INTERVAL:
            self.last_full_scan = now
            button = detect_play_button(
                image, self.people, self.text,
                prepared_people=self.people_scales, prepared_text=self.text_scales,
            )
        return button


def save_button_diagnostic(
    image: np.ndarray, button: PlayButton | Launcher2Button, path: Path
) -> None:
    diagnostic = image.copy()
    cv2.circle(diagnostic, (button.click_x, button.click_y), 14, (0, 0, 255), 4)
    cv2.putText(
        diagnostic,
        f"JOUER {button.confidence:.0%}",
        (max(0, button.click_x - 80), max(25, button.click_y - 25)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (0, 255, 0),
        2,
        cv2.LINE_AA,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), diagnostic):
        raise RuntimeError(f"Could not save the diagnostic image to {path}")


def launch_dofus(
    *,
    launcher_path: Path | None = None,
    assets_dir: Path = DEFAULT_ASSETS,
    wait_timeout: float = 2700.0,
    poll_interval: float = 0.20,
    dry_run: bool = False,
    diagnostic_path: Path | None = None,
) -> LaunchResult:
    """Open the launcher, wait for PLAY, and click it exactly once."""
    start = time.monotonic()
    window = ensure_launcher_window(launcher_path)
    detector = (
        Launcher2Detector(assets_dir) if window.kind is LauncherKind.MODERN
        else LegacyDetector(assets_dir)
    )
    deadline = time.monotonic() + wait_timeout
    page_request_time = time.monotonic() + 4.0
    previous_point = None
    last_message = 0.0
    last_conflict_check = float("-inf")
    restarted = False

    while time.monotonic() < deadline:
        image, origin_x, origin_y = capture_window(
            window.hwnd,
            settle_delay=LAUNCHER_CAPTURE_SETTLE,
        )
        button = detector.detect(image)
        if button is not None:
            if window.kind is LauncherKind.MODERN:
                # The layout can rescale while the launcher finishes opening.
                point = (origin_x + button.click_x, origin_y + button.click_y)
                stable = previous_point and all(
                    abs(a - b) <= 2 for a, b in zip(previous_point, point)
                )
                previous_point = point
                if not stable:
                    time.sleep(MINIMUM_POLL_INTERVAL)
                    continue
            if diagnostic_path is not None:
                save_button_diagnostic(image, button, diagnostic_path)
            if not is_launcher_window(window):
                raise RuntimeError("The selected launcher window changed during detection.")
            captured_geometry = (origin_x, origin_y, image.shape[1], image.shape[0])
            if get_client_geometry(window.hwnd) != captured_geometry:
                continue  # The window moved or resized. Scan its new client area.
            screen_x = origin_x + button.click_x
            screen_y = origin_y + button.click_y
            if not window_owns_screen_point(window.hwnd, screen_x, screen_y):
                raise RuntimeError("Another window is covering the launcher's PLAY button.")
            if not dry_run:
                click_screen(screen_x, screen_y)
            return LaunchResult(
                window_title=window.title,
                button=button,
                clicked=not dry_run,
                waited_seconds=time.monotonic() - start,
                executable=window.executable,
            )

        previous_point = None
        now = time.monotonic()
        if isinstance(detector, Launcher2Detector) and now - last_conflict_check >= 2.0:
            last_conflict_check = now
            if detector.has_instance_conflict(image):
                if restarted:
                    raise RuntimeError("Ankama Launcher 2 still reports another launcher is running.")
                window = restart_after_instance_conflict(window)
                restarted = True
                page_request_time = float("inf")  # The restart includes the game page URI.
                continue
            if now >= page_request_time:
                # The existing window may be on the home page or another game.
                show_dofus_page(window)
                page_request_time = float("inf")
        if now - last_message >= 30:
            elapsed = now - start
            print(f"PLAY unavailable after {elapsed:.0f}s; an update may be running, waiting...")
            last_message = now
        time.sleep(max(MINIMUM_POLL_INTERVAL, poll_interval))

    raise TimeoutError(f"The PLAY button did not appear within {wait_timeout:.0f} seconds.")


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher-path", type=Path, help="override automatic launcher selection")
    parser.add_argument("--assets-dir", type=Path, default=DEFAULT_ASSETS)
    parser.add_argument("--image", type=Path, help="test a screenshot without opening the launcher")
    parser.add_argument("--timeout", type=float, default=2700.0, help="maximum wait time in seconds")
    parser.add_argument("--poll", type=float, default=0.20, help="polling interval")
    parser.add_argument("--dry-run", action="store_true", help="detect without clicking")
    parser.add_argument("--diagnostic", type=Path, help="save the annotated detection image")
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()
    if args.image is not None:
        image = cv2.imread(str(args.image), cv2.IMREAD_COLOR)
        if image is None:
            print(f"Could not read the image at {args.image}")
            return 2
        try:
            # Custom asset folders from the original launcher contain only its templates.
            button = None
            if (args.assets_dir / "ankama2-play.png").is_file():
                button = Launcher2Detector(args.assets_dir).detect(image)
            if button is None:
                button = LegacyDetector(args.assets_dir).detect(image)
        except RuntimeError as error:
            print(str(error))
            return 2
        if button is None:
            print("PLAY button was not detected in the screenshot.")
            return 1
        if args.diagnostic is not None:
            save_button_diagnostic(image, button, args.diagnostic)
        print(
            f"PLAY button detected at ({button.click_x},{button.click_y}), "
            f"confidence {button.confidence:.0%}. No action was performed."
        )
        return 0

    try:
        result = launch_dofus(
            launcher_path=args.launcher_path,
            assets_dir=args.assets_dir,
            wait_timeout=args.timeout,
            poll_interval=args.poll,
            dry_run=args.dry_run,
            diagnostic_path=args.diagnostic,
        )
    except (RuntimeError, TimeoutError) as error:
        print(str(error))
        return 1

    action = "detected without clicking" if not result.clicked else "clicked"
    print(
        f"PLAY button {action} in {result.window_title!r} ({result.executable.name}) "
        f"at client ({result.button.click_x}, {result.button.click_y}) after "
        f"{result.waited_seconds:.1f}s (confidence {result.button.confidence:.0%})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
