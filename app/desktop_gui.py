"""Sleek dark-mode Windows Desktop GUI for TouchCast."""

from __future__ import annotations

import asyncio
import ctypes
import io
import secrets
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any

from PIL import Image, ImageTk

from .config import (
    APP_NAME,
    APP_VERSION,
    QUALITY_PRESETS,
    ServerConfig,
    build_pair_url,
    get_computer_name,
    get_lan_ips,
    resource_path,
)
from .qr_helper import generate_qr_png
from .server import TouchCastServer

BG_ROOT = "#0B1120"
BG_CARD = "#111827"
BG_ELEVATED = "#1E293B"
BORDER = "#283548"
TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
ACCENT = "#38BDF8"
ACCENT_BTN = "#0284C7"
ACCENT_HOVER = "#0369A1"
SUCCESS = "#34D399"
DANGER = "#EF4444"


def _apply_dark_titlebar(window: tk.Misc) -> None:
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
    except Exception:
        pass


class TouchCastBackendThread:
    """Runs the asyncio TouchCastServer cleanly on a background thread."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: TouchCastServer | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._error: str | None = None
        self.active_port: int = config.port

    def start(self) -> tuple[bool, str | None]:
        if self._thread and self._thread.is_alive():
            return True, None
        self._ready.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, name="TouchCastServerThread", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=8.0)
        return (self._error is None), self._error

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._serve())
        except Exception as exc:
            self._error = str(exc)
            self._ready.set()
        finally:
            try:
                loop.close()
            except Exception:
                pass

    async def _serve(self) -> None:
        self._server = TouchCastServer(self.config)
        # Try configured port, then fallback ports if already occupied
        ports_to_try = [self.config.port] + list(range(8766, 8776)) + [0]
        last_err: Exception | None = None
        for candidate in ports_to_try:
            self.config.port = candidate
            try:
                self.active_port = await self._server.start()
                self.config.port = self.active_port
                last_err = None
                break
            except OSError as exc:
                last_err = exc
        if last_err is not None:
            raise last_err

        self._stop_fut = asyncio.get_running_loop().create_future()
        self._ready.set()
        try:
            await self._stop_fut
        except asyncio.CancelledError:
            pass
        finally:
            await self._server.stop()

    def stop(self) -> None:
        if self._loop and not self._loop.is_closed() and hasattr(self, "_stop_fut"):
            try:
                self._loop.call_soon_threadsafe(
                    lambda: None if self._stop_fut.done() else self._stop_fut.set_result(True)
                )
            except RuntimeError:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._server = None
        self._thread = None

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and self._server is not None)

    def get_snapshot(self) -> dict[str, Any] | None:
        if not self._server:
            return None
        return self._server.get_host_snapshot()

    def set_monitor(self, idx: int) -> None:
        self.config.monitor_index = idx
        if self._server:
            self._server.set_default_monitor(idx)

    def set_preset(self, preset: str) -> None:
        self.config.apply_preset(preset)
        if self._server:
            self._server.set_default_preset(preset)

    def set_pin_policy(self, require_pin: bool, new_pin: str | None = None) -> None:
        self.config.require_pin = require_pin
        if new_pin is not None:
            self.config.pin = new_pin
        if self._server:
            self._server.set_pin_policy(require_pin, new_pin)


class HoverButton(tk.Button):
    def __init__(self, parent: tk.Widget, text: str, command, primary: bool = False) -> None:
        bg = ACCENT_BTN if primary else BG_ELEVATED
        hover = ACCENT_HOVER if primary else "#334155"
        super().__init__(
            parent,
            text=text,
            command=command,
            bg=bg,
            fg=TEXT_PRIMARY,
            activebackground=hover,
            activeforeground=TEXT_PRIMARY,
            relief=tk.FLAT,
            bd=0,
            padx=12,
            pady=6,
            font=("Segoe UI Semibold", 9),
            cursor="hand2",
        )
        self._bg = bg
        self._hover = hover
        self.bind("<Enter>", lambda _e: self.configure(bg=self._hover))
        self.bind("<Leave>", lambda _e: self.configure(bg=self._bg))


class TouchCastDesktopApp:
    """Desktop control center with live QR code, PIN, display switcher, and EULA viewer."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.config.open_dashboard = False
        self.backend = TouchCastBackendThread(self.config)

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{APP_VERSION} — Phone Display Mirror & Touch Remote")
        self.root.configure(bg=BG_ROOT)
        self.root.geometry("760x510")
        self.root.minsize(720, 480)
        _apply_dark_titlebar(self.root)

        ico = resource_path("app_icon.ico")
        if ico.exists():
            try:
                self.root.iconbitmap(str(ico))
            except Exception:
                pass

        self._qr_photo: ImageTk.PhotoImage | None = None
        self._last_qr_url: str = ""
        self._selected_ip_var = tk.StringVar()
        self._require_pin_var = tk.BooleanVar(value=self.config.require_pin)
        self._preset_var = tk.StringVar(value=self.config.preset)
        self._monitor_var = tk.IntVar(value=self.config.monitor_index)
        self._url_var = tk.StringVar(value="Starting server...")
        self._pin_var = tk.StringVar(value=self.config.pin if self.config.require_pin else "OFF")
        self._status_var = tk.StringVar(value="Starting TouchCast...")
        self._clients_var = tk.StringVar(value="Waiting for your phone to scan the QR code...")

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        ok, err = self.backend.start()
        if not ok:
            self._status_var.set(f"Error: {err}")
            messagebox.showerror(APP_NAME, f"Failed to start TouchCast server:\n{err}", parent=self.root)
        else:
            self._refresh_ui()

        self._poll_loop()

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_ROOT, padx=20, pady=16)
        outer.pack(fill=tk.BOTH, expand=True)

        # Header row
        hdr = tk.Frame(outer, bg=BG_ROOT)
        hdr.pack(fill=tk.X, pady=(0, 14))

        left_hdr = tk.Frame(hdr, bg=BG_ROOT)
        left_hdr.pack(side=tk.LEFT)
        tk.Label(
            left_hdr,
            text=f"{APP_NAME}  v{APP_VERSION}",
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            font=("Segoe UI Semibold", 17),
        ).pack(anchor="w")
        tk.Label(
            left_hdr,
            text=f"{get_computer_name()} · Real-Time Display Sync & Touch Control",
            bg=BG_ROOT,
            fg=TEXT_SECONDARY,
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        right_hdr = tk.Frame(hdr, bg=BG_ROOT)
        right_hdr.pack(side=tk.RIGHT)
        self._toggle_btn = HoverButton(right_hdr, "Stop Server", self._toggle_server)
        self._toggle_btn.pack(side=tk.RIGHT, padx=(8, 0))
        HoverButton(right_hdr, "License & EULA", self._show_license_dialog).pack(side=tk.RIGHT)

        # Main 2-column grid
        body = tk.Frame(outer, bg=BG_ROOT)
        body.pack(fill=tk.BOTH, expand=True)

        # Left column: QR Code Card
        qr_card = tk.Frame(body, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=16, pady=16)
        qr_card.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 14))

        qr_frame = tk.Frame(qr_card, bg="#FFFFFF", padx=10, pady=10)
        qr_frame.pack()
        self._qr_label = tk.Label(qr_frame, bg="#FFFFFF", width=220, height=220)
        self._qr_label.pack()

        tk.Label(
            qr_card,
            text="Scan with your Phone Camera",
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Segoe UI Semibold", 10),
        ).pack(pady=(12, 2))
        tk.Label(
            qr_card,
            text="Phone & laptop must share Wi-Fi\n(or phone Wi-Fi hotspot)",
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.CENTER,
        ).pack(pady=(0, 10))

        HoverButton(qr_card, "Open Web Dashboard", self._open_host_browser).pack(fill=tk.X)

        # Right column: Controls & Connection Details
        info_card = tk.Frame(body, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER, padx=18, pady=16)
        info_card.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        # Status badge
        status_row = tk.Frame(info_card, bg=BG_CARD)
        status_row.pack(fill=tk.X, pady=(0, 10))
        self._status_lbl = tk.Label(
            status_row,
            textvariable=self._status_var,
            bg=BG_CARD,
            fg=SUCCESS,
            font=("Segoe UI Semibold", 10),
        )
        self._status_lbl.pack(side=tk.LEFT)

        # Network adapter IP selector
        ip_row = tk.Frame(info_card, bg=BG_CARD)
        ip_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(ip_row, text="Wi-Fi IP:", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 9), width=11, anchor="w").pack(side=tk.LEFT)
        self._ip_combo = ttk.Combobox(ip_row, textvariable=self._selected_ip_var, state="readonly", width=18)
        self._ip_combo.pack(side=tk.LEFT)
        self._ip_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_qr_only())

        # Phone URL row
        url_row = tk.Frame(info_card, bg=BG_CARD)
        url_row.pack(fill=tk.X, pady=(0, 10))
        tk.Label(url_row, text="Phone URL:", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 9), width=11, anchor="w").pack(side=tk.LEFT)
        url_entry = tk.Entry(
            url_row,
            textvariable=self._url_var,
            state="readonly",
            readonlybackground=BG_ELEVATED,
            fg="#BAE6FD",
            relief=tk.FLAT,
            font=("Consolas", 10),
        )
        url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5, padx=(0, 8))
        HoverButton(url_row, "Copy", self._copy_url, primary=True).pack(side=tk.RIGHT)

        # PIN row
        pin_row = tk.Frame(info_card, bg=BG_CARD)
        pin_row.pack(fill=tk.X, pady=(0, 12))
        tk.Label(pin_row, text="Pairing PIN:", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 9), width=11, anchor="w").pack(side=tk.LEFT)
        tk.Label(
            pin_row,
            textvariable=self._pin_var,
            bg=BG_CARD,
            fg=SUCCESS,
            font=("Segoe UI Bold", 16),
        ).pack(side=tk.LEFT, padx=(0, 14))
        tk.Checkbutton(
            pin_row,
            text="Require PIN",
            variable=self._require_pin_var,
            command=self._on_pin_toggle,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            selectcolor=BG_ELEVATED,
            activebackground=BG_CARD,
            activeforeground=TEXT_PRIMARY,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=(0, 8))
        HoverButton(pin_row, "New PIN", self._regen_pin).pack(side=tk.RIGHT)

        # Display selector
        mon_row = tk.Frame(info_card, bg=BG_CARD)
        mon_row.pack(fill=tk.X, pady=(0, 10))
        tk.Label(mon_row, text="Cast Display:", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 9), width=11, anchor="w").pack(side=tk.LEFT)
        self._mon_frame = tk.Frame(mon_row, bg=BG_CARD)
        self._mon_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

        # Quality selector
        qual_row = tk.Frame(info_card, bg=BG_CARD)
        qual_row.pack(fill=tk.X, pady=(0, 12))
        tk.Label(qual_row, text="Quality:", bg=BG_CARD, fg=TEXT_SECONDARY, font=("Segoe UI", 9), width=11, anchor="w").pack(side=tk.LEFT)
        for key, label in (("ultra_fast", "Ultra Fast"), ("balanced", "Balanced"), ("crisp", "Crisp HD")):
            tk.Radiobutton(
                qual_row,
                text=label,
                variable=self._preset_var,
                value=key,
                command=lambda k=key: self.backend.set_preset(k),
                bg=BG_CARD,
                fg=TEXT_PRIMARY,
                selectcolor=BG_ELEVATED,
                activebackground=BG_CARD,
                activeforeground=TEXT_PRIMARY,
                font=("Segoe UI", 9),
            ).pack(side=tk.LEFT, padx=(0, 10))

        # Connected devices box
        clients_box = tk.Frame(info_card, bg=BG_ELEVATED, padx=12, pady=10)
        clients_box.pack(fill=tk.X, pady=(2, 10))
        tk.Label(
            clients_box,
            textvariable=self._clients_var,
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 9),
            justify=tk.LEFT,
            anchor="w",
        ).pack(fill=tk.X)

        # Gesture cheat sheet & Firewall note
        tk.Label(
            info_card,
            text=(
                "Phone Gestures: Tap = Left Click  |  Double-Tap = Double Click  |  "
                "Hold / 2-Finger Tap = Right Click\n"
                "1-Finger Drag = Drag/Move  |  2-Finger Slide = Scroll  |  Pinch = Zoom\n"
                "Tip: Allow TouchCast on Private networks if Windows Firewall prompts."
            ),
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            font=("Segoe UI", 8),
            justify=tk.LEFT,
        ).pack(anchor="w", side=tk.BOTTOM)

    def _current_pair_url(self) -> str:
        ips = get_lan_ips()
        ip = self._selected_ip_var.get()
        if ip not in ips:
            ip = ips[0]
            self._selected_ip_var.set(ip)
        return build_pair_url(
            ip,
            self.backend.active_port,
            pin=self.config.pin,
            require_pin=self.config.require_pin,
        )

    def _refresh_qr_only(self) -> None:
        url = self._current_pair_url()
        self._url_var.set(url)
        if url == self._last_qr_url:
            return
        self._last_qr_url = url
        png_bytes = generate_qr_png(url)
        pil_img = Image.open(io.BytesIO(png_bytes)).resize((220, 220), Image.Resampling.NEAREST)
        self._qr_photo = ImageTk.PhotoImage(pil_img)
        self._qr_label.configure(image=self._qr_photo)

    def _refresh_ui(self) -> None:
        ips = get_lan_ips()
        self._ip_combo["values"] = ips
        if self._selected_ip_var.get() not in ips:
            self._selected_ip_var.set(ips[0])

        if self.backend.is_running:
            self._status_var.set(f"● LIVE & READY on port {self.backend.active_port}")
            self._status_lbl.configure(fg=SUCCESS)
            self._toggle_btn.configure(text="Stop Server")
        else:
            self._status_var.set("● SERVER STOPPED")
            self._status_lbl.configure(fg=DANGER)
            self._toggle_btn.configure(text="Start Server")

        self._pin_var.set(self.config.pin if self.config.require_pin else "OFF")
        self._refresh_qr_only()

        snap = self.backend.get_snapshot()
        if snap:
            # Rebuild monitor radio buttons if monitor list changed
            monitors = snap.get("monitors", [])
            existing = getattr(self, "_rendered_monitors", None)
            sig = [(m["index"], m["label"]) for m in monitors]
            if sig != existing:
                self._rendered_monitors = sig
                for w in self._mon_frame.winfo_children():
                    w.destroy()
                for m in monitors:
                    short = "All Screens" if m["index"] == 0 else f"Display {m['index']} ({m['width']}×{m['height']})"
                    tk.Radiobutton(
                        self._mon_frame,
                        text=short,
                        variable=self._monitor_var,
                        value=m["index"],
                        command=lambda i=m["index"]: self.backend.set_monitor(i),
                        bg=BG_CARD,
                        fg=TEXT_PRIMARY,
                        selectcolor=BG_ELEVATED,
                        activebackground=BG_CARD,
                        activeforeground=TEXT_PRIMARY,
                        font=("Segoe UI", 9),
                    ).pack(side=tk.LEFT, padx=(0, 8))

            clients = snap.get("connected_clients", [])
            if not clients:
                self._clients_var.set("No phone connected yet. Point your phone camera at the QR code.")
            else:
                lines = [
                    f"Connected: {c['remote']}  (Display {c['monitor']}, {c['preset']}, {c['connected_s']}s)"
                    for c in clients
                ]
                self._clients_var.set("\n".join(lines))

    def _poll_loop(self) -> None:
        self._refresh_ui()
        self.root.after(1500, self._poll_loop)

    def _copy_url(self) -> None:
        url = self._url_var.get()
        self.root.clipboard_clear()
        self.root.clipboard_append(url)
        self._status_var.set("● Phone URL copied to clipboard!")

    def _open_host_browser(self) -> None:
        if self.backend.is_running:
            webbrowser.open(f"http://127.0.0.1:{self.backend.active_port}/host")

    def _on_pin_toggle(self) -> None:
        req = bool(self._require_pin_var.get())
        self.backend.set_pin_policy(req)
        self._last_qr_url = ""
        self._refresh_ui()

    def _regen_pin(self) -> None:
        new_pin = f"{secrets.randbelow(9000) + 1000}"
        self._require_pin_var.set(True)
        self.backend.set_pin_policy(True, new_pin)
        self._last_qr_url = ""
        self._refresh_ui()

    def _toggle_server(self) -> None:
        if self.backend.is_running:
            self.backend.stop()
        else:
            ok, err = self.backend.start()
            if not ok:
                messagebox.showerror(APP_NAME, f"Could not start server:\n{err}", parent=self.root)
        self._last_qr_url = ""
        self._refresh_ui()

    def _show_license_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"{APP_NAME} — License, EULA & Third-Party Notices")
        win.configure(bg=BG_ROOT)
        win.geometry("620x460")
        _apply_dark_titlebar(win)

        txt = scrolledtext.ScrolledText(
            win,
            wrap=tk.WORD,
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
            font=("Consolas", 9),
            relief=tk.FLAT,
            padx=12,
            pady=12,
        )
        txt.pack(fill=tk.BOTH, expand=True, padx=14, pady=14)

        sections: list[str] = []
        for fname in ("EULA.txt", "LICENSE.txt", "THIRD_PARTY_NOTICES.txt"):
            p = resource_path(fname)
            if p.exists():
                sections.append(p.read_text(encoding="utf-8").strip())
        txt.insert("1.0", ("\n\n" + ("=" * 68) + "\n\n").join(sections) or "MIT License")
        txt.configure(state=tk.DISABLED)

    def _on_close(self) -> None:
        self.backend.stop()
        self.root.destroy()

    def run(self) -> int:
        self.root.mainloop()
        return 0


def run_desktop_gui(config: ServerConfig) -> int:
    app = TouchCastDesktopApp(config)
    return app.run()
