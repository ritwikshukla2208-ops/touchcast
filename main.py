"""TouchCast entrypoint: launches Desktop GUI by default, or CLI mode with --cli."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import webbrowser

from app.config import QUALITY_PRESETS, ServerConfig, build_pair_url, get_lan_ips
from app.qr_helper import generate_qr_terminal
from app.server import TouchCastServer


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="TouchCast: Mirror your laptop screen to your phone and control it with touch."
    )
    parser.add_argument("--cli", action="store_true", help="Run in headless terminal/CLI mode instead of Desktop GUI")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP/WebSocket port (default: 8765)")
    parser.add_argument("--pin", default=None, help="Custom pairing PIN (default: random 4-digit)")
    parser.add_argument("--no-pin", action="store_true", help="Disable pairing PIN check")
    parser.add_argument(
        "--monitor",
        type=int,
        default=1,
        help="Initial monitor index (1 = primary, 2 = secondary, 0 = all displays)",
    )
    parser.add_argument(
        "--preset",
        choices=list(QUALITY_PRESETS.keys()),
        default="balanced",
        help="Quality preset (default: balanced)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open the local QR Host Dashboard in a browser window (CLI mode)",
    )
    return parser.parse_args(argv)


async def run_server(config: ServerConfig) -> None:
    server = TouchCastServer(config)
    port = await server.start()
    ips = get_lan_ips()
    primary_url = build_pair_url(ips[0], port, pin=config.pin, require_pin=config.require_pin)
    host_dashboard = f"http://127.0.0.1:{port}/host"

    print("=" * 68)
    print("  TOUCHCAST - REAL-TIME PHONE DISPLAY MIRROR & TOUCH CONTROLLER")
    print("=" * 68)
    print(f"  Primary Phone URL : {primary_url}")
    if len(ips) > 1:
        for alt in ips[1:]:
            alt_url = build_pair_url(alt, port, pin=config.pin, require_pin=config.require_pin)
            print(f"  Alternate URL     : {alt_url}")
    print(f"  Pairing PIN       : {config.pin if config.require_pin else 'DISABLED (--no-pin)'}")
    print(f"  Host Dashboard    : {host_dashboard}")
    print(f"  Stream Preset     : {config.preset} ({config.max_width}px, Q{config.jpeg_quality}, {config.target_fps} FPS)")
    print("-" * 68)
    print("  Scan this QR code with your phone camera (same Wi-Fi network):\n")
    try:
        print(generate_qr_terminal(primary_url))
    except Exception:
        print("  (Open Host Dashboard URL above to view QR code)")
    print("\n  If Windows Firewall prompts, allow access on Private networks.")
    print("  Press Ctrl+C to stop TouchCast.")
    print("=" * 68, flush=True)

    if config.open_dashboard:
        try:
            webbrowser.open(host_dashboard)
        except Exception:
            pass

    stop_event = asyncio.Event()
    try:
        await stop_event.wait()
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        await server.stop()


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure") and sys.stdout is not None:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    if sys.stderr is None:
        logging.basicConfig(handlers=[logging.NullHandler()], level=logging.INFO)
    else:
        logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s")
    args = parse_args(argv)
    config = ServerConfig(
        host=args.host,
        port=args.port,
        require_pin=not args.no_pin,
        monitor_index=args.monitor,
        open_dashboard=not args.no_browser,
    )
    if args.pin is not None:
        config.pin = args.pin
    config.apply_preset(args.preset)

    if args.cli:
        try:
            asyncio.run(run_server(config))
        except KeyboardInterrupt:
            print("\nTouchCast stopped.")
        return 0

    from app.desktop_gui import run_desktop_gui
    return run_desktop_gui(config)


if __name__ == "__main__":
    raise SystemExit(main())
