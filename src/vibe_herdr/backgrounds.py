"""Background artwork for Herdr Desktop.

Art is rendered as a high-resolution, palette-matched three.js scene through a headless
Chromium browser (`render3d`). When no browser is available the small pure-Python renderers
below are used instead, so a background always exists.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import struct
import tempfile
import threading
import zlib
from pathlib import Path

from vibe_herdr.models import HerdrTheme, hex_to_rgb
from vibe_herdr.render3d import (
    THREE_VERSION,
    RenderCancelled,
    RenderError,
    find_browser,
    render_job,
)

# Bump to invalidate every cached image after a change to the scenes.
RENDER_VERSION = 1

# 16:10 covers a 4K or Retina laptop window without upscaling.
DEFAULT_BROWSER_SIZE = (3840, 2400)
DEFAULT_FALLBACK_SIZE = (384, 216)
MAX_CACHED_IMAGES = 60

# Closest pure-Python pattern for art that only exists as a three.js scene.
_FALLBACK_PATTERN = {
    "orbs": "mesh",
    "crystals": "hex",
    "knot": "mesh",
    "ribbons": "aurora",
    "blocks": "hex",
    "dunes": "aurora",
    "topo": "paper",
    "warp": "starfield",
    "pixels": "scanlines",
}

_CACHE_FILE_RE = re.compile(r"^vibe-[a-z]+-[0-9a-f]{10}\.(png|jpg)$")
_browser_failures = 0


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _encode_rgb_png(width: int, height: int, rows: list[bytearray]) -> bytes:
    """Encode raw RGB row bytearrays (each length `width * 3`) into a valid PNG."""
    raw = bytearray()
    for row in rows:
        raw.append(0)  # Filter type 0 (None)
        raw.extend(row)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), level=6))
        + _png_chunk(b"IEND", b"")
    )


def _clamp_byte(v: float) -> int:
    if v <= 0.0:
        return 0
    if v >= 255.0:
        return 255
    return int(v)


def _lerp_rgb(
    c1: tuple[int, int, int], c2: tuple[int, int, int], t: float
) -> tuple[float, float, float]:
    return (
        c1[0] + (c2[0] - c1[0]) * t,
        c1[1] + (c2[1] - c1[1]) * t,
        c1[2] + (c2[2] - c1[2]) * t,
    )


def _blend(
    base: tuple[float, float, float],
    overlay: tuple[int, int, int],
    alpha: float,
) -> tuple[float, float, float]:
    inv = 1.0 - alpha
    return (
        base[0] * inv + overlay[0] * alpha,
        base[1] * inv + overlay[1] * alpha,
        base[2] * inv + overlay[2] * alpha,
    )


def _pattern_palette(theme: HerdrTheme) -> dict[str, tuple[int, int, int]]:
    t = theme.tokens
    ls = theme.layout
    c_from = ls.bg_gradient_from or t["sidebar_bg"]
    c_to = ls.bg_gradient_to or t["surface_dim"]
    return {
        "from": hex_to_rgb(c_from),
        "to": hex_to_rgb(c_to),
        "bg": hex_to_rgb(t["sidebar_bg"]),
        "dim": hex_to_rgb(t["surface_dim"]),
        "accent": hex_to_rgb(t["accent"]),
        "blue": hex_to_rgb(t["blue"]),
        "teal": hex_to_rgb(t["teal"]),
        "mauve": hex_to_rgb(t["mauve"]),
        "peach": hex_to_rgb(t["peach"]),
        "yellow": hex_to_rgb(t["yellow"]),
        "border": hex_to_rgb(t["overlay0"]),
        "text": hex_to_rgb(t["text"]),
    }


def _render_mesh(
    w: int, h: int, p: dict[str, tuple[int, int, int]], light: bool
) -> list[bytearray]:
    """Multi-point holographic aurora mesh with glowing radial color orbs."""
    orbs = [
        (0.18, 0.22, p["accent"], 0.42 if not light else 0.14, 0.55),
        (0.82, 0.26, p["blue"], 0.36 if not light else 0.12, 0.60),
        (0.72, 0.80, p["mauve"], 0.38 if not light else 0.12, 0.58),
        (0.24, 0.82, p["teal"], 0.28 if not light else 0.10, 0.52),
    ]
    rows: list[bytearray] = []
    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["from"], p["to"], (nx * 0.45 + ny * 0.55))
            for ox, oy, oc, strength, radius in orbs:
                dx = nx - ox
                dy = ny - oy
                d2 = dx * dx + dy * dy
                rad2 = radius * radius
                if d2 < rad2:
                    falloff = (1.0 - d2 / rad2) ** 2 * strength
                    r, g, b = _blend((r, g, b), oc, falloff)
            idx = x * 3
            row[idx] = _clamp_byte(r)
            row[idx + 1] = _clamp_byte(g)
            row[idx + 2] = _clamp_byte(b)
        rows.append(row)
    return rows


def _render_starfield(
    w: int, h: int, p: dict[str, tuple[int, int, int]], seed: int
) -> list[bytearray]:
    """Deep space nebula clouds + multi-scale crisp starfield with diffraction sparks."""
    rng = random.Random(seed)
    nebulae = [
        (0.25, 0.30, p["mauve"], 0.30, 0.50),
        (0.75, 0.62, p["blue"], 0.28, 0.55),
        (0.50, 0.20, p["accent"], 0.22, 0.42),
    ]
    rows: list[bytearray] = []
    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["from"], p["to"], ny * 0.75 + nx * 0.25)
            for ox, oy, oc, strength, rad in nebulae:
                d2 = (nx - ox) ** 2 + (ny - oy) ** 2
                r2 = rad * rad
                if d2 < r2:
                    f = (1.0 - d2 / r2) ** 2.2 * strength
                    r, g, b = _blend((r, g, b), oc, f)
            idx = x * 3
            row[idx] = _clamp_byte(r)
            row[idx + 1] = _clamp_byte(g)
            row[idx + 2] = _clamp_byte(b)
        rows.append(row)

    # Stamp crisp twinkling stars + a few bright cross-flare stars
    star_colors = [p["text"], p["blue"], p["accent"], p["teal"], p["yellow"]]
    for i in range(130):
        sx = rng.randint(2, w - 3)
        sy = rng.randint(2, h - 3)
        sc = star_colors[i % len(star_colors)]
        bright = rng.uniform(0.45, 0.98)
        row = rows[sy]
        idx = sx * 3
        nr, ng, nb = _blend((row[idx], row[idx + 1], row[idx + 2]), sc, bright)
        row[idx], row[idx + 1], row[idx + 2] = _clamp_byte(nr), _clamp_byte(ng), _clamp_byte(nb)
        if i < 22:
            # Soft 4-way starlight flare
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                r2 = rows[sy + dy]
                i2 = (sx + dx) * 3
                fr, fg, fb = _blend((r2[i2], r2[i2 + 1], r2[i2 + 2]), sc, bright * 0.45)
                r2[i2], r2[i2 + 1], r2[i2 + 2] = _clamp_byte(fr), _clamp_byte(fg), _clamp_byte(fb)
    return rows


def _render_synthgrid(
    w: int, h: int, p: dict[str, tuple[int, int, int]]
) -> list[bytearray]:
    """Outrun retro sunset horizon + glowing perspective neon laser grid."""
    horizon = int(h * 0.56)
    sun_cx = w * 0.5
    sun_cy = h * 0.46
    sun_r = h * 0.24
    rows: list[bytearray] = []

    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            if y < horizon:
                # Sky gradient + segmented retro sun
                sky_t = y / max(1, horizon)
                r, g, b = _lerp_rgb(p["to"], p["from"], sky_t)
                dx = x - sun_cx
                dy = y - sun_cy
                dist = math.hypot(dx, dy)
                if dist < sun_r:
                    # Horizontal retro blinds near lower half of sun
                    stripe_band = (y - (sun_cy - sun_r)) / (2 * sun_r)
                    cut = stripe_band > 0.52 and ((y // 4) % 2 == 0)
                    if not cut:
                        sun_col = _lerp_rgb(p["yellow"], p["accent"], stripe_band)
                        edge = min(1.0, (sun_r - dist) / 2.5)
                        r, g, b = _blend(
                            (r, g, b),
                            (_clamp_byte(sun_col[0]), _clamp_byte(sun_col[1]), _clamp_byte(sun_col[2])),
                            0.85 * edge,
                        )
                elif dist < sun_r * 1.9:
                    glow = (1.0 - (dist - sun_r) / (sun_r * 0.9)) ** 2 * 0.25
                    r, g, b = _blend((r, g, b), p["accent"], glow)
            else:
                # Perspective laser grid floor
                depth = (y - horizon + 1) / max(1, h - horizon)
                r, g, b = _lerp_rgb(p["from"], p["dim"], min(1.0, depth * 1.15))
                # Horizon glow line
                if y - horizon <= 2:
                    r, g, b = _blend((r, g, b), p["accent"], 0.65 - 0.2 * (y - horizon))
                # Perspective grid coordinates
                z = 1.0 / (depth + 0.08)
                gx = (nx - 0.5) * z * 1.6
                gz = z * 0.85
                dx_line = abs(gx - round(gx))
                dz_line = abs(gz - round(gz))
                line_w = 0.045 + 0.025 * (1.0 - depth)
                if dx_line < line_w or dz_line < line_w:
                    intensity = (0.28 + 0.42 * depth)
                    line_col = p["blue"] if dx_line < dz_line else p["accent"]
                    r, g, b = _blend((r, g, b), line_col, intensity)

            idx = x * 3
            row[idx] = _clamp_byte(r)
            row[idx + 1] = _clamp_byte(g)
            row[idx + 2] = _clamp_byte(b)
        rows.append(row)
    return rows


def _render_rain(
    w: int, h: int, p: dict[str, tuple[int, int, int]], seed: int
) -> list[bytearray]:
    """Rainy midnight street bokeh circles + diagonal neon rain streaks."""
    rng = random.Random(seed)
    bokeh = [
        (rng.uniform(0.08, 0.92), rng.uniform(0.12, 0.88), rng.choice([p["accent"], p["blue"], p["peach"], p["teal"]]), rng.uniform(0.06, 0.16), rng.uniform(0.14, 0.28))
        for _ in range(10)
    ]
    rows: list[bytearray] = []
    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["from"], p["to"], ny * 0.85 + nx * 0.15)
            for ox, oy, oc, rad, strength in bokeh:
                d2 = (nx - ox) ** 2 + (ny - oy) ** 2
                r2 = rad * rad
                if d2 < r2:
                    soft = (1.0 - d2 / r2) ** 1.6 * strength
                    r, g, b = _blend((r, g, b), oc, soft)
            idx = x * 3
            row[idx] = _clamp_byte(r)
            row[idx + 1] = _clamp_byte(g)
            row[idx + 2] = _clamp_byte(b)
        rows.append(row)

    # Diagonal translucent rain streaks
    for i in range(65):
        x0 = rng.randint(0, w - 1)
        y0 = rng.randint(0, h - 1)
        length = rng.randint(14, 38)
        col = p["accent"] if i % 4 == 0 else (p["blue"] if i % 3 == 0 else p["text"])
        alpha_peak = rng.uniform(0.16, 0.34)
        for step in range(length):
            px = x0 - step // 4
            py = y0 + step
            if 0 <= px < w and 0 <= py < h:
                fade = math.sin(math.pi * step / length) * alpha_peak
                row = rows[py]
                idx = px * 3
                nr, ng, nb = _blend((row[idx], row[idx + 1], row[idx + 2]), col, fade)
                row[idx], row[idx + 1], row[idx + 2] = _clamp_byte(nr), _clamp_byte(ng), _clamp_byte(nb)
    return rows


def _render_aurora(
    w: int, h: int, p: dict[str, tuple[int, int, int]], light: bool
) -> list[bytearray]:
    """Flowing northern lights sinusoidal ribbon curtains."""
    rows: list[bytearray] = []
    strength_scale = 0.20 if light else 0.48
    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["from"], p["to"], ny)
            wave1 = 0.34 + 0.14 * math.sin(nx * 5.2 + 0.6) + 0.05 * math.cos(nx * 11.0)
            wave2 = 0.56 + 0.12 * math.cos(nx * 4.4 - 0.8) + 0.04 * math.sin(nx * 9.5)
            d1 = abs(ny - wave1)
            d2 = abs(ny - wave2)
            if d1 < 0.24:
                f1 = ((1.0 - d1 / 0.24) ** 2.2) * strength_scale
                r, g, b = _blend((r, g, b), p["teal"], f1)
            if d2 < 0.22:
                f2 = ((1.0 - d2 / 0.22) ** 2.2) * (strength_scale * 0.85)
                r, g, b = _blend((r, g, b), p["accent"], f2)
            idx = x * 3
            row[idx] = _clamp_byte(r)
            row[idx + 1] = _clamp_byte(g)
            row[idx + 2] = _clamp_byte(b)
        rows.append(row)
    return rows


def _render_paper(
    w: int, h: int, p: dict[str, tuple[int, int, int]], seed: int, light: bool
) -> list[bytearray]:
    """Tactile card-stock paper grain, subtle organic tooth, and warm edge vignette."""
    rng = random.Random(seed)
    rows: list[bytearray] = []
    grain_amp = 6.5 if light else 5.0
    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        # Faint horizontal cotton fiber streak
        fiber = math.sin(y * 0.65) * 1.4
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["from"], p["to"], ny * 0.8 + nx * 0.2)
            # Soft handling vignette around edges
            edge_dist = math.hypot((nx - 0.5) * 1.4, (ny - 0.5) * 1.2)
            vig = max(0.0, edge_dist - 0.45) * (16.0 if light else 12.0)
            noise = (rng.random() - 0.5) * grain_amp + fiber
            idx = x * 3
            row[idx] = _clamp_byte(r + noise - vig)
            row[idx + 1] = _clamp_byte(g + noise - vig * 1.05)
            row[idx + 2] = _clamp_byte(b + noise - vig * 1.15)
        rows.append(row)
    return rows


def _render_scanlines(
    w: int, h: int, p: dict[str, tuple[int, int, int]], light: bool
) -> list[bytearray]:
    """Retro CRT phosphor scanlines + curved monitor glow vignette."""
    rows: list[bytearray] = []
    for y in range(h):
        ny = y / (h - 1)
        scan = 0.86 if (y % 3 == 0) else 1.0
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["bg"], p["dim"], 0.45)
            center_dist = math.hypot((nx - 0.5) * 1.6, (ny - 0.5) * 1.5)
            # Subtle phosphor center glow
            if center_dist < 0.85:
                glow = ((1.0 - center_dist / 0.85) ** 2) * (0.10 if light else 0.18)
                r, g, b = _blend((r, g, b), p["accent"], glow)
            # Dark monitor bezel vignette
            vig = max(0.0, 1.0 - max(0.0, center_dist - 0.55) * 0.65)
            factor = scan * vig
            idx = x * 3
            row[idx] = _clamp_byte(r * factor)
            row[idx + 1] = _clamp_byte(g * factor)
            row[idx + 2] = _clamp_byte(b * factor)
        rows.append(row)
    return rows


def _render_hex(
    w: int, h: int, p: dict[str, tuple[int, int, int]], light: bool
) -> list[bytearray]:
    """Geometric honeycomb / cyber hex lattice over a smooth gradient."""
    scale = 24.0
    sqrt3 = math.sqrt(3.0)
    rows: list[bytearray] = []
    line_alpha = 0.22 if light else 0.34
    for y in range(h):
        ny = y / (h - 1)
        row = bytearray(w * 3)
        for x in range(w):
            nx = x / (w - 1)
            r, g, b = _lerp_rgb(p["from"], p["to"], nx * 0.4 + ny * 0.6)
            # Axial hex grid distance to nearest cell edge
            px = x / scale
            py = y / scale
            q = (2.0 / 3.0) * px
            rr = (-1.0 / 3.0) * px + (sqrt3 / 3.0) * py
            ss = -q - rr
            rq, rrr, rs = round(q), round(rr), round(ss)
            dq, dr, ds = abs(rq - q), abs(rrr - rr), abs(rs - ss)
            if dq > dr and dq > ds:
                rq = -rrr - rs
            elif dr > ds:
                rrr = -rq - rs
            else:
                rs = -rq - rrr
            # Distance from hex center in cube coords -> edge is near 0.5
            edge = max(abs(q - rq), abs(rr - rrr), abs(ss - rs))
            if edge > 0.44:
                edge_col = p["accent"] if (int(rq + rrr) % 3 == 0) else p["border"]
                r, g, b = _blend((r, g, b), edge_col, line_alpha)
            idx = x * 3
            row[idx] = _clamp_byte(r)
            row[idx + 1] = _clamp_byte(g)
            row[idx + 2] = _clamp_byte(b)
        rows.append(row)
    return rows


def art_palette(theme: HerdrTheme) -> dict[str, str]:
    """Hex colours handed to the three.js scenes."""
    t = theme.tokens
    ls = theme.layout
    return {
        "from": ls.bg_gradient_from or t["sidebar_bg"],
        "to": ls.bg_gradient_to or t["surface_dim"],
        "bg": t["sidebar_bg"],
        "dim": t["surface_dim"],
        "panel": t["sidebar_bg"] if t["panel_bg"] == "reset" else t["panel_bg"],
        "accent": t["accent"],
        "blue": t["blue"],
        "teal": t["teal"],
        "mauve": t["mauve"],
        "peach": t["peach"],
        "yellow": t["yellow"],
        "green": t["green"],
        "red": t["red"],
        "border": t["overlay0"],
        "text": t["text"],
    }


def renderer_kind() -> str:
    """`"browser"` (three.js) or `"python"` (low-res fallback). `VIBE_HERDR_BG_RENDERER` overrides."""
    forced = (os.environ.get("VIBE_HERDR_BG_RENDERER") or "auto").strip().lower()
    if forced == "python":
        return "python"
    if _browser_failures >= 2 and forced != "browser":
        return "python"
    return "browser" if find_browser() else "python"


def renderer_status() -> str:
    """One-line description of how backgrounds will be rendered, for `vibe-herdr check`."""
    browser = find_browser()
    if renderer_kind() == "browser":
        w, h = _resolve_size("browser", None, None)
        return f"three.js {THREE_VERSION} at {w}x{h} via {browser}"
    if browser:
        return "low-res Python fallback (forced by VIBE_HERDR_BG_RENDERER)"
    return "low-res Python fallback (no Chrome, Chromium, Edge or Brave found)"


def _resolve_size(kind: str, width: int | None, height: int | None) -> tuple[int, int]:
    if width and height:
        return (int(width), int(height))
    if kind != "browser":
        return DEFAULT_FALLBACK_SIZE
    raw = os.environ.get("VIBE_HERDR_BG_SIZE", "")
    match = re.fullmatch(r"\s*(\d{3,5})\s*[xX]\s*(\d{3,5})\s*", raw)
    if match:
        return (
            max(640, min(7680, int(match.group(1)))),
            max(400, min(4800, int(match.group(2)))),
        )
    return DEFAULT_BROWSER_SIZE


def _job_params(theme: HerdrTheme, width: int, height: int) -> dict[str, object]:
    ls = theme.layout
    return {
        "scene": ls.bg_pattern,
        "seed": ls.bg_seed,
        "mode": theme.mode,
        "side": ls.sidebar_position,
        "angle": ls.bg_gradient_angle,
        "width": width,
        "height": height,
        "colors": art_palette(theme),
        "format": "image/jpeg",
        "quality": 0.93,
    }


def _target_path(
    theme: HerdrTheme, backgrounds_dir: Path, kind: str, width: int, height: int
) -> Path:
    sig = json.dumps(
        {"v": RENDER_VERSION, "kind": kind, **_job_params(theme, width, height)},
        sort_keys=True,
    )
    digest = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:10]
    ext = "jpg" if kind == "browser" else "png"
    return backgrounds_dir / f"vibe-{theme.layout.bg_pattern}-{digest}.{ext}"


def cached_background_image(
    theme: HerdrTheme,
    backgrounds_dir: Path,
    *,
    width: int | None = None,
    height: int | None = None,
) -> Path | None:
    """Return the already-rendered image for this theme's art, without rendering anything."""
    if theme.layout.bg_pattern == "none":
        return None
    kind = renderer_kind()
    w, h = _resolve_size(kind, width, height)
    path = _target_path(theme, backgrounds_dir, kind, w, h)
    return path if path.exists() else None


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _prune_cache(backgrounds_dir: Path, keep: Path) -> None:
    """Drop the least recently used generated images beyond `MAX_CACHED_IMAGES`."""
    try:
        ours = [
            p for p in backgrounds_dir.iterdir()
            if p.is_file() and _CACHE_FILE_RE.match(p.name) and p != keep
        ]
        ours.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for stale in ours[MAX_CACHED_IMAGES - 1:]:
            stale.unlink(missing_ok=True)
    except OSError:
        pass


def _render_python(theme: HerdrTheme, width: int, height: int, seed: int) -> bytes | None:
    pattern = _FALLBACK_PATTERN.get(theme.layout.bg_pattern, theme.layout.bg_pattern)
    palette = _pattern_palette(theme)
    light = theme.mode == "light"
    if pattern == "mesh":
        rows = _render_mesh(width, height, palette, light)
    elif pattern == "starfield":
        rows = _render_starfield(width, height, palette, seed)
    elif pattern == "synthgrid":
        rows = _render_synthgrid(width, height, palette)
    elif pattern == "rain":
        rows = _render_rain(width, height, palette, seed)
    elif pattern == "aurora":
        rows = _render_aurora(width, height, palette, light)
    elif pattern == "paper":
        rows = _render_paper(width, height, palette, seed, light)
    elif pattern == "scanlines":
        rows = _render_scanlines(width, height, palette, light)
    elif pattern == "hex":
        rows = _render_hex(width, height, palette, light)
    else:
        return None
    return _encode_rgb_png(width, height, rows)


def ensure_background_image(
    theme: HerdrTheme,
    backgrounds_dir: Path,
    *,
    width: int | None = None,
    height: int | None = None,
    cancel: threading.Event | None = None,
) -> Path | None:
    """Render (or reuse the cached) artwork for `theme.layout.bg_pattern`.

    Returns None for `"none"`, or when `cancel` is set before the render finishes.
    """
    global _browser_failures
    if theme.layout.bg_pattern == "none":
        return None

    kind = renderer_kind()
    if kind == "browser":
        w, h = _resolve_size(kind, width, height)
        path = _target_path(theme, backgrounds_dir, kind, w, h)
        if path.exists():
            os.utime(path)
            return path
        try:
            data = render_job(_job_params(theme, w, h), cancel=cancel)
            if not data.startswith(b"\xff\xd8"):
                raise RenderError("browser returned something that is not a JPEG")
        except RenderCancelled:
            return None
        except RenderError:
            _browser_failures += 1
        else:
            _browser_failures = 0
            _write_atomic(path, data)
            _prune_cache(backgrounds_dir, path)
            return path

    w, h = _resolve_size("python", width, height)
    path = _target_path(theme, backgrounds_dir, "python", w, h)
    if path.exists():
        os.utime(path)
        return path
    seed = int(hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:8], 16)
    data = _render_python(theme, w, h, seed)
    if data is None:
        return None
    _write_atomic(path, data)
    _prune_cache(backgrounds_dir, path)
    return path
