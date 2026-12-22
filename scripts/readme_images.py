"""Regenerate the README image: `uv run python scripts/readme_images.py`.

docs/themes.jpg  simulated Herdr windows for a spread of presets

Nothing here reads, captures or changes a Herdr install. Each window is a drawing: it uses
the colours and `layouts/vibe.json` values the tool would write for that preset, over its
rendered background art, with made-up names and terminal text (see `art/window.js`).
"""

from __future__ import annotations

from pathlib import Path

from vibe_herdr.backgrounds import art_palette
from vibe_herdr.herdr import build_herdr_app_layout_dict, theme_to_herdr_app_dict
from vibe_herdr.models import HerdrTheme
from vibe_herdr.presets import build_starter_themes
from vibe_herdr.render3d import render_job

DOCS = Path(__file__).resolve().parent.parent / "docs"

# A mix of dark and light, every focus style, both sidebar sides
THEMES = (
    "preset-tokyo-drift",
    "preset-bioluminescent-abyss",
    "preset-desert-parchment",
    "preset-starlight-space",
    "preset-matcha-oat",
    "preset-holographic-y2k",
    "preset-espresso-milan",
    "preset-sakura-rain",
)
CHIPS = ("accent", "blue", "teal", "green", "yellow", "red")


def _node(tree: dict, node_id: str) -> dict:
    if tree.get("id") == node_id:
        return tree
    for child in tree.get("children") or []:
        try:
            return _node(child, node_id)
        except KeyError:
            continue
    raise KeyError(node_id)


def window_spec(t: HerdrTheme) -> dict:
    """What the simulated window needs, read from the layout and theme the tool really writes."""
    has_art = t.layout.bg_pattern != "none"
    doc = build_herdr_app_layout_dict(t, bg_image_rel="backgrounds/art.jpg" if has_art else None)
    app = theme_to_herdr_app_dict(t)
    colors = app["colors"]
    pane = _node(doc, "main")["content"]["pane"]
    sidebar = _node(doc, "sidebar")
    order = [child["id"] for child in doc["children"]]
    bg = doc["background"]
    if isinstance(bg, dict) and "gradient" in bg:
        window = {"kind": "gradient", "from": bg["gradient"][0], "to": bg["gradient"][1], "angle": bg["angle"]}
    elif isinstance(bg, dict):
        window = {"kind": "art"}
    elif bg == "chrome":
        window = {"kind": "solid", "color": colors["chrome"]}
    else:
        window = {"kind": "glass", "color": bg}
    return {
        "c": {**colors, "ansi": app["ansi"], "term_fg": app["foreground"], "term_bg": app["background"]},
        "window": window,
        "sidebar": {
            "side": "right" if order.index("sidebar") > order.index("work") else "left",
            "width": sidebar["size"]["px"],
            "fill": sidebar.get("background") or colors["chrome"],
        },
        "pane": {
            "gap": pane["gap"],
            "radius": pane.get("radius", 0),
            "fill": app["background"] if pane["background"] == "background" else pane["background"],
            "border": (pane.get("border") or {}).get("width", 0),
            "focus": pane["focus"]["width"],
            "shadow": pane.get("shadow"),
            "veil": pane["veil"],
            "header": pane["header"]["position"],
            "pad": doc["terminal_padding"],
        },
        "focus": t.layout.focus_style,
        "name": t.name,
        "art": t.layout.bg_pattern,
        "contrast": f"{t.text_contrast():.1f}",
    }


def tile(t: HerdrTheme) -> dict:
    """One sheet tile: the preset's art (if any) with its simulated window and caption."""
    return {
        "scene": t.layout.bg_pattern if t.layout.bg_pattern != "none" else None,
        "seed": t.layout.bg_seed,
        "mode": t.mode,
        "side": t.layout.sidebar_position,
        "angle": t.layout.bg_gradient_angle,
        "colors": art_palette(t),
        "ui": window_spec(t),
        "label": t.name,
        "detail": f"{t.mode} · art: {t.layout.bg_pattern} · focus: {t.layout.focus_style}",
        "swatches": [t.tokens[k] for k in CHIPS],
    }


def sheet(themes: list[HerdrTheme], *, tile_w: int = 1200, tile_h: int = 750) -> bytes:
    return render_job(
        {
            "tiles": [tile(t) for t in themes],
            "tileW": tile_w, "tileH": tile_h, "cols": 2,
            "gutter": round(tile_w * 0.023), "caption": round(tile_w * 0.047), "quality": 0.9,
        },
        timeout=120,
    )


def main() -> None:
    by_id = {t.id: t for t in build_starter_themes()}
    DOCS.mkdir(exist_ok=True)
    out = DOCS / "themes.jpg"
    out.write_bytes(sheet([by_id[preset_id] for preset_id in THEMES]))
    print(f"{out.name}: {out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
