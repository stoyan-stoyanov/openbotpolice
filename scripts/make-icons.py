"""Draw Sensor's app icon and menu bar icons as PNGs, with no image library.

    python scripts/make-icons.py   # then: npx --prefix frontend tauri icon src-tauri/icons/app-icon.png

The app icon is rings around a dot on a dark rounded square. The menu bar icons are the same
mark in black on transparent, which macOS tints for the menu bar (a template image); the alert
one adds a dot in the corner for open issues. Linux panels get the app icon instead, which reads
on light and dark panels alike.
"""

import math
import struct
import zlib
from pathlib import Path

ICONS = Path(__file__).resolve().parent.parent / "src-tauri" / "icons"


def png(path: Path, size: int, pixel) -> None:
    """Write `pixel(x, y) -> (r, g, b, a)` sampled 4x4 per pixel."""
    rows = bytearray()
    samples = [(i + 0.5) / 4 for i in range(4)]
    for y in range(size):
        rows.append(0)
        for x in range(size):
            total = [0.0, 0.0, 0.0, 0.0]
            for sy in samples:
                for sx in samples:
                    r, g, b, a = pixel((x + sx) / size, (y + sy) / size)
                    total[0] += r * a
                    total[1] += g * a
                    total[2] += b * a
                    total[3] += a
            alpha = total[3] / 16
            colour = [round(c / total[3]) if total[3] else 0 for c in total[:3]]
            rows.extend([*colour, round(alpha * 255)])

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


def rounded_square(x: float, y: float, inset: float, radius: float) -> bool:
    lo, hi = inset, 1 - inset
    if not (lo <= x <= hi and lo <= y <= hi):
        return False
    cx = min(max(x, lo + radius), hi - radius)
    cy = min(max(y, lo + radius), hi - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius**2


def ring(distance: float, radius: float, width: float) -> bool:
    return abs(distance - radius) <= width / 2


def app_icon(x: float, y: float):
    # macOS app icons keep a margin around the rounded square.
    if not rounded_square(x, y, 0.1, 0.18):
        return (0, 0, 0, 0)
    d = math.hypot(x - 0.5, y - 0.5)
    if d <= 0.075:
        return (245, 166, 35, 1.0)
    if ring(d, 0.17, 0.045):
        return (236, 236, 238, 1.0)
    if ring(d, 0.27, 0.035):
        return (118, 118, 122, 1.0)
    # A soft gradient, lighter at the top.
    shade = 30 - round(12 * y)
    return (shade, shade, shade + 3, 1.0)


def tray(alert: bool):
    def pixel(x: float, y: float):
        d = math.hypot(x - 0.5, y - 0.5)
        if d <= 0.12 or ring(d, 0.3, 0.1) or ring(d, 0.46, 0.07) and not (alert and x > 0.62 and y < 0.38):
            return (0, 0, 0, 1.0)
        if alert and math.hypot(x - 0.82, y - 0.18) <= 0.15:
            return (0, 0, 0, 1.0)
        return (0, 0, 0, 0)

    return pixel


def linux_tray(alert: bool):
    """Linux panels can be light or dark and don't tint icons: the app icon, with a dot for issues."""

    def pixel(x: float, y: float):
        if alert and math.hypot(x - 0.8, y - 0.2) <= 0.17:
            return (230, 72, 60, 1.0)
        return app_icon(0.1 + x * 0.8, 0.1 + y * 0.8)

    return pixel


if __name__ == "__main__":
    ICONS.mkdir(parents=True, exist_ok=True)
    png(ICONS / "app-icon.png", 1024, app_icon)
    for name, alert in (("tray", False), ("tray-alert", True)):
        png(ICONS / f"{name}.png", 44, tray(alert))
        png(ICONS / f"{name}-linux.png", 44, linux_tray(alert))
    print(f"Wrote icons to {ICONS}")
