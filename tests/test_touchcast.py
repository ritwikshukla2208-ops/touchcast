"""Automated verification tests for TouchCast capture, input, QR, and WebSocket server."""

from __future__ import annotations

import asyncio
import ctypes
import sys
import unittest
from pathlib import Path

import aiohttp
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.capture import (
    FRAME_TYPE_VIDEO,
    FrameDiffDetector,
    MonitorInfo,
    encode_frame_jpeg,
    pack_frame_packet,
    unpack_frame_header,
)
from app.config import ServerConfig, build_pair_url, get_lan_ips
from app.input_win32 import (
    INPUT,
    MonitorRect,
    WindowsInputController,
    pixel_to_virtual_absolute,
    resolve_vk,
)
from app.qr_helper import generate_qr_png, generate_qr_svg, generate_qr_terminal
from app.server import TouchCastServer


class SpyInputController(WindowsInputController):
    """Records all input actions without injecting OS events."""

    def __init__(self) -> None:
        super().__init__(dry_run=True)
        self.events: list[tuple] = []
        self.cursor = (960, 540, True)

    def get_cursor_pos(self) -> tuple[int, int, bool]:
        return self.cursor

    def move_abs(self, px: int, py: int) -> None:
        self.cursor = (px, py, True)
        self.events.append(("move_abs", px, py))

    def move_rel(self, dx: int, dy: int) -> None:
        self.events.append(("move_rel", dx, dy))

    def mouse_down(self, button: str = "left", px: int | None = None, py: int | None = None) -> None:
        self.events.append(("down", button, px, py))

    def mouse_up(self, button: str = "left", px: int | None = None, py: int | None = None) -> None:
        self.events.append(("up", button, px, py))

    def click(self, button: str = "left", px: int | None = None, py: int | None = None, count: int = 1) -> None:
        self.events.append(("click", button, px, py, count))

    def scroll(self, dy: int = 0, dx: int = 0) -> None:
        self.events.append(("scroll", dy, dx))

    def type_text(self, text: str) -> None:
        self.events.append(("text", text))

    def press_key(self, key_name: str) -> bool:
        self.events.append(("key", key_name))
        return resolve_vk(key_name) is not None

    def press_hotkey(self, keys) -> bool:
        key_list = list(keys)
        self.events.append(("hotkey", key_list))
        return all(resolve_vk(k) is not None for k in key_list)


class MockScreenSource:
    """Synthetic dual-monitor capture source for deterministic tests."""

    def __init__(self) -> None:
        self.tick = 0
        self.monitors = [
            MonitorInfo(0, "All Displays (3840x1080)", 0, 0, 3840, 1080, False),
            MonitorInfo(1, "Display 1 (1920x1080) [Primary]", 0, 0, 1920, 1080, True),
            MonitorInfo(2, "Display 2 (1920x1080)", 1920, 0, 1920, 1080, False),
        ]

    def get_monitors(self) -> list[MonitorInfo]:
        return self.monitors

    def grab_bgr(self, monitor_index: int) -> tuple[np.ndarray, MonitorInfo]:
        self.tick += 1
        info = next((m for m in self.monitors if m.index == monitor_index), self.monitors[1])
        h = min(info.height, 720)
        w = min(info.width, 1280)
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        frame[:, :, 0] = (self.tick * 7) % 255
        frame[100:200, 100:300, 2] = 220
        return frame, info

    def close(self) -> None:
        pass


class TestInputAndCapture(unittest.TestCase):
    def test_win32_input_struct_size_64bit(self) -> None:
        if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(INPUT), 40)

    def test_monitor_rect_and_virtual_desktop_mapping(self) -> None:
        mon2 = MonitorRect(1920, 0, 1920, 1080)
        px, py = mon2.normalized_to_pixel(0.5, 0.5)
        self.assertEqual((px, py), (1920 + 960, 540))

        u, v, inside = mon2.pixel_to_normalized(px, py)
        self.assertTrue(inside)
        self.assertAlmostEqual(u, 0.5, places=2)
        self.assertAlmostEqual(v, 0.5, places=2)

        dx, dy = pixel_to_virtual_absolute(1920, 0, 0, 0, 3840, 1080)
        self.assertEqual((dx * 3840) // 65536, 1920)
        self.assertEqual((dy * 1080) // 65536, 0)

    def test_resolve_vk_codes(self) -> None:
        self.assertEqual(resolve_vk("enter"), 0x0D)
        self.assertEqual(resolve_vk("WIN"), 0x5B)
        self.assertEqual(resolve_vk("c"), ord("C"))
        self.assertIsNone(resolve_vk("NONEXISTENT_KEY"))

    def test_frame_pack_unpack_and_jpeg(self) -> None:
        img = np.full((720, 1280, 3), 80, dtype=np.uint8)
        jpeg, src_w, src_h = encode_frame_jpeg(img, max_width=640, quality=70)
        self.assertEqual((src_w, src_h), (1280, 720))
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))

        pkt = pack_frame_packet(
            msg_type=FRAME_TYPE_VIDEO,
            seq=42,
            monitor_idx=1,
            src_width=1920,
            src_height=1080,
            cursor_u=0.25,
            cursor_v=0.75,
            cursor_visible=True,
            keyframe=True,
            payload=jpeg,
        )
        hdr = unpack_frame_header(pkt)
        self.assertEqual(hdr["msg_type"], FRAME_TYPE_VIDEO)
        self.assertEqual(hdr["seq"], 42)
        self.assertEqual(hdr["monitor_idx"], 1)
        self.assertEqual(hdr["src_width"], 1920)
        self.assertEqual(hdr["src_height"], 1080)
        self.assertTrue(hdr["cursor_visible"])
        self.assertTrue(hdr["keyframe"])
        self.assertGreater(len(pkt), 20)

    def test_frame_diff_detector(self) -> None:
        det = FrameDiffDetector(keyframe_interval_s=10.0)
        f1 = np.zeros((360, 640, 3), dtype=np.uint8)
        send1, kf1 = det.should_send_frame(f1)
        self.assertTrue(send1)
        self.assertTrue(kf1)

        send2, _ = det.should_send_frame(f1.copy())
        self.assertFalse(send2)

        f2 = f1.copy()
        f2[16, 16, 1] = 200
        send3, kf3 = det.should_send_frame(f2)
        self.assertTrue(send3)
        self.assertFalse(kf3)

    def test_qr_and_config_helpers(self) -> None:
        url = build_pair_url("192.168.1.40", 8765, pin="4321", require_pin=True)
        self.assertEqual(url, "http://192.168.1.40:8765/?pin=4321")
        self.assertIn("<svg", generate_qr_svg(url))
        self.assertTrue(generate_qr_png(url).startswith(b"\x89PNG"))
        self.assertIn("█", generate_qr_terminal(url))
        self.assertGreaterEqual(len(get_lan_ips()), 1)


class TestTouchCastServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.spy = SpyInputController()
        self.cfg = ServerConfig(
            host="127.0.0.1",
            port=0,
            pin="2468",
            require_pin=True,
            monitor_index=1,
            open_dashboard=False,
        )
        self.server = TouchCastServer(
            self.cfg,
            input_ctrl=self.spy,
            screen_source_factory=MockScreenSource,
        )
        self.port = await self.server.start()
        self.base_url = f"http://127.0.0.1:{self.port}"

    async def asyncTearDown(self) -> None:
        await self.server.stop()

    async def test_http_endpoints_and_host_dashboard(self) -> None:
        async with aiohttp.ClientSession() as client:
            async with client.get(f"{self.base_url}/") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("TouchCast Remote", await r.text())

            async with client.get(f"{self.base_url}/host") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("TouchCast Host", await r.text())

            async with client.get(f"{self.base_url}/api/info") as r:
                info = await r.json()
                self.assertTrue(info["require_pin"])
                self.assertNotIn("pin", info)

            async with client.get(f"{self.base_url}/api/host-info") as r:
                hinfo = await r.json()
                self.assertEqual(hinfo["pin"], "2468")
                self.assertEqual(len(hinfo["monitors"]), 3)

            async with client.get(f"{self.base_url}/api/qr.svg") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("<svg", await r.text())

    async def test_websocket_auth_stream_and_touch_gestures(self) -> None:
        ws_url = f"ws://127.0.0.1:{self.port}/ws"
        async with aiohttp.ClientSession() as client:
            async with client.ws_connect(ws_url) as ws:
                # 1. Wrong PIN is rejected
                await ws.send_json({"t": "auth", "pin": "0000"})
                err = await ws.receive_json(timeout=3.0)
                self.assertEqual(err["t"], "auth_err")

                # 2. Valid PIN authenticates and receives monitor metadata
                await ws.send_json({"t": "auth", "pin": "2468"})
                ok = await ws.receive_json(timeout=3.0)
                self.assertEqual(ok["t"], "auth_ok")
                self.assertEqual(ok["monitor"], 1)

                # 3. Receives binary live video frame
                got_frame = False
                for _ in range(5):
                    msg = await ws.receive(timeout=3.0)
                    if msg.type == aiohttp.WSMsgType.BINARY:
                        hdr = unpack_frame_header(msg.data)
                        if hdr["msg_type"] == FRAME_TYPE_VIDEO:
                            self.assertTrue(msg.data[20:].startswith(b"\xff\xd8"))
                            await ws.send_bytes(bytes([0x41, (hdr["seq"] >> 8) & 0xFF, hdr["seq"] & 0xFF]))
                            got_frame = True
                            break
                self.assertTrue(got_frame)

                # 4. Touch gestures -> Win32 input controller
                await ws.send_json({"t": "click", "button": "left", "count": 1, "u": 0.5, "v": 0.5})
                await ws.send_json({"t": "click", "button": "left", "count": 2, "u": 0.25, "v": 0.25})
                await ws.send_json({"t": "click", "button": "right", "count": 1, "u": 0.75, "v": 0.5})
                await ws.send_json({"t": "down", "button": "left", "u": 0.1, "v": 0.1})
                await ws.send_json({"t": "move", "u": 0.2, "v": 0.2})
                await ws.send_json({"t": "up", "button": "left", "u": 0.2, "v": 0.2})
                await ws.send_json({"t": "move_rel", "dx": 15, "dy": -10})
                await ws.send_json({"t": "scroll", "dy": -120, "dx": 0, "u": 0.5, "v": 0.5})
                await ws.send_json({"t": "text", "text": "hello"})
                await ws.send_json({"t": "key", "key": "ENTER"})
                await ws.send_json({"t": "hotkey", "keys": ["CTRL", "C"]})
                await ws.send_json({"t": "set_monitor", "monitor": 2})
                await ws.send_json({"t": "set_quality", "preset": "ultra_fast"})
                await ws.send_json({"t": "ping", "ts": 123.4})

                # Drain responses until ping/monitor/quality replies arrive
                seen_types = set()
                for _ in range(12):
                    msg = await ws.receive(timeout=3.0)
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        payload = msg.json()
                        seen_types.add(payload.get("t"))
                        if {"monitor_changed", "quality_changed", "pong"}.issubset(seen_types):
                            break

                self.assertIn("monitor_changed", seen_types)
                self.assertIn("quality_changed", seen_types)
                self.assertIn("pong", seen_types)

                # Verify spy recorded exact touch coordinates and actions
                self.assertIn(("click", "left", 960, 540, 1), self.spy.events)
                self.assertIn(("click", "left", 480, 270, 2), self.spy.events)
                self.assertIn(("click", "right", 1439, 540, 1), self.spy.events)
                self.assertIn(("down", "left", 192, 108), self.spy.events)
                self.assertIn(("move_abs", 384, 216), self.spy.events)
                self.assertIn(("up", "left", 384, 216), self.spy.events)
                self.assertIn(("move_rel", 15, -10), self.spy.events)
                self.assertIn(("scroll", -120, 0), self.spy.events)
                self.assertIn(("text", "hello"), self.spy.events)
                self.assertIn(("key", "ENTER"), self.spy.events)
                self.assertIn(("hotkey", ["CTRL", "C"]), self.spy.events)

                # 5. Click on switched Display 2 maps to x >= 1920
                await ws.send_json({"t": "click", "button": "left", "count": 1, "u": 0.5, "v": 0.5})
                await ws.send_json({"t": "ping", "ts": 999})
                for _ in range(8):
                    msg = await ws.receive(timeout=3.0)
                    if msg.type == aiohttp.WSMsgType.TEXT and msg.json().get("t") == "pong":
                        break
                self.assertIn(("click", "left", 1920 + 960, 540, 1), self.spy.events)


class TestPackagingAndLifecycle(unittest.TestCase):
    def test_legal_and_resource_paths_exist(self) -> None:
        from app.config import resource_path

        for rel in (
            ("LICENSE.txt",),
            ("EULA.txt",),
            ("THIRD_PARTY_NOTICES.txt",),
            ("app_icon.ico",),
            ("app", "static", "index.html"),
            ("app", "static", "host.html"),
        ):
            self.assertTrue(resource_path(*rel).exists(), f"Missing resource: {rel}")

    def test_installer_payload_staging(self) -> None:
        import tempfile
        import installer_wizard

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_payload = tmp_path / "payload"
            fake_payload.mkdir()
            for fname in installer_wizard.PAYLOAD_FILES:
                (fake_payload / fname).write_text("stub", encoding="utf-8")

            dest_dir = tmp_path / "install"
            exe = installer_wizard.perform_install(
                install_dir=dest_dir,
                payload_dir=fake_payload,
                create_desktop_shortcut=False,
                create_start_shortcut=False,
                register_uninstall=False,
            )
            self.assertTrue(exe.exists())
            for fname in installer_wizard.PAYLOAD_FILES:
                self.assertTrue((dest_dir / fname).exists())

    def test_backend_thread_start_and_stop(self) -> None:
        from app.desktop_gui import TouchCastBackendThread

        cfg = ServerConfig(host="127.0.0.1", port=0, pin="5555", open_dashboard=False)
        backend = TouchCastBackendThread(cfg)
        ok, err = backend.start()
        self.assertTrue(ok, f"Backend failed: {err}")
        self.assertTrue(backend.is_running)
        snap = backend.get_snapshot()
        self.assertIsNotNone(snap)
        self.assertEqual(snap["pin"], "5555")
        backend.stop()
        self.assertFalse(backend.is_running)


if __name__ == "__main__":
    unittest.main()
