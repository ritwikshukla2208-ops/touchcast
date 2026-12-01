"""QR code SVG, PNG, and terminal Unicode rendering for instant phone pairing."""

from __future__ import annotations

import io
import qrcode
import qrcode.image.svg


def generate_qr_svg(url: str) -> str:
    """Return a clean inline SVG QR code for the pairing URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def generate_qr_png(url: str) -> bytes:
    """Return PNG bytes for the pairing URL QR code."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_qr_terminal(url: str) -> str:
    """Render a compact Unicode half-block QR code suitable for Windows terminals."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=1,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    lines: list[str] = []
    rows = len(matrix)
    for r in range(0, rows, 2):
        top_row = matrix[r]
        bot_row = matrix[r + 1] if r + 1 < rows else [False] * len(top_row)
        chars: list[str] = []
        for top, bot in zip(top_row, bot_row):
            if top and bot:
                chars.append("█")
            elif top and not bot:
                chars.append("▀")
            elif not top and bot:
                chars.append("▄")
            else:
                chars.append(" ")
        lines.append("".join(chars))
    return "\n".join(lines)
