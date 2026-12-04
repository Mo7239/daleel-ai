"""The Redis feature check that stops the agent from starting on a Redis without JSON + Search."""
from __future__ import annotations

from typing import Any

import pytest

from daleel.agent.checkpoint import missing_redis_modules


class _FakeRedis:
    def __init__(self, modules: list[dict[Any, Any]]) -> None:
        self._modules = modules

    async def module_list(self) -> list[dict[Any, Any]]:
        return self._modules


@pytest.mark.parametrize("modules", [
    [{b"name": b"ReJSON", b"ver": 80200}, {b"name": b"search", b"ver": 80205}],     # raw replies (bytes)
    [{"name": "search"}, {"name": "ReJSON"}, {"name": "bf"}],                          # decoded replies
])
async def test_redis_8_has_everything(modules: list[dict[Any, Any]]) -> None:
    assert await missing_redis_modules(_FakeRedis(modules)) == []


async def test_redis_7_without_modules_names_what_is_missing() -> None:
    assert await missing_redis_modules(_FakeRedis([])) == ["JSON", "Search"]


async def test_json_alone_is_not_enough() -> None:
    assert await missing_redis_modules(_FakeRedis([{b"name": b"ReJSON"}])) == ["Search"]
