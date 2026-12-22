"""Tests for multi-provider AI theme generator and JSON parsing."""

from __future__ import annotations

import asyncio
import json
import shutil

import httpx
import pytest

from vibe_herdr.generator import (
    GenerationError,
    extract_json_object,
    generate_theme,
    parse_generated_theme,
    resolve_provider,
)
from vibe_herdr.models import DEFAULT_PALETTE, HerdrTheme

SAMPLE_MODEL_JSON = json.dumps(
    {
        "name": "Cyber Kyoto",
        "description": "Wet midnight neon with warm lantern amber",
        "mode": "dark",
        "base_theme": "tokyo-night",
        "tokens": {
            "panel_bg": "#12151e",
            "sidebar_bg": "#0d1017",
            "surface_dim": "#080a0f",
            "surface0": "#1b2030",
            "surface1": "#262d42",
            "active_row_bg": "#182032",
            "selection_bg": "#2e3b59",
            "overlay0": "#465170",
            "overlay1": "#6b7899",
            "text": "#e6ecf8",
            "subtext0": "#9aa6c4",
            "accent": "#ff9e64",
            "blue": "#7aa2f7",
            "teal": "#73daca",
            "green": "#9ece6a",
            "yellow": "#e0af68",
            "peach": "#ff9e64",
            "red": "#f7768e",
            "mauve": "#bb9af7",
        },
    }
)


def test_extract_json_handles_fences_and_prose() -> None:
    fenced = f"Here is your theme:\n```json\n{SAMPLE_MODEL_JSON}\n```\nEnjoy!"
    parsed = extract_json_object(fenced)
    assert parsed["name"] == "Cyber Kyoto"

    with pytest.raises(GenerationError):
        extract_json_object("no json here")


def test_parse_generated_theme_validates_and_fills() -> None:
    theme = parse_generated_theme(
        SAMPLE_MODEL_JSON,
        prompt="rainy Kyoto neon",
        provider="anthropic",
        model="claude-sonnet-4-6",
    )
    assert theme.name == "Cyber Kyoto"
    assert theme.base_theme == "tokyo-night"
    assert theme.tokens["accent"] == "#ff9e64"
    assert theme.provider == "anthropic"


def test_resolve_provider_env_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "VIBE_HERDR_PROVIDER",
        "VIBE_HERDR_MODEL",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENROUTER_API_KEY",
        "OLLAMA_HOST",
    ):
        monkeypatch.delenv(var, raising=False)

    # When agy is in PATH, it is selected first by default
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/agy" if name == "agy" else None)
    prov, model = resolve_provider()
    assert prov == "agy"
    assert model == "default"

    # When agy is absent, fall back to API keys in priority order
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    prov, model = resolve_provider()
    assert prov == "openai"
    assert model

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    prov, _ = resolve_provider()
    assert prov == "anthropic"

    monkeypatch.setenv("VIBE_HERDR_PROVIDER", "gemini")
    monkeypatch.setenv("VIBE_HERDR_MODEL", "gemini-2.5-pro")
    prov, model = resolve_provider()
    assert prov == "gemini"
    assert model == "gemini-2.5-pro"


@pytest.mark.asyncio
async def test_generate_theme_agy_session_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_args: list[str] = []

    class FakeProc:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return (SAMPLE_MODEL_JSON.encode("utf-8"), b"")

        def kill(self) -> None:
            pass

    async def fake_exec(*args: str, **_kwargs):
        captured_args.extend(args)
        return FakeProc()

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/local/bin/agy" if name == "agy" else None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    theme = await generate_theme("rainy kyoto neon", provider="agy", model="default")
    assert theme.provider == "agy"
    assert theme.name == "Cyber Kyoto"
    assert theme.tokens["accent"] == "#ff9e64"
    assert captured_args[0] == "/usr/local/bin/agy"
    assert "--print" in captured_args
    assert "--disable-slash-commands" in captured_args
    assert "--json-schema" in captured_args
    assert "--model" not in captured_args
    assert any(a.startswith("--prompt=") for a in captured_args)

    # Explicit model override passes --model
    captured_args.clear()
    await generate_theme("rainy kyoto neon", provider="agy", model="flash")
    assert "--model" in captured_args
    assert "flash" in captured_args


@pytest.mark.asyncio
async def test_generate_theme_anthropic_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    captured_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_body
        captured_body = json.loads(request.content)
        return httpx.Response(
            200,
            json={"content": [{"type": "text", "text": SAMPLE_MODEL_JSON}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    base = HerdrTheme(name="Old Theme", tokens=dict(DEFAULT_PALETTE))
    theme = await generate_theme(
        "make it more amber and rainy",
        provider="anthropic",
        model="claude-sonnet-4-6",
        refine_theme=base,
        http_client=client,
    )
    await client.aclose()

    assert theme.name == "Cyber Kyoto"
    assert theme.tokens["accent"] == "#ff9e64"
    assert "Old Theme" in captured_body["messages"][0]["content"]


@pytest.mark.asyncio
async def test_generate_theme_openai_and_gemini_mocks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-oai-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test")

    def oai_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": SAMPLE_MODEL_JSON}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(oai_handler))
    t_oai = await generate_theme("neon kyoto", provider="openai", http_client=client)
    await client.aclose()
    assert t_oai.provider == "openai"
    assert t_oai.name == "Cyber Kyoto"

    def gem_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": SAMPLE_MODEL_JSON}]}}
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(gem_handler))
    t_gem = await generate_theme("neon kyoto", provider="gemini", http_client=client)
    await client.aclose()
    assert t_gem.provider == "gemini"
    assert t_gem.name == "Cyber Kyoto"
