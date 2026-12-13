import asyncio
from hashlib import sha256
from socket import gethostname
from unittest.mock import patch

import httpx
import pytest

from services.target.app import main


async def get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def test_health() -> None:
    response = asyncio.run(get("/health"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_work(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "ITERATIONS", 3)
    with patch.object(main, "sha256", wraps=sha256) as hash_call:
        response = asyncio.run(get("/work?iterations=1"))
    assert response.status_code == 200
    assert response.headers["X-Instance-Id"] == gethostname()
    assert response.json() == {"instance": gethostname(), "iterations": 3}
    digest = bytes(32)
    assert hash_call.call_count == 3
    for call in hash_call.call_args_list:
        assert call.args == (digest,)
        digest = sha256(digest).digest()


def test_iterations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORK_ITERATIONS", raising=False)
    assert main.read_iterations() == 58000
    monkeypatch.setenv("WORK_ITERATIONS", "17")
    assert main.read_iterations() == 17


@pytest.mark.parametrize("value", ["0", "-1", "abc", ""])
def test_invalid_iterations(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("WORK_ITERATIONS", value)
    with pytest.raises(ValueError, match="WORK_ITERATIONS"):
        main.read_iterations()
