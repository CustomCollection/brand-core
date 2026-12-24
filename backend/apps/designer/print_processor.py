"""
Dedicated Print Image Upscaling & Downscaling Pipeline.

Prepares every placed placement artwork to exact physical 300 DPI specifications
before uploading to AWS S3 and submitting to Qikink:
  - Pluggable BaseUpscaler interface (swappable to Real-ESRGAN API via config)
  - Alpha-safe progressive <=2x LANCZOS upscaling + subtle UnsharpMask (HighQualityLocalUpscaler)
  - Clean LANCZOS downscaling when high-res uploads exceed 300 DPI target pixels
  - Proportional physical inch adjustment after empty transparent outer margin trimming
  - 24.5 MB Qikink 25 MB guardrail with graceful DPI step-down (300 -> ... -> 150 DPI)
  - Composite mockup optimization (<= 1200 px, < 1.5 MB)
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
import io
from importlib import import_module

import numpy as np
from django.conf import settings
from PIL import Image, ImageFilter

MAX_PRINT_FILE_BYTES = 24_500_000  # 24.5 MB (safely under Qikink 25 MB limit)
QIKINK_MAX_PRINT_WIDTH_INCHES = 14.0
QIKINK_MAX_PRINT_HEIGHT_INCHES = 18.0
DPI_STEP_DOWN_LADDER = (300, 270, 240, 210, 180, 150)


@dataclass
class PrintReadyResult:
    png_bytes: bytes
    width_px: int
    height_px: int
    width_inches: float
    height_inches: float
    actual_dpi: int
    file_size_bytes: int
    operation: str  # "upscaled" | "downscaled" | "exact"


def _premultiplied_resize_rgba(image: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """
    Resize an RGBA image using premultiplied alpha float channels (`F` mode + LANCZOS)
    so semi-transparent edges never suffer dark or white fringe halos.
    """
    rgba = image.convert("RGBA")
    if rgba.size == target_size:
        return rgba

    arr = np.asarray(rgba, dtype=np.float32)
    alpha = arr[..., 3] / 255.0
    pm_r = arr[..., 0] * alpha
    pm_g = arr[..., 1] * alpha
    pm_b = arr[..., 2] * alpha

    tw, th = target_size
    r_res = np.asarray(Image.fromarray(pm_r, mode="F").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32)
    g_res = np.asarray(Image.fromarray(pm_g, mode="F").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32)
    b_res = np.asarray(Image.fromarray(pm_b, mode="F").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32)
    a_res = np.asarray(
        Image.fromarray(arr[..., 3], mode="F").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32
    )

    a_clipped = np.clip(a_res, 0.0, 255.0)
    a_norm = a_clipped / 255.0
    safe_a = np.where(a_norm > 1e-4, a_norm, 1.0)

    out_r = np.where(a_norm > 1e-4, np.clip(r_res / safe_a, 0.0, 255.0), 0.0)
    out_g = np.where(a_norm > 1e-4, np.clip(g_res / safe_a, 0.0, 255.0), 0.0)
    out_b = np.where(a_norm > 1e-4, np.clip(b_res / safe_a, 0.0, 255.0), 0.0)

    out_arr = np.stack([out_r, out_g, out_b, a_clipped], axis=-1).round().astype(np.uint8)
    return Image.fromarray(out_arr, mode="RGBA")


class BaseUpscaler(ABC):
    """Pluggable upscaler interface (local progressive LANCZOS or external super-resolution)."""

    @abstractmethod
    def upscale(self, image: Image.Image, target_size: tuple[int, int]) -> Image.Image:
        """Upscale `image` to `target_size` (width, height) while preserving RGBA cleanliness."""


class HighQualityLocalUpscaler(BaseUpscaler):
    """
    Default local upscaler:
      - Progressive <=2x steps with alpha-safe premultiplied LANCZOS resampling
      - Subtle UnsharpMask applied only to RGB channels so edges stay crisp without alpha halos
    """

    def upscale(self, image: Image.Image, target_size: tuple[int, int]) -> Image.Image:
        rgba = image.convert("RGBA")
        tw, th = max(1, int(target_size[0])), max(1, int(target_size[1]))
        if rgba.width >= tw and rgba.height >= th:
            return rgba if rgba.size == (tw, th) else _premultiplied_resize_rgba(rgba, (tw, th))

        current = rgba
        while current.width < tw or current.height < th:
            next_w = min(tw, max(current.width + 1, current.width * 2)) if current.width < tw else tw
            next_h = min(th, max(current.height + 1, current.height * 2)) if current.height < th else th
            current = _premultiplied_resize_rgba(current, (next_w, next_h))

        # Apply subtle UnsharpMask strictly to RGB (never ringing/haloing the alpha channel)
        r, g, b, a = current.split()
        rgb = Image.merge("RGB", (r, g, b)).filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=70, threshold=3)
        )
        ur, ug, ub = rgb.split()
        return Image.merge("RGBA", (ur, ug, ub, a))


def get_upscaler() -> BaseUpscaler:
    """Resolve configured upscaler backend or default to HighQualityLocalUpscaler."""
    dotted_path = getattr(settings, "PRINT_UPSCALER_CLASS", "")
    if dotted_path:
        module_path, cls_name = dotted_path.rsplit(".", 1)
        cls = getattr(import_module(module_path), cls_name)
        return cls()
    return HighQualityLocalUpscaler()


def _encode_png_with_dpi(image: Image.Image, dpi: int, compress_level: int = 4, optimize: bool = False) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", dpi=(dpi, dpi), optimize=optimize, compress_level=compress_level)
    return buf.getvalue()


def prepare_print_png(
    design_file,
    target_width_inches: float | None = None,
    target_height_inches: float | None = None,
    max_width_inches: float | None = None,
    max_height_inches: float | None = None,
    upscaler: BaseUpscaler | None = None,
) -> PrintReadyResult:
    """
    Prepare placement artwork as a trimmed, exact-300-DPI transparent PNG <= 24.5 MB.
    """
    if isinstance(design_file, Image.Image):
        raw_img = design_file.convert("RGBA")
    else:
        if hasattr(design_file, "seek"):
            design_file.seek(0)
        raw_img = Image.open(design_file).convert("RGBA")

    raw_w, raw_h = raw_img.size
    bbox = raw_img.getbbox()
    if not bbox:
        raise ValueError("Exported print artwork contains no visible pixels.")

    trimmed_img = raw_img.crop(bbox)
    trim_w, trim_h = trimmed_img.size

    if target_width_inches and target_height_inches and raw_w > 0 and raw_h > 0:
        phys_w = float(target_width_inches) * (trim_w / raw_w)
        phys_h = float(target_height_inches) * (trim_h / raw_h)
    else:
        phys_w = trim_w / 300.0
        phys_h = trim_h / 300.0

    phys_w = max(0.1, phys_w)
    phys_h = max(0.1, phys_h)
    eff_max_w = (
        min(float(max_width_inches), QIKINK_MAX_PRINT_WIDTH_INCHES)
        if max_width_inches
        else QIKINK_MAX_PRINT_WIDTH_INCHES
    )
    eff_max_h = (
        min(float(max_height_inches), QIKINK_MAX_PRINT_HEIGHT_INCHES)
        if max_height_inches
        else QIKINK_MAX_PRINT_HEIGHT_INCHES
    )
    scale_cap = min(1.0, eff_max_w / phys_w, eff_max_h / phys_h)
    if scale_cap < 1.0:
        phys_w *= scale_cap
        phys_h *= scale_cap

    final_w_in = round(phys_w, 2)
    final_h_in = round(phys_h, 2)

    target_w_300 = max(1, round(final_w_in * 300.0))
    target_h_300 = max(1, round(final_h_in * 300.0))

    active_upscaler = upscaler or get_upscaler()

    if trim_w < target_w_300 or trim_h < target_h_300:
        operation = "upscaled"
        base_300_img = active_upscaler.upscale(trimmed_img, (target_w_300, target_h_300))
    elif trim_w > target_w_300 or trim_h > target_h_300:
        operation = "downscaled"
        base_300_img = _premultiplied_resize_rgba(trimmed_img, (target_w_300, target_h_300))
    else:
        operation = "exact"
        base_300_img = trimmed_img

    for dpi in DPI_STEP_DOWN_LADDER:
        if dpi == 300:
            candidate_img = base_300_img
        else:
            step_w = max(1, round(final_w_in * dpi))
            step_h = max(1, round(final_h_in * dpi))
            candidate_img = _premultiplied_resize_rgba(base_300_img, (step_w, step_h))

        # Fast level-4 PNG encode (~3-5x faster on CPU); only fall back to level-9 if > 24.5 MB
        png_bytes = _encode_png_with_dpi(candidate_img, dpi, compress_level=4, optimize=False)
        if len(png_bytes) > MAX_PRINT_FILE_BYTES:
            png_bytes = _encode_png_with_dpi(candidate_img, dpi, compress_level=9, optimize=True)
        if len(png_bytes) <= MAX_PRINT_FILE_BYTES:
            return PrintReadyResult(
                png_bytes=png_bytes,
                width_px=candidate_img.width,
                height_px=candidate_img.height,
                width_inches=final_w_in,
                height_inches=final_h_in,
                actual_dpi=dpi,
                file_size_bytes=len(png_bytes),
                operation=operation,
            )

    raise ValueError("Exported print file exceeds 24.5 MB limit even at minimum 150 DPI.")


def optimize_mockup_image(
    mockup_file,
    max_dim: int = 1200,
    max_bytes: int = 1_500_000,
) -> tuple[bytes, str]:
    """
    Resize composite garment mockup preview cleanly to max 1200px and < 1.5 MB.
    Returns (bytes, content_type).
    """
    if isinstance(mockup_file, Image.Image):
        img = mockup_file.convert("RGBA")
    else:
        if hasattr(mockup_file, "seek"):
            mockup_file.seek(0)
        img = Image.open(mockup_file).convert("RGBA")

    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / max(w, h)
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)

    png_buf = io.BytesIO()
    img.save(png_buf, format="PNG", optimize=False, compress_level=4)
    png_bytes = png_buf.getvalue()
    if len(png_bytes) > max_bytes:
        png_buf = io.BytesIO()
        img.save(png_buf, format="PNG", optimize=True, compress_level=9)
        png_bytes = png_buf.getvalue()
    if len(png_bytes) <= max_bytes:
        return png_bytes, "image/png"

    # Fall back to JPEG composite over white if lossless PNG still exceeds 1.5 MB
    bg = Image.new("RGB", img.size, (255, 255, 255))
    bg.paste(img, mask=img.split()[3])
    for quality in (88, 80, 72):
        jpg_buf = io.BytesIO()
        bg.save(jpg_buf, format="JPEG", quality=quality, optimize=True)
        jpg_bytes = jpg_buf.getvalue()
        if len(jpg_bytes) <= max_bytes or quality == 72:
            return jpg_bytes, "image/jpeg"
    return png_bytes, "image/png"
