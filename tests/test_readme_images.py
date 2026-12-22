"""The README theme sheet: specs come from the real layout, and the simulator draws them."""

from __future__ import annotations

import importlib.util
import struct
from pathlib import Path

import pytest

from vibe_herdr.presets import build_starter_themes
from vibe_herdr.render3d import find_browser

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "readme_images.py"
_spec = importlib.util.spec_from_file_location("readme_images", SCRIPT)
assert _spec is not None and _spec.loader is not None
readme_images = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(readme_images)


def test_window_spec_is_read_from_the_generated_layout() -> None:
    presets = {t.id: t for t in build_starter_themes()}
    assert set(readme_images.THEMES) <= set(presets)

    for theme in presets.values():
        spec = readme_images.window_spec(theme)
        assert spec["sidebar"]["side"] == theme.layout.sidebar_position
        assert spec["sidebar"]["width"] == theme.layout.sidebar_width
        assert spec["pane"]["gap"] == theme.layout.pane_gap
        assert spec["pane"]["header"] == theme.layout.header_position
        assert spec["pane"]["veil"] == theme.layout.pane_veil
        assert spec["focus"] == theme.layout.focus_style
        assert len(spec["c"]["ansi"]) == 16
        # Art themes get a translucent sidebar over the image; the rest keep their window paint
        if theme.layout.bg_pattern != "none":
            assert spec["window"] == {"kind": "art"}
            assert len(spec["sidebar"]["fill"]) == 9
        else:
            assert spec["window"]["kind"] in ("solid", "gradient", "glass")

    swiss = readme_images.tile(presets["preset-swiss-brutalist"])
    assert swiss["scene"] is None and swiss["label"] == "Swiss Brutalist Grid"


@pytest.mark.skipif(find_browser() is None, reason="no Chromium-family browser installed")
def test_simulated_windows_render_with_and_without_art() -> None:
    presets = {t.id: t for t in build_starter_themes()}
    picks = [presets[i] for i in ("preset-tokyo-drift", "preset-swiss-brutalist", "preset-espresso-milan")]
    data = readme_images.sheet(picks, tile_w=480, tile_h=300)
    assert data.startswith(b"\xff\xd8")
    i = 2
    while data[i + 1] not in (0xC0, 0xC1, 0xC2):
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    height, width = struct.unpack(">HH", data[i + 5:i + 9])
    gutter, caption = round(480 * 0.023), round(480 * 0.047)
    assert (width, height) == (2 * 480 + 3 * gutter, 2 * (300 + caption) + 3 * gutter)
    assert len(data) > 40_000  # drawn windows, not an empty sheet
