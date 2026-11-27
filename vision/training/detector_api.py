"""Replaceable detector interface for Phase 11 (framework-neutral; imports nothing heavy).

SalonOS code that needs "boxes of retail product units in a photo" should depend ONLY on this module. Any model
(torchvision Faster R-CNN today; RT-DETR, YOLOX, a hosted endpoint, ... later) is plugged in by registering a factory.
Inference stays separate from the Phase 12 agent layer and never touches stock: output is a list of detections, and any
inventory comparison made from it is a *proposed discrepancy* for a human to verify.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, Sequence


@dataclass(frozen=True)
class Detection:
    x0: float
    y0: float
    x1: float
    y1: float
    score: float
    label: str = 'product_unit'

    @property
    def area(self) -> float:
        return max(0.0, self.x1 - self.x0) * max(0.0, self.y1 - self.y0)


@dataclass(frozen=True)
class DetectorInfo:
    name: str            # e.g. 'torchvision-fasterrcnn-resnet50-fpn-v2'
    version: str         # model version / checkpoint id
    code_license: str    # licence of the inference/training code
    weights_license: str  # licence or provenance of the weights (see PHASE11_BASELINE_REPORT.md)
    classes: tuple[str, ...] = ('product_unit',)


class Detector(Protocol):
    info: DetectorInfo

    def detect(self, image, score_threshold: float = 0.5) -> Sequence[Detection]:
        """image: a PIL.Image (RGB). Returns detections in pixel coordinates of that image."""
        ...


_REGISTRY: dict[str, Callable[..., Detector]] = {}


def register(name: str):
    def deco(factory: Callable[..., Detector]):
        _REGISTRY[name] = factory
        return factory
    return deco


def create(name: str, **kwargs) -> Detector:
    if name not in _REGISTRY:
        raise KeyError('unknown detector %r; registered: %s' % (name, sorted(_REGISTRY)))
    return _REGISTRY[name](**kwargs)
