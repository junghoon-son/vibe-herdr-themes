"""CLI entry point for vibe-herdr-themes (TUI + headless helper commands)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from vibe_herdr import __version__
from vibe_herdr.backgrounds import renderer_status
from vibe_herdr.generator import (
    GenerationError,
    detect_providers,
    generate_theme,
    resolve_provider,
)
from vibe_herdr.herdr import (
    apply_theme_sync,
    capture_original_snapshot,
    check_herdr_config,
    format_theme_herdr_app_json,
    format_theme_json,
    format_theme_toml,
    get_herdr_app_home,
    get_herdr_config_path,
    has_herdr_app,
    restore_snapshot_live,
)
from vibe_herdr.models import (
    BG_ART,
    BG_PATTERNS,
    BG_SEED_MAX,
    FOCUS_STYLES,
    SCENE_PLACES,
    SCENE_SIZES,
    SCENES,
)
from vibe_herdr.store import ThemeStore, copy_to_clipboard


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vibe-herdr",
        description="TUI-based English-prompt vibe themer for Herdr.",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Override Herdr config.toml path (default: $HERDR_CONFIG_PATH or ~/.config/herdr/config.toml)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override persistence directory for recent/saved themes",
    )

    sub = parser.add_subparsers(dest="command")

    # generate
    p_gen = sub.add_parser(
        "generate", aliases=["gen"], help="Generate and immediately apply a theme from an English prompt"
    )
    p_gen.add_argument("prompt", nargs="+", help="English vibe prompt")
    p_gen.add_argument("--provider", default=None, help="AI provider override")
    p_gen.add_argument("--model", default=None, help="Model override")
    p_gen.add_argument(
        "--save", action="store_true", help="Also bookmark the generated theme to Saved"
    )

    # list
    sub.add_parser("list", aliases=["ls"], help="List recent 10 and saved bookmarked themes")

    # apply
    p_apply = sub.add_parser("apply", help="Apply a saved or recent theme by name or ID")
    p_apply.add_argument("theme", help="Theme name or ID")

    # export
    p_exp = sub.add_parser("export", help="Export a theme as Herdr TOML snippet or JSON")
    p_exp.add_argument("theme", help="Theme name or ID")
    p_exp.add_argument(
        "--format",
        "-f",
        choices=("herdr-app", "toml", "json"),
        default="herdr-app",
        help="Export format (default: herdr-app)",
    )
    p_exp.add_argument("--out", "-o", type=Path, default=None, help="Output file path")
    p_exp.add_argument(
        "--copy", "-c", action="store_true", help="Also copy exported content to clipboard"
    )
    p_exp.add_argument(
        "--stdout", action="store_true", help="Print exported content to stdout instead of writing a file"
    )

    # import
    p_imp = sub.add_parser("import", help="Import a .toml or .json theme file into Saved")
    p_imp.add_argument("file", type=Path, help="Path to theme file")
    p_imp.add_argument(
        "--apply", action="store_true", help="Immediately apply the imported theme to Herdr"
    )

    # bg
    p_bg = sub.add_parser(
        "bg", help="List background art, or change it on a theme without touching its colors"
    )
    p_bg.add_argument(
        "art",
        nargs="?",
        default=None,
        help="Art name, or one of: next, prev, reroll (new variant). Omit to list.",
    )
    p_bg.add_argument(
        "--theme", default=None, help="Theme name or ID (default: the active theme)"
    )
    p_bg.add_argument("--variant", type=int, default=None, help="Pick a variant number (1-based)")

    # focus
    p_focus = sub.add_parser(
        "focus", help="List focused-pane styles, or set one on a theme (plain border, glow, animated)"
    )
    p_focus.add_argument("style", nargs="?", default=None, help="Style name, or `next`. Omit to list.")
    p_focus.add_argument(
        "--theme", default=None, help="Theme name or ID (default: the active theme)"
    )

    # scene
    p_scene = sub.add_parser(
        "scene", help="List scenes, or set the one every theme shows (a small agent-activity card)"
    )
    p_scene.add_argument("name", nargs="?", default=None, help="Scene name, or `next`. Omit to list.")
    p_scene.add_argument(
        "--theme", default=None, help="Theme to apply with it (default: the active theme)"
    )
    p_scene.add_argument(
        "--place", choices=list(SCENE_PLACES), default=None,
        help="top: a card above the terminals; side: the Agents list's slot in the sidebar",
    )
    p_scene.add_argument("--size", choices=list(SCENE_SIZES), default=None, help="How much room it gets")

    # restore
    sub.add_parser("restore", help="Restore original pre-vibe Herdr theme snapshot")

    # check
    sub.add_parser("check", help="Inspect detected AI providers and Herdr config status")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    store = ThemeStore(
        data_dir=args.data_dir,
        seed_presets=(args.command != "check"),
    )
    config_path: Path | None = args.config

    if args.command is None:
        from vibe_herdr.app import VibeHerdrApp

        app = VibeHerdrApp(store=store, config_path=config_path)
        app.run()
        return 0

    if args.command in ("generate", "gen"):
        prompt_text = " ".join(args.prompt).strip()
        store.ensure_original_snapshot(capture_original_snapshot(config_path))
        try:
            theme = asyncio.run(
                generate_theme(
                    prompt_text,
                    provider=args.provider or store.preferred_provider,
                    model=args.model or store.preferred_model,
                )
            )
        except GenerationError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        store.add_recent(theme)
        if args.save:
            store.bookmark(theme)
        res = apply_theme_sync(theme, config_path=config_path)
        print(f"Generated: {theme.name} ({theme.id}) [{theme.mode}, base={theme.base_theme}]")
        if theme.description:
            print(f"Mood:      {theme.description}")
        print(f"Herdr:     {res.message}")
        return 0

    if args.command in ("list", "ls"):
        print(f"Recent ({len(store.recent)}/10):")
        if not store.recent:
            print("  (none)")
        for idx, t in enumerate(store.recent, start=1):
            star = " ★" if store.is_saved(t.id) else ""
            active = " ●" if t.id == store.active_theme_id else ""
            print(f"  {idx:>2}. {t.name}{star}{active}  [{t.id}]  {t.prompt}")
        print(f"\nSaved ({len(store.saved)}):")
        if not store.saved:
            print("  (none)")
        for t in store.saved:
            active = " ●" if t.id == store.active_theme_id else ""
            print(f"  ★ {t.name}{active}  [{t.id}]")
        print(f"\nPresets ({len(store.presets)}):")
        for idx, t in enumerate(store.presets, start=1):
            star = " ★" if store.is_saved(t.id) else ""
            active = " ●" if t.id == store.active_theme_id else ""
            print(f"  {idx:>2}. {t.name}{star}{active}  [{t.mode}]  ({t.layout.summary()})")
        return 0

    if args.command == "apply":
        theme = store.find(args.theme)
        if theme is None:
            print(f"Theme not found: {args.theme}", file=sys.stderr)
            return 1
        store.ensure_original_snapshot(capture_original_snapshot(config_path))
        res = apply_theme_sync(theme, config_path=config_path)
        store.set_active(theme.id)
        print(f"Applied '{theme.name}': {res.message}")
        return 0

    if args.command == "export":
        theme = store.find(args.theme)
        if theme is None:
            print(f"Theme not found: {args.theme}", file=sys.stderr)
            return 1

        if args.stdout:
            if args.format == "toml":
                content = format_theme_toml(theme)
            elif args.format == "herdr-app":
                content = format_theme_herdr_app_json(theme)
            else:
                content = format_theme_json(theme)
            print(content, end="")
        else:
            dest, content = store.export_theme(
                theme, fmt=args.format, out_path=args.out
            )
            print(f"Exported {args.format.upper()} -> {dest}")
        if args.copy:
            ok, msg = copy_to_clipboard(content)
            print(msg, file=sys.stderr if not ok else sys.stdout)
        return 0

    if args.command == "import":
        if not args.file.is_file():
            print(f"File not found: {args.file}", file=sys.stderr)
            return 1
        theme = store.import_theme(args.file)
        print(f"Imported '{theme.name}' ({theme.id}) into Saved themes.")
        if args.apply:
            store.ensure_original_snapshot(capture_original_snapshot(config_path))
            res = apply_theme_sync(theme, config_path=config_path)
            store.set_active(theme.id)
            print(f"Herdr: {res.message}")
        return 0

    if args.command == "bg":
        target = args.theme or store.active_theme_id
        theme = store.find(target) if target else None
        if args.art is None and args.variant is None:
            current = theme.layout.bg_pattern if theme else None
            for name in BG_PATTERNS:
                mark = "●" if name == current else " "
                print(f"  {mark} {name:<10} {BG_ART[name]}")
            if theme is not None:
                print(f"\n{theme.name}: {theme.layout.bg_pattern}, variant {theme.layout.bg_seed + 1}")
            return 0
        if theme is None:
            print("No active theme — pass --theme NAME or apply one first.", file=sys.stderr)
            return 1
        layout = theme.layout
        idx = BG_PATTERNS.index(layout.bg_pattern)
        if args.art in ("next", "prev"):
            layout.bg_pattern = BG_PATTERNS[(idx + (1 if args.art == "next" else -1)) % len(BG_PATTERNS)]
        elif args.art == "reroll":
            layout.bg_seed = (layout.bg_seed + 1) % (BG_SEED_MAX + 1)
        elif args.art in BG_PATTERNS:
            layout.bg_pattern = args.art
        elif args.art is not None:
            print(f"Unknown art '{args.art}'. Choose from: {', '.join(BG_PATTERNS)}", file=sys.stderr)
            return 1
        if args.variant is not None:
            layout.bg_seed = max(0, min(BG_SEED_MAX, args.variant - 1))
        store.ensure_original_snapshot(capture_original_snapshot(config_path))
        res = apply_theme_sync(theme, config_path=config_path)
        store.set_active(theme.id)
        print(f"'{theme.name}' background: {layout.bg_pattern}, variant {layout.bg_seed + 1} — {res.message}")
        return 0

    if args.command == "focus":
        target = args.theme or store.active_theme_id
        theme = store.find(target) if target else None
        styles = list(FOCUS_STYLES)
        if args.style is None:
            current = theme.layout.focus_style if theme else None
            for name in styles:
                print(f"  {'●' if name == current else ' '} {name:<8} {FOCUS_STYLES[name]}")
            return 0
        if theme is None:
            print("No active theme — pass --theme NAME or apply one first.", file=sys.stderr)
            return 1
        if args.style == "next":
            theme.layout.focus_style = styles[(styles.index(theme.layout.focus_style) + 1) % len(styles)]
        elif args.style in FOCUS_STYLES:
            theme.layout.focus_style = args.style
        else:
            print(f"Unknown style '{args.style}'. Choose from: {', '.join(styles)}", file=sys.stderr)
            return 1
        store.ensure_original_snapshot(capture_original_snapshot(config_path))
        res = apply_theme_sync(theme, config_path=config_path)
        store.set_active(theme.id)
        print(f"'{theme.name}' focus: {theme.layout.focus_style} — {res.message}")
        return 0

    if args.command == "scene":
        target = args.theme or store.active_theme_id
        theme = store.find(target) if target else None
        names = list(SCENES)
        # One scene for every theme: it stays as it is when the theme changes.
        now = store.scene
        if args.name is None and args.place is None and args.size is None:
            for name in names:
                print(f"  {'●' if name == now['scene'] else ' '} {name:<8} {SCENES[name]}")
            if now["scene"] != "none":
                print(f"\n{now['scene_place']} ({SCENE_PLACES[now['scene_place']]}), {now['scene_size']} — on every theme")
            return 0
        if args.name == "next":
            scene = names[(names.index(now["scene"]) + 1) % len(names)]
        elif args.name in SCENES or args.name is None:
            scene = args.name
        else:
            print(f"Unknown scene '{args.name}'. Choose from: {', '.join(names)}", file=sys.stderr)
            return 1
        now = store.set_scene(scene, args.place, args.size)
        where = f" ({now['scene_place']}, {now['scene_size']})" if now["scene"] != "none" else ""
        if theme is None:
            print(f"Scene: {now['scene']}{where} — saved; it shows with the next theme you apply.")
            return 0
        store.wear_scene(theme)
        store.ensure_original_snapshot(capture_original_snapshot(config_path))
        res = apply_theme_sync(theme, config_path=config_path)
        store.set_active(theme.id)
        print(f"Scene: {now['scene']}{where}, on every theme — {res.message}")
        return 0

    if args.command == "restore":
        if store.original_snapshot is None:
            print("No original Herdr theme snapshot recorded yet.", file=sys.stderr)
            return 1
        res = asyncio.run(
            restore_snapshot_live(store.original_snapshot, config_path=config_path)
        )
        store.set_active(None)
        print(f"Restored original Herdr theme: {res.message}")
        return 0

    if args.command == "check":
        app_home = get_herdr_app_home()
        print(
            f"Herdr Desktop: {app_home} ({'detected' if has_herdr_app() else 'not detected'})"
        )
        cfg = get_herdr_config_path(config_path)
        print(f"Herdr TUI cfg: {cfg} ({'exists' if cfg.exists() else 'will be created'})")
        if cfg.exists():
            ok, msg = check_herdr_config(config_path)
            print(f"Config check: {'OK' if ok else 'ISSUES'} — {msg}")
        print(f"Data store:   {store.store_path}")
        print(f"Backgrounds:  {renderer_status()}")
        print("\nAI Providers:")
        for s in detect_providers():
            mark = "●" if s.available else "○"
            print(f"  {mark} {s.name:<11} {s.reason} (default: {s.default_model})")
        try:
            prov, model = resolve_provider(
                store.preferred_provider, store.preferred_model
            )
            print(f"\nActive engine: {prov} ({model})")
        except GenerationError as exc:
            print(f"\nActive engine: NONE — {exc}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
