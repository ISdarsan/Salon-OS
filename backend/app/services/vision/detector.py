"""The detector behind a small interface. The real one runs in a separate process (torch stays out of the API); tests use
a fake. Detection never touches stock: it returns boxes, and everything after that is a proposal for a person."""

from __future__ import annotations

import json
import subprocess  # noqa: S404 (fixed argument list, no shell)
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import Settings
from app.services.vision.counting import Detection

LOW_SCORE_FLOOR = (
    0.05  # the process returns everything above this; the caller applies the real threshold
)
REPLY_TIMEOUT_S = 120.0


class DetectorError(Exception):
    """The detector could not produce boxes for a photo. Carries a short code only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Detected:
    width: int
    height: int
    detections: list[Detection]


class Detector(Protocol):
    version: str

    def detect(self, path: Path) -> Detected: ...

    def close(self) -> None: ...


class SubprocessDetector:
    """Long-lived detector process (the model loads once); one request at a time."""

    def __init__(self, python: str, detector_dir: str, checkpoint: str) -> None:
        self.version = (
            f"torchvision-fasterrcnn:{Path(checkpoint).parent.name}/{Path(checkpoint).name}"
        )
        script = Path(__file__).with_name("infer_server.py")
        self._proc = subprocess.Popen(  # noqa: S603
            [python, str(script), "--detector-dir", detector_dir, "--checkpoint", checkpoint],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        self._lock = threading.Lock()
        ready = self._read()
        if not ready.get("ready"):
            raise DetectorError("detector_start_failed")

    def _read(self) -> dict[str, object]:
        assert self._proc.stdout is not None  # noqa: S101
        line = self._proc.stdout.readline()
        if not line:
            raise DetectorError("detector_exited")
        data = json.loads(line)
        if not isinstance(data, dict):
            raise DetectorError("detector_bad_reply")
        return data

    def detect(self, path: Path) -> Detected:
        assert self._proc.stdin is not None  # noqa: S101
        with self._lock:
            if self._proc.poll() is not None:
                raise DetectorError("detector_exited")
            self._proc.stdin.write(json.dumps({"path": str(path)}) + "\n")
            self._proc.stdin.flush()
            reply = self._read()
        if "error" in reply:
            raise DetectorError("detector_failed")
        rows = reply["detections"]
        assert isinstance(rows, list)  # noqa: S101
        return Detected(
            int(reply["width"]),  # type: ignore[call-overload]
            int(reply["height"]),  # type: ignore[call-overload]
            [Detection(*map(float, r)) for r in rows],
        )

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._proc.kill()


def build_detector(settings: Settings) -> Detector | None:
    """None when vision is not configured (photos then wait in the queue; nothing is guessed)."""
    if not (settings.vision_python and settings.vision_detector_dir and settings.vision_checkpoint):
        return None
    if not Path(settings.vision_checkpoint).is_file():
        return None
    return SubprocessDetector(
        settings.vision_python, settings.vision_detector_dir, settings.vision_checkpoint
    )
