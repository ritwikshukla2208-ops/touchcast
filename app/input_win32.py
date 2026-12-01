"""Win32 SendInput mouse, multi-touch gesture action, and keyboard controller."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Iterable


# Win32 constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

WHEEL_DELTA = 120
CURSOR_SHOWING = 0x00000001


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", POINT),
    ]


# Virtual key map for special keys & shortcut combinations
VK_CODES: dict[str, int] = {
    "BACKSPACE": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "SHIFT": 0x10,
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "ALT": 0x12,
    "PAUSE": 0x13,
    "CAPSLOCK": 0x14,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "END": 0x23,
    "HOME": 0x24,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "PRINTSCREEN": 0x2C,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "WIN": 0x5B,
    "LWIN": 0x5B,
    "RWIN": 0x5C,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
    "VOLUME_MUTE": 0xAD,
    "VOLUME_DOWN": 0xAE,
    "VOLUME_UP": 0xAF,
    "MEDIA_NEXT": 0xB0,
    "MEDIA_PREV": 0xB1,
    "MEDIA_STOP": 0xB2,
    "MEDIA_PLAY_PAUSE": 0xB3,
}

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2C, 0x2D, 0x2E, 0x5B, 0x5C,
    0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,
}


def enable_dpi_awareness() -> None:
    """Make process Per-Monitor DPI Aware v2 so capture & input align 1:1."""
    try:
        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            if user32.SetProcessDpiAwarenessContext(ctypes.c_ssize_t(-4)):
                return
        user32.SetProcessDPIAware()
    except Exception:
        pass


@dataclass(frozen=True)
class MonitorRect:
    left: int
    top: int
    width: int
    height: int

    def normalized_to_pixel(self, u: float, v: float) -> tuple[int, int]:
        """Map normalized [0..1] monitor coordinates to desktop pixel coordinates."""
        u_clamped = max(0.0, min(1.0, float(u)))
        v_clamped = max(0.0, min(1.0, float(v)))
        x = self.left + int(round(u_clamped * max(0, self.width - 1)))
        y = self.top + int(round(v_clamped * max(0, self.height - 1)))
        return x, y

    def pixel_to_normalized(self, px: int, py: int) -> tuple[float, float, bool]:
        """Map desktop pixel coordinates to normalized [0..1] inside this monitor."""
        inside = (
            self.left <= px < self.left + self.width
            and self.top <= py < self.top + self.height
        )
        u = (px - self.left) / max(1, self.width - 1)
        v = (py - self.top) / max(1, self.height - 1)
        return max(0.0, min(1.0, u)), max(0.0, min(1.0, v)), inside


def pixel_to_virtual_absolute(
    px: int, py: int, vx: int, vy: int, vw: int, vh: int
) -> tuple[int, int]:
    """Convert virtual-desktop pixel coordinates to [0..65535] SendInput coords."""
    vw_safe = max(1, vw)
    vh_safe = max(1, vh)
    dx = int(((px - vx) + 0.5) * 65536 / vw_safe)
    dy = int(((py - vy) + 0.5) * 65536 / vh_safe)
    return max(0, min(65535, dx)), max(0, min(65535, dy))


def resolve_vk(key_name: str) -> int | None:
    """Resolve a key name ('ENTER', 'A', '1', 'Win') to a Win32 virtual-key code."""
    upper = key_name.strip().upper()
    if upper in VK_CODES:
        return VK_CODES[upper]
    if len(upper) == 1:
        code = ord(upper)
        if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A:
            return code
    return None


class WindowsInputController:
    """Thread-safe Windows input injector using Win32 SendInput."""

    def __init__(self, dry_run: bool = False) -> None:
        self._dry_run = dry_run
        self._user32 = ctypes.windll.user32 if not dry_run else None
        if not dry_run:
            enable_dpi_awareness()

    def get_virtual_screen_bounds(self) -> MonitorRect:
        if self._dry_run or self._user32 is None:
            return MonitorRect(0, 0, 1920, 1080)
        vx = self._user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = self._user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = self._user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) or 1920
        vh = self._user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) or 1080
        return MonitorRect(vx, vy, vw, vh)

    def get_cursor_pos(self) -> tuple[int, int, bool]:
        if self._dry_run or self._user32 is None:
            return (960, 540, True)
        ci = CURSORINFO()
        ci.cbSize = ctypes.sizeof(CURSORINFO)
        if self._user32.GetCursorInfo(ctypes.byref(ci)):
            return (
                int(ci.ptScreenPos.x),
                int(ci.ptScreenPos.y),
                bool(ci.flags & CURSOR_SHOWING),
            )
        pt = POINT()
        if self._user32.GetCursorPos(ctypes.byref(pt)):
            return (int(pt.x), int(pt.y), True)
        return (0, 0, False)

    def _send_inputs(self, inputs: list[INPUT]) -> int:
        if self._dry_run or self._user32 is None or not inputs:
            return len(inputs)
        arr = (INPUT * len(inputs))(*inputs)
        return int(self._user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))

    @staticmethod
    def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.union.mi = MOUSEINPUT(
            dx=dx,
            dy=dy,
            mouseData=ctypes.c_ulong(data).value,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        )
        return inp

    @staticmethod
    def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = KEYBDINPUT(
            wVk=vk,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        )
        return inp

    def move_abs(self, px: int, py: int) -> None:
        v = self.get_virtual_screen_bounds()
        dx, dy = pixel_to_virtual_absolute(px, py, v.left, v.top, v.width, v.height)
        flags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        self._send_inputs([self._mouse_input(flags, dx, dy)])

    def move_rel(self, dx: int, dy: int) -> None:
        if dx == 0 and dy == 0:
            return
        self._send_inputs([self._mouse_input(MOUSEEVENTF_MOVE, int(dx), int(dy))])

    def mouse_down(self, button: str = "left", px: int | None = None, py: int | None = None) -> None:
        if px is not None and py is not None:
            self.move_abs(px, py)
        flag = {
            "left": MOUSEEVENTF_LEFTDOWN,
            "right": MOUSEEVENTF_RIGHTDOWN,
            "middle": MOUSEEVENTF_MIDDLEDOWN,
        }.get(button, MOUSEEVENTF_LEFTDOWN)
        self._send_inputs([self._mouse_input(flag)])

    def mouse_up(self, button: str = "left", px: int | None = None, py: int | None = None) -> None:
        if px is not None and py is not None:
            self.move_abs(px, py)
        flag = {
            "left": MOUSEEVENTF_LEFTUP,
            "right": MOUSEEVENTF_RIGHTUP,
            "middle": MOUSEEVENTF_MIDDLEUP,
        }.get(button, MOUSEEVENTF_LEFTUP)
        self._send_inputs([self._mouse_input(flag)])

    def click(
        self,
        button: str = "left",
        px: int | None = None,
        py: int | None = None,
        count: int = 1,
    ) -> None:
        if px is not None and py is not None:
            self.move_abs(px, py)
            time.sleep(0.008)
        down_flag, up_flag = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }.get(button, (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP))
        for idx in range(max(1, count)):
            self._send_inputs([
                self._mouse_input(down_flag),
                self._mouse_input(up_flag),
            ])
            if idx + 1 < count:
                time.sleep(0.045)

    def scroll(self, dy: int = 0, dx: int = 0) -> None:
        events: list[INPUT] = []
        if dy:
            events.append(self._mouse_input(MOUSEEVENTF_WHEEL, data=int(dy)))
        if dx:
            events.append(self._mouse_input(MOUSEEVENTF_HWHEEL, data=int(dx)))
        if events:
            self._send_inputs(events)

    def type_text(self, text: str) -> None:
        """Type arbitrary Unicode text via KEYEVENTF_UNICODE (handles UTF-16 surrogates)."""
        if not text:
            return
        events: list[INPUT] = []
        encoded = text.encode("utf-16-le")
        for i in range(0, len(encoded), 2):
            code_unit = int.from_bytes(encoded[i : i + 2], "little")
            if code_unit == 0x000A:  # newline -> Enter
                events.append(self._key_input(vk=0x0D, flags=0))
                events.append(self._key_input(vk=0x0D, flags=KEYEVENTF_KEYUP))
                continue
            events.append(self._key_input(vk=0, scan=code_unit, flags=KEYEVENTF_UNICODE))
            events.append(
                self._key_input(
                    vk=0,
                    scan=code_unit,
                    flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                )
            )
        # Send in chunks so very long pastes do not hit SendInput queue limits
        chunk_size = 64
        for i in range(0, len(events), chunk_size):
            self._send_inputs(events[i : i + chunk_size])

    def press_key(self, key_name: str) -> bool:
        vk = resolve_vk(key_name)
        if vk is None:
            return False
        ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        self._send_inputs([
            self._key_input(vk=vk, flags=ext),
            self._key_input(vk=vk, flags=ext | KEYEVENTF_KEYUP),
        ])
        return True

    def press_hotkey(self, keys: Iterable[str]) -> bool:
        vks: list[int] = []
        for k in keys:
            vk = resolve_vk(k)
            if vk is None:
                return False
            vks.append(vk)
        if not vks:
            return False
        events: list[INPUT] = []
        for vk in vks:
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            events.append(self._key_input(vk=vk, flags=ext))
        for vk in reversed(vks):
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            events.append(self._key_input(vk=vk, flags=ext | KEYEVENTF_KEYUP))
        self._send_inputs(events)
        return True
