"""Tests for models, color normalization, and Herdr config.toml integration."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from vibe_herdr.herdr import (
    capture_original_snapshot,
    check_herdr_config,
    format_theme_herdr_app_json,
    format_theme_json,
    format_theme_toml,
    parse_theme_from_file,
    restore_snapshot_to_config,
    theme_to_herdr_app_dict,
    write_theme_to_config,
    write_theme_to_herdr_app,
)
from vibe_herdr.models import (
    DEFAULT_PALETTE,
    THEME_TOKENS,
    HerdrTheme,
    contrast_ratio,
    normalize_color,
)


def _sample_theme(name: str = "Kyoto Rain", accent: str = "#ff9e64") -> HerdrTheme:
    tokens = dict(DEFAULT_PALETTE)
    tokens["accent"] = accent
    tokens["panel_bg"] = "#161821"
    tokens["sidebar_bg"] = "#12141c"
    return HerdrTheme(
        name=name,
        prompt="rainy Kyoto ramen shop at 2am",
        description="Warm amber lantern light on wet dark slate",
        base_theme="tokyo-night",
        mode="dark",
        tokens=tokens,
        provider="anthropic",
        model="claude-sonnet-4-6",
    )


def test_normalize_color_variants() -> None:
    assert normalize_color("#AABBCC") == "#aabbcc"
    assert normalize_color("a1b2c3") == "#a1b2c3"
    assert normalize_color("#abc") == "#aabbcc"
    assert normalize_color("rgb(255, 0, 16)") == "#ff0010"
    assert normalize_color("reset", allow_reset=True) == "reset"
    assert normalize_color("reset", allow_reset=False) is None
    assert normalize_color("not-a-color") is None
    assert normalize_color("rgb(300, 0, 0)") is None


def test_contrast_ratio_black_white() -> None:
    assert pytest.approx(contrast_ratio("#ffffff", "#000000"), rel=1e-2) == 21.0
    assert pytest.approx(contrast_ratio("#111111", "#111111"), rel=1e-2) == 1.0


def test_write_theme_preserves_comments_and_other_sections(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        """# My custom Herdr config
onboarding = false

[theme]
# Keep my comment nearby
name = "nord"
auto_switch = true

[theme.custom]
stale_invalid_key = "#000000"
accent = "#88c0d0"

[keys]
# Prefix key comment
prefix = "ctrl+a"
""",
        encoding="utf-8",
    )

    snapshot = capture_original_snapshot(cfg)
    assert snapshot.had_config is True
    assert snapshot.had_theme_section is True
    assert snapshot.theme_data["name"] == "nord"
    assert snapshot.theme_data["auto_switch"] is True

    theme = _sample_theme()
    write_theme_to_config(theme, config_path=cfg)
    written = cfg.read_text(encoding="utf-8")

    # Comments and unrelated sections are preserved
    assert "# My custom Herdr config" in written
    assert "# Prefix key comment" in written
    assert 'prefix = "ctrl+a"' in written
    assert "onboarding = false" in written

    # Theme section updated cleanly and stale key removed
    assert 'name = "tokyo-night"' in written
    assert "auto_switch = false" in written
    assert 'accent = "#ff9e64"' in written
    assert "stale_invalid_key" not in written
    for key in THEME_TOKENS:
        assert f'{key} = "{theme.tokens[key]}"' in written

    # Validate with real `herdr config check` if herdr is installed
    if shutil.which("herdr"):
        ok, output = check_herdr_config(cfg)
        assert ok, f"herdr config check failed: {output}"

    # Restore original snapshot
    restore_snapshot_to_config(snapshot, config_path=cfg)
    restored = cfg.read_text(encoding="utf-8")
    assert 'name = "nord"' in restored
    assert "auto_switch = true" in restored
    assert 'prefix = "ctrl+a"' in restored


def test_export_and_import_roundtrip_toml_and_json(tmp_path: Path) -> None:
    theme = _sample_theme("Espresso Milan", accent="#d98c54")

    toml_file = tmp_path / "espresso-milan.toml"
    toml_file.write_text(format_theme_toml(theme), encoding="utf-8")
    imported_toml = parse_theme_from_file(toml_file)
    assert imported_toml.name == "Espresso Milan"
    assert imported_toml.base_theme == "tokyo-night"
    assert imported_toml.prompt == theme.prompt
    assert imported_toml.description == theme.description
    assert imported_toml.tokens == theme.tokens

    json_file = tmp_path / "espresso-milan.json"
    json_file.write_text(format_theme_json(theme), encoding="utf-8")
    imported_json = parse_theme_from_file(json_file)
    assert imported_json.id == theme.id
    assert imported_json.name == "Espresso Milan"
    assert imported_json.tokens == theme.tokens
    assert imported_json.provider == "anthropic"

    app_json_file = tmp_path / "vibe-espresso-milan.json"
    app_json_file.write_text(format_theme_herdr_app_json(theme), encoding="utf-8")
    imported_app = parse_theme_from_file(app_json_file)
    assert imported_app.name == "Espresso Milan"
    assert imported_app.tokens["accent"] == "#d98c54"
    assert imported_app.tokens["panel_bg"] == "#161821"


def test_write_and_restore_herdr_desktop_app(tmp_path: Path) -> None:
    import json

    app_home = tmp_path / "herdr-app"
    app_home.mkdir()
    settings_path = app_home / "settings.json"
    settings_path.write_text(
        json.dumps({"zoom": 0.9, "sounds": {"enabled": True}}, indent=2),
        encoding="utf-8",
    )
    cfg = tmp_path / "config.toml"

    snap = capture_original_snapshot(config_path=cfg, app_home=app_home)
    assert snap.had_app_settings is True
    assert snap.had_app_theme is False

    theme = _sample_theme("Tokyo Drift", accent="#ff2e55")
    theme.layout.window_bg_type = "gradient"
    theme.layout.bg_gradient_from = "#070d1f"
    theme.layout.bg_gradient_to = "#2b0a1c"
    theme.layout.bg_gradient_angle = 160
    theme.layout.sidebar_position = "right"
    theme.layout.pane_gap = 10
    theme.layout.pane_radius = 12
    theme.layout.pane_shadow = "lg"
    theme.layout.terminal_opacity = 0.90

    theme_file, layout_file, slug = write_theme_to_herdr_app(theme, app_home=app_home)
    assert slug == "vibe-tokyo-drift"
    assert theme_file == app_home / "themes" / "vibe-tokyo-drift.json"
    assert layout_file == app_home / "layouts" / "vibe.json"
    payload = json.loads(theme_file.read_text(encoding="utf-8"))
    assert len(payload["ansi"]) == 16
    assert payload["colors"]["accent"] == "#ff2e55"

    layout_doc = json.loads(layout_file.read_text(encoding="utf-8"))
    assert layout_doc["theme"] == "vibe-tokyo-drift"
    assert layout_doc["background"] == {
        "gradient": ["#070d1f", "#2b0a1c"],
        "angle": 160,
    }
    assert layout_doc["terminal_opacity"] == 0.90
    # Sidebar moved to the right
    assert [c["id"] for c in layout_doc["children"]] == ["work", "sidebar"]

    updated_settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert updated_settings["theme"] == "vibe-tokyo-drift"
    assert updated_settings["appearance"] == "dark"
    assert updated_settings["minimum_contrast"] == 4.5
    assert updated_settings["zoom"] == 0.9

    # Test frosted glass mode as well
    theme.layout.window_bg_type = "glass"
    _tf2, layout_file2, _slug2 = write_theme_to_herdr_app(theme, app_home=app_home)
    glass_doc = json.loads(layout_file2.read_text(encoding="utf-8"))
    assert glass_doc["window_blur"] is True
    assert glass_doc["background"].startswith("#") and len(glass_doc["background"]) == 9

    restore_snapshot_to_config(snap, config_path=cfg, app_home=app_home)
    restored_settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert "theme" not in restored_settings
    assert "appearance" not in restored_settings
    assert "minimum_contrast" not in restored_settings
    assert restored_settings["zoom"] == 0.9


def test_contrast_enforced_across_all_starter_themes_and_bad_inputs() -> None:
    from vibe_herdr.presets import build_starter_themes

    # 1. Every starter theme passes strict UI + terminal ANSI contrast checks
    for t in build_starter_themes():
        app = theme_to_herdr_app_dict(t)
        bg = app["background"]
        chrome = app["colors"]["chrome"]
        assert contrast_ratio(app["foreground"], bg) >= 7.0
        assert contrast_ratio(app["colors"]["foreground"], chrome) >= 7.0
        assert contrast_ratio(app["colors"]["muted"], chrome) >= 5.0
        assert contrast_ratio(app["colors"]["dim"], chrome) >= 4.5
        assert contrast_ratio(app["colors"]["accent"], bg) >= 4.5
        assert contrast_ratio(app["colors"]["accent_foreground"], app["colors"]["accent"]) >= 4.5
        assert contrast_ratio(app["ansi"][0], bg) >= 2.75
        for idx in range(1, 16):
            assert contrast_ratio(app["ansi"][idx], bg) >= 4.5, f"{t.name} ansi[{idx}]"

    # 2. Terrible dark-on-dark tokens get auto-corrected to legible contrast
    bad = HerdrTheme(
        name="Unreadable Input",
        tokens={
            **DEFAULT_PALETTE,
            "panel_bg": "#141414",
            "sidebar_bg": "#101010",
            "text": "#222222",
            "subtext0": "#282828",
            "overlay1": "#2a2a2a",
            "accent": "#2b1035",
        },
    )
    assert contrast_ratio(bad.tokens["text"], "#141414") >= 7.0
    assert contrast_ratio(bad.tokens["subtext0"], "#141414") >= 5.0
    assert contrast_ratio(bad.tokens["overlay1"], "#141414") >= 4.5
    assert contrast_ratio(bad.tokens["accent"], "#141414") >= 4.5


def test_backgrounds_render_for_every_art_and_wire_into_layout(tmp_path: Path) -> None:
    import json
    from vibe_herdr.backgrounds import ensure_background_image
    from vibe_herdr.models import BG_PATTERNS

    app_home = tmp_path / "herdr-app"
    app_home.mkdir()
    theme = _sample_theme("Unicorn Art", accent="#ff47d1")

    # Every art style produces a valid cached image (pure-Python fallback renderer in tests)
    for pat in BG_PATTERNS:
        theme.layout.bg_pattern = pat
        img = ensure_background_image(theme, app_home / "backgrounds", width=96, height=54)
        if pat == "none":
            assert img is None
        else:
            assert img is not None and img.exists()
            raw = img.read_bytes()
            assert raw.startswith(b"\x89PNG\r\n\x1a\n")
            assert len(raw) > 100

    theme.layout.bg_pattern = "synthgrid"
    _tf, layout_file, _slug = write_theme_to_herdr_app(theme, app_home=app_home)
    assert layout_file is not None
    layout_doc = json.loads(layout_file.read_text(encoding="utf-8"))
    assert isinstance(layout_doc["background"], dict)
    assert layout_doc["background"]["image"].startswith("backgrounds/vibe-synthgrid-")
    assert layout_doc["background"]["fit"] == "cover"


def test_retired_fx_strip_is_gone_and_old_mods_are_cleaned_up(tmp_path: Path) -> None:
    import json
    from vibe_herdr.herdr import remove_retired_mods
    from vibe_herdr.models import LayoutStyle

    app_home = tmp_path / "herdr-app"
    ours = app_home / "mods" / "vibe-fx"
    ours.mkdir(parents=True)
    (ours / "mod.json").write_text('{\n  "place": "none"\n}\n', encoding="utf-8")
    (ours / "main.js").write_text("export default class VibeFx extends View {}\n", encoding="utf-8")
    (ours / "jsconfig.json").write_text("{}", encoding="utf-8")  # written by Herdr next to a mod
    flight = app_home / "mods" / "vibe-flight"
    flight.mkdir()
    (flight / "main.js").write_text("export default class VibeFlight extends View {}\n", encoding="utf-8")
    someone_elses = app_home / "mods" / "other"
    someone_elses.mkdir()
    (someone_elses / "main.js").write_text("export default class Other extends View {}\n", encoding="utf-8")

    # A theme saved while the strip existed still loads; the field is simply ignored
    old_layout = LayoutStyle.from_dict({"fx": "sparkle", "bg_pattern": "none", "pane_gap": 6})
    assert not hasattr(old_layout, "fx") and "fx" not in old_layout.to_dict()
    assert "fx:" not in old_layout.summary()

    theme = _sample_theme("No Strip")
    theme.layout = old_layout
    _tf, layout_file, _slug = write_theme_to_herdr_app(theme, app_home=app_home)
    assert layout_file is not None
    assert "vibe-fx" not in layout_file.read_text(encoding="utf-8")
    work = next(c for c in json.loads(layout_file.read_text(encoding="utf-8"))["children"] if c["id"] == "work")
    assert [c["id"] for c in work["children"]] == ["tabs", "work-body", "work-bottom"]

    assert not ours.exists() and not flight.exists()  # removed on apply
    assert someone_elses.is_dir()

    # A folder with that name that is not our mod is left alone
    ours.mkdir()
    (ours / "main.js").write_text("export default class Mine extends View {}\n", encoding="utf-8")
    assert remove_retired_mods(app_home) == []
    assert ours.is_dir()
