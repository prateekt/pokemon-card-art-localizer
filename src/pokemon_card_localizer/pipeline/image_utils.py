from __future__ import annotations

import io
from pathlib import Path

from pokemon_card_localizer.config import IMAGE_MAX_PIXELS

_pillow_checked = False
_pillow_available = False


def _check_pillow() -> bool:
    global _pillow_checked, _pillow_available
    if not _pillow_checked:
        try:
            import PIL  # noqa: F401

            _pillow_available = True
        except ImportError:
            _pillow_available = False
        _pillow_checked = True
    return _pillow_available


def load_image_bytes_for_model(image_path: Path) -> tuple[bytes, str]:
    """Return image bytes and mime type, downscaling large hires art to reduce Gemini latency/cost."""
    raw = image_path.read_bytes()
    if not _check_pillow() or IMAGE_MAX_PIXELS <= 0:
        mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
        return raw, mime

    from PIL import Image

    with Image.open(io.BytesIO(raw)) as img:
        img = img.convert("RGB")
        w, h = img.size
        max_dim = max(w, h)
        if max_dim > IMAGE_MAX_PIXELS:
            scale = IMAGE_MAX_PIXELS / max_dim
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88, optimize=True)
        return buf.getvalue(), "image/jpeg"
