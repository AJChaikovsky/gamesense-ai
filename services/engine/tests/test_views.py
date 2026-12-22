from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from gamesense.capture import Frame, FrameRingBuffer
from gamesense.capture.replay import make_frame
from gamesense.capture.views import (
    CENTER,
    LAYOUTS,
    build_views,
    crop,
    estimate_image_tokens,
    frames_needed,
    image_guide,
    layout_by_name,
    patch_tokens,
    regions_for,
)
from gamesense.evals.frames import extract
from gamesense.providers.prompt import context_block
from gamesense.tools.make_sample_clip import make_clip


def _native(width: int = 1920, height: int = 1080) -> np.ndarray:
    """A frame with a one-pixel-wide white cross at the centre (a 'small object')."""
    image = np.zeros((height, width, 3), np.uint8)
    image[height // 2, width // 2 - 20 : width // 2 + 20] = 255
    image[height // 2 - 20 : height // 2 + 20, width // 2] = 255
    return image


def test_make_frame_keeps_a_sharp_copy_only_when_useful() -> None:
    f = make_frame(0, 1.0, _native(), max_width=1280, detail_width=1920)
    assert f.width == 1280
    assert f.detail is not None and f.detail.shape[1] == 1920
    assert make_frame(0, 1.0, _native(), 1280, 0).detail is None
    assert make_frame(0, 1.0, _native(1280, 720), 1280, 1920).detail is None  # nothing to gain


def test_ring_buffer_keeps_detail_on_the_newest_frame_only() -> None:
    buf = FrameRingBuffer(capacity=4)
    for i in range(3):
        buf.append(make_frame(i, float(i), _native(), 1280, 1920))
    frames = buf.last(3)
    assert [f.detail is not None for f in frames] == [False, False, True]
    assert buf.get("f0") is not None  # replacing the frame kept it findable by id


def test_layouts_and_frames_needed() -> None:
    assert set(LAYOUTS) == {"baseline", "sharp", "focus"}
    assert all(frames_needed(layout) == 2 for layout in LAYOUTS.values())
    with pytest.raises(ValueError, match="unknown frame layout"):
        layout_by_name("nope")


def test_baseline_matches_the_original_two_frames() -> None:
    frames = [make_frame(i, i * 0.25, _native(), 1280) for i in range(3)]
    views = build_views(frames, LAYOUTS["baseline"], "minecraft")
    assert views.sizes == [(1024, 576), (1024, 576)]
    assert views.captions[-1] == "current frame"
    assert image_guide(LAYOUTS["baseline"], views) is None  # prompt unchanged


def test_focus_sends_frame_zoom_and_hud_with_captions() -> None:
    frames = [make_frame(i, i * 0.25, _native(), 1280, 1920) for i in range(2)]
    views = build_views(frames, LAYOUTS["focus"], "minecraft")
    assert views.sizes[0] == (512, 288)  # earlier frame, small
    assert views.sizes[1] == (1024, 576)  # current frame
    assert views.sizes[2][0] == 768  # centre zoom
    assert len(views.jpegs) == 4 and "hotbar" in views.captions[3]
    assert views.captions[0].startswith("earlier frame (0.2")
    guide = image_guide(LAYOUTS["focus"], views)
    assert guide is not None and "Image 3: zoom on the middle" in guide
    # About the same image tokens as baseline (2 x 1024x576 = 1384 on Luna).
    assert estimate_image_tokens(views) < 1.4 * 1384


def test_focus_without_a_hud_region_still_zooms() -> None:
    assert [r.name for r in regions_for(LAYOUTS["focus"], "cs2")] == ["center"]
    assert [r.name for r in regions_for(LAYOUTS["focus"], "minecraft")] == ["center", "hud"]
    assert regions_for(LAYOUTS["sharp"], "minecraft") == []


def test_zoom_uses_the_sharp_copy() -> None:
    sharp = make_frame(0, 0.0, _native(), 1280, 1920)
    soft = Frame(id="f0", index=0, timestamp=0.0, image=sharp.image)
    # The one-pixel line survives at full brightness only in the crop cut from detail.
    assert crop(sharp.detail, CENTER).max() > crop(soft.image, CENTER).max()  # type: ignore[arg-type]


def test_crop_size_limits() -> None:
    piece = crop(_native(1280, 720), CENTER)
    assert piece.shape[1] == 768 and piece.shape[0] == round(288 * 768 / 410)


def test_patch_tokens() -> None:
    assert patch_tokens(1024, 576) == 692
    assert patch_tokens(1024, 1024) == 1229  # OpenAI's worked example


def test_context_block_lists_images() -> None:
    text = context_block(
        recent_tips=[],
        last_activity=None,
        last_observations=[],
        seconds_since_last_tip=None,
        images="Image 1: current frame",
    )
    assert "- Images in this request: Image 1: current frame" in text


def test_extract_builds_layout_views_and_judge_frames(tmp_path: Path) -> None:
    clip = tmp_path / "c.mp4"
    make_clip(clip, seconds=3.0, fps=10)
    focus = extract(clip, 0.0, 2.0, layout=LAYOUTS["focus"], game_id="minecraft")
    base = extract(clip, 0.0, 2.0)
    assert len(focus.jpegs) == 4 and focus.guide
    assert len(base.jpegs) == 2 and base.guide is None
    # The judge gets the same two sharp frames whatever the layout.
    assert focus.judge_jpegs == base.judge_jpegs and len(base.judge_jpegs) == 2
    w = int(cv2.imdecode(np.frombuffer(base.judge_jpegs[0], np.uint8), cv2.IMREAD_COLOR).shape[1])
    assert w <= 1280
