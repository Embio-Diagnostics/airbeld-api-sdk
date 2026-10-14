"""Tests pinned to known defects. The manifest is tests/defects.yaml; the checker is
scripts/check_defects.py. Flip a defect's state there in the same diff that fixes it."""

import asyncio
import importlib.metadata
from itertools import pairwise
from unittest.mock import MagicMock, patch

import httpx
import pytest

from airbeld.client import AirbeldClient
from airbeld.version import __version__, get_user_agent


def _response(status_code: int, json_data, headers=None):
    response = MagicMock(spec=httpx.Response)
    response.status_code = status_code
    response.is_success = status_code < 400
    response.headers = headers or {}
    response.json.return_value = json_data
    response.text = ""
    return response


def test_s2_user_agent_version_is_the_package_version():
    """S2: the User-Agent reported 0.1.1 while the package was 0.4.0."""
    installed = importlib.metadata.version("airbeld-api-sdk")

    assert __version__ == installed
    assert get_user_agent() == f"airbeld-api-sdk/{installed}"


@pytest.mark.asyncio
async def test_s2_client_sends_the_package_version_in_user_agent():
    """S2: the header on the wire, not just the helper, carries the package version."""
    installed = importlib.metadata.version("airbeld-api-sdk")

    async with AirbeldClient(token="test-token") as client:
        assert client._client.headers["User-Agent"] == f"airbeld-api-sdk/{installed}"


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="S1: _request calls time.sleep(Retry-After) on the event loop (fixed by task 16)",
)
@pytest.mark.asyncio
async def test_s1_rate_limit_wait_does_not_block_the_event_loop():
    """S1: while the SDK waits out a 429, other coroutines must keep running.

    A heartbeat task ticks every 20 ms; if the SDK blocks the loop for the Retry-After
    seconds, the largest gap between ticks is about that long.
    """
    loop = asyncio.get_running_loop()
    ticks: list[float] = [loop.time()]

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(0.02)
            ticks.append(loop.time())

    responses = [_response(429, {"error": "slow down"}, {"Retry-After": "1"}), _response(200, [])]
    beat = asyncio.create_task(heartbeat())
    try:
        with patch.object(httpx.AsyncClient, "request", side_effect=responses):
            async with AirbeldClient(token="test-token") as client:
                assert await client.async_get_devices() == []
    finally:
        beat.cancel()
    longest_gap = max(b - a for a, b in pairwise(ticks))

    assert longest_gap < 0.5, f"event loop was blocked for {longest_gap:.2f}s during a 429 wait"
