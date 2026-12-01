"""Configuration, LAN IP discovery, pairing PIN generation, and presets."""

from __future__ import annotations

import ipaddress
import os
import secrets
import socket
import sys
from dataclasses import dataclass, field
from pathlib import Path

APP_NAME = "TouchCast"
APP_VERSION = "1.0.0"
APP_PUBLISHER = "TouchCast Contributors"


def resource_path(*parts: str) -> Path:
    """Resolve bundled resource paths in both source and PyInstaller frozen builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base.joinpath(*parts)


QUALITY_PRESETS: dict[str, dict[str, int]] = {
    "ultra_fast": {"max_width": 960, "jpeg_quality": 55, "target_fps": 35},
    "balanced": {"max_width": 1280, "jpeg_quality": 72, "target_fps": 30},
    "crisp": {"max_width": 1920, "jpeg_quality": 85, "target_fps": 24},
}


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8765
    pin: str = field(default_factory=lambda: f"{secrets.randbelow(9000) + 1000}")
    require_pin: bool = True
    monitor_index: int = 1  # 1 = primary monitor, 0 = all monitors combined
    preset: str = "balanced"
    max_width: int = 1280
    jpeg_quality: int = 72
    target_fps: int = 30
    open_dashboard: bool = True

    def apply_preset(self, preset_name: str) -> bool:
        preset = QUALITY_PRESETS.get(preset_name)
        if not preset:
            return False
        self.preset = preset_name
        self.max_width = preset["max_width"]
        self.jpeg_quality = preset["jpeg_quality"]
        self.target_fps = preset["target_fps"]
        return True


def _is_virtual_or_tunnel(ip: str) -> bool:
    """Return True for link-local or common virtual adapter subnets."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        return True
    return False


def get_lan_ips() -> list[str]:
    """Discover local IPv4 addresses sorted by best LAN reachability."""
    found: list[str] = []

    # Primary heuristic: UDP route probe (does not transmit packets)
    for target in ("192.168.1.1", "10.0.0.1", "8.8.8.8"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if ip and not _is_virtual_or_tunnel(ip) and ip not in found:
                found.append(ip)
        except OSError:
            pass
        finally:
            sock.close()

    # Fallback: enumerate hostname addresses
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not _is_virtual_or_tunnel(ip) and ip not in found:
                found.append(ip)
    except OSError:
        pass

    if not found:
        found.append("127.0.0.1")

    def _score(ip: str) -> tuple[int, str]:
        if ip.startswith("192.168."):
            return (0, ip)
        if ip.startswith("10."):
            return (1, ip)
        if ip.startswith("172."):
            return (2, ip)
        return (3, ip)

    found.sort(key=_score)
    return found


def build_pair_url(ip: str, port: int, pin: str | None = None, require_pin: bool = True) -> str:
    base = f"http://{ip}:{port}/"
    if require_pin and pin:
        return f"{base}?pin={pin}"
    return base


def get_computer_name() -> str:
    return os.environ.get("COMPUTERNAME") or socket.gethostname() or "Windows Laptop"
