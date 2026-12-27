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


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Run one share of the tests when PROSEVIEW_TEST_SHARD is "k/n".

    CI spreads the slow suites over several machines this way. Tests are
    dealt out in turn after markers have deselected theirs, so the shares
    are even and together run every test exactly once.
    """
    shard = os.environ.get("PROSEVIEW_TEST_SHARD", "").strip()
    if not shard:
        return
    try:
        index, total = (int(part) for part in shard.split("/"))
    except ValueError:
        raise pytest.UsageError(f"PROSEVIEW_TEST_SHARD must look like 2/4, not {shard!r}") from None
    if not 1 <= index <= total:
        raise pytest.UsageError(f"PROSEVIEW_TEST_SHARD {shard!r} is out of range")
    keep = [item for position, item in enumerate(items) if position % total == index - 1]
    skipped = [item for position, item in enumerate(items) if position % total != index - 1]
    if skipped:
        config.hook.pytest_deselected(items=skipped)
    items[:] = keep
