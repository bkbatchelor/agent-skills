#!/usr/bin/env python3
"""
Recolor the default neon terminal-box badge via HSV hue remapping so it matches
a video's color palette, preserving alpha transparency.

Usage:
  recolor_logo.py <input-png> <output-png> [--primary #8b5cf6] [--secondary #10b981] [--saturation 0.88]
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
from PIL import Image


def hex_to_hue(hex_color: str) -> float:
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", hex_color.strip())
    if not m:
        raise ValueError(f"Expected 6-digit hex color like #8b5cf6, got: {hex_color!r}")
    raw = m.group(1)
    r, g, b = (int(raw[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    mx, mn = max(r, g, b), min(r, g, b)
    df = mx - mn
    if df <= 1e-6:
        return 0.0
    if mx == r:
        h = ((g - b) / df) % 6.0
    elif mx == g:
        h = ((b - r) / df) + 2.0
    else:
        h = ((r - g) / df) + 4.0
    return (h * 60.0) % 360.0


def rgb_to_hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    df = mx - mn
    h = np.zeros_like(mx)
    mask = df > 1e-6
    rm = mask & (mx == r)
    gm = mask & (mx == g)
    bm = mask & (mx == b)
    h[rm] = ((g[rm] - b[rm]) / df[rm]) % 6.0
    h[gm] = ((b[gm] - r[gm]) / df[gm]) + 2.0
    h[bm] = ((r[bm] - g[bm]) / df[bm]) + 4.0
    h = (h * 60.0) % 360.0
    s = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
    v = mx
    return h, s, v


def hsv_to_rgb(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    c = v * s
    x = c * (1.0 - np.abs(((h / 60.0) % 2.0) - 1.0))
    m = v - c
    hi = (np.floor(h / 60.0).astype(np.int32)) % 6
    r = np.zeros_like(v)
    g = np.zeros_like(v)
    b = np.zeros_like(v)
    for idx, (rv, gv, bv) in enumerate(
        [(c, x, 0), (x, c, 0), (0, c, x), (0, x, c), (x, 0, c), (c, 0, x)]
    ):
        mk = hi == idx
        r[mk] = rv[mk] if isinstance(rv, np.ndarray) else rv
        g[mk] = gv[mk] if isinstance(gv, np.ndarray) else gv
        b[mk] = bv[mk] if isinstance(bv, np.ndarray) else bv
    return np.stack([r + m, g + m, b + m], axis=-1)


def recolor_logo(
    src: Path,
    dst: Path,
    primary_hex: str = "#8b5cf6",
    secondary_hex: str = "#10b981",
    saturation: float = 0.88,
) -> Path:
    primary_hue = hex_to_hue(primary_hex)
    secondary_hue = hex_to_hue(secondary_hex)

    img = Image.open(src).convert("RGBA")
    rgba = np.asarray(img, dtype=np.float32) / 255.0
    rgb = rgba[..., :3]
    alpha = rgba[..., 3:4]

    h, s, v = rgb_to_hsv(rgb)
    h_new = h.copy()

    # Remap magenta/pink band (255..355 deg) around primary_hue (22 deg span).
    mag = (h >= 255.0) & (h <= 355.0)
    h_new[mag] = ((primary_hue - 6.0) + (h[mag] - 255.0) * (22.0 / 100.0)) % 360.0

    # Shift cyan band (165..225 deg, peaking ~186 deg) toward secondary_hue.
    cya = (h >= 165.0) & (h < 225.0)
    delta = ((secondary_hue - 186.0 + 180.0) % 360.0) - 180.0
    u = (h[cya] - 165.0) / 60.0
    shift = delta * (np.sin(np.pi * np.clip(u, 0.0, 1.0)) ** 0.85)
    h_new[cya] = (h[cya] + shift) % 360.0

    s_new = np.clip(s * saturation, 0.0, 1.0)
    out_rgb = hsv_to_rgb(h_new, s_new, v)
    out_rgba = np.concatenate([out_rgb, alpha], axis=-1)
    out_u8 = np.clip(np.round(out_rgba * 255.0), 0, 255).astype(np.uint8)

    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(out_u8, "RGBA").save(dst, "PNG", optimize=True)
    return dst


def main() -> None:
    parser = argparse.ArgumentParser(description="Palette-match the default neon closing logo.")
    parser.add_argument("input", type=Path, help="Source logo PNG path")
    parser.add_argument("output", type=Path, help="Output recolored PNG path")
    parser.add_argument("--primary", default="#8b5cf6", help="Target hex color for magenta/pink hues (default: #8b5cf6)")
    parser.add_argument("--secondary", default="#10b981", help="Target hex color for cyan hues (default: #10b981)")
    parser.add_argument("--saturation", type=float, default=0.88, help="Saturation multiplier (default: 0.88)")
    args = parser.parse_args()

    if not args.input.is_file():
        raise SystemExit(f"FAIL: {args.input} not found")

    out = recolor_logo(
        args.input,
        args.output,
        primary_hex=args.primary,
        secondary_hex=args.secondary,
        saturation=args.saturation,
    )
    print(out)


if __name__ == "__main__":
    main()
