"""What the model sees on each call: frame layouts and zoomed crops.

The live model kept missing small things (a pig across a field, a log in the hotbar,
the hunger bar) because every call sent two whole frames squeezed to 1024 px wide.
A layout decides which images go out instead:

- ``baseline``: the original two frames at 1024 px, JPEG quality 80.
- ``sharp``: the same two frames at 1280 px, quality 90. Simple, about 60% more image
  tokens.
- ``focus``: the current frame at 1024 px, a zoom on the middle of the screen (where
  the crosshair is and what the player is looking at), a close-up of the game's HUD,
  and the previous frame small, for motion. About the same image tokens as baseline.

Crops are cut from the sharpest copy we have (``Frame.detail``, up to 1920 px), so a
zoom carries real pixels rather than an upscaled blur whenever the game runs above
1280 px. Every layout comes with captions that tell the model what each image is.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from .base import Frame
from .replay import downscale


@dataclass(frozen=True, slots=True)
class Region:
    """A crop in fractions of the frame: ``(x0, y0, x1, y1)`` with 0..1 coordinates.

    The crop is resized to a width between ``min_width`` and ``max_width``: small crops
    are enlarged so the model gets more image patches on small objects, big ones shrunk
    to keep tokens in check.
    """

    name: str
    caption: str
    box: tuple[float, float, float, float]
    min_width: int = 640
    max_width: int = 768


@dataclass(frozen=True, slots=True)
class FrameLayout:
    name: str
    frame_width: int = 1024  # the current frame
    jpeg_quality: int = 80
    history: int = 1  # earlier frames sent before the current one
    history_width: int = 1024
    center_zoom: bool = False
    hud_zoom: bool = False
    crop_quality: int = 90


LAYOUTS: dict[str, FrameLayout] = {
    "baseline": FrameLayout("baseline"),
    "sharp": FrameLayout("sharp", frame_width=1280, jpeg_quality=90, history_width=1280),
    "focus": FrameLayout(
        "focus",
        frame_width=1024,
        jpeg_quality=85,
        history_width=512,
        center_zoom=True,
        hud_zoom=True,
    ),
}
DEFAULT_LAYOUT = "baseline"

# The middle of the screen: the crosshair and whatever the player is looking at.
CENTER = Region(
    "center",
    "zoom on the middle of the screen (crosshair and what the player is looking at)",
    (0.34, 0.30, 0.66, 0.70),
    min_width=768,
    max_width=768,
)

# HUD close-ups per game, measured on 16:9 screenshots at default HUD settings.
# Unusual aspect ratios or HUD scales may need these adjusted; `gamesense-eval views`
# writes the crops out so they are easy to check on a real clip.
HUD_REGIONS: dict[str, tuple[Region, ...]] = {
    # Hotbar, hearts, hunger and armor sit together at the bottom centre.
    "minecraft": (
        Region(
            "hud",
            "HUD close-up: hotbar, hearts, hunger and armor",
            (0.27, 0.80, 0.73, 1.0),
            min_width=640,
            max_width=900,
        ),
    ),
    # Health, FP and stamina bars at the top left.
    "fromsoft_rpg": (
        Region(
            "hud",
            "HUD close-up: health, FP and stamina bars",
            (0.0, 0.0, 0.42, 0.13),
            min_width=640,
            max_width=800,
        ),
    ),
    # CS2 health, armor, ammo and money arrive exactly through Game State Integration,
    # so it gets no HUD crop; the centre zoom (distant enemies) matters more there.
}


@dataclass(frozen=True, slots=True)
class FrameViews:
    jpegs: list[bytes]
    captions: list[str]  # one per image, in order
    sizes: list[tuple[int, int]]  # (width, height) of each image as sent

    @property
    def guide(self) -> str:
        """One line for the prompt naming every image, e.g. 'Image 1: ...; Image 2: ...'."""
        return "; ".join(f"Image {i}: {c}" for i, c in enumerate(self.captions, start=1))


def layout_by_name(name: str) -> FrameLayout:
    try:
        return LAYOUTS[name]
    except KeyError:
        raise ValueError(
            f"unknown frame layout {name!r}; choose from {', '.join(LAYOUTS)}"
        ) from None


def regions_for(layout: FrameLayout, game_id: str | None) -> list[Region]:
    regions: list[Region] = []
    if layout.center_zoom:
        regions.append(CENTER)
    if layout.hud_zoom and game_id:
        regions.extend(HUD_REGIONS.get(game_id, ()))
    return regions


def crop(image: np.ndarray, region: Region) -> np.ndarray:
    height, width = image.shape[:2]
    x0, y0, x1, y1 = region.box
    left, right = round(x0 * width), max(round(x0 * width) + 1, round(x1 * width))
    top, bottom = round(y0 * height), max(round(y0 * height) + 1, round(y1 * height))
    piece = image[top:bottom, left:right]
    crop_w = piece.shape[1]
    target = min(max(crop_w, region.min_width), region.max_width)
    if target == crop_w:
        return piece
    scale = target / crop_w
    size = (target, max(1, round(piece.shape[0] * scale)))
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    return cv2.resize(piece, size, interpolation=interp)


def _jpeg(image: np.ndarray, quality: int) -> bytes:
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG encode failed")
    return bytes(buf.tobytes())


def build_views(
    frames: Sequence[Frame], layout: FrameLayout, game_id: str | None = None
) -> FrameViews:
    """Encode the images for one model call from the most recent ``frames`` (oldest first)."""
    if not frames:
        raise ValueError("no frames")
    current = frames[-1]
    earlier = list(frames[:-1])[-layout.history :] if layout.history > 0 else []
    images: list[tuple[np.ndarray, int, str]] = []
    for f in earlier:
        ago = current.timestamp - f.timestamp
        images.append(
            (
                downscale(f.image, layout.history_width),
                layout.jpeg_quality,
                f"earlier frame ({ago:.1f} s before the current one)",
            )
        )
    images.append(
        (downscale(current.image, layout.frame_width), layout.jpeg_quality, "current frame")
    )
    source = current.detail if current.detail is not None else current.image
    for region in regions_for(layout, game_id):
        caption = f"{region.caption}, current frame"
        images.append((crop(source, region), layout.crop_quality, caption))
    return FrameViews(
        jpegs=[_jpeg(img, q) for img, q, _ in images],
        captions=[c for _, _, c in images],
        sizes=[(int(img.shape[1]), int(img.shape[0])) for img, _, _ in images],
    )


def image_guide(layout: FrameLayout, views: FrameViews) -> str | None:
    """The prompt line that explains the images, or None for plain frame layouts.

    Layouts without crops send no guide, so ``baseline`` keeps the exact prompt the
    November evals were scored on.
    """
    if len(views.captions) <= frames_needed(layout):
        return None
    return (
        f"{views.guide}. Read small objects, items and HUD values from the close-ups; "
        "they show the same moment as the current frame."
    )


def frames_needed(layout: FrameLayout) -> int:
    return layout.history + 1


def patch_tokens(width: int, height: int, multiplier: float = 1.2, patch: int = 32) -> int:
    """Image input tokens on OpenAI's patch-billed models (GPT-5.6 Luna: 32 px, x1.2).

    Assumes the image is under the model's size limit, which every layout here is.
    """
    return math.ceil(math.ceil(width / patch) * math.ceil(height / patch) * multiplier)


def estimate_image_tokens(views: FrameViews) -> int:
    return sum(patch_tokens(w, h) for w, h in views.sizes)
