"""Persistent storage for recent-10 generated themes, saved bookmarks, and exports."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from vibe_herdr.herdr import (
    OriginalThemeSnapshot,
    format_theme_herdr_app_json,
    format_theme_json,
    format_theme_toml,
    parse_theme_from_file,
)
from vibe_herdr.models import HerdrTheme, LayoutStyle, slugify
from vibe_herdr.presets import (
    LEGACY_PRESET_ART,
    RETIRED_PRESET_IDS,
    build_starter_themes,
)

MAX_RECENT = 10
# 2: three.js background art, focus styles (bg_seed, focus_style, preset_visuals, re-paired presets)
STORE_VERSION = 3


def get_data_dir(override: Path | str | None = None) -> Path:
    if override is not None:
        return Path(override).expanduser()
    env_dir = os.environ.get("VIBE_HERDR_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "vibe-herdr-themes"


def copy_to_clipboard(text: str) -> tuple[bool, str]:
    """Copy text to the OS clipboard using native CLI tools."""
    candidates: list[list[str]] = []
    if sys.platform == "darwin":
        candidates.append(["pbcopy"])
    elif sys.platform.startswith("win"):
        candidates.append(["clip"])
    else:
        candidates.extend(
            [
                ["wl-copy"],
                ["xclip", "-selection", "clipboard"],
                ["xsel", "--clipboard", "--input"],
            ]
        )

    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            proc = subprocess.run(
                [exe, *cmd[1:]],
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                return (True, f"Copied to clipboard via {cmd[0]}")
        except (OSError, subprocess.TimeoutExpired):
            continue
    return (False, "No clipboard utility found (pbcopy/wl-copy/xclip/xsel)")


# The look a user can change on a built-in preset without it becoming a stored theme
_VISUAL_KEYS = ("bg_pattern", "bg_seed", "focus_style")

# The scene shows what agents are doing, not a vibe, so there is one setting for every
# theme: it stays put when the theme changes.
_SCENE_KEYS = ("scene", "scene_place", "scene_size")
_NO_SCENE = {"scene": "none", "scene_place": "top", "scene_size": "regular"}


def _clean_scene(values: dict) -> dict[str, str]:
    """Scene settings with anything unknown put back to its default."""
    layout = LayoutStyle.from_dict({k: values[k] for k in _SCENE_KEYS if values.get(k)}).to_dict()
    return {k: layout[k] for k in _SCENE_KEYS}


def _scene_kept_per_theme(raw: dict, active_id: str | None) -> dict[str, str]:
    """What an older store, which kept a scene on each theme, should carry over: the active
    theme's scene if it is on, else the first one that is."""
    kept: list[tuple[object, dict]] = []
    for item in [*(raw.get("saved") or []), *(raw.get("recent") or [])]:
        if isinstance(item, dict) and isinstance(item.get("layout"), dict):
            kept.append((item.get("id"), item["layout"]))
    visuals = raw.get("preset_visuals")
    if isinstance(visuals, dict):
        kept += [(tid, v) for tid, v in visuals.items() if isinstance(v, dict)]
    on = [(tid, v) for tid, v in kept if v.get("scene") not in (None, "", "none")]
    pick = next((v for tid, v in on if tid == active_id), on[0][1] if on else None)
    return _clean_scene(pick) if pick else dict(_NO_SCENE)


def _visuals(theme: HerdrTheme) -> tuple[object, ...]:
    layout = theme.layout.to_dict()
    return tuple(layout[key] for key in _VISUAL_KEYS)


class ThemeStore:
    """Manages persisted recent-10 generated themes, saved bookmarks, and exports."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        *,
        seed_presets: bool = True,
    ) -> None:
        self.data_dir = get_data_dir(data_dir)
        self.store_path = self.data_dir / "store.json"
        self.exports_dir = self.data_dir / "exports"

        self.recent: list[HerdrTheme] = []
        self.saved: list[HerdrTheme] = []
        self.presets: list[HerdrTheme] = build_starter_themes()
        self._preset_defaults = {
            t.id: _visuals(t) for t in self.presets
        }
        self.active_theme_id: str | None = None
        self.original_snapshot: OriginalThemeSnapshot | None = None
        self.preferred_provider: str | None = None
        self.preferred_model: str | None = None
        self.scene: dict[str, str] = dict(_NO_SCENE)
        self.seeded: bool = False

        self.load()
        if seed_presets and not self.seeded and not self.recent and not self.saved:
            self.recent = [t.clone(new_id=False) for t in self.presets[:MAX_RECENT]]
            self.seeded = True
            self.save()
        self._wear_scene_all()

    def wear_scene(self, theme: HerdrTheme) -> HerdrTheme:
        """Give a theme the scene every theme shares."""
        for key in _SCENE_KEYS:
            setattr(theme.layout, key, self.scene[key])
        return theme

    def _wear_scene_all(self) -> None:
        for theme in (*self.presets, *self.recent, *self.saved):
            self.wear_scene(theme)

    def set_scene(
        self, scene: str | None = None, place: str | None = None, size: str | None = None
    ) -> dict[str, str]:
        """Change the scene, where it sits or its size, for every theme."""
        wanted = {"scene": scene, "scene_place": place, "scene_size": size}
        self.scene = _clean_scene({**self.scene, **{k: v for k, v in wanted.items() if v}})
        self._wear_scene_all()
        self.save()
        return dict(self.scene)

    def load(self) -> None:
        if not self.store_path.exists():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return

        self.seeded = bool(raw.get("seeded", False))
        starter_by_id = {t.id: t for t in build_starter_themes()}
        try:
            stored_version = int(raw.get("version") or 1)
        except (TypeError, ValueError):
            stored_version = 1

        def _hydrate(item: dict) -> HerdrTheme:
            theme = HerdrTheme.from_dict(item)
            # Keep built-in starter presets synced with latest contrast-calibrated tokens & visuals
            if theme.id in starter_by_id and theme.provider == "preset":
                starter = starter_by_id[theme.id]
                theme.tokens = dict(starter.tokens)
                raw_layout = item.get("layout") if isinstance(item.get("layout"), dict) else {}
                if "layout" not in item:
                    theme.layout = starter.layout
                else:
                    if "bg_pattern" not in raw_layout:
                        theme.layout.bg_pattern = starter.layout.bg_pattern
                    if "focus_style" not in raw_layout:
                        theme.layout.focus_style = starter.layout.focus_style
                # v1 stores hold the pre-three.js pairings: move presets the user never
                # re-styled onto the current artwork, and leave deliberate choices alone.
                legacy = LEGACY_PRESET_ART.get(theme.id)
                if (
                    stored_version < STORE_VERSION
                    and legacy is not None
                    and raw_layout.get("bg_pattern") == legacy
                ):
                    theme.layout.bg_pattern = starter.layout.bg_pattern
            return theme

        self.recent = [
            _hydrate(item)
            for item in (raw.get("recent") or [])
            if isinstance(item, dict)
            and not (item.get("provider") == "preset" and item.get("id") in RETIRED_PRESET_IDS)
        ][:MAX_RECENT]

        self.saved = [
            _hydrate(item)
            for item in (raw.get("saved") or [])
            if isinstance(item, dict)
        ]

        # Art and focus style picked for built-in presets (they are not stored as full themes)
        visuals = raw.get("preset_visuals")
        if isinstance(visuals, dict):
            for preset in self.presets:
                override = visuals.get(preset.id)
                if isinstance(override, dict):
                    merged = {**preset.layout.to_dict(), **{
                        k: override[k] for k in _VISUAL_KEYS if k in override
                    }}
                    preset.layout = LayoutStyle.from_dict(merged)

        active_id = raw.get("active_theme_id")
        self.active_theme_id = str(active_id) if active_id else None

        shared = raw.get("scene")
        self.scene = (
            _clean_scene(shared)
            if isinstance(shared, dict)
            else _scene_kept_per_theme(raw, self.active_theme_id)
        )
        if self.active_theme_id in RETIRED_PRESET_IDS and not any(
            t.id == self.active_theme_id for t in (*self.recent, *self.saved)
        ):
            self.active_theme_id = None

        snap = raw.get("original_snapshot")
        if isinstance(snap, dict):
            self.original_snapshot = OriginalThemeSnapshot.from_dict(snap)

        pref_p = raw.get("preferred_provider")
        pref_m = raw.get("preferred_model")
        self.preferred_provider = str(pref_p) if pref_p else None
        self.preferred_model = str(pref_m) if pref_m else None

    def save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        preset_visuals = {
            t.id: dict(zip(_VISUAL_KEYS, _visuals(t)))
            for t in self.presets
            if _visuals(t) != self._preset_defaults.get(t.id)
        }
        payload = {
            "version": STORE_VERSION,
            "seeded": self.seeded,
            "active_theme_id": self.active_theme_id,
            "preferred_provider": self.preferred_provider,
            "preferred_model": self.preferred_model,
            "scene": dict(self.scene),
            "original_snapshot": (
                self.original_snapshot.to_dict() if self.original_snapshot else None
            ),
            "preset_visuals": preset_visuals,
            "recent": [t.to_dict() for t in self.recent[:MAX_RECENT]],
            "saved": [t.to_dict() for t in self.saved],
        }
        content = json.dumps(payload, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=".store.vibe-", suffix=".tmp", dir=str(self.data_dir)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.store_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def ensure_original_snapshot(self, snapshot: OriginalThemeSnapshot) -> None:
        """Record the pre-vibe Herdr snapshot once if not already saved."""
        if self.original_snapshot is None:
            self.original_snapshot = snapshot
            self.save()

    def add_recent(self, theme: HerdrTheme) -> HerdrTheme:
        """Prepend a newly generated theme to recent list (capped at MAX_RECENT=10)."""
        self.recent = [t for t in self.recent if t.id != theme.id]
        self.recent.insert(0, self.wear_scene(theme))
        self.recent = self.recent[:MAX_RECENT]
        self.active_theme_id = theme.id
        self.save()
        return theme

    def is_saved(self, theme_id: str) -> bool:
        return any(t.id == theme_id for t in self.saved)

    def bookmark(self, theme: HerdrTheme) -> bool:
        """Add theme to saved bookmarks. Returns True if added, False if already saved."""
        if self.is_saved(theme.id):
            return False
        self.saved.insert(0, theme.clone(new_id=False))
        self.save()
        return True

    def unbookmark(self, theme_id: str) -> bool:
        """Remove theme from saved bookmarks. Returns True if removed."""
        before = len(self.saved)
        self.saved = [t for t in self.saved if t.id != theme_id]
        if len(self.saved) != before:
            self.save()
            return True
        return False

    def toggle_bookmark(self, theme: HerdrTheme) -> bool:
        """Toggle bookmark state. Returns True if now saved, False if unbookmarked."""
        if self.is_saved(theme.id):
            self.unbookmark(theme.id)
            return False
        self.bookmark(theme)
        return True

    def rename(self, theme_id: str, new_name: str) -> bool:
        clean = new_name.strip()
        if not clean:
            return False
        updated = False
        for collection in (self.recent, self.saved):
            for item in collection:
                if item.id == theme_id:
                    item.name = clean
                    updated = True
        if updated:
            self.save()
        return updated

    def delete_recent(self, theme_id: str) -> bool:
        before = len(self.recent)
        self.recent = [t for t in self.recent if t.id != theme_id]
        if len(self.recent) != before:
            self.save()
            return True
        return False

    def delete_saved(self, theme_id: str) -> bool:
        return self.unbookmark(theme_id)

    def set_active(self, theme_id: str | None) -> None:
        self.active_theme_id = theme_id
        self.save()

    def set_provider_preference(
        self, provider: str | None, model: str | None
    ) -> None:
        self.preferred_provider = provider or None
        self.preferred_model = model or None
        self.save()

    def find(self, query: str) -> HerdrTheme | None:
        """Find a theme by ID, exact name (case-insensitive), or prefix match."""
        q = query.strip().lower()
        if not q:
            return None
        all_themes = [*self.saved, *self.recent, *self.presets]
        for t in all_themes:
            if t.id.lower() == q:
                return t
        for t in all_themes:
            if t.name.lower() == q:
                return t
        for t in all_themes:
            if t.name.lower().startswith(q) or t.id.lower().startswith(q):
                return t
        for t in all_themes:
            if q in t.name.lower():
                return t
        return None

    def export_theme(
        self,
        theme: HerdrTheme,
        fmt: Literal["toml", "json", "herdr-app"] = "toml",
        out_path: Path | str | None = None,
    ) -> tuple[Path, str]:
        """Write a theme export file in TOML, portable JSON, or Herdr Desktop JSON format."""
        if fmt == "toml":
            content = format_theme_toml(theme)
            ext = "toml"
        elif fmt == "herdr-app":
            content = format_theme_herdr_app_json(theme)
            ext = "herdr-app.json"
        else:
            content = format_theme_json(theme)
            ext = "json"
        if out_path is not None:
            dest = Path(out_path).expanduser()
        else:
            self.exports_dir.mkdir(parents=True, exist_ok=True)
            dest = self.exports_dir / f"{slugify(theme.name)}.{ext}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        return (dest, content)

    def import_theme(self, file_path: Path | str) -> HerdrTheme:
        """Import a `.json` or `.toml` theme file into the saved bookmarks list."""
        path = Path(file_path).expanduser()
        theme = parse_theme_from_file(path)
        # Ensure fresh ID if an identical ID already exists with different content
        if self.is_saved(theme.id):
            theme = theme.clone(new_id=True)
        self.saved.insert(0, self.wear_scene(theme))
        self.save()
        return theme
