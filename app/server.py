"""Async HTTP + WebSocket streaming and touch-control server for TouchCast."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from aiohttp import WSMsgType, web

from .capture import (
    FRAME_TYPE_CURSOR,
    FRAME_TYPE_VIDEO,
    FrameDiffDetector,
    MonitorInfo,
    MssScreenSource,
    ScreenSource,
    encode_frame_jpeg,
    pack_frame_packet,
)
from .config import (
    QUALITY_PRESETS,
    ServerConfig,
    build_pair_url,
    get_computer_name,
    get_lan_ips,
    resource_path,
)
from .input_win32 import MonitorRect, WindowsInputController
from .qr_helper import generate_qr_png, generate_qr_svg

logger = logging.getLogger("touchcast.server")

STATIC_DIR = resource_path("app", "static")


@dataclass(eq=False)
class ClientSession:
    ws: web.WebSocketResponse
    remote: str
    authenticated: bool = False
    monitor_index: int = 1
    preset: str = "balanced"
    max_width: int = 1280
    jpeg_quality: int = 72
    target_fps: int = 30
    seq: int = 0
    in_flight: int = 0
    last_sent_at: float = 0.0
    last_ack_at: float = 0.0
    force_keyframe: bool = True
    last_cursor: tuple[int, int, bool] = (-1, -1, False)
    diff_detector: FrameDiffDetector = field(default_factory=FrameDiffDetector)
    connected_at: float = field(default_factory=time.time)
    last_status_error: str | None = None


class TouchCastServer:
    """Real-time laptop display broadcaster and touch input server."""

    def __init__(
        self,
        config: ServerConfig,
        input_ctrl: WindowsInputController | None = None,
        screen_source_factory: Callable[[], ScreenSource] | None = None,
    ) -> None:
        self.config = config
        self.input_ctrl = input_ctrl or WindowsInputController()
        self._screen_source_factory = screen_source_factory or MssScreenSource
        self._clients: set[ClientSession] = set()
        self._clients_lock = threading.Lock()
        self._failed_auth: dict[str, tuple[int, float]] = {}
        self._stop_event = threading.Event()
        self._capture_thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cached_monitors: list[MonitorInfo] = []
        self._app = self._build_app()
        self._runner: web.AppRunner | None = None

    @property
    def app(self) -> web.Application:
        return self._app

    def _build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_get("/host", self._handle_host)
        app.router.add_get("/app.js", self._handle_static("app.js", "application/javascript"))
        app.router.add_get("/styles.css", self._handle_static("styles.css", "text/css"))
        app.router.add_get("/manifest.json", self._handle_static("manifest.json", "application/manifest+json"))
        app.router.add_get("/api/info", self._handle_api_info)
        app.router.add_get("/api/host-info", self._handle_api_host_info)
        app.router.add_post("/api/host-monitor", self._handle_api_host_monitor)
        app.router.add_get("/api/qr.svg", self._handle_qr_svg)
        app.router.add_get("/api/qr.png", self._handle_qr_png)
        app.router.add_get("/ws", self._handle_ws)
        app.on_startup.append(self._on_startup)
        app.on_cleanup.append(self._on_cleanup)
        return app

    async def _on_startup(self, _app: web.Application) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event.clear()
        self._refresh_monitors_sync()
        self._capture_thread = threading.Thread(
            target=self._capture_loop,
            name="TouchCastCapture",
            daemon=True,
        )
        self._capture_thread.start()

    async def _on_cleanup(self, _app: web.Application) -> None:
        self._stop_event.set()
        with self._clients_lock:
            clients = list(self._clients)
        for client in clients:
            await client.ws.close()
        if self._capture_thread and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=2.0)

    def _refresh_monitors_sync(self) -> list[MonitorInfo]:
        try:
            src = self._screen_source_factory()
            try:
                self._cached_monitors = src.get_monitors()
            finally:
                src.close()
        except Exception as exc:
            logger.warning("Monitor enumeration fallback: %s", exc)
            if not self._cached_monitors:
                v = self.input_ctrl.get_virtual_screen_bounds()
                self._cached_monitors = [
                    MonitorInfo(
                        index=1,
                        label=f"Display 1 ({v.width}x{v.height}) [Primary]",
                        left=v.left,
                        top=v.top,
                        width=v.width,
                        height=v.height,
                        is_primary=True,
                    )
                ]
        return self._cached_monitors

    @staticmethod
    def _is_loopback(request: web.Request) -> bool:
        peer = request.remote or ""
        return peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _handle_static(self, filename: str, content_type: str):
        async def _handler(_request: web.Request) -> web.Response:
            path = STATIC_DIR / filename
            if not path.is_file():
                raise web.HTTPNotFound(text=f"Missing static file: {filename}")
            return web.Response(
                text=path.read_text(encoding="utf-8"),
                content_type=content_type,
                headers={"Cache-Control": "no-store"},
            )
        return _handler

    async def _handle_index(self, _request: web.Request) -> web.Response:
        path = STATIC_DIR / "index.html"
        return web.Response(
            text=path.read_text(encoding="utf-8"),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def _handle_host(self, request: web.Request) -> web.Response:
        if not self._is_loopback(request):
            raise web.HTTPForbidden(text="Host dashboard is only accessible locally on the laptop.")
        path = STATIC_DIR / "host.html"
        return web.Response(
            text=path.read_text(encoding="utf-8"),
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def _handle_api_info(self, _request: web.Request) -> web.Response:
        return web.json_response({
            "computer_name": get_computer_name(),
            "require_pin": self.config.require_pin,
            "preset": self.config.preset,
            "presets": list(QUALITY_PRESETS.keys()),
        })

    def _host_payload(self) -> dict[str, Any]:
        ips = get_lan_ips()
        primary_ip = ips[0]
        port = self._effective_port()
        pair_url = build_pair_url(
            primary_ip,
            port,
            pin=self.config.pin,
            require_pin=self.config.require_pin,
        )
        alt_urls = [
            build_pair_url(ip, port, pin=self.config.pin, require_pin=self.config.require_pin)
            for ip in ips
        ]
        with self._clients_lock:
            connected = [
                {
                    "remote": c.remote,
                    "monitor": c.monitor_index,
                    "preset": c.preset,
                    "connected_s": int(max(0, time.time() - c.connected_at)),
                }
                for c in self._clients
                if c.authenticated
            ]
        return {
            "computer_name": get_computer_name(),
            "ips": ips,
            "port": port,
            "pin": self.config.pin if self.config.require_pin else None,
            "require_pin": self.config.require_pin,
            "pair_url": pair_url,
            "alt_urls": alt_urls,
            "monitors": [m.to_dict() for m in self._cached_monitors],
            "default_monitor": self.config.monitor_index,
            "connected_clients": connected,
        }

    def _effective_port(self) -> int:
        if self._runner:
            for site in self._runner.sites:
                server = getattr(site, "_server", None)
                sockets = getattr(server, "sockets", None)
                if sockets:
                    return int(sockets[0].getsockname()[1])
        return self.config.port

    def get_host_snapshot(self) -> dict[str, Any]:
        return self._host_payload()

    def set_default_monitor(self, idx: int) -> None:
        self.config.monitor_index = idx
        with self._clients_lock:
            for client in self._clients:
                client.monitor_index = idx
                client.force_keyframe = True
                client.diff_detector.reset()

    def set_default_preset(self, preset_name: str) -> None:
        if not self.config.apply_preset(preset_name):
            return
        with self._clients_lock:
            for client in self._clients:
                client.preset = self.config.preset
                client.max_width = self.config.max_width
                client.jpeg_quality = self.config.jpeg_quality
                client.target_fps = self.config.target_fps
                client.force_keyframe = True

    def set_pin_policy(self, require_pin: bool, new_pin: str | None = None) -> None:
        self.config.require_pin = require_pin
        if new_pin is not None:
            self.config.pin = new_pin

    async def _handle_api_host_info(self, request: web.Request) -> web.Response:
        if not self._is_loopback(request):
            raise web.HTTPForbidden(text="Localhost only")
        return web.json_response(self._host_payload())

    async def _handle_api_host_monitor(self, request: web.Request) -> web.Response:
        if not self._is_loopback(request):
            raise web.HTTPForbidden(text="Localhost only")
        data = await request.json()
        idx = int(data.get("monitor", 1))
        self.config.monitor_index = idx
        with self._clients_lock:
            for client in self._clients:
                client.monitor_index = idx
                client.force_keyframe = True
        return web.json_response({"ok": True, "monitor": idx})

    async def _handle_qr_svg(self, request: web.Request) -> web.Response:
        if not self._is_loopback(request):
            raise web.HTTPForbidden(text="Localhost only")
        url = request.query.get("url") or self._host_payload()["pair_url"]
        svg = generate_qr_svg(url)
        return web.Response(text=svg, content_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    async def _handle_qr_png(self, request: web.Request) -> web.Response:
        if not self._is_loopback(request):
            raise web.HTTPForbidden(text="Localhost only")
        url = request.query.get("url") or self._host_payload()["pair_url"]
        png = generate_qr_png(url)
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})

    def _check_pin_allowed(self, remote: str, candidate: str) -> tuple[bool, str | None]:
        if not self.config.require_pin:
            return True, None
        now = time.monotonic()
        fails, lock_until = self._failed_auth.get(remote, (0, 0.0))
        if now < lock_until:
            wait_s = int(max(1, lock_until - now))
            return False, f"Too many attempts. Wait {wait_s}s."
        if hmac.compare_digest(str(candidate).strip(), self.config.pin):
            self._failed_auth.pop(remote, None)
            return True, None
        fails += 1
        lock = now + 15.0 if fails >= 8 else 0.0
        self._failed_auth[remote] = (fails if fails < 8 else 0, lock)
        return False, "Incorrect PIN."

    def _get_monitor_rect(self, monitor_idx: int) -> MonitorRect:
        for m in self._cached_monitors:
            if m.index == monitor_idx:
                return m.to_rect()
        if self._cached_monitors:
            return self._cached_monitors[0].to_rect()
        return self.input_ctrl.get_virtual_screen_bounds()

    def _resolve_coords(self, session: ClientSession, msg: dict[str, Any]) -> tuple[int | None, int | None]:
        if "u" not in msg or "v" not in msg:
            return None, None
        rect = self._get_monitor_rect(session.monitor_index)
        return rect.normalized_to_pixel(float(msg["u"]), float(msg["v"]))

    def _handle_control_message(self, session: ClientSession, raw: str) -> dict[str, Any] | None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(msg, dict):
            return None

        msg_type = msg.get("t")
        if msg_type == "ping":
            return {"t": "pong", "ts": msg.get("ts")}

        if msg_type == "auth":
            ok, err = self._check_pin_allowed(session.remote, str(msg.get("pin", "")))
            if not ok:
                return {"t": "auth_err", "error": err}
            session.authenticated = True
            session.force_keyframe = True
            monitors = self._cached_monitors or self._refresh_monitors_sync()
            return {
                "t": "auth_ok",
                "computer": get_computer_name(),
                "monitors": [m.to_dict() for m in monitors],
                "monitor": session.monitor_index,
                "preset": session.preset,
                "max_width": session.max_width,
                "jpeg_quality": session.jpeg_quality,
                "target_fps": session.target_fps,
            }

        if not session.authenticated:
            return {"t": "auth_err", "error": "Authentication required."}

        if msg_type == "ack":
            session.in_flight = max(0, session.in_flight - 1)
            session.last_ack_at = time.monotonic()
            return None

        if msg_type == "keyframe":
            session.force_keyframe = True
            return None

        if msg_type == "move":
            px, py = self._resolve_coords(session, msg)
            if px is not None and py is not None:
                self.input_ctrl.move_abs(px, py)
            return None

        if msg_type == "move_rel":
            self.input_ctrl.move_rel(int(round(float(msg.get("dx", 0)))), int(round(float(msg.get("dy", 0)))))
            return None

        if msg_type == "click":
            px, py = self._resolve_coords(session, msg)
            button = str(msg.get("button", "left"))
            count = int(msg.get("count", 1))
            self.input_ctrl.click(button=button, px=px, py=py, count=max(1, min(3, count)))
            return None

        if msg_type == "down":
            px, py = self._resolve_coords(session, msg)
            self.input_ctrl.mouse_down(button=str(msg.get("button", "left")), px=px, py=py)
            return None

        if msg_type == "up":
            px, py = self._resolve_coords(session, msg)
            self.input_ctrl.mouse_up(button=str(msg.get("button", "left")), px=px, py=py)
            return None

        if msg_type == "scroll":
            px, py = self._resolve_coords(session, msg)
            if px is not None and py is not None:
                self.input_ctrl.move_abs(px, py)
            self.input_ctrl.scroll(
                dy=int(round(float(msg.get("dy", 0)))),
                dx=int(round(float(msg.get("dx", 0)))),
            )
            return None

        if msg_type == "text":
            self.input_ctrl.type_text(str(msg.get("text", "")))
            return None

        if msg_type == "key":
            self.input_ctrl.press_key(str(msg.get("key", "")))
            return None

        if msg_type == "hotkey":
            keys = msg.get("keys")
            if isinstance(keys, list):
                self.input_ctrl.press_hotkey([str(k) for k in keys])
            return None

        if msg_type == "set_monitor":
            idx = int(msg.get("monitor", 1))
            monitors = self._cached_monitors
            if any(m.index == idx for m in monitors):
                session.monitor_index = idx
                session.force_keyframe = True
                session.diff_detector.reset()
                return {"t": "monitor_changed", "monitor": idx}
            return None

        if msg_type == "set_quality":
            preset = msg.get("preset")
            if isinstance(preset, str) and preset in QUALITY_PRESETS:
                p = QUALITY_PRESETS[preset]
                session.preset = preset
                session.max_width = p["max_width"]
                session.jpeg_quality = p["jpeg_quality"]
                session.target_fps = p["target_fps"]
            if "max_width" in msg:
                session.max_width = max(480, min(3840, int(msg["max_width"])))
            if "jpeg_quality" in msg:
                session.jpeg_quality = max(25, min(95, int(msg["jpeg_quality"])))
            if "target_fps" in msg:
                session.target_fps = max(5, min(60, int(msg["target_fps"])))
            session.force_keyframe = True
            return {
                "t": "quality_changed",
                "preset": session.preset,
                "max_width": session.max_width,
                "jpeg_quality": session.jpeg_quality,
                "target_fps": session.target_fps,
            }

        return None

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)

        remote = request.remote or "unknown"
        session = ClientSession(
            ws=ws,
            remote=remote,
            authenticated=not self.config.require_pin,
            monitor_index=self.config.monitor_index,
            preset=self.config.preset,
            max_width=self.config.max_width,
            jpeg_quality=self.config.jpeg_quality,
            target_fps=self.config.target_fps,
        )

        # Support direct pin query param as convenience (from QR code link)
        q_pin = request.query.get("pin")
        if not session.authenticated and q_pin is not None:
            ok, _ = self._check_pin_allowed(remote, q_pin)
            if ok:
                session.authenticated = True

        with self._clients_lock:
            self._clients.add(session)

        if session.authenticated:
            monitors = self._cached_monitors or self._refresh_monitors_sync()
            await ws.send_json({
                "t": "auth_ok",
                "computer": get_computer_name(),
                "monitors": [m.to_dict() for m in monitors],
                "monitor": session.monitor_index,
                "preset": session.preset,
                "max_width": session.max_width,
                "jpeg_quality": session.jpeg_quality,
                "target_fps": session.target_fps,
            })

        try:
            async for ws_msg in ws:
                if ws_msg.type == WSMsgType.TEXT:
                    reply = self._handle_control_message(session, ws_msg.data)
                    if reply is not None:
                        await ws.send_json(reply)
                elif ws_msg.type == WSMsgType.BINARY:
                    # Compact binary ack: [0x41 ('A'), seq_hi, seq_lo]
                    if len(ws_msg.data) >= 1 and ws_msg.data[0] == 0x41:
                        session.in_flight = max(0, session.in_flight - 1)
                        session.last_ack_at = time.monotonic()
                elif ws_msg.type == WSMsgType.ERROR:
                    break
        finally:
            with self._clients_lock:
                self._clients.discard(session)

        return ws

    def _schedule_ws_bytes(self, session: ClientSession, payload: bytes) -> None:
        if self._loop and not session.ws.closed:
            self._loop.create_task(self._send_bytes_safe(session, payload))

    def _schedule_ws_json(self, session: ClientSession, obj: dict[str, Any]) -> None:
        if self._loop and not session.ws.closed:
            self._loop.create_task(self._send_json_safe(session, obj))

    @staticmethod
    async def _send_bytes_safe(session: ClientSession, payload: bytes) -> None:
        if not session.ws.closed:
            try:
                await session.ws.send_bytes(payload)
            except Exception:
                pass

    @staticmethod
    async def _send_json_safe(session: ClientSession, obj: dict[str, Any]) -> None:
        if not session.ws.closed:
            try:
                await session.ws.send_json(obj)
            except Exception:
                pass

    def _dispatch_ws_bytes(self, session: ClientSession, payload: bytes) -> None:
        if self._loop is None or self._loop.is_closed() or session.ws.closed:
            return
        try:
            self._loop.call_soon_threadsafe(self._schedule_ws_bytes, session, payload)
        except RuntimeError:
            pass

    def _dispatch_ws_json(self, session: ClientSession, obj: dict[str, Any]) -> None:
        if self._loop is None or self._loop.is_closed() or session.ws.closed:
            return
        try:
            self._loop.call_soon_threadsafe(self._schedule_ws_json, session, obj)
        except RuntimeError:
            pass

    def _capture_loop(self) -> None:
        """Background thread capturing displays and streaming frames with zero queue lag."""
        source: ScreenSource | None = None
        while not self._stop_event.is_set():
            with self._clients_lock:
                active = [c for c in self._clients if c.authenticated and not c.ws.closed]

            if not active:
                if source is not None:
                    source.close()
                    source = None
                self._stop_event.wait(0.05)
                continue

            if source is None:
                try:
                    source = self._screen_source_factory()
                    self._cached_monitors = source.get_monitors()
                except Exception as exc:
                    for c in active:
                        err_msg = f"Capture init failed: {exc}"
                        if c.last_status_error != err_msg:
                            c.last_status_error = err_msg
                            self._dispatch_ws_json(c, {"t": "status", "state": "error", "message": err_msg})
                    self._stop_event.wait(0.3)
                    continue

            now = time.monotonic()
            # Determine which sessions are ready for a tick based on target FPS & backpressure
            ready: list[ClientSession] = []
            min_interval = 1.0 / 30.0
            for c in active:
                interval = 1.0 / max(5, c.target_fps)
                min_interval = min(min_interval, interval)
                if now - c.last_sent_at < interval:
                    continue
                if c.in_flight >= 2 and (now - c.last_sent_at) < 0.35:
                    continue
                ready.append(c)

            if not ready:
                self._stop_event.wait(min(0.015, max(0.002, min_interval / 2)))
                continue

            # Group ready clients by monitor index to grab each display at most once per tick
            by_monitor: dict[int, list[ClientSession]] = {}
            for c in ready:
                by_monitor.setdefault(c.monitor_index, []).append(c)

            cur_px, cur_py, cur_vis = self.input_ctrl.get_cursor_pos()

            for mon_idx, mon_clients in by_monitor.items():
                try:
                    bgr, mon_info = source.grab_bgr(mon_idx)
                    self._cached_monitors = source.get_monitors()
                except Exception as exc:
                    err_msg = f"Waiting for Windows desktop ({exc})"
                    for c in mon_clients:
                        if c.last_status_error != err_msg:
                            c.last_status_error = err_msg
                            self._dispatch_ws_json(c, {"t": "status", "state": "unavailable", "message": err_msg})
                    self._stop_event.wait(0.15)
                    continue

                rect = mon_info.to_rect()
                cu, cv, inside = rect.pixel_to_normalized(cur_px, cur_py)
                cursor_shown = cur_vis and inside

                # Encode cache per (max_width, quality) within this monitor tick
                encoded_cache: dict[tuple[int, int], tuple[bytes, int, int]] = {}

                for c in mon_clients:
                    if c.last_status_error is not None:
                        c.last_status_error = None
                        self._dispatch_ws_json(c, {"t": "status", "state": "ok", "message": ""})

                    should_send, is_keyframe = c.diff_detector.should_send_frame(
                        bgr, force=c.force_keyframe
                    )
                    cursor_tuple = (int(cu * 2000), int(cv * 2000), cursor_shown)
                    cursor_moved = cursor_tuple != c.last_cursor

                    if should_send:
                        c.force_keyframe = False
                        c.last_cursor = cursor_tuple
                        key = (c.max_width, c.jpeg_quality)
                        if key not in encoded_cache:
                            encoded_cache[key] = encode_frame_jpeg(bgr, c.max_width, c.jpeg_quality)
                        jpeg_bytes, src_w, src_h = encoded_cache[key]
                        c.seq = (c.seq + 1) & 0xFFFF
                        c.in_flight = min(2, c.in_flight + 1)
                        c.last_sent_at = now
                        pkt = pack_frame_packet(
                            msg_type=FRAME_TYPE_VIDEO,
                            seq=c.seq,
                            monitor_idx=mon_info.index,
                            src_width=src_w,
                            src_height=src_h,
                            cursor_u=cu,
                            cursor_v=cv,
                            cursor_visible=cursor_shown,
                            keyframe=is_keyframe,
                            payload=jpeg_bytes,
                        )
                        self._dispatch_ws_bytes(c, pkt)
                    elif cursor_moved:
                        c.last_cursor = cursor_tuple
                        c.last_sent_at = now
                        pkt = pack_frame_packet(
                            msg_type=FRAME_TYPE_CURSOR,
                            seq=c.seq,
                            monitor_idx=mon_info.index,
                            src_width=mon_info.width,
                            src_height=mon_info.height,
                            cursor_u=cu,
                            cursor_v=cv,
                            cursor_visible=cursor_shown,
                        )
                        self._dispatch_ws_bytes(c, pkt)

            self._stop_event.wait(0.004)

        if source is not None:
            source.close()

    async def start(self) -> int:
        self._runner = web.AppRunner(self._app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.config.host, self.config.port)
        await site.start()
        return self._effective_port()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
