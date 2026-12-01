"""Generate crisp multi-size app_icon.ico for TouchCast executables."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def build_touchcast_icon(size: int = 256) -> Image.Image:
    """Draw a modern dark-slate laptop + phone touch cast icon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 256.0

    # Rounded dark badge background with cyan/blue border
    pad = int(round(10 * s))
    rad = int(round(52 * s))
    d.rounded_rectangle(
        (pad, pad, size - pad, size - pad),
        radius=rad,
        fill=(11, 18, 34, 255),
        outline=(56, 189, 248, 255),
        width=max(2, int(round(8 * s))),
    )

    # Laptop display silhouette (left/upper)
    lap_l, lap_t, lap_r, lap_b = (
        int(round(40 * s)),
        int(round(54 * s)),
        int(round(192 * s)),
        int(round(154 * s)),
    )
    d.rounded_rectangle(
        (lap_l, lap_t, lap_r, lap_b),
        radius=int(round(14 * s)),
        fill=(23, 37, 84, 255),
        outline=(56, 189, 248, 255),
        width=max(2, int(round(6 * s))),
    )
    # Laptop base
    d.rounded_rectangle(
        (int(round(28 * s)), int(round(158 * s)), int(round(204 * s)), int(round(172 * s))),
        radius=int(round(6 * s)),
        fill=(148, 163, 184, 255),
    )

    # Cast signal waves inside laptop
    cx, cy = int(round(92 * s)), int(round(124 * s))
    for r_val in (22, 42):
        rr = int(round(r_val * s))
        d.arc(
            (cx - rr, cy - rr, cx + rr, cy + rr),
            start=270,
            end=360,
            fill=(52, 211, 153, 255),
            width=max(2, int(round(6 * s))),
        )
    dot_r = max(2, int(round(6 * s)))
    d.ellipse((cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r), fill=(52, 211, 153, 255))

    # Overlapping Phone silhouette (bottom right) with touch ripple
    ph_l, ph_t, ph_r, ph_b = (
        int(round(142 * s)),
        int(round(104 * s)),
        int(round(218 * s)),
        int(round(218 * s)),
    )
    d.rounded_rectangle(
        (ph_l, ph_t, ph_r, ph_b),
        radius=int(round(16 * s)),
        fill=(15, 23, 42, 255),
        outline=(248, 250, 252, 255),
        width=max(2, int(round(6 * s))),
    )
    d.rounded_rectangle(
        (ph_l + int(round(8 * s)), ph_t + int(round(14 * s)), ph_r - int(round(8 * s)), ph_b - int(round(14 * s))),
        radius=int(round(8 * s)),
        fill=(37, 99, 235, 255),
    )
    # Touch point + ripple on phone screen
    tx, ty = int(round(180 * s)), int(round(160 * s))
    tr1 = max(2, int(round(14 * s)))
    tr2 = max(1, int(round(6 * s)))
    d.ellipse((tx - tr1, ty - tr1, tx + tr1, ty + tr1), outline=(186, 230, 253, 255), width=max(1, int(round(4 * s))))
    d.ellipse((tx - tr2, ty - tr2, tx + tr2, ty + tr2), fill=(255, 255, 255, 255))
    return img


def main() -> None:
    out_path = Path(__file__).resolve().parents[1] / "app_icon.ico"
    base = build_touchcast_icon(256)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    base.save(out_path, format="ICO", sizes=sizes)
    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
