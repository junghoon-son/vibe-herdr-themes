"""Tests for ThemeStore persistence, recent-10 cap, bookmarks, and exports."""

from __future__ import annotations

import json
from pathlib import Path

from vibe_herdr.models import DEFAULT_PALETTE, HerdrTheme
from vibe_herdr.store import MAX_RECENT, ThemeStore


def _make_theme(n: int) -> HerdrTheme:
    tokens = dict(DEFAULT_PALETTE)
    tokens["accent"] = f"#{n:02x}88cc"
    return HerdrTheme(
        name=f"Vibe {n}",
        prompt=f"prompt number {n}",
        tokens=tokens,
    )


def test_recent_capped_at_ten_and_persists(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path, seed_presets=False)
    themes = [_make_theme(i) for i in range(1, 13)]
    for t in themes:
        store.add_recent(t)

    assert len(store.recent) == MAX_RECENT == 10
    # Most recent is index 0
    assert store.recent[0].name == "Vibe 12"
    assert store.recent[-1].name == "Vibe 3"

    # Reload from disk
    reloaded = ThemeStore(data_dir=tmp_path)
    assert len(reloaded.recent) == 10
    assert reloaded.recent[0].name == "Vibe 12"
    assert reloaded.active_theme_id == themes[-1].id


def test_bookmark_rename_delete_and_find(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path, seed_presets=False)
    t1 = _make_theme(1)
    t2 = _make_theme(2)
    store.add_recent(t1)
    store.add_recent(t2)

    assert not store.is_saved(t1.id)
    assert store.toggle_bookmark(t1) is True
    assert store.is_saved(t1.id)
    assert len(store.saved) == 1

    # Renaming updates both recent and saved
    assert store.rename(t1.id, "Midnight Ramen") is True
    assert store.saved[0].name == "Midnight Ramen"
    assert next(t for t in store.recent if t.id == t1.id).name == "Midnight Ramen"

    # Find by prefix and ID
    assert store.find("midnight") is not None
    assert store.find(t1.id) is not None

    # Unbookmark removes from saved but leaves recent intact
    assert store.toggle_bookmark(t1) is False
    assert not store.is_saved(t1.id)
    assert any(t.id == t1.id for t in store.recent)

    # Delete from recent
    assert store.delete_recent(t2.id) is True
    assert all(t.id != t2.id for t in store.recent)


def test_export_and_import_through_store(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path, seed_presets=False)
    t = _make_theme(7)
    toml_path, toml_content = store.export_theme(t, fmt="toml")
    json_path, json_content = store.export_theme(t, fmt="json")

    assert toml_path.exists()
    assert json_path.exists()
    assert "[theme.custom]" in toml_content
    assert '"vibe-herdr-theme/v1"' in json_content

    imported = store.import_theme(toml_path)
    assert imported.name == "Vibe 7"
    assert store.is_saved(imported.id)


def test_starter_presets_seeded_once_and_high_contrast(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path)
    preset_names = [t.name for t in store.presets]
    assert len(store.presets) == 36
    assert len(set(t.id for t in store.presets)) == 36
    assert len(set(preset_names)) == 36
    assert "Materia" not in preset_names
    assert "Unicorn Bubblegum Punk" in preset_names
    assert "Tokyo Drift" in preset_names
    assert "Steampunk Lollipop Jelly" in preset_names
    assert "Vaporwave Mall 1994" in preset_names
    assert "Game Boy Pocket 1996" in preset_names
    assert len(store.recent) == MAX_RECENT == 10
    assert store.seeded is True
    assert store.find("Game Boy") is not None

    # Every starter preset must meet WCAG AAA contrast (>= 7.0)
    for t in store.presets:
        assert t.text_contrast() >= 7.0, f"{t.name} contrast too low: {t.text_contrast()}"

    # Deleting all themes does not re-seed on reload
    for t in list(store.recent):
        store.delete_recent(t.id)
    assert len(store.recent) == 0

    reloaded = ThemeStore(data_dir=tmp_path)
    assert len(reloaded.recent) == 0
    assert reloaded.seeded is True


def test_retired_preset_leaves_recent_but_a_bookmark_stays(tmp_path: Path) -> None:
    import json

    from vibe_herdr.presets import RETIRED_PRESET_IDS

    assert "preset-materia" in RETIRED_PRESET_IDS
    assert ThemeStore(data_dir=tmp_path / "fresh").find("Materia") is None

    seeded = {"id": "preset-materia", "name": "Materia", "provider": "preset", "mode": "light", "tokens": dict(DEFAULT_PALETTE)}
    kept = {"id": "abc123", "name": "My Own", "provider": "agy", "tokens": dict(DEFAULT_PALETTE)}
    (tmp_path / "store.json").write_text(
        json.dumps({
            "version": 2, "seeded": True, "active_theme_id": "preset-materia",
            "recent": [seeded, kept], "saved": [],
        }),
        encoding="utf-8",
    )
    store = ThemeStore(data_dir=tmp_path)
    assert [t.id for t in store.recent] == ["abc123"]
    assert store.active_theme_id is None

    # Bookmarking it was the user's own choice, so that copy survives
    (tmp_path / "store.json").write_text(
        json.dumps({
            "version": 2, "seeded": True, "active_theme_id": "preset-materia",
            "recent": [seeded], "saved": [seeded],
        }),
        encoding="utf-8",
    )
    store = ThemeStore(data_dir=tmp_path)
    assert store.recent == [] and [t.id for t in store.saved] == ["preset-materia"]
    assert store.active_theme_id == "preset-materia"


def test_scene_is_one_setting_for_every_theme(tmp_path: Path) -> None:
    store = ThemeStore(data_dir=tmp_path, seed_presets=False)
    first = store.add_recent(_make_theme(1))
    assert store.scene["scene"] == "none" and first.layout.scene == "none"

    # Turning it on reaches every theme, not only the one on screen
    assert store.set_scene("hive", "side", "large") == {"scene": "hive", "scene_place": "side", "scene_size": "large"}
    for theme in (first, *store.presets):
        assert (theme.layout.scene, theme.layout.scene_place, theme.layout.scene_size) == ("hive", "side", "large")
    # ... and themes that arrive later
    second = store.add_recent(_make_theme(2))
    assert "scene:hive/side/large" in second.layout.summary()

    # One part can change on its own; nonsense falls back to the default
    assert store.set_scene(size="regular")["scene_place"] == "side"
    assert store.set_scene(place="roof")["scene_place"] == "top"

    # It is saved once, apart from any theme, and is there after a restart
    saved = json.loads((tmp_path / "store.json").read_text(encoding="utf-8"))
    assert saved["scene"] == {"scene": "hive", "scene_place": "top", "scene_size": "regular"}
    assert all("scene" not in look for look in saved["preset_visuals"].values())
    reloaded = ThemeStore(data_dir=tmp_path)
    assert reloaded.find("Vibe 1").layout.scene == "hive" and reloaded.presets[3].layout.scene == "hive"

    reloaded.set_scene("none")
    assert all(t.layout.scene == "none" for t in (*reloaded.recent, *reloaded.presets))


def test_scene_an_older_store_kept_on_one_theme_carries_over_to_all(tmp_path: Path) -> None:
    plain = {"id": "aaa111", "name": "Plain", "provider": "agy", "tokens": dict(DEFAULT_PALETTE)}
    lit = {
        "id": "bbb222", "name": "Lit", "provider": "agy", "tokens": dict(DEFAULT_PALETTE),
        "layout": {"scene": "hive", "scene_place": "side", "scene_size": "large"},
    }
    # The active theme never had it; another one did
    (tmp_path / "store.json").write_text(
        json.dumps({"version": 2, "seeded": True, "active_theme_id": "aaa111", "recent": [plain, lit], "saved": []}),
        encoding="utf-8",
    )
    store = ThemeStore(data_dir=tmp_path)
    assert store.scene == {"scene": "hive", "scene_place": "side", "scene_size": "large"}
    assert store.find("Plain").layout.scene == "hive"

    # A preset's old per-theme choice counts too, and the active theme's wins
    (tmp_path / "store.json").write_text(
        json.dumps({
            "version": 2, "seeded": True, "active_theme_id": "preset-x", "recent": [lit], "saved": [],
            "preset_visuals": {"preset-x": {"scene": "hive", "scene_place": "top", "scene_size": "regular"}},
        }),
        encoding="utf-8",
    )
    assert ThemeStore(data_dir=tmp_path).scene == {"scene": "hive", "scene_place": "top", "scene_size": "regular"}

    # Nothing was ever switched on: it stays off
    (tmp_path / "store.json").write_text(
        json.dumps({"version": 2, "seeded": True, "active_theme_id": "aaa111", "recent": [plain], "saved": []}),
        encoding="utf-8",
    )
    assert ThemeStore(data_dir=tmp_path).scene["scene"] == "none"
