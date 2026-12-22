"""Shared test setup."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _python_background_renderer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests off the headless browser unless a test opts in explicitly."""
    monkeypatch.setenv("VIBE_HERDR_BG_RENDERER", "python")
    monkeypatch.delenv("VIBE_HERDR_BG_SIZE", raising=False)
