"""Modal screens for exporting, importing, renaming, and configuring AI providers."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static, TabbedContent, TabPane, TextArea

from vibe_herdr.generator import DEFAULT_MODELS, PROVIDER_NAMES, detect_providers
from vibe_herdr.herdr import (
    format_theme_herdr_app_json,
    format_theme_json,
    format_theme_toml,
)
from vibe_herdr.models import HerdrTheme, slugify
from vibe_herdr.store import ThemeStore, copy_to_clipboard


class ExportModal(ModalScreen[str | None]):
    """Export a theme as Herdr TOML snippet or portable JSON (clipboard + file)."""

    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    DEFAULT_CSS = """
    ExportModal {
        align: center middle;
    }
    #export-dialog {
        width: 92%;
        max-width: 84;
        height: 88%;
        max-height: 34;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }
    #export-title {
        text-style: bold;
        margin-bottom: 1;
    }
    #export-tabs {
        height: 1fr;
    }
    .export-preview {
        height: 1fr;
    }
    #export-path-row {
        height: auto;
        margin-top: 1;
        align-vertical: middle;
    }
    #export-path-label {
        width: 10;
        content-align: left middle;
    }
    #export-path-input {
        width: 1fr;
    }
    #export-actions {
        height: auto;
        margin-top: 1;
        align-horizontal: right;
    }
    #export-actions Button {
        margin-left: 1;
    }
    #export-status {
        height: 1;
        color: $success;
        margin-top: 1;
    }
    """

    def __init__(self, theme: HerdrTheme, store: ThemeStore) -> None:
        super().__init__()
        self._theme = theme
        self._store = store
        self._toml_text = format_theme_toml(theme)
        self._app_json_text = format_theme_herdr_app_json(theme)
        self._json_text = format_theme_json(theme)
        self._active_fmt: Literal["toml", "json", "herdr-app"] = "herdr-app"

    def _default_path(self, fmt: Literal["toml", "json", "herdr-app"]) -> str:
        ext = "toml" if fmt == "toml" else ("herdr-app.json" if fmt == "herdr-app" else "json")
        return str(self._store.exports_dir / f"{slugify(self._theme.name)}.{ext}")

    def compose(self) -> ComposeResult:
        with Vertical(id="export-dialog"):
            yield Label(f"Export Theme: {self._theme.name}", id="export-title")
            with TabbedContent(id="export-tabs"):
                with TabPane("Herdr Desktop JSON", id="tab-herdr-app"):
                    yield TextArea(
                        self._app_json_text,
                        read_only=True,
                        classes="export-preview",
                        id="app-json-area",
                    )
                with TabPane("Herdr TUI TOML", id="tab-toml"):
                    yield TextArea(
                        self._toml_text,
                        read_only=True,
                        classes="export-preview",
                        id="toml-area",
                    )
                with TabPane("Portable JSON", id="tab-json"):
                    yield TextArea(
                        self._json_text,
                        read_only=True,
                        classes="export-preview",
                        id="json-area",
                    )
            with Horizontal(id="export-path-row"):
                yield Label("Path:", id="export-path-label")
                yield Input(
                    value=self._default_path("herdr-app"),
                    compact=True,
                    id="export-path-input",
                )
            yield Static("", id="export-status")
            with Horizontal(id="export-actions"):
                yield Button("Copy", variant="primary", compact=True, id="btn-copy")
                yield Button("Save File", variant="success", compact=True, id="btn-save")
                yield Button("Close", variant="default", compact=True, id="btn-close")

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)

    @on(TabbedContent.TabActivated, "#export-tabs")
    def _on_tab_changed(self, event: TabbedContent.TabActivated) -> None:
        if event.pane.id == "tab-toml":
            self._active_fmt = "toml"
        elif event.pane.id == "tab-json":
            self._active_fmt = "json"
        else:
            self._active_fmt = "herdr-app"
        path_input = self.query_one("#export-path-input", Input)
        path_input.value = self._default_path(self._active_fmt)

    @on(Button.Pressed, "#btn-copy")
    def _on_copy(self) -> None:
        if self._active_fmt == "toml":
            text = self._toml_text
        elif self._active_fmt == "herdr-app":
            text = self._app_json_text
        else:
            text = self._json_text
        ok, msg = copy_to_clipboard(text)
        status = self.query_one("#export-status", Static)
        status.update(
            f"✓ {self._active_fmt.upper()} copied ({msg})"
            if ok
            else f"✗ {msg}"
        )

    @on(Button.Pressed, "#btn-save")
    def _on_save(self) -> None:
        dest_raw = self.query_one("#export-path-input", Input).value.strip()
        dest = Path(dest_raw).expanduser() if dest_raw else None
        try:
            saved_path, _ = self._store.export_theme(
                self._theme, fmt=self._active_fmt, out_path=dest
            )
            self.dismiss(f"Exported {self._active_fmt.upper()} to {saved_path}")
        except OSError as exc:
            self.query_one("#export-status", Static).update(f"✗ Save failed: {exc}")

    @on(Button.Pressed, "#btn-close")
    def _on_close(self) -> None:
        self.dismiss(None)


class ImportModal(ModalScreen[HerdrTheme | None]):
    """Import a `.toml` or `.json` theme file into Saved themes."""

    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    DEFAULT_CSS = """
    ImportModal {
        align: center middle;
    }
    #import-dialog {
        width: 90%;
        max-width: 72;
        height: auto;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }
    #import-title {
        text-style: bold;
        margin-bottom: 1;
    }
    #import-hint {
        color: $text-muted;
        margin-bottom: 1;
    }
    #import-error {
        color: $error;
        height: 1;
        margin-top: 1;
    }
    #import-actions {
        height: auto;
        margin-top: 1;
        align-horizontal: right;
    }
    #import-actions Button {
        margin-left: 1;
    }
    """

    def __init__(self, store: ThemeStore) -> None:
        super().__init__()
        self._store = store

    def compose(self) -> ComposeResult:
        with Vertical(id="import-dialog"):
            yield Label("Import Theme File (.toml or .json)", id="import-title")
            yield Static(
                f"Exports dir: {self._store.exports_dir}",
                id="import-hint",
            )
            yield Input(
                placeholder="/path/to/theme.toml or theme.json",
                compact=True,
                id="import-path-input",
            )
            yield Static("", id="import-error")
            with Horizontal(id="import-actions"):
                yield Button("Import", variant="primary", compact=True, id="btn-import")
                yield Button("Cancel", compact=True, id="btn-cancel")

    def on_mount(self) -> None:
        self.query_one("#import-path-input", Input).focus()

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)

    def _do_import(self) -> None:
        raw_path = self.query_one("#import-path-input", Input).value.strip()
        if not raw_path:
            self.query_one("#import-error", Static).update("Enter a file path")
            return
        path = Path(raw_path).expanduser()
        if not path.is_file():
            self.query_one("#import-error", Static).update(f"File not found: {path}")
            return
        try:
            theme = self._store.import_theme(path)
            self.dismiss(theme)
        except Exception as exc:
            self.query_one("#import-error", Static).update(f"Import failed: {exc}")

    @on(Input.Submitted, "#import-path-input")
    def _on_submit(self) -> None:
        self._do_import()

    @on(Button.Pressed, "#btn-import")
    def _on_import_btn(self) -> None:
        self._do_import()

    @on(Button.Pressed, "#btn-cancel")
    def _on_cancel(self) -> None:
        self.dismiss(None)


class RenameModal(ModalScreen[str | None]):
    """Rename a saved or recent theme."""

    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    DEFAULT_CSS = """
    RenameModal {
        align: center middle;
    }
    #rename-dialog {
        width: 86%;
        max-width: 58;
        height: auto;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }
    #rename-title {
        text-style: bold;
        margin-bottom: 1;
    }
    #rename-actions {
        height: auto;
        margin-top: 1;
        align-horizontal: right;
    }
    #rename-actions Button {
        margin-left: 1;
    }
    """

    def __init__(self, current_name: str) -> None:
        super().__init__()
        self._current_name = current_name

    def compose(self) -> ComposeResult:
        with Vertical(id="rename-dialog"):
            yield Label("Rename Theme", id="rename-title")
            yield Input(value=self._current_name, compact=True, id="rename-input")
            with Horizontal(id="rename-actions"):
                yield Button("Rename", variant="primary", compact=True, id="btn-rename")
                yield Button("Cancel", compact=True, id="btn-cancel")

    def on_mount(self) -> None:
        inp = self.query_one("#rename-input", Input)
        inp.focus()
        inp.cursor_position = len(inp.value)

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)

    def _submit(self) -> None:
        val = self.query_one("#rename-input", Input).value.strip()
        self.dismiss(val or None)

    @on(Input.Submitted, "#rename-input")
    def _on_enter(self) -> None:
        self._submit()

    @on(Button.Pressed, "#btn-rename")
    def _on_save(self) -> None:
        self._submit()

    @on(Button.Pressed, "#btn-cancel")
    def _on_cancel(self) -> None:
        self.dismiss(None)


class ProviderModal(ModalScreen[tuple[str | None, str | None] | None]):
    """Inspect detected AI providers and pick a provider/model override."""

    BINDINGS = [Binding("escape", "dismiss_modal", "Close")]

    DEFAULT_CSS = """
    ProviderModal {
        align: center middle;
    }
    #provider-dialog {
        width: 92%;
        max-width: 76;
        height: auto;
        max-height: 90%;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }
    #provider-title {
        text-style: bold;
        margin-bottom: 1;
    }
    #provider-status-list {
        margin-bottom: 1;
        padding: 0 1;
        border: round $panel;
    }
    .field-label {
        margin-top: 1;
    }
    #provider-actions {
        height: auto;
        margin-top: 1;
        align-horizontal: right;
    }
    #provider-actions Button {
        margin-left: 1;
    }
    """

    def __init__(
        self,
        current_provider: str | None,
        current_model: str | None,
    ) -> None:
        super().__init__()
        self._current_provider = current_provider or "auto"
        self._current_model = current_model or ""

    def compose(self) -> ComposeResult:
        statuses = detect_providers()
        lines = []
        for s in statuses:
            icon = "[green]●[/]" if s.available else "[dim]○[/]"
            lines.append(
                f"{icon} [bold]{s.name:<11}[/] {s.reason}"
            )

        options: list[tuple[str, str]] = [("Auto-detect (recommended)", "auto")]
        for name in PROVIDER_NAMES:
            options.append((f"{name} ({DEFAULT_MODELS[name]})", name))

        with Vertical(id="provider-dialog"):
            yield Label("AI Theme Generator Provider", id="provider-title")
            yield Static("\n".join(lines), id="provider-status-list")
            yield Label("Provider:", classes="field-label")
            yield Select(
                options,
                value=self._current_provider,
                allow_blank=False,
                compact=True,
                id="provider-select",
            )
            yield Label("Model override (optional):", classes="field-label")
            yield Input(
                value=self._current_model,
                placeholder="blank = session/provider default (e.g. flash, pro, claude-sonnet-4-6)",
                compact=True,
                id="model-input",
            )
            with Horizontal(id="provider-actions"):
                yield Button("Save", variant="primary", compact=True, id="btn-save")
                yield Button("Cancel", compact=True, id="btn-cancel")

    def action_dismiss_modal(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-save")
    def _on_save(self) -> None:
        prov = str(self.query_one("#provider-select", Select).value)
        model = self.query_one("#model-input", Input).value.strip()
        self.dismiss((None if prov == "auto" else prov, model or None))

    @on(Button.Pressed, "#btn-cancel")
    def _on_cancel(self) -> None:
        self.dismiss(None)
