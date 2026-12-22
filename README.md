# vibe-herdr-themes

A TUI-based English-prompt **vibe themer** for [Herdr](https://herdr.dev) (Herdr Desktop `herdr-app` & Herdr TUI `herdr`) with live scroll-to-apply, 36 handcrafted presets, high-resolution three.js 3D background art, glowing focused-pane styles, recent-10 cycling, persistent bookmarks, and export/import.

![Simulated Herdr windows for eight of the presets](docs/themes.jpg)

*Eight of the 36 presets. These are simulated windows, not screenshots: each is drawn from the colors and layout values the tool writes for that preset, over its rendered background art. The space names and terminal text are made up. Regenerate with `uv run python scripts/readme_images.py`.*

## Features

- **English-to-Herdr Palette + Layout Generation**: Type any English vibe (e.g. *"purple pink unicorn punk bubblegum"*, *"rainy Kyoto ramen shop at 2am"*) to generate all 19 verified color tokens **plus** Herdr Desktop panel, background-art and focus styling.
- **Apply Live as You Scroll**: Scrolling with your mouse wheel/trackpad, `↑`/`↓`, `j`/`k`, or `[`/`]` immediately updates Herdr Desktop (`~/.config/herdr-app/themes/`, `layouts/vibe.json`, `settings.json`) and Herdr TUI (`~/.config/herdr/config.toml`) live.
- **36 Handcrafted WCAG-Verified Presets**: Browse the **`Presets (36)`** tab (`3`) spanning neon cyber, frosted glass, retro hardware (CRT, Amber, Game Boy), editorial light themes (Swiss Brutalist, Desert Parchment, Matcha Oat), and cozy dark aesthetics.
- **3D Background Art (`w` / `W` / `v`)**: Seventeen art styles rendered as real three.js scenes in the theme's own palette, at 3840×2400 on the GPU, and cached in `~/.config/herdr-app/backgrounds/`. Art is independent of the theme: `w` / `W` step through the styles, `v` re-composes the current one (a new variant), and the colors stay put.
  - **3D scenes**: `orbs` (glass & pearl spheres), `crystals` (faceted gem shards), `knot` (clay torus knot), `ribbons` (satin ribbons), `blocks` (isometric rounded blocks), `hex` (extruded hexagon columns), `dunes` (rolling dunes, low sun), `topo` (contour map), `synthgrid` (outrun sun + wireframe valley), `starfield` (ringed planet in deep space), `warp` (flying through space, stars streaking past).
  - **Atmospheres**: `mesh` (flowing silk gradient), `aurora` (northern lights over low-poly peaks), `rain` (city-light bokeh through rain), `paper` (layered paper-cut contours).
  - **Intentional pixel art**: `scanlines` (CRT wireframe), `pixels` (ordered-dither dunes) — rendered small on purpose and scaled up with hard edges.
  - Art is a still image: Herdr draws only the first frame of an animated image used as a window background, so motion lives in the animated focused-pane styles and the optional hive scene.
  - Rendering needs a Chromium-family browser (Chrome, Chromium, Edge, Brave or Vivaldi), run headless against a bundled page on localhost; the first render of an art/theme pair takes about a second and the theme applies immediately while it finishes. Without a browser the tool falls back to small pure-Python patterns. `vibe-herdr check` shows which renderer is active.
- **Focused-Pane Styles (`o`)**: How the pane with the keyboard is marked — `line` (Herdr's plain accent border), `glow` (border plus a steady soft glow in the pane header), `pulse` (the glow breathes), `sweep` (a light glides along the edge), `shimmer` (a multi-color shifting edge). The glow styles swap in a small `vibe-pane` header mod (`~/.config/herdr-app/mods/vibe-pane/`) that shows the same pane facts as Herdr's own header; `line` leaves Herdr's header untouched. Presets and generated themes pick a style to suit the vibe.
- **Hive Scene (`m` / `M`)**: An optional view of where agents are working: a small, flat, top-down honeycomb with one hexagon per repo that currently has agents, named in full, plus **Unknown** for agents that are in no repo.
  - A repo with work in progress lights up inside a bright continuous outline that pulses while a soft halo breathes around it, with small particles flying in towards it and a count when more than one agent is working there. A blocked agent's tile takes the theme's blocked color and a faster pulse. Repos with nothing going on fade back. Only work is marked: which pane has the keyboard changes nothing here.
  - Nothing is configured or stored about your repos. Each agent is placed by the folder it is in now, as Herdr's sidebar reports it, and git names the repo (a linked worktree counts as its main repo); a folder that is not a repo goes by its own name.
  - Every agent is listed with the repo it is in: the ones in progress beside the honeycomb, or all of them under it in the sidebar. Click a line or a tile to jump to that agent.
  - `m` steps it off, above the terminals, or into the sidebar in place of Herdr's Agents list; `M` switches between regular and large. Above the terminals the card is only as wide as its content. Off by default.
  - It is one setting for every theme, not part of a theme's look: turn it on once and it stays as it is when you change theme.
  - It is drawn by a `vibe-hive` mod with Herdr's own shapes and text; the pulse, fade and particle flight are Herdr's native animations, and nothing ticks while no agent is working.
- **Guaranteed Contrast**: Automatic hue-preserving WCAG contrast enforcement across UI chrome and terminal ANSI 0–15 (`>= 7.0:1` primary text, `>= 5.0:1` muted, `>= 4.5:1` accents/ANSI) plus `minimum_contrast: 4.5` in Herdr Desktop so even live scrollback stays crisp.
- **Recent 10 + Saved Bookmarks**: Persists your last 10 generated themes and unlimited bookmarks in `~/.local/share/vibe-herdr-themes/store.json`.
- **Export & Import**: Export any theme as **Herdr Desktop JSON**, **Herdr TUI TOML**, or **Portable JSON** (file + clipboard), and import `.json`/`.toml` files back into Saved.
- **AGY-First Multi-Provider AI**: Uses your logged-in **Antigravity (`agy`)** session out of the box (structured `--json-schema`, no API key required), or switches to Anthropic, OpenAI, Gemini, OpenRouter, Ollama, or `gemini` CLI via env vars or `p`.
- **One-Key Restore (`u`)**: Snapshots your pre-vibe Herdr Desktop layout, `settings.json`, and `config.toml` so `u` restores your original look anytime.

## Quick Start

```bash
# Run the interactive TUI
uv run vibe-herdr

# Or install globally with uv
uv tool install --editable .
vibe-herdr
```

Check detected Herdr targets and AI providers:

```bash
uv run vibe-herdr check
```

## TUI Keybindings

| Key | Action |
| --- | --- |
| `/` or `g` | Focus the English prompt bar |
| `n` | Load a random vibe prompt into the prompt bar |
| `Enter` | Generate theme & apply immediately to Herdr |
| `1` / `2` / `3` | Jump to **Recent (10)** / **Saved** / **Presets (36)** |
| `↑` / `↓`, `j` / `k`, wheel | Scroll list (applies theme + layout live) |
| `[` / `]` | Cycle previous / next through **Recent 10** live |
| `w` / `W` | Next / previous **background art** (colors unchanged) |
| `v` | New **variant** of the current background art |
| `o` | Cycle the **focused-pane style** (line, glow, pulse, sweep, shimmer) |
| `m` / `M` | **Hive scene**: off, above the terminals, or in the sidebar / regular or large |
| `b` or `s` | Bookmark / unbookmark selected theme into **Saved** |
| `t` | Toggle **Refine Mode** (iterate on current theme) |
| `e` / `i` | **Export** (Desktop JSON / TUI TOML / JSON + clipboard) / **Import** |
| `r` / `d` | Rename / Delete theme |
| `p` | Choose AI provider & model override |
| `u` | Restore original pre-vibe Herdr theme & layout |
| `Esc` | Return focus from prompt bar to theme list |
| `q` | Quit |

## CLI Subcommands

```bash
vibe-herdr                                          # Launch TUI
vibe-herdr generate "espresso bar in Milan"         # Generate & apply headless
vibe-herdr list                                     # List recent 10, saved & all 36 presets
vibe-herdr apply "Desert Parchment"                 # Apply any saved/recent/preset theme
vibe-herdr bg                                       # List background art styles
vibe-herdr bg dunes                                 # Put `dunes` on the active theme (or: next, prev, reroll)
vibe-herdr bg knot --theme "Terracotta Kiln" --variant 3   # Art + variant on a named theme
vibe-herdr focus                                    # List focused-pane styles
vibe-herdr focus pulse                              # Set one on the active theme (or: next)
vibe-herdr scene hive                               # Honeycomb view of where agents are working (or: none, next)
vibe-herdr scene hive --place side --size large     # Put it in the sidebar instead of the Agents list, larger
vibe-herdr export "Tokyo Drift" -f herdr-app -c     # Export & copy to clipboard
vibe-herdr import ./my-theme.json --apply           # Import & apply
vibe-herdr restore                                  # Restore original Herdr theme & layout
vibe-herdr check                                    # Inspect Herdr targets & AI providers
```

## Environment Variables

- `VIBE_HERDR_PROVIDER` — force provider (`agy`, `anthropic`, `openai`, `gemini`, `openrouter`, `ollama`, `gemini-cli`)
- `VIBE_HERDR_MODEL` — override model name (blank uses active `agy` session default)
- `VIBE_HERDR_AGY_EFFORT` — `agy` reasoning effort (default `low`)
- `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` (`OPENAI_BASE_URL`), `GEMINI_API_KEY` / `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `OLLAMA_HOST`
- `VIBE_HERDR_BG_SIZE` — background render size as `WIDTHxHEIGHT` (default `3840x2400`)
- `VIBE_HERDR_BROWSER` — browser binary used for rendering (default: first Chromium-family browser found)
- `VIBE_HERDR_BG_RENDERER` — `auto` (default), `browser`, or `python` to force the low-res fallback
- `HERDR_APP_HOME` — override Herdr Desktop dir (default `~/.config/herdr-app`)
- `HERDR_CONFIG_PATH` — override Herdr TUI `config.toml` path (default `~/.config/herdr/config.toml`)
- `VIBE_HERDR_DATA_DIR` — override theme store & exports directory (default `~/.local/share/vibe-herdr-themes`)

## Third-party

Background art is rendered with [three.js](https://threejs.org) r170 (MIT), bundled in `src/vibe_herdr/art/vendor/` with its license.
