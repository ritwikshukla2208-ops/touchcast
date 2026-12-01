"""Low-latency multi-monitor screen capture, fast JPEG encoding, and binary framing."""

from __future__ import annotations

import io
import struct
import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from .input_win32 import MonitorRect

try:
    import cv2  # type: ignore
except ImportError:  # pragma: no cover
    cv2 = None

from PIL import Image

try:
    import mss
    from mss.exception import ScreenShotError
except ImportError:  # pragma: no cover
    mss = None  # type: ignore
    ScreenShotError = RuntimeError  # type: ignore


FRAME_MAGIC = b"TCF1"
FRAME_TYPE_VIDEO = 1
FRAME_TYPE_CURSOR = 2
HEADER_STRUCT = struct.Struct("!4sBBHHHHHHH")  # 20 bytes


@dataclass(frozen=True)
class MonitorInfo:
    index: int
    label: str
    left: int
    top: int
    width: int
    height: int
    is_primary: bool

    def to_rect(self) -> MonitorRect:
        return MonitorRect(self.left, self.top, self.width, self.height)

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "label": self.label,
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
            "is_primary": self.is_primary,
        }


class ScreenSource(Protocol):
    """Protocol for real (mss) and synthetic (test) screen capture sources."""

    def get_monitors(self) -> list[MonitorInfo]: ...

    def grab_bgr(self, monitor_index: int) -> tuple[np.ndarray, MonitorInfo]: ...

    def close(self) -> None: ...


class MssScreenSource:
    """Thread-owned mss screen capture backend."""

    def __init__(self) -> None:
        if mss is None:
            raise RuntimeError("mss package is not installed")
        self._sct = mss.MSS()

    def _reinit(self) -> None:
        try:
            self._sct.close()
        except Exception:
            pass
        self._sct = mss.MSS()

    def get_monitors(self) -> list[MonitorInfo]:
        raw_mons = self._sct.monitors
        result: list[MonitorInfo] = []
        for idx, m in enumerate(raw_mons):
            if idx == 0:
                label = f"All Displays ({m['width']}x{m['height']})"
            else:
                primary_tag = " [Primary]" if m.get("is_primary") else ""
                label = f"Display {idx} ({m['width']}x{m['height']}){primary_tag}"
            result.append(
                MonitorInfo(
                    index=idx,
                    label=label,
                    left=int(m["left"]),
                    top=int(m["top"]),
                    width=int(m["width"]),
                    height=int(m["height"]),
                    is_primary=bool(m.get("is_primary", idx == 1)),
                )
            )
        return result

    def grab_bgr(self, monitor_index: int) -> tuple[np.ndarray, MonitorInfo]:
        monitors = self.get_monitors()
        if not monitors:
            raise RuntimeError("No displays detected")
        safe_idx = monitor_index if 0 <= monitor_index < len(monitors) else (1 if len(monitors) > 1 else 0)
        info = monitors[safe_idx]
        raw_mon = self._sct.monitors[safe_idx]
        try:
            shot = self._sct.grab(raw_mon)
        except ScreenShotError:
            self._reinit()
            shot = self._sct.grab(self._sct.monitors[safe_idx])
        bgra = np.frombuffer(shot.bgra, dtype=np.uint8).reshape((shot.height, shot.width, 4))
        bgr = bgra[:, :, :3]
        return bgr, info

    def close(self) -> None:
        try:
            self._sct.close()
        except Exception:
            pass


def encode_frame_jpeg(
    bgr: np.ndarray,
    max_width: int,
    quality: int,
) -> tuple[bytes, int, int]:
    """Resize if wider than max_width and encode BGR ndarray as JPEG bytes."""
    src_h, src_w = bgr.shape[:2]
    target = bgr
    if max_width > 0 and src_w > max_width:
        scale = max_width / float(src_w)
        out_w = max(2, int(round(src_w * scale)))
        out_h = max(2, int(round(src_h * scale)))
        if cv2 is not None:
            target = cv2.resize(bgr, (out_w, out_h), interpolation=cv2.INTER_AREA)
        else:
            rgb = bgr[:, :, ::-1]
            pil_img = Image.fromarray(rgb)
            pil_img = pil_img.resize((out_w, out_h), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            pil_img.save(buf, format="JPEG", quality=quality, optimize=False)
            return buf.getvalue(), src_w, src_h

    if cv2 is not None:
        ok, encoded = cv2.imencode(
            ".jpg",
            target,
            [int(cv2.IMWRITE_JPEG_QUALITY), int(max(20, min(95, quality)))],
        )
        if ok:
            return encoded.tobytes(), src_w, src_h

    rgb = target[:, :, ::-1]
    pil_img = Image.fromarray(rgb)
    buf = io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=int(max(20, min(95, quality))))
    return buf.getvalue(), src_w, src_h


def pack_frame_packet(
    msg_type: int,
    seq: int,
    monitor_idx: int,
    src_width: int,
    src_height: int,
    cursor_u: float,
    cursor_v: float,
    cursor_visible: bool,
    keyframe: bool = False,
    payload: bytes = b"",
) -> bytes:
    """Pack binary header + optional JPEG payload for WebSocket delivery."""
    flags = (1 if cursor_visible else 0) | (2 if keyframe else 0)
    cx = max(0, min(65535, int(round(max(0.0, min(1.0, cursor_u)) * 65535))))
    cy = max(0, min(65535, int(round(max(0.0, min(1.0, cursor_v)) * 65535))))
    header = HEADER_STRUCT.pack(
        FRAME_MAGIC,
        msg_type,
        flags,
        seq & 0xFFFF,
        monitor_idx & 0xFFFF,
        min(65535, max(1, src_width)),
        min(65535, max(1, src_height)),
        cx,
        cy,
        0,
    )
    return header + payload if payload else header


def unpack_frame_header(data: bytes) -> dict[str, int | bool]:
    """Unpack 20-byte frame header (primarily used by tests and diagnostics)."""
    magic, msg_type, flags, seq, mon_idx, src_w, src_h, cx, cy, _ = HEADER_STRUCT.unpack_from(data, 0)
    if magic != FRAME_MAGIC:
        raise ValueError(f"Invalid magic header: {magic!r}")
    return {
        "msg_type": msg_type,
        "cursor_visible": bool(flags & 1),
        "keyframe": bool(flags & 2),
        "seq": seq,
        "monitor_idx": mon_idx,
        "src_width": src_w,
        "src_height": src_h,
        "cursor_x_u16": cx,
        "cursor_y_u16": cy,
    }


class FrameDiffDetector:
    """Fast subsampled frame differencing to skip identical idle frames."""

    def __init__(self, keyframe_interval_s: float = 2.5) -> None:
        self._last_sample: np.ndarray | None = None
        self._last_shape: tuple[int, int] | None = None
        self._last_sent_at: float = 0.0
        self._keyframe_interval_s = keyframe_interval_s

    def reset(self) -> None:
        self._last_sample = None
        self._last_shape = None
        self._last_sent_at = 0.0

    def should_send_frame(self, bgr: np.ndarray, force: bool = False) -> tuple[bool, bool]:
        """Return (should_send, is_keyframe)."""
        now = time.monotonic()
        shape = (int(bgr.shape[0]), int(bgr.shape[1]))
        # Sample green channel every 8 pixels (~30 KB for 1080p)
        sample = bgr[::8, ::8, 1]
        if force or self._last_sample is None or self._last_shape != shape:
            self._last_sample = sample.copy()
            self._last_shape = shape
            self._last_sent_at = now
            return True, True

        if not np.array_equal(sample, self._last_sample):
            self._last_sample = sample.copy()
            self._last_sent_at = now
            return True, False

        if now - self._last_sent_at >= self._keyframe_interval_s:
            self._last_sent_at = now
            return True, True

        return False, False
