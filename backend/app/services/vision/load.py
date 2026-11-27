"""Keep the shelf detector busy in the background, for the latency measurement only (never used by the product).

`tests/live/test_live_scenarios.py` starts `background_inference` in a thread while the scenarios run, so the measured
scenario times include the language model and the vision model sharing the machine (one GPU, or one CPU)."""

from __future__ import annotations

import os
import threading
from pathlib import Path

from app.services.vision.detector import DetectorError, SubprocessDetector

REPO = Path(__file__).resolve().parents[4]
DEFAULTS = {
    "python": REPO / "datasets" / ".venv-cv" / "Scripts" / "python.exe",
    "detector_dir": REPO / "datasets" / "phase11",
    "checkpoint": REPO
    / "datasets"
    / "shelf_v1"
    / "detector_v1"
    / "runs"
    / "baseline2"
    / "final.pt",
    "images": REPO / "datasets" / "shelf_v1" / "detector_v1" / "images" / "val",
}


def _path(name: str) -> Path:
    return Path(os.environ.get(f"LIVE_VISION_{name.upper()}", str(DEFAULTS[name])))


def background_inference(stop: threading.Event, counter: list[int] | None = None) -> None:
    """Run the detector over the local validation photos in a loop until `stop` is set. Counts finished images."""
    images = sorted(_path("images").glob("*.jpg"))
    if not images:
        return
    detector = SubprocessDetector(
        str(_path("python")), str(_path("detector_dir")), str(_path("checkpoint"))
    )
    try:
        while not stop.is_set():
            for image in images:
                if stop.is_set():
                    break
                try:
                    detector.detect(image)
                except DetectorError:
                    return
                if counter is not None:
                    counter[0] += 1
    finally:
        detector.close()
