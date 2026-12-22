"""End-to-end Textual pilot tests for VibeHerdrApp."""

from __future__ import annotations

from pathlib import Path

import pytest

from vibe_herdr.app import VibeHerdrApp
from vibe_herdr.herdr import ReloadResult, write_theme_to_config
from vibe_herdr.models import DEFAULT_PALETTE, HerdrTheme
from vibe_herdr.store import ThemeStore


def _make_fake_generator():
    counter = {"n": 0}
    calls: list[dict] = []

    async def fake_gen(
        prompt: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        refine_theme: HerdrTheme | None = None,
    ) -> HerdrTheme:
        counter["n"] += 1
        n = counter["n"]
        calls.append({"prompt": prompt, "refine_theme": refine_theme})
        tokens = dict(DEFAULT_PALETTE)
        tokens["accent"] = f"#{n:02x}a0f0"
        return HerdrTheme(
            name=f"Theme {n}",
            prompt=prompt,
            description=f"Generated from {prompt}",
            base_theme="tokyo-night",
            tokens=tokens,
            provider=provider or "mock",
            model=model or "mock-1",
        )

    return fake_gen, calls


@pytest.mark.asyncio
async def test_tui_generate_cycle_bookmark_and_immediate_apply(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text('[theme]\nname = "catppuccin"\n', encoding="utf-8")
    store = ThemeStore(data_dir=tmp_path / "data", seed_presets=False)
    applied: list[str] = []

    async def fake_apply(theme: HerdrTheme, config_path: Path | None) -> ReloadResult:
        write_theme_to_config(theme, config_path=config_path)
        applied.append(theme.name)
        return ReloadResult(
            applied_to_file=True,
            reloaded_live=True,
            message="Applied & reloaded live in Herdr",
        )

    fake_gen, gen_calls = _make_fake_generator()
    app = VibeHerdrApp(
        store=store,
        config_path=cfg,
        generator_fn=fake_gen,
        applier_fn=fake_apply,
    )

    async with app.run_test(size=(120, 40)) as pilot:
        # Submit 3 English prompts
        for prompt in ("warm autumn cabin", "arctic aurora", "retro crt amber"):
            await pilot.press("/")
            inp = app.query_one("#prompt-input")
            inp.value = prompt
            await pilot.press("enter")
            await pilot.pause()
            await app.workers.wait_for_complete()

        assert len(store.recent) == 3
        assert store.recent[0].name == "Theme 3"
        assert applied[-1] == "Theme 3"
        assert 'accent = "#03a0f0"' in cfg.read_text(encoding="utf-8")

        # Blur prompt back to list
        await pilot.press("escape")
        await pilot.pause()

        # Cycle next through recent list with `]` -> should immediately apply Theme 2
        await pilot.press("]")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Theme 2"
        assert 'accent = "#02a0f0"' in cfg.read_text(encoding="utf-8")

        # Cycle next again -> immediately applies Theme 1
        await pilot.press("]")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Theme 1"

        # Cycle prev with `[` -> immediately applies Theme 2
        await pilot.press("[")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Theme 2"

        # Bookmark Theme 2 with `b`
        await pilot.press("b")
        await pilot.pause()
        assert len(store.saved) == 1
        assert store.saved[0].name == "Theme 2"
        assert store.is_saved(store.recent[1].id)

        # Toggle Refine mode with `t`, then submit a refinement prompt
        await pilot.press("t")
        await pilot.press("/")
        app.query_one("#prompt-input").value = "make it warmer"
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()

        assert gen_calls[-1]["refine_theme"] is not None
        assert gen_calls[-1]["refine_theme"].name == "Theme 2"
        assert store.recent[0].name == "Theme 4"
        assert applied[-1] == "Theme 4"


@pytest.mark.asyncio
async def test_tui_export_and_rename_modals(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    store = ThemeStore(data_dir=tmp_path / "data", seed_presets=False)
    t1 = HerdrTheme(name="Solar Flare", prompt="sunset", tokens=dict(DEFAULT_PALETTE))
    store.add_recent(t1)

    async def fake_apply(theme: HerdrTheme, config_path: Path | None) -> ReloadResult:
        return ReloadResult(True, True, "OK")

    app = VibeHerdrApp(store=store, config_path=cfg, applier_fn=fake_apply)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # Open Rename modal
        await pilot.press("r")
        await pilot.pause()
        rename_input = app.screen.query_one("#rename-input")
        rename_input.value = "Crimson Sunset"
        await pilot.press("enter")
        await pilot.pause()
        assert store.recent[0].name == "Crimson Sunset"

        # Open Export modal and save Herdr Desktop JSON file
        await pilot.press("e")
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause()
        exported_app = store.exports_dir / "crimson-sunset.herdr-app.json"
        assert exported_app.exists()
        assert '"ansi"' in exported_app.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_tui_arrow_navigation_applies_immediately(tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    store = ThemeStore(data_dir=tmp_path / "data", seed_presets=False)
    for idx in range(1, 4):
        tokens = dict(DEFAULT_PALETTE)
        tokens["accent"] = f"#1{idx}88ee"
        store.add_recent(HerdrTheme(name=f"Palette {idx}", prompt=f"vibe {idx}", tokens=tokens))

    applied: list[str] = []

    async def fake_apply(theme: HerdrTheme, config_path: Path | None) -> ReloadResult:
        applied.append(theme.name)
        return ReloadResult(True, True, "OK")

    app = VibeHerdrApp(store=store, config_path=cfg, applier_fn=fake_apply)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        # Recent order is [Palette 3, Palette 2, Palette 1]
        await pilot.press("down")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Palette 2"

        await pilot.press("down")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Palette 1"

        await pilot.press("up")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Palette 2"

        # Mouse wheel scrolling directly on the list also applies immediately
        lv = app.query_one("#recent-list")
        from textual.events import MouseScrollDown, MouseScrollUp

        lv.post_message(
            MouseScrollDown(lv, 2, 2, 0, 0, 0, False, False, False)
        )
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Palette 1"

        lv.post_message(
            MouseScrollUp(lv, 2, 2, 0, 0, 0, False, False, False)
        )
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert applied[-1] == "Palette 2"

