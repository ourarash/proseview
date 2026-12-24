"""Shared fixtures for the unit tests."""

from __future__ import annotations

import os

import pytest

from proseview import ai_mode


@pytest.fixture(autouse=True)
def _ai_switch_is_not_this_computers(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory):
    """The writer's own AI switch never changes what a test sees.

    Without a state folder of the test's own, the switch is read from a
    fresh temporary file (AI on), not from this computer's app settings.
    """
    real = ai_mode.settings_path
    fake = tmp_path_factory.mktemp("ai-switch") / "app-settings.json"
    monkeypatch.setattr(ai_mode, "settings_path", lambda: real() if os.environ.get("XDG_STATE_HOME") else fake)
