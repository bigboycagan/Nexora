"""Screen capture and coordinate mapping."""

from __future__ import annotations

import base64
import ctypes
import io
import sys
from dataclasses import dataclass

from PIL import Image

IS_WINDOWS = sys.platform == "win32"


def make_dpi_aware() -> None:
    """Use physical pixels everywhere so screenshot and mouse coordinates agree on HiDPI screens."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def exclude_window_from_capture(hwnd: int) -> bool:
    """Hide our own overlay from screenshots (Windows 10 2004+). Returns True on success."""
    if not IS_WINDOWS or not hwnd:
        return False
    WDA_EXCLUDEFROMCAPTURE = 0x11
    try:
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


@dataclass
class Frame:
    """A screenshot as sent to the model, plus what is needed to map points back to the screen."""

    image: Image.Image
    left: int  # monitor origin in physical pixels
    top: int
    scale: float  # model pixels = screen pixels * scale

    @property
    def width(self) -> int:
        return self.image.width

    @property
    def height(self) -> int:
        return self.image.height

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        x = min(max(x, 0), self.width - 1)
        y = min(max(y, 0), self.height - 1)
        return int(round(self.left + x / self.scale)), int(round(self.top + y / self.scale))

    def to_model(self, sx: float, sy: float) -> tuple[int, int]:
        return int(round((sx - self.left) * self.scale)), int(round((sy - self.top) * self.scale))

    def png_base64(self) -> str:
        buf = io.BytesIO()
        self.image.save(buf, format="PNG", optimize=False)
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def jpeg_base64(self, quality: int = 80) -> str:
        buf = io.BytesIO()
        self.image.convert("RGB").save(buf, format="JPEG", quality=quality)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def fit_scale(width: int, height: int, max_side: int) -> float:
    longest = max(width, height)
    return 1.0 if longest <= max_side else max_side / longest


class ScreenCapturer:
    def __init__(self, monitor: int = 1, max_side: int = 1366):
        import mss

        factory = getattr(mss, "MSS", None) or mss.mss  # mss>=10 renamed the class
        self._mss = factory()
        mons = self._mss.monitors
        self.monitor_index = monitor if 0 <= monitor < len(mons) else 1
        self.max_side = max_side

    @property
    def monitor(self) -> dict:
        return self._mss.monitors[self.monitor_index]

    def grab(self, draw_cursor: bool = True) -> Frame:
        mon = self.monitor
        raw = self._mss.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        scale = fit_scale(img.width, img.height, self.max_side)
        if scale != 1.0:
            img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
        frame = Frame(image=img, left=mon["left"], top=mon["top"], scale=scale)
        if draw_cursor:
            _draw_cursor(frame)
        return frame


def _draw_cursor(frame: Frame) -> None:
    """Mark the mouse position: the model sees where the pointer is."""
    try:
        import pyautogui

        sx, sy = pyautogui.position()
    except Exception:
        return
    x, y = frame.to_model(sx, sy)
    if not (0 <= x < frame.width and 0 <= y < frame.height):
        return
    from PIL import ImageDraw

    d = ImageDraw.Draw(frame.image)
    d.polygon([(x, y), (x, y + 16), (x + 4, y + 12), (x + 11, y + 12)], fill="white", outline="black")
