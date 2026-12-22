"""Main Textual TUI application for vibe-herdr-themes."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from pathlib import Path

from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    Footer,
    Input,
    ListItem,
    ListView,
    Static,
    TabbedContent,
    TabPane,
)

from vibe_herdr.generator import (
    GenerationError,
    generate_theme,
    resolve_provider,
)
from vibe_herdr.herdr import (
    ReloadResult,
    apply_theme_live,
    background_pending,
    capture_original_snapshot,
    restore_snapshot_live,
)
from vibe_herdr.modals import (
    ExportModal,
    ImportModal,
    ProviderModal,
    RenameModal,
)
from vibe_herdr.models import BG_PATTERNS, BG_SEED_MAX, FOCUS_STYLES, SCENE_SIZES, HerdrTheme
from vibe_herdr.presets import RANDOM_VIBE_PROMPTS
from vibe_herdr.preview import (
    render_empty_preview,
    render_theme_list_row,
    render_theme_preview,
)
from vibe_herdr.store import MAX_RECENT, ThemeStore

GeneratorFn = Callable[..., Awaitable[HerdrTheme]]
ApplierFn = Callable[[HerdrTheme, Path | None], Awaitable[ReloadResult]]

COMPACT_WIDTH_THRESHOLD = 104


class ScrollApplyListView(ListView):
    """ListView where mouse wheel / trackpad scrolling moves selection to apply live."""

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        if len(self.children) > 0:
            event.stop()
            cur = 0 if self.index is None else self.index
            nxt = min(len(self.children) - 1, cur + 1)
            if nxt != self.index:
                self.index = nxt

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        if len(self.children) > 0:
            event.stop()
            cur = 0 if self.index is None else self.index
            prev = max(0, cur - 1)
            if prev != self.index:
                self.index = prev


class ThemeListItem(ListItem):
    """A ListItem carrying a reference to its HerdrTheme."""

    def __init__(
        self,
        theme: HerdrTheme,
        *,
        is_saved: bool,
        is_active: bool,
        index_label: str = "",
        compact_width: bool = False,
    ) -> None:
        super().__init__()
        self.theme_obj = theme
        self._is_saved = is_saved
        self._is_active = is_active
        self._index_label = index_label
        self._compact_width = compact_width

    def compose(self) -> ComposeResult:
        yield Static(
            render_theme_list_row(
                self.theme_obj,
                is_saved=self._is_saved,
                is_active=self._is_active,
                index_label=self._index_label,
                compact_width=self._compact_width,
            ),
            classes="theme-row-label",
        )


class VibeHerdrApp(App[None]):
    """Interactive TUI vibe themer for Herdr."""

    TITLE = "vibe-herdr"
    ENABLE_COMMAND_PALETTE = False

    BINDINGS = [
        Binding("/", "focus_prompt", "Prompt"),
        Binding("g", "focus_prompt", "Prompt", show=False),
        Binding("n", "random_prompt", "Random"),
        Binding("1", "tab_recent", "Recent", show=False),
        Binding("2", "tab_saved", "Saved", show=False),
        Binding("3", "tab_presets", "Presets", show=False),
        Binding("[", "cycle_recent_prev", "Prev"),
        Binding("]", "cycle_recent_next", "Next"),
        Binding("j", "list_down", "Down", show=False),
        Binding("k", "list_up", "Up", show=False),
        Binding("b", "toggle_bookmark", "Save"),
        Binding("s", "toggle_bookmark", "Save", show=False),
        Binding("a", "apply_selected", "Apply", show=False),
        Binding("t", "toggle_refine", "Refine"),
        Binding("w", "cycle_bg_pattern", "BG art"),
        Binding("W", "cycle_bg_pattern_back", "BG art back", show=False),
        Binding("v", "reroll_bg", "Variant"),
        Binding("o", "cycle_focus", "Focus"),
        Binding("m", "cycle_scene", "Scene"),
        Binding("M", "cycle_scene_size", "Scene size", show=False),
        Binding("e", "export_theme", "Export"),
        Binding("i", "import_theme", "Import", show=False),
        Binding("r", "rename_theme", "Rename", show=False),
        Binding("d", "delete_theme", "Delete", show=False),
        Binding("p", "configure_provider", "AI"),
        Binding("u", "restore_original", "Restore", show=False),
        Binding("escape", "focus_list", "List", show=False),
        Binding("q", "quit", "Quit"),
    ]

    CSS = """
    Screen {
        layout: vertical;
    }

    #top-bar {
        height: 1;
        padding: 0 2;
        background: $panel;
        layout: horizontal;
    }

    #app-title {
        width: 1fr;
        text-style: bold;
        color: $accent;
    }

    #ai-badge {
        width: auto;
        color: $text-muted;
    }

    #prompt-bar {
        height: auto;
        padding: 1 2;
        background: $surface;
        border-bottom: solid $panel;
        align-vertical: middle;
    }

    #prompt-input {
        width: 1fr;
        border: none;
        background: $panel;
        padding: 0 1;
    }

    #prompt-input:focus {
        border: none;
        background: $boost;
    }

    #btn-refine {
        margin-left: 1;
        min-width: 10;
    }

    #btn-generate {
        margin-left: 1;
        min-width: 10;
    }

    /* Wide screen: side-by-side */
    #main-body {
        height: 1fr;
        layout: horizontal;
    }

    #left-pane {
        width: 38;
        min-width: 32;
        max-width: 46;
        height: 1fr;
        border-right: solid $panel;
    }

    #right-pane {
        width: 1fr;
        height: 1fr;
        layout: vertical;
    }

    /* Compact / split-pane screen (< 104 cols): vertical stack! */
    Screen.compact #main-body {
        layout: vertical;
    }

    Screen.compact #left-pane {
        width: 1fr;
        min-width: 0;
        max-width: 100%;
        height: 8;
        border-right: none;
        border-bottom: solid $panel;
    }

    Screen.compact #left-pane.empty-pane {
        height: 5;
    }

    Screen.compact #right-pane {
        width: 1fr;
        height: 1fr;
    }

    #theme-tabs {
        height: 1fr;
    }

    #theme-tabs ContentSwitcher {
        height: 1fr;
    }

    TabPane {
        padding: 0;
        height: 1fr;
    }

    #recent-list, #saved-list, #presets-list {
        height: 1fr;
        padding: 0 1;
    }

    ThemeListItem {
        padding: 0 1;
        height: 1;
    }

    .theme-row-label {
        height: 1;
    }

    .empty-list-hint {
        padding: 1 2;
        color: $text-muted;
        text-align: center;
    }

    #preview-scroll {
        height: 1fr;
        padding: 1 2;
    }

    #action-bar {
        height: auto;
        padding: 0 2;
        background: $surface;
        border-top: solid $panel;
        align-vertical: middle;
    }

    #action-bar Button {
        margin-right: 1;
        min-width: 6;
    }

    #status-bar {
        height: 1;
        padding: 0 2;
        background: $panel;
        color: $text-muted;
    }
    """

    def __init__(
        self,
        *,
        store: ThemeStore | None = None,
        config_path: Path | None = None,
        generator_fn: GeneratorFn | None = None,
        applier_fn: ApplierFn | None = None,
    ) -> None:
        super().__init__()
        self.store = store or ThemeStore()
        self.config_path = config_path
        self._generator_fn: GeneratorFn = generator_fn or generate_theme
        self._applier_fn: ApplierFn = applier_fn or apply_theme_live

        self._selected_theme: HerdrTheme | None = None
        self._active_theme_id: str | None = self.store.active_theme_id
        self._refine_mode: bool = False
        self._is_generating: bool = False
        self._rebuilding_lists: bool = False
        self._is_compact: bool = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="top-bar"):
            yield Static("vibe-herdr  [dim]live Herdr themer[/]", id="app-title")
            yield Static("", id="ai-badge")

        with Horizontal(id="prompt-bar"):
            yield Input(
                placeholder="Describe a vibe in English... (Enter)",
                compact=True,
                id="prompt-input",
            )
            yield Button("Refine", compact=True, id="btn-refine", variant="default")
            yield Button("Generate", compact=True, id="btn-generate", variant="primary")

        with Container(id="main-body"):
            with Vertical(id="left-pane"):
                with TabbedContent(id="theme-tabs"):
                    with TabPane(self._recent_tab_title(), id="pane-recent"):
                        yield ScrollApplyListView(id="recent-list")
                        yield Static(
                            "No generated themes yet — enter a vibe above!",
                            id="recent-empty",
                            classes="empty-list-hint",
                        )
                    with TabPane(self._saved_tab_title(), id="pane-saved"):
                        yield ScrollApplyListView(id="saved-list")
                        yield Static(
                            "No saved themes yet — press 'b' to bookmark.",
                            id="saved-empty",
                            classes="empty-list-hint",
                        )
                    with TabPane(self._presets_tab_title(), id="pane-presets"):
                        yield ScrollApplyListView(id="presets-list")

            with Vertical(id="right-pane"):
                with VerticalScroll(id="preview-scroll"):
                    yield Static("", id="preview-content")
                with Horizontal(id="action-bar"):
                    yield Button("☆ Save", compact=True, id="btn-bookmark", variant="default")
                    yield Button("Export", compact=True, id="btn-export", variant="default")
                    yield Button("Import", compact=True, id="btn-import", variant="default")
                    yield Button("Rename", compact=True, id="btn-rename", variant="default")
                    yield Button("Restore", compact=True, id="btn-restore", variant="warning")

        yield Static("", id="status-bar")
        yield Footer(compact=True)

    async def on_mount(self) -> None:
        try:
            snap = capture_original_snapshot(self.config_path)
            self.store.ensure_original_snapshot(snap)
        except OSError:
            pass

        self._apply_responsive_layout(self.size.width)
        self._update_ai_badge()
        await self._rebuild_lists(select_id=self._active_theme_id)

        initial = self._find_initial_theme()
        if initial is not None:
            self._selected_theme = initial
        self._refresh_preview()

        self._set_status("Scroll (↑/↓ or wheel) or press [ / ] to apply live to Herdr")
        if not self.store.recent and not self.store.saved:
            self.query_one("#prompt-input", Input).focus()
        else:
            self._active_list_view().focus()

    async def on_resize(self, event: events.Resize) -> None:
        changed = self._apply_responsive_layout(event.size.width)
        if changed:
            await self._rebuild_lists(
                select_id=self._selected_theme.id if self._selected_theme else None
            )
        self._refresh_preview()

    def _apply_responsive_layout(self, width: int) -> bool:
        compact = width < COMPACT_WIDTH_THRESHOLD
        changed = compact != self._is_compact
        self._is_compact = compact
        self.screen.set_class(compact, "compact")
        return changed

    def _preview_width(self) -> int:
        total = max(44, self.size.width)
        if self._is_compact:
            return max(44, total - 6)
        return max(44, total - 44)

    def _recent_tab_title(self) -> str:
        return f"Recent ({len(self.store.recent)}/{MAX_RECENT})"

    def _saved_tab_title(self) -> str:
        return f"Saved ({len(self.store.saved)})"

    def _presets_tab_title(self) -> str:
        return f"Presets ({len(self.store.presets)})"

    def _provider_summary(self) -> str:
        try:
            prov, model = resolve_provider(
                self.store.preferred_provider, self.store.preferred_model
            )
            if prov == "agy" and model in ("default", "agy", "auto"):
                return "agy (session)"
            return prov if prov == model else f"{prov}/{model}"
        except GenerationError:
            return "not set (press 'p')"

    def _update_ai_badge(self) -> None:
        self.query_one("#ai-badge", Static).update(f"AI: {self._provider_summary()}")

    def _set_status(self, message: str) -> None:
        self.query_one("#status-bar", Static).update(message)

    def _find_initial_theme(self) -> HerdrTheme | None:
        if self._active_theme_id:
            for t in (*self.store.recent, *self.store.saved, *self.store.presets):
                if t.id == self._active_theme_id:
                    return t
        if self.store.recent:
            return self.store.recent[0]
        if self.store.saved:
            return self.store.saved[0]
        if self.store.presets:
            return self.store.presets[0]
        return None

    def _active_tab_id(self) -> str:
        return self.query_one("#theme-tabs", TabbedContent).active

    def _active_list_view(self) -> ListView:
        tab_id = self._active_tab_id()
        if tab_id == "pane-saved":
            return self.query_one("#saved-list", ListView)
        if tab_id == "pane-presets":
            return self.query_one("#presets-list", ListView)
        return self.query_one("#recent-list", ListView)

    def _update_tab_titles(self) -> None:
        tabs = self.query_one("#theme-tabs", TabbedContent)
        try:
            tabs.get_tab("pane-recent").label = self._recent_tab_title()
            tabs.get_tab("pane-saved").label = self._saved_tab_title()
            tabs.get_tab("pane-presets").label = self._presets_tab_title()
        except Exception:
            pass

    async def _rebuild_lists(self, *, select_id: str | None = None) -> None:
        """Synchronize Recent, Saved, and Presets ListViews with ThemeStore without stale events."""
        self._rebuilding_lists = True
        recent_lv = self.query_one("#recent-list", ListView)
        saved_lv = self.query_one("#saved-list", ListView)
        presets_lv = self.query_one("#presets-list", ListView)
        recent_empty = self.query_one("#recent-empty", Static)
        saved_empty = self.query_one("#saved-empty", Static)
        try:
            with recent_lv.prevent(ListView.Highlighted), saved_lv.prevent(
                ListView.Highlighted
            ), presets_lv.prevent(ListView.Highlighted):
                await recent_lv.clear()
                await saved_lv.clear()
                await presets_lv.clear()

                recent_empty.display = len(self.store.recent) == 0
                recent_lv.display = len(self.store.recent) > 0
                saved_empty.display = len(self.store.saved) == 0
                saved_lv.display = len(self.store.saved) > 0

                left_pane = self.query_one("#left-pane", Vertical)
                left_pane.set_class(
                    len(self.store.recent) == 0
                    and len(self.store.saved) == 0
                    and self._active_tab_id() != "pane-presets",
                    "empty-pane",
                )

                # In wide mode the left pane is narrower (~38 cols), so hide prompt suffix there;
                # in stacked compact mode the list spans the full pane width so prompts fit nicely!
                hide_prompt = not self._is_compact

                recent_items: list[ThemeListItem] = []
                recent_sel_idx: int | None = None
                for idx, theme in enumerate(self.store.recent):
                    recent_items.append(
                        ThemeListItem(
                            theme,
                            is_saved=self.store.is_saved(theme.id),
                            is_active=(theme.id == self._active_theme_id),
                            index_label=f"{idx + 1:>2}.",
                            compact_width=hide_prompt,
                        )
                    )
                    if select_id and theme.id == select_id:
                        recent_sel_idx = idx
                if recent_items:
                    await recent_lv.extend(recent_items)

                saved_items: list[ThemeListItem] = []
                saved_sel_idx: int | None = None
                for idx, theme in enumerate(self.store.saved):
                    saved_items.append(
                        ThemeListItem(
                            theme,
                            is_saved=True,
                            is_active=(theme.id == self._active_theme_id),
                            compact_width=hide_prompt,
                        )
                    )
                    if select_id and theme.id == select_id:
                        saved_sel_idx = idx
                if saved_items:
                    await saved_lv.extend(saved_items)

                preset_items: list[ThemeListItem] = []
                preset_sel_idx: int | None = None
                for idx, theme in enumerate(self.store.presets):
                    preset_items.append(
                        ThemeListItem(
                            theme,
                            is_saved=self.store.is_saved(theme.id),
                            is_active=(theme.id == self._active_theme_id),
                            index_label=f"{idx + 1:>2}.",
                            compact_width=hide_prompt,
                        )
                    )
                    if select_id and theme.id == select_id:
                        preset_sel_idx = idx
                if preset_items:
                    await presets_lv.extend(preset_items)

                if recent_sel_idx is not None:
                    recent_lv.index = recent_sel_idx
                elif self.store.recent:
                    recent_lv.index = 0

                if saved_sel_idx is not None:
                    saved_lv.index = saved_sel_idx
                elif self.store.saved:
                    saved_lv.index = 0

                if preset_sel_idx is not None:
                    presets_lv.index = preset_sel_idx
                elif self.store.presets:
                    presets_lv.index = 0

                self._update_tab_titles()
        finally:
            self.call_after_refresh(self._end_rebuild)

    def _end_rebuild(self) -> None:
        self._rebuilding_lists = False

    def _refresh_preview(self) -> None:
        preview = self.query_one("#preview-content", Static)
        bookmark_btn = self.query_one("#btn-bookmark", Button)

        if self._selected_theme is None:
            preview.update(render_empty_preview(self._provider_summary()))
            bookmark_btn.label = "☆ Save"
            bookmark_btn.variant = "default"
            return

        is_saved = self.store.is_saved(self._selected_theme.id)
        preview.update(
            render_theme_preview(
                self._selected_theme,
                is_saved=is_saved,
                width=self._preview_width(),
            )
        )
        bookmark_btn.label = "★ Saved" if is_saved else "☆ Save"
        bookmark_btn.variant = "success" if is_saved else "default"

    def _select_and_apply(self, theme: HerdrTheme, *, force: bool = False) -> None:
        """Select a theme in the UI and immediately apply it to Herdr."""
        changed = (
            self._selected_theme is None
            or self._selected_theme.id != theme.id
            or self._active_theme_id != theme.id
        )
        self._selected_theme = theme
        self._active_theme_id = theme.id
        self.store.set_active(theme.id)
        self._refresh_preview()

        if changed or force:
            self._apply_theme_worker(theme)

    @work(exclusive=True, group="apply-herdr")
    async def _apply_theme_worker(self, theme: HerdrTheme) -> None:
        art = theme.layout.bg_pattern
        if art != "none" and self._applier_fn is apply_theme_live and background_pending(theme):
            self._set_status(f"Applying '{theme.name}' · rendering 3D background '{art}'...")
        else:
            self._set_status(f"Applying '{theme.name}' ({theme.layout.summary()})...")
        # Brief coalesce so rapid trackpad/arrow flicks only trigger the final layout reload
        await asyncio.sleep(0.05)
        try:
            result = await self._applier_fn(theme, self.config_path)
            icon = "✓" if result.reloaded_live else "•"
            self._set_status(f"{icon} [{theme.name}] {result.message}")
        except Exception as exc:
            self._set_status(f"✗ Failed to apply '{theme.name}': {exc}")

    @work(exclusive=True, group="generate-theme")
    async def _generate_theme_worker(self, prompt: str) -> None:
        self._is_generating = True
        gen_btn = self.query_one("#btn-generate", Button)
        prompt_inp = self.query_one("#prompt-input", Input)
        gen_btn.disabled = True
        gen_btn.label = "Vibing..."

        refine_target = self._selected_theme if self._refine_mode else None
        mode_label = (
            f"Refining '{refine_target.name}'" if refine_target else "Generating"
        )
        self._set_status(f"⟳ {mode_label} via {self._provider_summary()}...")

        try:
            theme = await self._generator_fn(
                prompt,
                provider=self.store.preferred_provider,
                model=self.store.preferred_model,
                refine_theme=refine_target,
            )
        except Exception as exc:
            self._set_status(f"✗ Generation failed: {exc}")
            self.notify(str(exc), title="Generation Error", severity="error")
            return
        finally:
            self._is_generating = False
            gen_btn.disabled = False
            gen_btn.label = "Generate"

        self.store.add_recent(theme)
        self._active_theme_id = theme.id
        self._selected_theme = theme

        self.query_one("#theme-tabs", TabbedContent).active = "pane-recent"
        await self._rebuild_lists(select_id=theme.id)
        self._refresh_preview()
        prompt_inp.value = ""
        self._apply_theme_worker(theme)

    # ── Event Handlers ────────────────────────────────────────────────────────

    @on(Input.Submitted, "#prompt-input")
    def _on_prompt_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text or self._is_generating:
            return
        self._generate_theme_worker(text)

    @on(Button.Pressed, "#btn-generate")
    def _on_generate_pressed(self) -> None:
        text = self.query_one("#prompt-input", Input).value.strip()
        if not text:
            self.query_one("#prompt-input", Input).focus()
            self._set_status("Type an English vibe prompt first, then press Enter")
            return
        if not self._is_generating:
            self._generate_theme_worker(text)

    @on(Button.Pressed, "#btn-refine")
    def _on_refine_pressed(self) -> None:
        self.action_toggle_refine()

    @on(Button.Pressed, "#btn-bookmark")
    async def _on_bookmark_pressed(self) -> None:
        await self.action_toggle_bookmark()

    @on(Button.Pressed, "#btn-export")
    def _on_export_pressed(self) -> None:
        self.action_export_theme()

    @on(Button.Pressed, "#btn-rename")
    def _on_rename_pressed(self) -> None:
        self.action_rename_theme()

    @on(Button.Pressed, "#btn-import")
    def _on_import_pressed(self) -> None:
        self.action_import_theme()

    @on(Button.Pressed, "#btn-restore")
    def _on_restore_pressed(self) -> None:
        self.action_restore_original()

    @on(ListView.Highlighted, "#recent-list")
    @on(ListView.Highlighted, "#saved-list")
    @on(ListView.Highlighted, "#presets-list")
    def _on_list_highlighted(self, event: ListView.Highlighted) -> None:
        if self._rebuilding_lists or event.item is None:
            return
        if isinstance(event.item, ThemeListItem):
            self._select_and_apply(event.item.theme_obj)

    @on(ListView.Selected, "#recent-list")
    @on(ListView.Selected, "#saved-list")
    @on(ListView.Selected, "#presets-list")
    def _on_list_selected(self, event: ListView.Selected) -> None:
        if event.item is None:
            return
        if isinstance(event.item, ThemeListItem):
            self._select_and_apply(event.item.theme_obj, force=True)

    @on(TabbedContent.TabActivated, "#theme-tabs")
    def _on_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        if self._rebuilding_lists:
            return
        left_pane = self.query_one("#left-pane", Vertical)
        left_pane.set_class(
            len(self.store.recent) == 0
            and len(self.store.saved) == 0
            and event.pane.id != "pane-presets",
            "empty-pane",
        )
        if event.pane.id == "pane-saved":
            lv = self.query_one("#saved-list", ListView)
        elif event.pane.id == "pane-presets":
            lv = self.query_one("#presets-list", ListView)
        else:
            lv = self.query_one("#recent-list", ListView)
        if lv.highlighted_child and isinstance(lv.highlighted_child, ThemeListItem):
            self._select_and_apply(lv.highlighted_child.theme_obj)

    # ── Keybinding Actions ────────────────────────────────────────────────────

    def action_focus_prompt(self) -> None:
        self.query_one("#prompt-input", Input).focus()

    def action_random_prompt(self) -> None:
        inp = self.query_one("#prompt-input", Input)
        current = inp.value.strip()
        choices = [p for p in RANDOM_VIBE_PROMPTS if p != current] or list(
            RANDOM_VIBE_PROMPTS
        )
        picked = random.choice(choices)
        inp.value = picked
        inp.focus()
        inp.cursor_position = len(picked)
        self._set_status("Loaded random vibe prompt — press Enter to generate!")

    def action_focus_list(self) -> None:
        self._active_list_view().focus()

    def action_tab_recent(self) -> None:
        self.query_one("#theme-tabs", TabbedContent).active = "pane-recent"
        self.query_one("#recent-list", ListView).focus()

    def action_tab_saved(self) -> None:
        self.query_one("#theme-tabs", TabbedContent).active = "pane-saved"
        self.query_one("#saved-list", ListView).focus()

    def action_tab_presets(self) -> None:
        self.query_one("#theme-tabs", TabbedContent).active = "pane-presets"
        self.query_one("#presets-list", ListView).focus()

    def action_list_down(self) -> None:
        lv = self._active_list_view()
        if lv.display:
            lv.action_cursor_down()

    def action_list_up(self) -> None:
        lv = self._active_list_view()
        if lv.display:
            lv.action_cursor_up()

    def _cycle_recent(self, delta: int) -> None:
        """Cycle through the recent 10 generated themes and apply immediately."""
        if not self.store.recent:
            self._set_status("No recent themes to cycle yet — generate one first!")
            return
        tabs = self.query_one("#theme-tabs", TabbedContent)
        tabs.active = "pane-recent"
        lv = self.query_one("#recent-list", ListView)
        count = len(self.store.recent)

        cur_idx = 0
        if self._selected_theme:
            for idx, item in enumerate(self.store.recent):
                if item.id == self._selected_theme.id:
                    cur_idx = idx
                    break
        new_idx = (cur_idx + delta) % count
        self._rebuilding_lists = True
        try:
            lv.index = new_idx
        finally:
            self.call_after_refresh(self._end_rebuild)

        target = self.store.recent[new_idx]
        self._select_and_apply(target, force=True)

    def action_cycle_recent_prev(self) -> None:
        self._cycle_recent(-1)

    def action_cycle_recent_next(self) -> None:
        self._cycle_recent(1)

    def action_toggle_refine(self) -> None:
        self._refine_mode = not self._refine_mode
        btn = self.query_one("#btn-refine", Button)
        inp = self.query_one("#prompt-input", Input)
        if self._refine_mode:
            btn.label = "● Refine"
            btn.variant = "success"
            inp.placeholder = "Tweak current theme... (e.g. 'warmer & higher contrast')"
            self._set_status("Refine ON — next prompt will evolve the selected theme")
        else:
            btn.label = "Refine"
            btn.variant = "default"
            inp.placeholder = "Describe a vibe in English... (Enter)"
            self._set_status("Refine OFF — next prompt will generate a fresh theme")

    def action_apply_selected(self) -> None:
        if self._selected_theme is None:
            self._set_status("Select or generate a theme first")
            return
        self._select_and_apply(self._selected_theme, force=True)

    def _step_bg_pattern(self, delta: int) -> None:
        """Move the selected theme to the next/previous background art, keeping its colours."""
        if self._selected_theme is None:
            self._set_status("Select a theme first to cycle background artwork")
            return
        layout = self._selected_theme.layout
        idx = BG_PATTERNS.index(layout.bg_pattern) if layout.bg_pattern in BG_PATTERNS else 0
        layout.bg_pattern = BG_PATTERNS[(idx + delta) % len(BG_PATTERNS)]
        self.store.save()
        self._refresh_preview()
        self._apply_theme_worker(self._selected_theme)

    def action_cycle_bg_pattern(self) -> None:
        self._step_bg_pattern(1)

    def action_cycle_bg_pattern_back(self) -> None:
        self._step_bg_pattern(-1)

    def action_reroll_bg(self) -> None:
        """Re-compose the current background art (new variant) without changing the theme."""
        if self._selected_theme is None:
            self._set_status("Select a theme first to change its background variant")
            return
        layout = self._selected_theme.layout
        if layout.bg_pattern == "none":
            self._set_status("No background art on this theme — press 'w' to pick one")
            return
        layout.bg_seed = (layout.bg_seed + 1) % (BG_SEED_MAX + 1)
        self.store.save()
        self._refresh_preview()
        self._apply_theme_worker(self._selected_theme)

    def action_cycle_focus(self) -> None:
        """Cycle how the focused pane is marked (plain border, glow, animated glows)."""
        if self._selected_theme is None:
            self._set_status("Select a theme first to change the focus style")
            return
        styles = list(FOCUS_STYLES)
        layout = self._selected_theme.layout
        idx = styles.index(layout.focus_style) if layout.focus_style in styles else 0
        layout.focus_style = styles[(idx + 1) % len(styles)]
        self.store.save()
        self._refresh_preview()
        self._apply_theme_worker(self._selected_theme)

    def action_cycle_scene(self) -> None:
        """Step the hive scene: off, above the terminals, in the sidebar. It is one setting
        for every theme, so it stays as it is when the theme changes."""
        if self._selected_theme is None:
            self._set_status("Select a theme first to change the scene")
            return
        steps = [("none", "top"), ("hive", "top"), ("hive", "side")]
        now = self.store.scene
        current = (now["scene"], now["scene_place"] if now["scene"] != "none" else "top")
        scene, place = steps[(steps.index(current) + 1) % len(steps)]
        self.store.set_scene(scene, place)
        self.store.wear_scene(self._selected_theme)
        self._refresh_preview()
        self._apply_theme_worker(self._selected_theme)

    def action_cycle_scene_size(self) -> None:
        """Make the scene bigger or smaller where it sits."""
        if self._selected_theme is None or self.store.scene["scene"] == "none":
            self._set_status("Turn a scene on first with 'm'")
            return
        size = self.store.scene["scene_size"]
        self.store.set_scene(size=SCENE_SIZES[(SCENE_SIZES.index(size) + 1) % len(SCENE_SIZES)])
        self.store.wear_scene(self._selected_theme)
        self._refresh_preview()
        self._apply_theme_worker(self._selected_theme)

    async def action_toggle_bookmark(self) -> None:
        if self._selected_theme is None:
            self._set_status("Select a theme first to bookmark it")
            return
        theme = self._selected_theme
        now_saved = self.store.toggle_bookmark(theme)
        await self._rebuild_lists(select_id=theme.id)
        self._refresh_preview()
        if now_saved:
            self._set_status(f"★ Saved '{theme.name}' to bookmarks")
        else:
            self._set_status(f"☆ Removed '{theme.name}' from bookmarks")

    def action_export_theme(self) -> None:
        if self._selected_theme is None:
            self._set_status("Select a theme first to export")
            return

        def _after_export(msg: str | None) -> None:
            if msg:
                self._set_status(f"✓ {msg}")

        self.push_screen(ExportModal(self._selected_theme, self.store), _after_export)

    def action_import_theme(self) -> None:
        async def _after_import(theme: HerdrTheme | None) -> None:
            if theme is None:
                return
            self.query_one("#theme-tabs", TabbedContent).active = "pane-saved"
            self._active_theme_id = theme.id
            self._selected_theme = theme
            await self._rebuild_lists(select_id=theme.id)
            self._refresh_preview()
            self._apply_theme_worker(theme)

        self.push_screen(ImportModal(self.store), _after_import)

    def action_rename_theme(self) -> None:
        if self._selected_theme is None:
            self._set_status("Select a theme first to rename")
            return
        target_id = self._selected_theme.id

        async def _after_rename(new_name: str | None) -> None:
            if not new_name:
                return
            if self.store.rename(target_id, new_name):
                if self._selected_theme and self._selected_theme.id == target_id:
                    self._selected_theme.name = new_name
                await self._rebuild_lists(select_id=target_id)
                self._refresh_preview()
                self._set_status(f"Renamed theme to '{new_name}'")

        self.push_screen(RenameModal(self._selected_theme.name), _after_rename)

    async def action_delete_theme(self) -> None:
        if self._selected_theme is None:
            return
        theme = self._selected_theme
        tab_id = self._active_tab_id()

        if tab_id == "pane-presets":
            self._set_status("Built-in presets can't be deleted — press 'b' to bookmark or 't' to refine")
            return
        if tab_id == "pane-saved":
            self.store.delete_saved(theme.id)
            self._set_status(f"Removed '{theme.name}' from Saved themes")
            remaining = self.store.saved
        else:
            self.store.delete_recent(theme.id)
            self._set_status(f"Removed '{theme.name}' from Recent themes")
            remaining = self.store.recent

        next_theme = remaining[0] if remaining else (
            self.store.recent[0]
            if self.store.recent
            else (self.store.saved[0] if self.store.saved else None)
        )
        self._selected_theme = next_theme
        await self._rebuild_lists(select_id=next_theme.id if next_theme else None)
        self._refresh_preview()
        if next_theme is not None:
            self._select_and_apply(next_theme, force=True)

    def action_configure_provider(self) -> None:
        def _after_provider(result: tuple[str | None, str | None] | None) -> None:
            if result is None:
                return
            prov, model = result
            self.store.set_provider_preference(prov, model)
            self._update_ai_badge()
            self._refresh_preview()
            self._set_status(f"Updated AI engine → {self._provider_summary()}")

        self.push_screen(
            ProviderModal(
                self.store.preferred_provider, self.store.preferred_model
            ),
            _after_provider,
        )

    def action_restore_original(self) -> None:
        if self.store.original_snapshot is None:
            self._set_status("No original Herdr snapshot available")
            return
        self._restore_original_worker()

    @work(exclusive=True, group="apply-herdr")
    async def _restore_original_worker(self) -> None:
        snap = self.store.original_snapshot
        if snap is None:
            return
        try:
            result = await restore_snapshot_live(snap, config_path=self.config_path)
            self._active_theme_id = None
            self.store.set_active(None)
            await self._rebuild_lists(
                select_id=self._selected_theme.id if self._selected_theme else None
            )
            icon = "✓" if result.reloaded_live else "•"
            self._set_status(f"{icon} {result.message}")
        except Exception as exc:
            self._set_status(f"✗ Failed to restore original theme: {exc}")
