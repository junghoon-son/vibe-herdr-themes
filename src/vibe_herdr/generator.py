"""Multi-provider AI theme generator turning English prompts into Herdr palettes."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from typing import Any

import httpx

from vibe_herdr.models import (
    BG_ART,
    BG_PATTERNS,
    FOCUS_STYLES,
    DEFAULT_PALETTE,
    HERDR_BASE_THEMES,
    THEME_TOKEN_SPECS,
    THEME_TOKENS,
    HerdrTheme,
    LayoutStyle,
    normalize_color,
    relative_luminance,
)

PROVIDER_NAMES: tuple[str, ...] = (
    "agy",
    "anthropic",
    "openai",
    "gemini",
    "openrouter",
    "ollama",
    "gemini-cli",
)

DEFAULT_MODELS: dict[str, str] = {
    "agy": "default",
    "anthropic": "claude-sonnet-4-6",
    "openai": "gpt-4.1-mini",
    "gemini": "gemini-2.5-flash",
    "openrouter": "openai/gpt-4.1-mini",
    "ollama": "llama3.2",
    "gemini-cli": "gemini-cli",
}

THEME_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "description", "mode", "base_theme", "tokens", "layout"],
    "properties": {
        "name": {"type": "string"},
        "description": {"type": "string"},
        "mode": {"type": "string", "enum": ["dark", "light"]},
        "base_theme": {"type": "string", "enum": list(HERDR_BASE_THEMES)},
        "tokens": {
            "type": "object",
            "additionalProperties": False,
            "required": list(THEME_TOKENS),
            "properties": {
                key: {"type": "string"} for key in THEME_TOKENS
            },
        },
        "layout": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "window_bg_type",
                "bg_gradient_from",
                "bg_gradient_to",
                "bg_gradient_angle",
                "bg_pattern",
                "sidebar_position",
                "sidebar_width",
                "pane_gap",
                "pane_radius",
                "pane_border_width",
                "pane_focus_width",
                "focus_style",
                "pane_shadow",
                "pane_veil",
                "terminal_opacity",
                "header_position",
                "header_reveal",
            ],
            "properties": {
                "window_bg_type": {"type": "string", "enum": ["solid", "gradient", "glass"]},
                "bg_gradient_from": {"type": "string"},
                "bg_gradient_to": {"type": "string"},
                "bg_gradient_angle": {"type": "integer"},
                "bg_pattern": {"type": "string", "enum": list(BG_PATTERNS)},
                "sidebar_position": {"type": "string", "enum": ["left", "right"]},
                "sidebar_width": {"type": "integer"},
                "pane_gap": {"type": "integer"},
                "pane_radius": {"type": "integer"},
                "pane_border_width": {"type": "integer"},
                "pane_focus_width": {"type": "integer"},
                "focus_style": {"type": "string", "enum": list(FOCUS_STYLES)},
                "pane_shadow": {"type": "string", "enum": ["none", "sm", "md", "lg"]},
                "pane_veil": {"type": "number"},
                "terminal_opacity": {"type": "number"},
                "header_position": {"type": "string", "enum": ["top", "bottom"]},
                "header_reveal": {"type": "string", "enum": ["always", "hover"]},
            },
        },
    },
}


class GenerationError(RuntimeError):
    """Raised when AI theme generation fails."""


@dataclass
class ProviderStatus:
    name: str
    available: bool
    default_model: str
    reason: str


def detect_providers() -> list[ProviderStatus]:
    """Inspect environment variables and local tools to list provider readiness."""
    statuses: list[ProviderStatus] = []

    agy_bin = shutil.which("agy")
    statuses.append(
        ProviderStatus(
            name="agy",
            available=bool(agy_bin),
            default_model=os.environ.get("AGY_MODEL") or DEFAULT_MODELS["agy"],
            reason=(
                f"uses active agy session ({agy_bin})"
                if agy_bin
                else "agy CLI not in PATH"
            ),
        )
    )

    ant_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    statuses.append(
        ProviderStatus(
            name="anthropic",
            available=ant_key,
            default_model=os.environ.get("ANTHROPIC_MODEL")
            or DEFAULT_MODELS["anthropic"],
            reason="ANTHROPIC_API_KEY set" if ant_key else "ANTHROPIC_API_KEY not set",
        )
    )

    oai_key = bool(os.environ.get("OPENAI_API_KEY"))
    oai_base = os.environ.get("OPENAI_BASE_URL")
    statuses.append(
        ProviderStatus(
            name="openai",
            available=oai_key,
            default_model=os.environ.get("OPENAI_MODEL") or DEFAULT_MODELS["openai"],
            reason=(
                f"OPENAI_API_KEY set ({oai_base})"
                if oai_key and oai_base
                else ("OPENAI_API_KEY set" if oai_key else "OPENAI_API_KEY not set")
            ),
        )
    )

    gem_key = bool(
        os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    )
    statuses.append(
        ProviderStatus(
            name="gemini",
            available=gem_key,
            default_model=os.environ.get("GEMINI_MODEL") or DEFAULT_MODELS["gemini"],
            reason=(
                "GEMINI_API_KEY / GOOGLE_API_KEY set"
                if gem_key
                else "GEMINI_API_KEY / GOOGLE_API_KEY not set"
            ),
        )
    )

    or_key = bool(os.environ.get("OPENROUTER_API_KEY"))
    statuses.append(
        ProviderStatus(
            name="openrouter",
            available=or_key,
            default_model=os.environ.get("OPENROUTER_MODEL")
            or DEFAULT_MODELS["openrouter"],
            reason=(
                "OPENROUTER_API_KEY set" if or_key else "OPENROUTER_API_KEY not set"
            ),
        )
    )

    ollama_host = os.environ.get("OLLAMA_HOST")
    ollama_bin = shutil.which("ollama")
    ollama_ready = bool(ollama_host or ollama_bin)
    statuses.append(
        ProviderStatus(
            name="ollama",
            available=ollama_ready,
            default_model=os.environ.get("OLLAMA_MODEL") or DEFAULT_MODELS["ollama"],
            reason=(
                f"OLLAMA_HOST={ollama_host}"
                if ollama_host
                else (
                    "ollama binary found (http://localhost:11434)"
                    if ollama_bin
                    else "OLLAMA_HOST / ollama not detected"
                )
            ),
        )
    )

    gem_cli = shutil.which("gemini")
    statuses.append(
        ProviderStatus(
            name="gemini-cli",
            available=bool(gem_cli),
            default_model=DEFAULT_MODELS["gemini-cli"],
            reason=f"CLI found at {gem_cli}" if gem_cli else "gemini CLI not in PATH",
        )
    )

    return statuses


def resolve_provider(
    preferred_provider: str | None = None,
    preferred_model: str | None = None,
) -> tuple[str, str]:
    """Resolve the active (provider, model) pair from args, env vars, or auto-detect."""
    statuses = {s.name: s for s in detect_providers()}

    chosen = (
        preferred_provider
        or os.environ.get("VIBE_HERDR_PROVIDER")
        or ""
    ).strip().lower()

    if chosen:
        if chosen not in statuses:
            raise GenerationError(
                f"Unknown provider '{chosen}'. Choose from: {', '.join(PROVIDER_NAMES)}"
            )
        model = (
            preferred_model
            or os.environ.get("VIBE_HERDR_MODEL")
            or statuses[chosen].default_model
        )
        return (chosen, model)

    # Priority order: active agy session first, then API keys, then local CLIs/Ollama
    auto_order = ["agy", "anthropic", "openai", "gemini", "openrouter"]
    if os.environ.get("OLLAMA_HOST"):
        auto_order.append("ollama")
    auto_order.extend(["gemini-cli", "ollama"])

    seen: set[str] = set()
    for name in auto_order:
        if name in seen:
            continue
        seen.add(name)
        if statuses[name].available:
            model = (
                preferred_model
                or os.environ.get("VIBE_HERDR_MODEL")
                or statuses[name].default_model
            )
            return (name, model)

    raise GenerationError(
        "No AI provider detected. Sign into `agy`, or set ANTHROPIC_API_KEY, "
        "OPENAI_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY, or OLLAMA_HOST."
    )


def build_system_prompt() -> str:
    token_lines = "\n".join(
        f'  - "{k}" ({cat}): {desc}' for k, cat, desc in THEME_TOKEN_SPECS
    )
    base_list = ", ".join(HERDR_BASE_THEMES)
    bg_choices = " | ".join(f'"{name}"' for name in BG_PATTERNS)
    focus_choices = " | ".join(f'"{name}"' for name in FOCUS_STYLES)
    focus_lines = "; ".join(f'"{name}" = {desc}' for name, desc in FOCUS_STYLES.items())
    bg_lines = "\n".join(
        f'   - "{name}": {desc}' for name, desc in BG_ART.items() if name != "none"
    )
    return f"""You are an expert color designer and terminal UI theme architect for Herdr (a terminal workspace manager for AI coding agents).

Your job is to translate an English vibe/mood/aesthetic description into a cohesive, atmospheric, highly legible 19-token Herdr color theme.

Return ONLY a valid JSON object (no markdown fences, no commentary) with this exact schema:
{{
  "name": "Evocative 2-4 word theme name",
  "description": "One concise sentence describing the mood and palette",
  "mode": "dark" or "light",
  "base_theme": one of [{base_list}],
  "tokens": {{
    "panel_bg": "#rrggbb",
    "sidebar_bg": "#rrggbb",
    "surface_dim": "#rrggbb",
    "surface0": "#rrggbb",
    "surface1": "#rrggbb",
    "active_row_bg": "#rrggbb",
    "selection_bg": "#rrggbb",
    "overlay0": "#rrggbb",
    "overlay1": "#rrggbb",
    "text": "#rrggbb",
    "subtext0": "#rrggbb",
    "accent": "#rrggbb",
    "blue": "#rrggbb",
    "teal": "#rrggbb",
    "green": "#rrggbb",
    "yellow": "#rrggbb",
    "peach": "#rrggbb",
    "red": "#rrggbb",
    "mauve": "#rrggbb"
  }},
  "layout": {{
    "window_bg_type": "solid" | "gradient" | "glass",
    "bg_gradient_from": "#rrggbb",
    "bg_gradient_to": "#rrggbb",
    "bg_gradient_angle": 145,
    "bg_pattern": {bg_choices},
    "sidebar_position": "left" | "right",
    "sidebar_width": 268,
    "pane_gap": 8,
    "pane_radius": 10,
    "pane_border_width": 1,
    "pane_focus_width": 2,
    "focus_style": {focus_choices},
    "pane_shadow": "none" | "sm" | "md" | "lg",
    "pane_veil": 0.18,
    "terminal_opacity": 0.92,
    "header_position": "top" | "bottom",
    "header_reveal": "always" | "hover"
  }}
}}

Token roles:
{token_lines}

Design rules:
1. Every color MUST be a 6-digit hex string `#rrggbb`.
2. Legibility is paramount: `text` vs `panel_bg`, `sidebar_bg`, and `active_row_bg` MUST have high WCAG contrast (>= 7:1 preferred, never below 4.5:1). `subtext0` must also remain clearly readable (>= 4.5:1).
3. Build a smooth tonal elevation ladder:
   - For dark themes: `surface_dim` (darkest) <= `sidebar_bg` <= `panel_bg` < `active_row_bg` < `surface0` < `surface1` < `selection_bg`.
   - For light themes: `surface_dim` (lightest or softest chrome) -> `sidebar_bg` / `panel_bg` -> subtly tinted `active_row_bg`, `surface0`, `surface1`, `selection_bg`.
4. `overlay0` and `overlay1` should clearly separate panels/borders without overpowering `text`.
5. `accent` should capture the hero color of the vibe and stand out cleanly against `panel_bg` and `active_row_bg`.
6. Semantic colors (`green`, `yellow`, `red`, `blue`, `teal`, `peach`, `mauve`) must remain semantically recognizable while harmonized in temperature and saturation with the overall vibe.
7. Design `layout` to match the vibe's physical feel (panels, backgrounds, spacing):
   - Use `"gradient"` for rich atmospheric / neon / sunset / candy vibes (`bg_gradient_from` and `bg_gradient_to` should harmonize with `sidebar_bg`/`accent`), `"glass"` for misty/translucent/rainy/cyber vibes, and `"solid"` for crisp retro CRT / brutalist / minimal vibes.
   - Match `pane_radius` (0 for retro/brutalist, 4-8 for sleek tech, 10-14 for soft/playful/cozy), `pane_gap` (0-14), `pane_shadow`, `terminal_opacity` (0.85-0.95 lets gradients/glass glow subtly behind terminals; 1.0 for crisp opaque paper/CRT), and `header_position` / `sidebar_position` (default `"left"` unless the prompt implies right/HUD).
8. Pick the `bg_pattern` artwork that best matches the vibe's subject. It is rendered as a 3D scene in the theme's own colours behind the panels:
{bg_lines}
   Prefer a 3D scene over `"mesh"` unless the vibe is plain or abstract; use `"scanlines"` / `"pixels"` only for retro hardware, CRT or 8-bit vibes; use `"none"` for strict minimal or brutalist vibes.
9. `focus_style` is how the focused pane is marked: {focus_lines}. Use `"line"` for minimal, editorial, paper or brutalist vibes, `"glow"` for cozy or moody ones, and an animated style (`"pulse"`, `"sweep"`, `"shimmer"`) only when the vibe is neon, sci-fi, arcade or otherwise energetic.
10. Make the palette & layout genuinely distinctive and faithful to the prompt."""


def build_user_prompt(
    prompt: str, refine_theme: HerdrTheme | None = None
) -> str:
    if refine_theme is None:
        return f"Create a Herdr terminal theme for this vibe:\n\n{prompt.strip()}"

    current_json = json.dumps(
        {
            "name": refine_theme.name,
            "description": refine_theme.description,
            "mode": refine_theme.mode,
            "base_theme": refine_theme.base_theme,
            "tokens": refine_theme.tokens,
            "layout": refine_theme.layout.to_dict(),
        },
        indent=2,
    )
    return (
        "Refine the existing Herdr theme below according to the user's feedback. "
        "Keep the elements that already work well and evolve the palette & name to match the tweak.\n\n"
        f"Current theme:\n{current_json}\n\n"
        f"Refinement request: {prompt.strip()}"
    )


def _unwrap_envelope(data: dict[str, Any]) -> dict[str, Any]:
    """Unwrap CLI JSON envelopes (e.g. `structured_output`, `result`, `response`)."""
    if "tokens" in data or any(k in data for k in ("panel_bg", "sidebar_bg", "accent")):
        return data
    for key in ("structured_output", "result", "response", "output", "text"):
        val = data.get(key)
        if isinstance(val, dict):
            return _unwrap_envelope(val)
        if isinstance(val, str) and val.strip():
            return _unwrap_envelope(extract_json_object(val))
    return data


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object from raw LLM output."""
    text = raw_text.strip()
    if not text:
        raise GenerationError("Model returned an empty response")

    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence_match:
        text = fence_match.group(1)

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return _unwrap_envelope(parsed)
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return _unwrap_envelope(parsed)
        except json.JSONDecodeError as exc:
            raise GenerationError(
                f"Could not parse JSON from model output: {exc}"
            ) from exc

    raise GenerationError("Model response did not contain a valid JSON object")


def parse_generated_theme(
    raw_text: str,
    *,
    prompt: str,
    provider: str,
    model: str,
) -> HerdrTheme:
    """Validate and construct a HerdrTheme from raw model text output."""
    data = extract_json_object(raw_text)
    raw_tokens = data.get("tokens")
    if not isinstance(raw_tokens, dict):
        raw_tokens = {k: v for k, v in data.items() if k in THEME_TOKENS}
    if not raw_tokens:
        raise GenerationError("Model JSON did not include a 'tokens' color map")

    cleaned_tokens: dict[str, str] = {}
    valid_count = 0
    for key in THEME_TOKENS:
        val = raw_tokens.get(key)
        norm = (
            normalize_color(str(val), allow_reset=(key == "panel_bg"))
            if val is not None
            else None
        )
        if norm:
            cleaned_tokens[key] = norm
            valid_count += 1
        else:
            cleaned_tokens[key] = DEFAULT_PALETTE[key]

    if valid_count < 8:
        raise GenerationError(
            f"Model only produced {valid_count}/19 valid hex tokens"
        )

    name = str(data.get("name") or "").strip()
    if not name:
        words = [w.capitalize() for w in re.findall(r"[A-Za-z0-9]+", prompt)[:3]]
        name = " ".join(words) or "Vibe Theme"

    description = str(data.get("description") or "").strip()
    base_theme = str(data.get("base_theme") or "catppuccin").strip().lower()
    if base_theme not in HERDR_BASE_THEMES:
        base_theme = "catppuccin"

    mode = str(data.get("mode") or "").strip().lower()
    if mode not in ("dark", "light"):
        bg = cleaned_tokens["sidebar_bg"]
        mode = "light" if relative_luminance(bg) > 0.4 else "dark"

    raw_layout = data.get("layout")
    layout = LayoutStyle.from_dict(raw_layout if isinstance(raw_layout, dict) else None)
    if not layout.bg_gradient_from:
        layout.bg_gradient_from = cleaned_tokens["sidebar_bg"]
    if not layout.bg_gradient_to:
        layout.bg_gradient_to = cleaned_tokens["surface_dim"]

    return HerdrTheme(
        name=name,
        prompt=prompt.strip(),
        description=description,
        base_theme=base_theme,
        mode=mode,
        tokens=cleaned_tokens,
        provider=provider,
        model=model,
        layout=layout,
    )


async def _call_agy(
    system: str, user: str, model: str, timeout: float = 60.0
) -> str:
    """Convert prompt using the user's active Antigravity (`agy`) CLI session."""
    agy_bin = shutil.which("agy")
    if not agy_bin:
        raise GenerationError("`agy` CLI not found in PATH")

    combined = (
        f"{system}\n\n"
        "IMPORTANT: Do NOT call any tools, run commands, or read any files. "
        "Respond immediately with ONLY the JSON object matching the schema.\n\n"
        f"{user}"
    )

    effort = os.environ.get("VIBE_HERDR_AGY_EFFORT", "low").strip().lower()
    cmd = [
        agy_bin,
        "--print",
        "--output-format",
        "text",
        "--disable-slash-commands",
        "--json-schema",
        json.dumps(THEME_JSON_SCHEMA),
        "--print-timeout",
        f"{int(timeout)}s",
    ]
    if effort:
        cmd.extend(["--effort", effort])
    if model and model.lower() not in ("default", "agy", "auto"):
        cmd.extend(["--model", model])
    cmd.append(f"--prompt={combined}")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=tempfile.gettempdir(),
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=timeout + 5.0
        )
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise GenerationError(f"`agy` timed out after {int(timeout)}s") from exc

    out_text = stdout.decode("utf-8", errors="replace").strip()
    err_text = stderr.decode("utf-8", errors="replace").strip()
    if proc.returncode != 0:
        detail = err_text.splitlines()[-1] if err_text else f"exit {proc.returncode}"
        raise GenerationError(
            f"`agy` session failed ({detail}). Make sure you are signed in (`agy login`)."
        )
    if not out_text:
        raise GenerationError(
            f"`agy` returned empty output{f': {err_text[:200]}' if err_text else ''}"
        )
    return out_text


async def _call_anthropic(
    system: str, user: str, model: str, client: httpx.AsyncClient
) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise GenerationError("ANTHROPIC_API_KEY is not set")
    base_url = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    resp = await client.post(
        f"{base_url}/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 1200,
            "temperature": 0.7,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
    )
    if resp.status_code >= 400:
        raise GenerationError(
            f"Anthropic API error ({resp.status_code}): {resp.text[:240]}"
        )
    payload = resp.json()
    blocks = payload.get("content") or []
    parts = [
        b.get("text", "")
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    return "\n".join(parts)


async def _call_openai_compat(
    system: str,
    user: str,
    model: str,
    client: httpx.AsyncClient,
    *,
    api_key: str,
    base_url: str,
    extra_headers: dict[str, str] | None = None,
    provider_label: str = "OpenAI",
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        **(extra_headers or {}),
    }
    resp = await client.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers=headers,
        json={
            "model": model,
            "temperature": 0.7,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        },
    )
    if resp.status_code >= 400:
        raise GenerationError(
            f"{provider_label} API error ({resp.status_code}): {resp.text[:240]}"
        )
    payload = resp.json()
    choices = payload.get("choices") or []
    if not choices:
        raise GenerationError(f"{provider_label} returned no choices")
    msg = choices[0].get("message") or {}
    return str(msg.get("content") or "")


async def _call_gemini(
    system: str, user: str, model: str, client: httpx.AsyncClient
) -> str:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise GenerationError("GEMINI_API_KEY / GOOGLE_API_KEY is not set")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    resp = await client.post(
        url,
        headers={"Content-Type": "application/json"},
        json={
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0.7,
                "responseMimeType": "application/json",
            },
        },
    )
    if resp.status_code >= 400:
        raise GenerationError(
            f"Gemini API error ({resp.status_code}): {resp.text[:240]}"
        )
    payload = resp.json()
    candidates = payload.get("candidates") or []
    if not candidates:
        raise GenerationError("Gemini returned no candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))


async def _call_ollama(
    system: str, user: str, model: str, client: httpx.AsyncClient
) -> str:
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    if not host.startswith(("http://", "https://")):
        host = f"http://{host}"
    try:
        resp = await client.post(
            f"{host}/api/chat",
            json={
                "model": model,
                "stream": False,
                "format": "json",
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
    except httpx.ConnectError as exc:
        raise GenerationError(
            f"Could not connect to Ollama at {host}. Start Ollama (`ollama serve`) or choose another provider."
        ) from exc
    if resp.status_code >= 400:
        raise GenerationError(
            f"Ollama API error ({resp.status_code}): {resp.text[:240]}"
        )
    payload = resp.json()
    return str((payload.get("message") or {}).get("content") or "")


async def _call_gemini_cli(system: str, user: str) -> str:
    gem_bin = shutil.which("gemini")
    if not gem_bin:
        raise GenerationError("`gemini` CLI not found in PATH")
    combined = f"{system}\n\n{user}"
    proc = await asyncio.create_subprocess_exec(
        gem_bin,
        "-p",
        combined,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60.0)
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise GenerationError("`gemini` CLI timed out after 60s") from exc

    if proc.returncode != 0:
        err = stderr.decode("utf-8", errors="replace").strip()
        raise GenerationError(
            f"`gemini` CLI failed (exit {proc.returncode}): {err[:240]}"
        )
    return stdout.decode("utf-8", errors="replace")


async def generate_theme(
    prompt: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    refine_theme: HerdrTheme | None = None,
    timeout: float = 60.0,
    http_client: httpx.AsyncClient | None = None,
) -> HerdrTheme:
    """Generate a HerdrTheme from an English prompt using the resolved AI provider."""
    clean_prompt = prompt.strip()
    if not clean_prompt:
        raise GenerationError("Please enter a theme vibe prompt first")

    active_provider, active_model = resolve_provider(provider, model)
    system = build_system_prompt()
    user = build_user_prompt(clean_prompt, refine_theme=refine_theme)

    if active_provider == "agy":
        raw_text = await _call_agy(system, user, active_model, timeout=timeout)
    elif active_provider == "gemini-cli":
        raw_text = await _call_gemini_cli(system, user)
    else:
        owns_client = http_client is None
        client = http_client or httpx.AsyncClient(timeout=timeout)
        try:
            if active_provider == "anthropic":
                raw_text = await _call_anthropic(system, user, active_model, client)
            elif active_provider == "openai":
                api_key = os.environ.get("OPENAI_API_KEY")
                if not api_key:
                    raise GenerationError("OPENAI_API_KEY is not set")
                base_url = os.environ.get(
                    "OPENAI_BASE_URL", "https://api.openai.com/v1"
                )
                raw_text = await _call_openai_compat(
                    system,
                    user,
                    active_model,
                    client,
                    api_key=api_key,
                    base_url=base_url,
                    provider_label="OpenAI",
                )
            elif active_provider == "openrouter":
                api_key = os.environ.get("OPENROUTER_API_KEY")
                if not api_key:
                    raise GenerationError("OPENROUTER_API_KEY is not set")
                raw_text = await _call_openai_compat(
                    system,
                    user,
                    active_model,
                    client,
                    api_key=api_key,
                    base_url="https://openrouter.ai/api/v1",
                    extra_headers={
                        "HTTP-Referer": "https://herdr.dev",
                        "X-Title": "vibe-herdr-themes",
                    },
                    provider_label="OpenRouter",
                )
            elif active_provider == "gemini":
                raw_text = await _call_gemini(system, user, active_model, client)
            elif active_provider == "ollama":
                raw_text = await _call_ollama(system, user, active_model, client)
            else:
                raise GenerationError(f"Unsupported provider: {active_provider}")
        except httpx.TimeoutException as exc:
            raise GenerationError(
                f"Request to {active_provider} timed out after {timeout:.0f}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise GenerationError(
                f"Network error calling {active_provider}: {exc}"
            ) from exc
        finally:
            if owns_client:
                await client.aclose()

    return parse_generated_theme(
        raw_text,
        prompt=clean_prompt,
        provider=active_provider,
        model=active_model,
    )
