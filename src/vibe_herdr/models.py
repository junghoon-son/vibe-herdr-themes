"""Data models and color helpers for Herdr themes."""

from __future__ import annotations

import colorsys
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

# Built-in base themes supported by Herdr (from `herdr --default-config`)
HERDR_BASE_THEMES: tuple[str, ...] = (
    "catppuccin",
    "terminal",
    "tokyo-night",
    "dracula",
    "nord",
    "gruvbox",
    "one-dark",
    "solarized",
    "kanagawa",
    "rose-pine",
    "vesper",
)

# All 19 color tokens verified against `herdr config check` (herdr 0.8.2)
THEME_TOKEN_SPECS: tuple[tuple[str, str, str], ...] = (
    # (token_key, category, role description)
    ("panel_bg", "Surfaces", "Main terminal frame & panel background"),
    ("sidebar_bg", "Surfaces", "Sidebar background"),
    ("surface_dim", "Surfaces", "Deepest dim surface / subtle separators"),
    ("surface0", "Surfaces", "Elevated surface level 0 (cards, badges)"),
    ("surface1", "Surfaces", "Elevated surface level 1 (hover, inputs)"),
    ("active_row_bg", "Surfaces", "Active workspace / focused agent row"),
    ("selection_bg", "Surfaces", "Highlighted list & text selection"),
    ("overlay0", "Borders & Muted", "Subtle borders & muted dividers"),
    ("overlay1", "Borders & Muted", "Secondary icons, line numbers, hints"),
    ("text", "Typography", "Primary foreground text"),
    ("subtext0", "Typography", "Secondary / metadata text"),
    ("accent", "Accents", "Primary brand accent, focused borders, highlights"),
    ("blue", "Accents", "Info, links, active workspace accents"),
    ("teal", "Accents", "Secondary cool accent, branch / sync indicators"),
    ("green", "Semantic", "Success, running / completed agents"),
    ("yellow", "Semantic", "Warning, waiting / needs-attention status"),
    ("peach", "Semantic", "Warm highlight, modified / pending items"),
    ("red", "Semantic", "Error, destructive actions, failed state"),
    ("mauve", "Accents", "Expressive accent, special tags / AI badges"),
)

THEME_TOKENS: tuple[str, ...] = tuple(spec[0] for spec in THEME_TOKEN_SPECS)

# Default fallback palette (Catppuccin Mocha-inspired) used to fill missing tokens
DEFAULT_PALETTE: dict[str, str] = {
    "panel_bg": "#1e1e2e",
    "sidebar_bg": "#181825",
    "surface_dim": "#11111b",
    "surface0": "#313244",
    "surface1": "#45475a",
    "active_row_bg": "#262637",
    "selection_bg": "#45475a",
    "overlay0": "#6c7086",
    "overlay1": "#7f849c",
    "text": "#cdd6f4",
    "subtext0": "#a6adc8",
    "accent": "#cba6f7",
    "blue": "#89b4fa",
    "teal": "#94e2d5",
    "green": "#a6e3a1",
    "yellow": "#f9e2af",
    "peach": "#fab387",
    "red": "#f38ba8",
    "mauve": "#cba6f7",
}

_HEX6_RE = re.compile(r"^#([0-9a-fA-F]{6})$")
_HEX3_RE = re.compile(r"^#([0-9a-fA-F]{3})$")
_RGB_RE = re.compile(
    r"^rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)$", re.IGNORECASE
)


def normalize_color(value: str, *, allow_reset: bool = False) -> str | None:
    """Normalize a hex or rgb() color into lowercase `#rrggbb` (or `"reset"`).

    Returns None if invalid.
    """
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if allow_reset and raw.lower() == "reset":
        return "reset"

    # Allow missing leading `#`
    candidate = raw if raw.startswith("#") else f"#{raw}"
    m6 = _HEX6_RE.match(candidate)
    if m6:
        return f"#{m6.group(1).lower()}"

    m3 = _HEX3_RE.match(candidate)
    if m3:
        h = m3.group(1).lower()
        return f"#{h[0]*2}{h[1]*2}{h[2]*2}"

    mrgb = _RGB_RE.match(raw)
    if mrgb:
        r, g, b = (int(mrgb.group(1)), int(mrgb.group(2)), int(mrgb.group(3)))
        if 0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255:
            return f"#{r:02x}{g:02x}{b:02x}"

    return None


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert `#rrggbb` to (r, g, b) ints. Falls back to (30, 30, 46)."""
    norm = normalize_color(hex_color)
    if not norm or not norm.startswith("#"):
        return (30, 30, 46)
    return (int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16))


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance in [0.0, 1.0]."""
    r, g, b = hex_to_rgb(hex_color)

    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(fg: str, bg: str) -> float:
    """Compute WCAG contrast ratio between two hex colors (1.0 to 21.0)."""
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def readable_fg_for(bg: str) -> str:
    """Return high-contrast near-black or white foreground text for a given background."""
    dark = "#0e0e12"
    light = "#ffffff"
    return dark if contrast_ratio(dark, bg) >= contrast_ratio(light, bg) else light


def ensure_contrast(fg: str, bg: str, min_ratio: float = 4.5) -> str:
    """Adjust `fg` lightness (preserving hue) until WCAG contrast vs `bg` >= `min_ratio`."""
    fg_norm = normalize_color(fg)
    bg_norm = normalize_color(bg)
    if not fg_norm or not bg_norm:
        return fg
    if contrast_ratio(fg_norm, bg_norm) >= min_ratio:
        return fg_norm

    r, g, b = hex_to_rgb(fg_norm)
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    bg_is_dark = relative_luminance(bg_norm) < 0.35

    if bg_is_dark:
        lo, hi = l, 0.98
        best = "#ffffff"
        for _ in range(18):
            mid = (lo + hi) / 2.0
            nr, ng, nb = colorsys.hls_to_rgb(h, mid, s)
            cand = f"#{int(round(nr * 255)):02x}{int(round(ng * 255)):02x}{int(round(nb * 255)):02x}"
            if contrast_ratio(cand, bg_norm) >= min_ratio:
                best = cand
                hi = mid
            else:
                lo = mid
        return best

    lo, hi = 0.04, l
    best = "#0e0e12"
    for _ in range(18):
        mid = (lo + hi) / 2.0
        nr, ng, nb = colorsys.hls_to_rgb(h, mid, s)
        cand = f"#{int(round(nr * 255)):02x}{int(round(ng * 255)):02x}{int(round(nb * 255)):02x}"
        if contrast_ratio(cand, bg_norm) >= min_ratio:
            best = cand
            lo = mid
        else:
            hi = mid
    return best


def enforce_palette_contrast(tokens: dict[str, str]) -> dict[str, str]:
    """Guarantee legible WCAG contrast across terminal and UI text/accent tokens."""
    out = dict(tokens)
    panel_bg = out["sidebar_bg"] if out["panel_bg"] == "reset" else out["panel_bg"]
    sidebar_bg = out["sidebar_bg"]
    active_bg = out["active_row_bg"]

    # Primary text: >= 7.0:1 (AAA) against main surfaces & active row
    for surf in (panel_bg, sidebar_bg, active_bg):
        out["text"] = ensure_contrast(out["text"], surf, 7.0)

    # Secondary text: >= 5.0:1 against main surfaces
    for surf in (panel_bg, sidebar_bg, active_bg):
        out["subtext0"] = ensure_contrast(out["subtext0"], surf, 5.0)

    # Muted/dim labels & bright-black ANSI: >= 4.5:1 against main & sidebar backgrounds
    for surf in (panel_bg, sidebar_bg):
        out["overlay1"] = ensure_contrast(out["overlay1"], surf, 4.5)

    # Accent & semantic colors: >= 4.5:1 against panel & sidebar backgrounds
    for key in ("accent", "blue", "teal", "green", "yellow", "peach", "red", "mauve"):
        for surf in (panel_bg, sidebar_bg):
            out[key] = ensure_contrast(out[key], surf, 4.5)

    return out


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "herdr-theme"


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(round(float(val)))))
    except (TypeError, ValueError):
        return default


def _clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        return round(max(lo, min(hi, float(val))), 2)
    except (TypeError, ValueError):
        return default


# Background art styles, in `w` cycling order. Rendered as palette-matched three.js scenes
# (see `art/main.js`); the first group is 3D geometry, then shader atmospheres, then pixel art.
BG_ART: dict[str, str] = {
    "none": "no artwork (solid, gradient or glass window)",
    "orbs": "floating glass and pearl spheres",
    "crystals": "faceted gem shards",
    "knot": "sculpted clay torus knot",
    "ribbons": "twisting satin ribbons",
    "blocks": "isometric field of rounded blocks",
    "hex": "extruded hexagon columns",
    "dunes": "rolling dunes under a low sun",
    "topo": "topographic contour map",
    "synthgrid": "outrun sun over a wireframe valley",
    "starfield": "ringed planet in deep space",
    "warp": "flying through space, stars streaking past",
    "mesh": "soft flowing silk gradient",
    "aurora": "northern lights over low-poly peaks",
    "rain": "city-light bokeh through rain",
    "paper": "layered paper-cut contours",
    "scanlines": "CRT wireframe with scanlines (intentional pixel art)",
    "pixels": "dithered pixel-art dunes (intentional pixel art)",
}

BG_PATTERNS: tuple[str, ...] = tuple(BG_ART)

BG_SEED_MAX = 9999

# How the focused pane is marked. "line" is Herdr's plain accent border; the rest add a
# glow in the pane header, drawn by the `vibe-pane` mod and animated natively on the GPU.
FOCUS_STYLES: dict[str, str] = {
    "line": "plain accent border",
    "glow": "border plus a steady soft glow",
    "pulse": "glow that slowly breathes",
    "sweep": "glow with a light gliding along the edge",
    "shimmer": "glow with a multi-colour shifting edge",
}


# A small block above the terminals, drawn by a mod of its own. Herdr can only animate
# inside a mod's block, so this is a slim card rather than a moving background.
SCENES: dict[str, str] = {
    "none": "no scene",
    "hive": "a honeycomb of the repos agents are in: a repo's tile lights up while agents work there",
}

# Where the scene goes, and how much room it gets there
SCENE_PLACES: dict[str, str] = {
    "top": "a card above the terminals",
    "side": "in the sidebar, in place of the Agents list",
}
SCENE_SIZES: tuple[str, ...] = ("regular", "large")


@dataclass
class LayoutStyle:
    """Herdr Desktop layout styling: backgrounds, artwork, focus style, panels & frames."""

    window_bg_type: str = "solid"  # "solid" | "gradient" | "glass"
    bg_gradient_from: str = ""
    bg_gradient_to: str = ""
    bg_gradient_angle: int = 145
    bg_pattern: str = "none"  # one of BG_PATTERNS
    bg_seed: int = 0  # composition variant of the background art
    sidebar_position: str = "left"  # "left" | "right"
    sidebar_width: int = 268
    pane_gap: int = 8
    pane_radius: int = 10
    pane_border_width: int = 1
    pane_focus_width: int = 2
    focus_style: str = "line"  # one of FOCUS_STYLES
    scene: str = "none"  # one of SCENES
    scene_place: str = "top"  # one of SCENE_PLACES
    scene_size: str = "regular"  # one of SCENE_SIZES
    pane_shadow: str = "sm"  # "none" | "sm" | "md" | "lg"
    pane_veil: float = 0.15
    terminal_opacity: float = 1.0
    header_position: str = "top"  # "top" | "bottom"
    header_reveal: str = "always"  # "always" | "hover"
    terminal_padding: tuple[int, int] = (8, 16)

    def __post_init__(self) -> None:
        if self.window_bg_type not in ("solid", "gradient", "glass"):
            self.window_bg_type = "solid"
        self.bg_gradient_from = normalize_color(self.bg_gradient_from) or ""
        self.bg_gradient_to = normalize_color(self.bg_gradient_to) or ""
        self.bg_gradient_angle = _clamp_int(self.bg_gradient_angle, 0, 360, 145)
        if self.bg_pattern not in BG_PATTERNS:
            self.bg_pattern = "none"
        self.bg_seed = _clamp_int(self.bg_seed, 0, BG_SEED_MAX, 0)
        if self.sidebar_position not in ("left", "right"):
            self.sidebar_position = "left"
        self.sidebar_width = _clamp_int(self.sidebar_width, 180, 360, 268)
        self.pane_gap = _clamp_int(self.pane_gap, 0, 18, 8)
        self.pane_radius = _clamp_int(self.pane_radius, 0, 18, 10)
        self.pane_border_width = _clamp_int(self.pane_border_width, 0, 3, 1)
        self.pane_focus_width = _clamp_int(self.pane_focus_width, 1, 3, 2)
        if self.focus_style not in FOCUS_STYLES:
            self.focus_style = "line"
        if self.scene not in SCENES:
            self.scene = "none"
        if self.scene_place not in SCENE_PLACES:
            self.scene_place = "top"
        if self.scene_size not in SCENE_SIZES:
            self.scene_size = "regular"
        if self.pane_shadow not in ("none", "sm", "md", "lg"):
            self.pane_shadow = "sm"
        self.pane_veil = _clamp_float(self.pane_veil, 0.0, 0.5, 0.15)
        self.terminal_opacity = _clamp_float(self.terminal_opacity, 0.72, 1.0, 1.0)
        if self.header_position not in ("top", "bottom"):
            self.header_position = "top"
        if self.header_reveal not in ("always", "hover"):
            self.header_reveal = "always"
        if isinstance(self.terminal_padding, (list, tuple)) and len(self.terminal_padding) == 2:
            self.terminal_padding = (
                _clamp_int(self.terminal_padding[0], 0, 24, 8),
                _clamp_int(self.terminal_padding[1], 0, 32, 16),
            )
        else:
            self.terminal_padding = (8, 16)

    def summary(self) -> str:
        if self.bg_pattern != "none":
            bg_str = f"bg:{self.bg_pattern}" + (f"#{self.bg_seed}" if self.bg_seed else "")
        elif self.window_bg_type == "gradient":
            bg_str = f"gradient {self.bg_gradient_angle}°"
        elif self.window_bg_type == "glass":
            bg_str = "frosted glass"
        else:
            bg_str = "solid"
        parts = [bg_str]
        if self.focus_style != "line":
            parts.append(f"focus:{self.focus_style}")
        if self.scene != "none":
            where = "" if self.scene_place == "top" else f"/{self.scene_place}"
            size = "" if self.scene_size == "regular" else f"/{self.scene_size}"
            parts.append(f"scene:{self.scene}{where}{size}")
        parts.extend(
            [
                f"gap {self.pane_gap}px",
                f"radius {self.pane_radius}px",
            ]
        )
        if self.pane_shadow != "none":
            parts.append(f"shadow {self.pane_shadow}")
        if self.terminal_opacity < 0.99:
            parts.append(f"opacity {int(round(self.terminal_opacity * 100))}%")
        if self.sidebar_position == "right":
            parts.append("sidebar right")
        if self.header_position == "bottom" or self.header_reveal == "hover":
            parts.append(f"header {self.header_position}/{self.header_reveal}")
        return " · ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_bg_type": self.window_bg_type,
            "bg_gradient_from": self.bg_gradient_from,
            "bg_gradient_to": self.bg_gradient_to,
            "bg_gradient_angle": self.bg_gradient_angle,
            "bg_pattern": self.bg_pattern,
            "bg_seed": self.bg_seed,
            "sidebar_position": self.sidebar_position,
            "sidebar_width": self.sidebar_width,
            "pane_gap": self.pane_gap,
            "pane_radius": self.pane_radius,
            "pane_border_width": self.pane_border_width,
            "pane_focus_width": self.pane_focus_width,
            "focus_style": self.focus_style,
            "scene": self.scene,
            "scene_place": self.scene_place,
            "scene_size": self.scene_size,
            "pane_shadow": self.pane_shadow,
            "pane_veil": self.pane_veil,
            "terminal_opacity": self.terminal_opacity,
            "header_position": self.header_position,
            "header_reveal": self.header_reveal,
            "terminal_padding": list(self.terminal_padding),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> LayoutStyle:
        if not isinstance(data, dict):
            return cls()
        pad = data.get("terminal_padding")
        pad_tuple = (pad[0], pad[1]) if isinstance(pad, (list, tuple)) and len(pad) == 2 else (8, 16)
        return cls(
            window_bg_type=str(data.get("window_bg_type") or "solid"),
            bg_gradient_from=str(data.get("bg_gradient_from") or ""),
            bg_gradient_to=str(data.get("bg_gradient_to") or ""),
            bg_gradient_angle=data.get("bg_gradient_angle", 145),
            bg_pattern=str(data.get("bg_pattern") or "none"),
            bg_seed=data.get("bg_seed", 0),
            sidebar_position=str(data.get("sidebar_position") or "left"),
            sidebar_width=data.get("sidebar_width", 268),
            pane_gap=data.get("pane_gap", 8),
            pane_radius=data.get("pane_radius", 10),
            pane_border_width=data.get("pane_border_width", 1),
            pane_focus_width=data.get("pane_focus_width", 2),
            focus_style=str(data.get("focus_style") or "line"),
            scene=str(data.get("scene") or "none"),
            scene_place=str(data.get("scene_place") or "top"),
            scene_size=str(data.get("scene_size") or "regular"),
            pane_shadow=str(data.get("pane_shadow") or "sm"),
            pane_veil=data.get("pane_veil", 0.15),
            terminal_opacity=data.get("terminal_opacity", 1.0),
            header_position=str(data.get("header_position") or "top"),
            header_reveal=str(data.get("header_reveal") or "always"),
            terminal_padding=pad_tuple,
        )


@dataclass
class HerdrTheme:
    """A complete Herdr theme with metadata and all `[theme.custom]` tokens."""

    name: str
    prompt: str = ""
    description: str = ""
    base_theme: str = "catppuccin"
    tokens: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_PALETTE))
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    created_at: str = field(default_factory=utc_now_iso)
    provider: str = ""
    model: str = ""
    mode: str = "dark"  # "dark" or "light"
    layout: LayoutStyle = field(default_factory=LayoutStyle)

    def __post_init__(self) -> None:
        if self.base_theme not in HERDR_BASE_THEMES:
            self.base_theme = "catppuccin"
        cleaned: dict[str, str] = {}
        for key in THEME_TOKENS:
            raw = self.tokens.get(key)
            allow_reset = key == "panel_bg"
            norm = normalize_color(raw, allow_reset=allow_reset) if raw else None
            cleaned[key] = norm if norm else DEFAULT_PALETTE[key]
        self.tokens = enforce_palette_contrast(cleaned)
        if self.mode not in ("dark", "light"):
            bg = self.tokens["sidebar_bg"]
            self.mode = "light" if relative_luminance(bg) > 0.4 else "dark"
        if isinstance(self.layout, dict):
            self.layout = LayoutStyle.from_dict(self.layout)
        elif not isinstance(self.layout, LayoutStyle):
            self.layout = LayoutStyle()

    def swatch_colors(self) -> list[str]:
        """Representative 6-color swatch strip for compact list previews."""
        bg = (
            self.tokens["sidebar_bg"]
            if self.tokens["panel_bg"] == "reset"
            else self.tokens["panel_bg"]
        )
        return [
            bg,
            self.tokens["accent"],
            self.tokens["blue"],
            self.tokens["green"],
            self.tokens["yellow"],
            self.tokens["red"],
        ]

    def text_contrast(self) -> float:
        bg = (
            self.tokens["sidebar_bg"]
            if self.tokens["panel_bg"] == "reset"
            else self.tokens["panel_bg"]
        )
        return contrast_ratio(self.tokens["text"], bg)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "prompt": self.prompt,
            "description": self.description,
            "base_theme": self.base_theme,
            "mode": self.mode,
            "created_at": self.created_at,
            "provider": self.provider,
            "model": self.model,
            "tokens": dict(self.tokens),
            "layout": self.layout.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HerdrTheme:
        tokens = data.get("tokens")
        if not isinstance(tokens, dict):
            tokens = {}
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:10]),
            name=str(data.get("name") or "Untitled Theme"),
            prompt=str(data.get("prompt") or ""),
            description=str(data.get("description") or ""),
            base_theme=str(data.get("base_theme") or "catppuccin"),
            mode=str(data.get("mode") or ""),
            created_at=str(data.get("created_at") or utc_now_iso()),
            provider=str(data.get("provider") or ""),
            model=str(data.get("model") or ""),
            tokens={str(k): str(v) for k, v in tokens.items()},
            layout=LayoutStyle.from_dict(data.get("layout")),
        )

    def clone(self, *, new_id: bool = False, name: str | None = None) -> HerdrTheme:
        return HerdrTheme(
            id=uuid.uuid4().hex[:10] if new_id else self.id,
            name=name if name is not None else self.name,
            prompt=self.prompt,
            description=self.description,
            base_theme=self.base_theme,
            mode=self.mode,
            created_at=self.created_at,
            provider=self.provider,
            model=self.model,
            tokens=dict(self.tokens),
            layout=LayoutStyle.from_dict(self.layout.to_dict()),
        )
