"""Photo quality gate: blur, light and framing, using Pillow only. A photo that fails is rejected with the reason and
never counted: a count from a blurry, dark or tiny photo would be a guess dressed as a measurement."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from PIL import Image, ImageFilter, ImageStat

from app.core.config import Settings

_LAPLACIAN = ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128)
_LONG_SIDE = (
    768  # sharpness is measured at a fixed size so it does not depend on the camera's resolution
)


@dataclass(frozen=True)
class Quality:
    sharpness: float
    brightness: float
    width: int
    height: int
    ok: bool
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["reasons"] = list(self.reasons)
        return data


def assess(image: Image.Image, settings: Settings) -> Quality:
    width, height = image.size
    gray = image.convert("L")
    scale = _LONG_SIDE / max(width, height)
    if scale < 1:
        gray = gray.resize((round(width * scale), round(height * scale)), Image.Resampling.LANCZOS)
    sharpness = float(ImageStat.Stat(gray.filter(_LAPLACIAN)).var[0])
    brightness = float(ImageStat.Stat(gray).mean[0])
    reasons: list[str] = []
    if sharpness < settings.vision_min_sharpness:
        reasons.append("too_blurry")
    if brightness < settings.vision_min_brightness:
        reasons.append("too_dark")
    if brightness > settings.vision_max_brightness:
        reasons.append("too_bright")
    if min(width, height) < settings.vision_min_side_px or max(width, height) > 5 * min(
        width, height
    ):
        reasons.append("bad_framing")  # too small to count products, or an extreme crop
    return Quality(
        round(sharpness, 1), round(brightness, 1), width, height, not reasons, tuple(reasons)
    )
