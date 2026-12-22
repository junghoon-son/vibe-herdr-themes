"""Rich truecolor renderables for Herdr live theme previews and color swatches."""

from __future__ import annotations

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from vibe_herdr.models import (
    BG_ART,
    FOCUS_STYLES,
    SCENE_PLACES,
    SCENES,
    THEME_TOKEN_SPECS,
    HerdrTheme,
    readable_fg_for,
)


def render_theme_list_row(
    theme: HerdrTheme,
    *,
    is_saved: bool,
    is_active: bool,
    index_label: str = "",
    compact_width: bool = False,
) -> Text:
    """Clean single-line row with truecolor swatch bar, name, bookmark star, and optional prompt."""
    line = Text(no_wrap=True, overflow="ellipsis")

    if is_active:
        line.append("● ", style=f"bold {theme.tokens['accent']}")
    else:
        line.append("  ")

    if index_label:
        line.append(f"{index_label} ", style="dim")

    # 5-block mini truecolor swatch bar
    for color in theme.swatch_colors()[:5]:
        line.append("██", style=color)
    line.append(" ")

    name_style = "bold" if is_active else ""
    line.append(theme.name, style=name_style)
    if is_saved:
        line.append(" ★", style="#f9e2af")

    if theme.prompt and not compact_width:
        line.append(f"  {theme.prompt}", style="dim")

    return line


def _resolved_panel_bg(theme: HerdrTheme) -> str:
    return (
        theme.tokens["sidebar_bg"]
        if theme.tokens["panel_bg"] == "reset"
        else theme.tokens["panel_bg"]
    )


def _fit_cell(txt: Text, bg: str, width: int) -> Text:
    """Truncate or pad a Rich Text segment to exact character width with background."""
    if len(txt.plain) > width:
        txt.truncate(max(1, width), overflow="ellipsis")
    pad = width - len(txt.plain)
    if pad > 0:
        txt.append(" " * pad, style=f"on {bg}")
    return txt


def render_herdr_mockup(theme: HerdrTheme, width: int = 72) -> Panel:
    """Render a responsive miniature Herdr sidebar + terminal pane using exact theme tokens."""
    t = theme.tokens
    panel_bg = _resolved_panel_bg(theme)
    sidebar_bg = t["sidebar_bg"]
    active_bg = t["active_row_bg"]
    sel_bg = t["selection_bg"]
    surf0 = t["surface0"]
    surf1 = t["surface1"]
    surf_dim = t["surface_dim"]
    ov0 = t["overlay0"]
    ov1 = t["overlay1"]
    fg = t["text"]
    sub = t["subtext0"]
    accent = t["accent"]
    green = t["green"]
    yellow = t["yellow"]
    red = t["red"]
    blue = t["blue"]
    teal = t["teal"]
    peach = t["peach"]
    mauve = t["mauve"]

    # Panel border (2) + padding (2) + vertical divider (1) = 5 cols overhead
    inner_w = max(36, min(width - 5, 92))
    side_w = max(16, min(22, int(inner_w * 0.34)))
    main_w = max(18, inner_w - side_w)

    rows: list[tuple[Text, Text]] = []

    # Row 0: Header bar
    s0 = Text()
    s0.append(" HERDR ", style=f"bold {readable_fg_for(accent)} on {accent}")
    s0.append(" spaces", style=f"bold {fg} on {surf_dim}")
    m0 = Text()
    m0.append(" 1:code ", style=f"bold {readable_fg_for(accent)} on {accent}")
    m0.append(" 2:tests ", style=f"{sub} on {surf0}")
    m0.append(" 3:logs ", style=f"{ov1} on {surf_dim}")
    rows.append((_fit_cell(s0, surf_dim, side_w), _fit_cell(m0, surf_dim, main_w)))

    # Row 1: Active workspace
    s1 = Text()
    s1.append("▌", style=f"{accent} on {active_bg}")
    s1.append("● ", style=f"{green} on {active_bg}")
    s1.append("vibe-themer", style=f"bold {fg} on {active_bg}")
    m1 = Text()
    m1.append(" ~/vibe-herdr ", style=f"bold {blue} on {panel_bg}")
    m1.append("main", style=f"{teal} on {panel_bg}")
    m1.append(" +2 ~1", style=f"{peach} on {panel_bg}")
    rows.append((_fit_cell(s1, active_bg, side_w), _fit_cell(m1, panel_bg, main_w)))

    # Row 2: Active workspace branch/agent line
    s2 = Text()
    s2.append("  main ", style=f"{teal} on {active_bg}")
    s2.append("claude", style=f"{mauve} on {active_bg}")
    m2 = Text()
    m2.append(" $ ", style=f"bold {accent} on {panel_bg}")
    m2.append("herdr server reload-config", style=f"{fg} on {panel_bg}")
    rows.append((_fit_cell(s2, active_bg, side_w), _fit_cell(m2, panel_bg, main_w)))

    # Row 3: Waiting workspace
    s3 = Text()
    s3.append(" ◐ ", style=f"{yellow} on {sidebar_bg}")
    s3.append("api-service", style=f"{fg} on {sidebar_bg}")
    m3 = Text()
    m3.append(" ✓ ", style=f"bold {green} on {panel_bg}")
    m3.append("Config reloaded ", style=f"{fg} on {panel_bg}")
    m3.append("(12ms)", style=f"{sub} on {panel_bg}")
    rows.append((_fit_cell(s3, sidebar_bg, side_w), _fit_cell(m3, panel_bg, main_w)))

    # Row 4: Selected / hovered item
    s4 = Text()
    s4.append(" ✕ ", style=f"{red} on {sel_bg}")
    s4.append("payments", style=f"bold {fg} on {sel_bg}")
    m4 = Text()
    m4.append(" ⚠ ", style=f"{yellow} on {surf0}")
    m4.append(" waiting for input ", style=f"{fg} on {surf0}")
    m4.append(" ^B o ", style=f"bold {accent} on {surf1}")
    rows.append((_fit_cell(s4, sel_bg, side_w), _fit_cell(m4, panel_bg, main_w)))

    # Row 5: Footer / status
    s5 = Text()
    s5.append(" ^B ? ", style=f"{sub} on {surf0}")
    s5.append(" help", style=f"{ov1} on {surf_dim}")
    m5 = Text()
    m5.append(" NORMAL ", style=f"bold {readable_fg_for(blue)} on {blue}")
    m5.append(" 3 agents ", style=f"{sub} on {surf_dim}")
    m5.append("● ready", style=f"{green} on {surf_dim}")
    rows.append((_fit_cell(s5, surf_dim, side_w), _fit_cell(m5, surf_dim, main_w)))

    mockup = Text()
    for idx, (left, right) in enumerate(rows):
        mockup.append_text(left)
        mockup.append("│", style=f"{ov0} on {sidebar_bg}")
        mockup.append_text(right)
        if idx < len(rows) - 1:
            mockup.append("\n")

    return Panel(
        mockup,
        title=f"[bold {accent}]Herdr Live Preview[/]",
        border_style=ov0,
        style=f"on {surf_dim}",
        padding=(0, 1),
    )


def render_token_swatches(theme: HerdrTheme, width: int = 72) -> Table:
    """Render all 19 Herdr custom tokens in an adaptive 1-, 2-, or 3-column grid."""
    cols = 3 if width >= 88 else (2 if width >= 50 else 1)
    table = Table.grid(expand=True, padding=(0, 1))
    for _ in range(cols):
        table.add_column(ratio=1)

    items: list[Text] = []
    for key, _category, _desc in THEME_TOKEN_SPECS:
        val = theme.tokens[key]
        swatch_bg = _resolved_panel_bg(theme) if val == "reset" else val
        swatch_fg = readable_fg_for(swatch_bg)
        cell = Text(no_wrap=True, overflow="ellipsis")
        cell.append(f" {val:<7} ", style=f"bold {swatch_fg} on {swatch_bg}")
        cell.append(f" {key}")
        items.append(cell)

    rows_needed = (len(items) + cols - 1) // cols
    for r in range(rows_needed):
        row_cells = []
        for c in range(cols):
            idx = r + c * rows_needed
            row_cells.append(items[idx] if idx < len(items) else Text(""))
        table.add_row(*row_cells)

    return table


def render_theme_preview(
    theme: HerdrTheme, *, is_saved: bool, width: int = 72
) -> Group:
    """Full preview pane: header metadata + responsive Herdr mockup + 19-token grid."""
    accent = theme.tokens["accent"]
    contrast = theme.text_contrast()
    grade = "AAA" if contrast >= 7.0 else ("AA" if contrast >= 4.5 else "LOW")
    grade_color = (
        "#a6e3a1" if contrast >= 7.0 else ("#f9e2af" if contrast >= 4.5 else "#f38ba8")
    )

    header = Text()
    header.append(theme.name, style=f"bold {accent}")
    if is_saved:
        header.append("  ★ Saved", style="bold #f9e2af")
    header.append(f"  ·  {theme.mode}  ·  base: {theme.base_theme}", style="dim")
    header.append(f"  ·  {contrast:.1f}:1 {grade}", style=f"bold {grade_color}")

    if theme.description:
        header.append(f"\n{theme.description}", style="italic")
    if theme.prompt:
        header.append("\nPrompt: ", style="bold dim")
        header.append(theme.prompt, style="dim")

    header.append("\nLayout: ", style="bold dim")
    if theme.layout.window_bg_type == "gradient" and theme.layout.bg_gradient_from and theme.layout.bg_gradient_to:
        header.append("██", style=theme.layout.bg_gradient_from)
        header.append("→", style="dim")
        header.append("██ ", style=theme.layout.bg_gradient_to)
    header.append(theme.layout.summary(), style="dim")

    art = theme.layout.bg_pattern
    header.append("\nArt: ", style="bold dim")
    header.append(art, style=f"bold {accent}" if art != "none" else "dim")
    header.append(f" — {BG_ART.get(art, '')}", style="dim")
    if art != "none":
        header.append(f" · variant {theme.layout.bg_seed + 1}", style="dim")
    header.append("   w/W", style="bold dim")
    header.append(" change art  ", style="dim")
    header.append("v", style="bold dim")
    header.append(" new variant", style="dim")

    focus = theme.layout.focus_style
    header.append("\nFocus: ", style="bold dim")
    header.append(focus, style=f"bold {accent}" if focus != "line" else "dim")
    header.append(f" — {FOCUS_STYLES.get(focus, '')}", style="dim")
    header.append("   o", style="bold dim")
    header.append(" change", style="dim")

    scene = theme.layout.scene
    header.append("\nScene: ", style="bold dim")
    header.append(scene, style=f"bold {accent}" if scene != "none" else "dim")
    if scene == "none":
        header.append(f" — {SCENES['none']}", style="dim")
    else:
        header.append(f" — {SCENE_PLACES[theme.layout.scene_place]}, {theme.layout.scene_size}", style="dim")
    header.append("   m", style="bold dim")
    header.append(" off / top / sidebar  ", style="dim")
    header.append("M", style="bold dim")
    header.append(" size · same on every theme", style="dim")

    return Group(
        header,
        Text(""),
        render_herdr_mockup(theme, width=width),
        Text(""),
        Text("Palette Tokens (19)", style="bold dim"),
        render_token_swatches(theme, width=width),
    )


def render_empty_preview(provider_summary: str) -> Text:
    """Clean, open onboarding view with plenty of breathing room."""
    body = Text()
    body.append("Vibe Herdr Themes\n", style="bold cyan")
    body.append(
        "Type an English vibe above and press Enter — your Herdr UI reloads live.\n\n",
        style="dim",
    )

    body.append("Example prompts\n", style="bold")
    examples = [
        "rainy Kyoto ramen shop at 2am, amber neon & wet slate",
        "sun-bleached desert parchment light theme, terracotta & sage",
        "1983 green phosphor CRT terminal with obsidian bezel",
        "Nordic fjord at twilight, icy cyan & muted pine",
        "espresso bar in Milan, roast brown, crema & copper",
    ]
    for ex in examples:
        body.append("  › ", style="cyan")
        body.append(f"{ex}\n", style="italic")

    body.append("\nWorkflow\n", style="bold")
    tips = [
        ("[ / ]", "Cycle your recent 10 generated themes (applies live)"),
        ("↑ / ↓", "Select from Recent or Saved (applies live)"),
        ("b", "Bookmark / unbookmark the active theme"),
        ("t", "Toggle Refine mode to tweak the current palette"),
        ("e / i", "Export (TOML / JSON + clipboard) or import a file"),
        ("p / u", "Switch AI provider  ·  Restore original config.toml"),
    ]
    for key, desc in tips:
        body.append(f"  {key:<7}", style="bold cyan")
        body.append(f" {desc}\n", style="dim")

    body.append(f"\nAI Engine: ", style="bold dim")
    body.append(provider_summary, style="bold green")
    return body
