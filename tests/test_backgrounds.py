"""Background art: catalogue, caching, placeholder apply, store persistence and the three.js renderer."""

from __future__ import annotations

import json
import struct
import threading
from pathlib import Path

import pytest

from vibe_herdr import backgrounds
from vibe_herdr.app import VibeHerdrApp
from vibe_herdr.backgrounds import (
    cached_background_image,
    ensure_background_image,
    renderer_kind,
)
from vibe_herdr.herdr import ReloadResult, background_pending, write_theme_to_herdr_app
from vibe_herdr.models import BG_ART, BG_PATTERNS, DEFAULT_PALETTE, HerdrTheme, LayoutStyle
from vibe_herdr.presets import LEGACY_PRESET_ART, PRESET_ART, build_starter_themes
from vibe_herdr.render3d import ART_DIR, RenderCancelled, find_browser, render_job
from vibe_herdr.store import STORE_VERSION, ThemeStore

needs_browser = pytest.mark.skipif(find_browser() is None, reason="no Chromium-family browser installed")


def _theme(pattern: str = "orbs", seed: int = 0) -> HerdrTheme:
    return HerdrTheme(
        name="Art Test",
        tokens=dict(DEFAULT_PALETTE),
        layout=LayoutStyle(bg_pattern=pattern, bg_seed=seed, window_bg_type="solid"),
    )


def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Read (width, height) from a JPEG's start-of-frame marker."""
    i = 2
    while i < len(data):
        marker = data[i + 1]
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            return (width, height)
        i += 2 + length
    raise AssertionError("no SOF marker")


def test_art_catalogue_is_consistent() -> None:
    assert BG_PATTERNS[0] == "none"
    assert set(BG_PATTERNS) == set(BG_ART)
    # Everything shipped before the three.js art is still a valid name
    for legacy in ("mesh", "starfield", "synthgrid", "rain", "aurora", "paper", "scanlines", "hex"):
        assert legacy in BG_PATTERNS
    # Every scene the catalogue promises exists in the bundled page
    scenes_js = (ART_DIR / "main.js").read_text(encoding="utf-8")
    registry = scenes_js.split("const SCENES = {", 1)[1].split("}", 1)[0]
    assert {name.strip() for name in registry.split(",")} == set(BG_PATTERNS) - {"none"}
    for preset_id, art in PRESET_ART.items():
        assert art in BG_PATTERNS, preset_id
    assert set(PRESET_ART) == set(LEGACY_PRESET_ART) == {t.id for t in build_starter_themes()}


def test_seed_roundtrips_and_changes_the_cached_image(tmp_path: Path) -> None:
    theme = _theme("dunes", seed=3)
    again = HerdrTheme.from_dict(json.loads(json.dumps(theme.to_dict())))
    assert again.layout.bg_seed == 3
    assert "bg:dunes#3" in again.layout.summary()
    assert LayoutStyle(bg_seed=-5).bg_seed == 0

    assert renderer_kind() == "python"
    first = ensure_background_image(theme, tmp_path)
    assert first is not None and first.suffix == ".png"
    assert cached_background_image(theme, tmp_path) == first
    theme.layout.bg_seed = 4
    assert cached_background_image(theme, tmp_path) is None
    second = ensure_background_image(theme, tmp_path)
    assert second is not None and second != first


def test_cache_prunes_only_its_own_old_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backgrounds, "MAX_CACHED_IMAGES", 3)
    keepsake = tmp_path / "my-wallpaper.png"
    keepsake.write_bytes(b"not ours")
    theme = _theme("mesh")
    made = []
    for seed in range(5):
        theme.layout.bg_seed = seed
        made.append(ensure_background_image(theme, tmp_path, width=48, height=30))
    ours = sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("vibe-"))
    assert len(ours) == 3
    assert made[-1] is not None and made[-1].exists()
    assert keepsake.exists()


def test_layout_uses_placeholder_until_art_is_rendered(tmp_path: Path) -> None:
    app_home = tmp_path / "herdr-app"
    app_home.mkdir()
    theme = _theme("blocks")
    assert background_pending(theme, app_home) is True

    _tf, layout_file, _slug = write_theme_to_herdr_app(theme, app_home=app_home, render_background=False)
    assert layout_file is not None
    doc = json.loads(layout_file.read_text(encoding="utf-8"))
    assert "gradient" in doc["background"]  # stand-in while the scene renders
    sidebar = next(c for c in doc["children"] if c["id"] == "sidebar")
    assert len(sidebar["background"]) == 9  # translucent, as it will be over the image
    assert not list((app_home / "backgrounds").glob("vibe-*"))  # nothing rendered yet

    image = ensure_background_image(theme, app_home / "backgrounds")
    assert image is not None
    assert background_pending(theme, app_home) is False
    _tf, layout_file, _slug = write_theme_to_herdr_app(theme, app_home=app_home, render_background=False)
    doc = json.loads(layout_file.read_text(encoding="utf-8"))
    assert doc["background"] == {"image": f"backgrounds/{image.name}", "fit": "cover"}

    theme.layout.bg_pattern = "none"
    assert background_pending(theme, app_home) is False


def test_store_keeps_preset_art_choices_and_migrates_untouched_presets(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path)
    preset = store.find("preset-swiss-brutalist")
    assert preset is not None and preset.layout.bg_pattern == "none"
    preset.layout.bg_pattern = "topo"
    preset.layout.bg_seed = 7
    store.save()
    reloaded = ThemeStore(data_dir=tmp_path).find("preset-swiss-brutalist")
    assert reloaded is not None
    assert (reloaded.layout.bg_pattern, reloaded.layout.bg_seed) == ("topo", 7)

    # A v1 store: one preset still on its old pairing, one the user re-styled on purpose
    starters = {t.id: t for t in build_starter_themes()}
    untouched = starters["preset-bioluminescent-abyss"].to_dict()
    untouched["layout"]["bg_pattern"] = LEGACY_PRESET_ART[untouched["id"]]
    untouched["layout"]["fx"] = "sparkle"  # a field from before the strip was removed
    restyled = starters["preset-tokyo-drift"].to_dict()
    restyled["layout"]["bg_pattern"] = "aurora"
    old_dir = tmp_path / "old"
    old_dir.mkdir()
    (old_dir / "store.json").write_text(
        json.dumps({"version": 1, "seeded": True, "recent": [untouched, restyled], "saved": []}),
        encoding="utf-8",
    )
    migrated = ThemeStore(data_dir=old_dir)
    by_id = {t.id: t for t in migrated.recent}
    assert by_id["preset-bioluminescent-abyss"].layout.bg_pattern == PRESET_ART["preset-bioluminescent-abyss"]
    assert by_id["preset-tokyo-drift"].layout.bg_pattern == "aurora"
    migrated.save()
    assert json.loads((old_dir / "store.json").read_text(encoding="utf-8"))["version"] == STORE_VERSION


@pytest.mark.asyncio
async def test_tui_cycles_art_and_variant_without_changing_theme(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path / "data", seed_presets=False)
    store.add_recent(_theme("none"))
    applied: list[tuple[str, str, int]] = []

    async def fake_apply(theme: HerdrTheme, config_path: Path | None) -> ReloadResult:
        applied.append((theme.name, theme.layout.bg_pattern, theme.layout.bg_seed))
        return ReloadResult(True, True, "OK")

    app = VibeHerdrApp(store=store, config_path=tmp_path / "config.toml", applier_fn=fake_apply)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        for key, expected in (
            ("w", (BG_PATTERNS[1], 0)),
            ("w", (BG_PATTERNS[2], 0)),
            ("W", (BG_PATTERNS[1], 0)),
            ("v", (BG_PATTERNS[1], 1)),
            ("v", (BG_PATTERNS[1], 2)),
        ):
            await pilot.press(key)
            await pilot.pause()
            await app.workers.wait_for_complete()
            assert applied[-1] == ("Art Test", *expected)
    assert ThemeStore(data_dir=tmp_path / "data", seed_presets=False).recent[0].layout.bg_seed == 2


@needs_browser
def test_threejs_renderer_produces_a_jpeg_at_the_requested_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VIBE_HERDR_BG_RENDERER", "auto")
    assert renderer_kind() == "browser"
    theme = _theme("blocks")
    image = ensure_background_image(theme, tmp_path, width=640, height=400)
    assert image is not None and image.suffix == ".jpg"
    data = image.read_bytes()
    assert data.startswith(b"\xff\xd8")
    assert _jpeg_size(data) == (640, 400)
    # Rendered pixels, not an empty frame: a flat image this size compresses to a few KB
    assert len(data) > 12_000
    assert ensure_background_image(theme, tmp_path, width=640, height=400) == image

    monkeypatch.setenv("VIBE_HERDR_BG_SIZE", "800x500")
    resized = ensure_background_image(theme, tmp_path)
    assert resized is not None and _jpeg_size(resized.read_bytes()) == (800, 500)


@needs_browser
def test_every_scene_renders_in_both_modes() -> None:
    """One contact sheet per mode: a shader or scene error in any style fails the job."""
    for mode, colors in (("dark", backgrounds.art_palette(_theme())), ("light", None)):
        if colors is None:
            light = next(t for t in build_starter_themes() if t.mode == "light")
            colors = backgrounds.art_palette(light)
        scenes = [name for name in BG_PATTERNS if name != "none"]
        data = render_job(
            {
                "mode": mode, "side": "left", "angle": 160, "seed": 1, "colors": colors,
                "tiles": [{"scene": name} for name in scenes], "tileW": 240, "tileH": 150, "cols": 4,
            },
            timeout=90,
        )
        assert _jpeg_size(data) == (960, 150 * -(-len(scenes) // 4))


@needs_browser
def test_cancelled_render_stops_promptly() -> None:
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RenderCancelled):
        render_job({"scene": "orbs", "width": 320, "height": 200}, cancel=cancel)


def test_focus_style_swaps_in_the_glow_header(tmp_path: Path) -> None:
    from vibe_herdr.herdr import build_herdr_app_layout_dict
    from vibe_herdr.models import FOCUS_STYLES

    def pane_frame(doc: dict) -> dict:
        def find(node: dict, node_id: str) -> dict | None:
            if node.get("id") == node_id:
                return node
            for child in node.get("children") or []:
                hit = find(child, node_id)
                if hit:
                    return hit
            return None
        main = find(doc, "main")
        assert main is not None
        return main["content"]["pane"]

    theme = _theme("none")
    plain = pane_frame(build_herdr_app_layout_dict(theme))
    assert plain["header"]["content"] == {"mod": "sheet-pane"}  # Herdr's own header, untouched
    assert plain["focus"] == {"width": 2, "color": "accent"}

    for style in FOCUS_STYLES:
        if style == "line":
            continue
        theme.layout.focus_style = style
        theme.layout.header_position = "bottom"
        frame = pane_frame(build_herdr_app_layout_dict(theme))
        assert frame["header"]["content"] == {"mod": "vibe-pane", "props": {"focus": style, "pos": "bottom"}}
        assert f"focus:{style}" in theme.layout.summary()

    app_home = tmp_path / "herdr-app"
    app_home.mkdir()
    write_theme_to_herdr_app(theme, app_home=app_home)
    mod = (app_home / "mods" / "vibe-pane" / "main.js").read_text(encoding="utf-8")
    assert "export default class VibePane extends View" in mod
    assert all(f'"{style}"' in mod for style in ("pulse", "sweep", "shimmer"))


def test_hive_scene_goes_above_the_terminals_or_into_the_sidebar(tmp_path: Path) -> None:
    from vibe_herdr.herdr import VIBE_SCENE_HEIGHTS, VIBE_SCENE_WEIGHTS, build_herdr_app_layout_dict
    from vibe_herdr.models import SCENE_PLACES, SCENE_SIZES, SCENES

    def work_children(doc: dict) -> list[dict]:
        return next(c for c in doc["children"] if c["id"] == "work")["children"]

    theme = _theme("none")
    assert theme.layout.scene == "none"
    assert [c["id"] for c in work_children(build_herdr_app_layout_dict(theme))] == ["tabs", "work-body", "work-bottom"]

    theme.layout.scene = "hive"
    theme.layout.sidebar_position = "right"
    theme.layout.pane_gap = 6
    theme.layout.pane_radius = 9
    children = work_children(build_herdr_app_layout_dict(theme))
    assert [c["id"] for c in children] == ["tabs", "vibe-scene", "work-body", "work-bottom"]
    scene = children[1]
    assert scene["size"] == {"px": VIBE_SCENE_HEIGHTS["regular"] + 6}
    assert scene["content"]["mod"] == "vibe-hive"
    props = scene["content"]["props"]
    # Lined up with the panes: flush on the sidebar side, 8px on the other, pane gap below
    assert {k: props[k] for k in ("ml", "mr", "mb", "radius")} == {"ml": 8, "mr": 0, "mb": 6, "radius": 9}
    # Nothing about anyone's repos travels in the layout: the mod reads the agents' folders
    assert set(props) == {"fill", "radius", "border", "ml", "mr", "mb"}
    assert "scene:hive" in theme.layout.summary()

    theme.layout.scene_size = "large"
    assert work_children(build_herdr_app_layout_dict(theme))[1]["size"] == {"px": VIBE_SCENE_HEIGHTS["large"] + 6}
    assert "scene:hive/large" in theme.layout.summary()
    theme.layout.scene_size = "regular"

    # In the sidebar it takes the Agents list's slot and leaves the work column alone
    theme.layout.scene_place = "side"
    doc = build_herdr_app_layout_dict(theme)
    assert [c["id"] for c in work_children(doc)] == ["tabs", "work-body", "work-bottom"]
    sidebar = next(c for c in doc["children"] if c["id"] == "sidebar")
    lists = next(c for c in sidebar["children"] if c["id"] == "sidebar-lists")
    assert [c["id"] for c in lists["children"]] == ["spaces", "vibe-scene"]
    slot = lists["children"][1]
    assert slot["size"] == {"weight": VIBE_SCENE_WEIGHTS["regular"]} and slot["content"]["mod"] == "vibe-hive"
    assert slot["content"]["props"] == {}  # a solid sidebar frames it
    # Over artwork the sidebar is see-through, so the scene brings a mostly opaque backing
    over_art = _theme("orbs")
    over_art.layout.scene, over_art.layout.scene_place = "hive", "side"
    art_doc = build_herdr_app_layout_dict(over_art, bg_image_rel="backgrounds/x.jpg")
    art_sidebar = next(c for c in art_doc["children"] if c["id"] == "sidebar")
    art_slot = next(c for c in art_sidebar["children"] if c["id"] == "sidebar-lists")["children"][1]
    fill = art_slot["content"]["props"]["fill"]
    assert int(art_sidebar["background"][-2:], 16) < 0xC0 and int(fill[-2:], 16) >= 0xC8
    assert fill[:7] == art_sidebar["background"][:7]
    assert "scene:hive/side" in theme.layout.summary()
    # A base layout with no Agents list to replace falls back to the card on top
    bare = build_herdr_app_layout_dict(_theme("none"))
    next(c for c in next(c for c in bare["children"] if c["id"] == "sidebar")["children"] if c["id"] == "sidebar-lists")["children"].pop()
    assert "vibe-scene" in [c["id"] for c in work_children(build_herdr_app_layout_dict(theme, base_layout=bare))]
    theme.layout.scene_place = "top"

    app_home = tmp_path / "herdr-app"
    app_home.mkdir()
    write_theme_to_herdr_app(theme, app_home=app_home)
    mod = (app_home / "mods" / "vibe-hive" / "main.js").read_text(encoding="utf-8")
    assert "export default class VibeHive extends View" in mod
    # One tile per repo that has agents, found from their folders, with Unknown for agents
    # in no repo. Names are shown in full, never as initials.
    # An agent is placed by its live folder (pane, then space), not the one its terminal started in.
    assert "byPane.get(a.pane) || bySpace.get(a.space) || started.get(a.address)" in mod
    assert "this.repoFor(cwdOf.get(a.address), onOf.get(a.address), cx)" in mod and "--git-common-dir" in mod
    assert 'name: "Unknown"' in mod
    assert "nameLines(g.name)" in mod and "initials" not in mod
    assert "p.areas" not in mod and "p.repos" not in mod
    # Every agent is listed with the repo it is in
    assert "this.rows.push({ a, g, repo:" in mod and "agentLine(row" in mod
    # Flat and top-down: interlocked flat-top hexagons, no projection, no rendered images
    assert "function honeycomb(" in mod and "TILT" not in mod and "image(" not in mod
    # Emphasis is a continuous outline that pulses on tiles with work in progress, a count
    # when several agents share one, and a fade on the rest
    assert 'a.status === "working"' in mod and "HEX_RING" in mod and '.loop("opacity"' in mod
    # Particles fly in only while work is in progress; nothing ticks otherwise.
    assert "hv-dot-" in mod and '.transition("left"' in mod and "if (!this.busy" in mod
    assert "brackets(" not in mod
    assert "g.working.length > 1" in mod and '.transition("opacity", { duration: 900 })' in mod
    # A slow check redraws when an agent has gone (a closed workspace) without Herdr saying so
    assert "this.snapshot() !== this.seen" in mod and "window()?.visible === false" in mod
    # Sizes Herdr reports are window pixels: they are brought back to zoom 1 before use
    assert "this.size.width / zoom" in mod and "this.size.height / zoom" in mod and "settings().zoom" in mod
    # Only work is marked: the pane that has the keyboard changes nothing in the hive
    assert "focused" not in mod

    assert set(SCENES) == {"none", "hive"}
    assert set(SCENE_PLACES) == {"top", "side"} and SCENE_SIZES == ("regular", "large")
    bad = LayoutStyle.from_dict({"scene": "hive", "scene_place": "roof", "scene_size": "huge"})
    assert (bad.scene_place, bad.scene_size) == ("top", "regular")
    assert LayoutStyle.from_dict({"scene": "bogus"}).scene == "none"
    assert HerdrTheme.from_dict(json.loads(json.dumps(theme.to_dict()))).layout.scene == "hive"


@pytest.mark.asyncio
async def test_tui_m_key_toggles_the_scene(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path / "data", seed_presets=False)
    store.add_recent(_theme("none"))
    seen: list[tuple[str, str, str]] = []

    async def fake_apply(theme: HerdrTheme, config_path: Path | None) -> ReloadResult:
        seen.append((theme.layout.scene, theme.layout.scene_place, theme.layout.scene_size))
        return ReloadResult(True, True, "OK")

    app = VibeHerdrApp(store=store, config_path=tmp_path / "config.toml", applier_fn=fake_apply)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # m: off -> above the terminals -> sidebar -> off; M: size, only while a scene is on
        for key, expected in (
            ("m", ("hive", "top", "regular")),
            ("M", ("hive", "top", "large")),
            ("m", ("hive", "side", "large")),
            ("m", ("none", "top", "large")),
        ):
            await pilot.press(key)
            await pilot.pause()
            await app.workers.wait_for_complete()
            assert seen[-1] == expected
        before = len(seen)
        await pilot.press("M")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert len(seen) == before  # nothing to resize
