"""`floormesh serve`: the settings it hands to uvicorn."""

from typing import Any

import pytest
import uvicorn

from floormesh import cli, logs


@pytest.mark.parametrize(("value", "deflate"), [(None, True), ("false", False), ("true", True)])
def test_live_messages_are_compressed_unless_turned_off(
    monkeypatch: pytest.MonkeyPatch, value: str | None, deflate: bool
) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: seen.update(kwargs))
    monkeypatch.setattr(logs, "configure", lambda *args, **kwargs: None)
    if value is None:
        monkeypatch.delenv("FLOORMESH_WS_COMPRESSION", raising=False)
    else:
        monkeypatch.setenv("FLOORMESH_WS_COMPRESSION", value)

    assert cli._serve("127.0.0.1", 8000, migrate=False) == 0
    assert seen["ws_per_message_deflate"] is deflate
