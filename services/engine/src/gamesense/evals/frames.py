"""Rebuild what the live coach would have seen at a case's decision moment."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2

from ..capture import Frame
from ..capture.replay import make_frame
from ..capture.views import (
    LAYOUTS,
    FrameLayout,
    FrameViews,
    build_views,
    frames_needed,
    image_guide,
)
from ..perception import FastPath, Signals

# The judge always sees the same images whatever layout the model got, so scores
# from different layouts are comparable: the last two frames, sharp.
JUDGE_LAYOUT = FrameLayout("judge", frame_width=1280, jpeg_quality=90, history_width=1280)


@dataclass(frozen=True, slots=True)
class CaseFrames:
    jpegs: list[bytes]
    signals: Signals
    frame_times: list[float]
    guide: str | None = None  # prompt line naming each image (layouts with crops)
    sizes: list[tuple[int, int]] = field(default_factory=list)
    judge_jpegs: list[bytes] = field(default_factory=list)


def extract(
    clip: Path,
    start_s: float,
    end_s: float,
    *,
    sample_fps: float = 4.0,
    max_width: int = 1280,
    detail_width: int = 1920,
    layout: FrameLayout | None = None,
    game_id: str | None = None,
) -> CaseFrames:
    """Sample the clip from ``start_s`` to ``end_s`` like ``ReplaySource`` does.

    Every sampled frame goes through the fast path (so the signals match a live run),
    and the images for the model are built exactly as the live loop builds them.
    """
    layout = layout or LAYOUTS["baseline"]
    cap = cv2.VideoCapture(str(clip))
    if not cap.isOpened():
        raise FileNotFoundError(f"cannot open clip: {clip}")
    try:
        times: list[float] = []
        t = start_s
        step = 1.0 / sample_fps
        while t <= end_s + 1e-6:
            times.append(t)
            t += step
        fast = FastPath()
        frames: list[Frame] = []
        signals: Signals | None = None
        for i, ts in enumerate(times):
            cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
            ok, image = cap.read()
            if not ok:
                break
            frame = make_frame(i, ts, image, max_width, detail_width)
            signals = fast.update(frame)
            frames.append(frame)
        if signals is None:
            raise ValueError(f"no frames in {clip} between {start_s}s and {end_s}s")
        chosen = frames[-frames_needed(layout) :]
        views: FrameViews = build_views(chosen, layout, game_id)
        judge = build_views(frames[-frames_needed(JUDGE_LAYOUT) :], JUDGE_LAYOUT)
        return CaseFrames(
            jpegs=views.jpegs,
            signals=signals,
            frame_times=[f.timestamp for f in chosen],
            guide=image_guide(layout, views),
            sizes=views.sizes,
            judge_jpegs=judge.jpegs,
        )
    finally:
        cap.release()
