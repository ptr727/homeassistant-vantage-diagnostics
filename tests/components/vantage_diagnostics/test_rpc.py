"""Tests for running requests on the shared connection."""

import asyncio
from unittest.mock import MagicMock

from aiovantage.errors import (
    ClientConnectionError,
    ClientError,
    LoginFailedError,
    LoginRequiredError,
)
import pytest

from custom_components.vantage_diagnostics.const import UNLOADED
from custom_components.vantage_diagnostics.rpc import SharedRpc
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .conftest import FakeClient, runtime_of
from .ha_common import MockConfigEntry


async def test_cancelled_caller_leaves_the_request_running() -> None:
    """Test that cancelling the wait for a request does not cancel the request."""
    rpc = SharedRpc(MagicMock())
    release = asyncio.Event()
    finished = asyncio.Event()

    async def request() -> str:
        await release.wait()
        finished.set()
        return "reply"

    caller = asyncio.ensure_future(rpc.run(request))
    await asyncio.sleep(0)
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller

    assert not finished.is_set()
    release.set()
    await rpc.async_shutdown()
    assert finished.is_set()


async def test_shutdown_waits_for_requests_and_refuses_new_ones() -> None:
    """Test that a shutdown stops new requests and awaits those sent."""
    rpc = SharedRpc(MagicMock())
    started = asyncio.Event()
    release = asyncio.Event()

    async def request() -> str:
        started.set()
        await release.wait()
        return "reply"

    caller = asyncio.ensure_future(rpc.run(request))
    await started.wait()
    shutdown = asyncio.ensure_future(rpc.async_shutdown())
    await asyncio.sleep(0)

    assert not shutdown.done()
    assert not rpc.usable
    with pytest.raises(ClientConnectionError, match=UNLOADED):
        await rpc.run(request)

    release.set()
    await shutdown
    assert await caller == "reply"


async def test_request_not_sent_once_closed_before_it_starts() -> None:
    """Test that a request is not sent once the runner closed after run() was called."""
    rpc = SharedRpc(MagicMock())
    sent = False

    async def request() -> None:
        nonlocal sent
        sent = True

    # The caller's first step schedules the request's task, which runs after this test resumes
    caller = asyncio.ensure_future(rpc.run(request))
    await asyncio.sleep(0)
    rpc.close()

    with pytest.raises(ClientConnectionError, match=UNLOADED):
        await caller
    assert not sent


async def test_shutdown_cancels_a_stuck_request(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that a request still running at the timeout is cancelled, which its caller sees as unloaded."""
    monkeypatch.setattr(
        "custom_components.vantage_diagnostics.rpc.SHUTDOWN_TIMEOUT", 0.01
    )
    caplog.set_level("DEBUG")
    rpc = SharedRpc(MagicMock())
    started = asyncio.Event()
    stuck = asyncio.Event()

    async def request() -> None:
        started.set()
        await stuck.wait()

    caller = asyncio.ensure_future(rpc.run(request))
    await started.wait()
    await rpc.async_shutdown()

    assert "Cancelling 1 request(s) still running" in caplog.text
    with pytest.raises(ClientConnectionError, match=UNLOADED):
        await caller


async def test_request_error_reaches_the_caller_only_once() -> None:
    """Test that a failing request raises to its caller."""
    rpc = SharedRpc(MagicMock())

    async def request() -> None:
        raise ValueError("Bad reply")

    with pytest.raises(ValueError, match="Bad reply"):
        await rpc.run(request)


@pytest.mark.parametrize(
    ("error", "closes"),
    [
        (LoginFailedError("Bad login"), 1),
        (LoginRequiredError("No login"), 1),
        (ClientConnectionError("Refused"), 0),
    ],
)
async def test_refused_login_closes_the_connection(
    init_integration: MockConfigEntry,
    client: FakeClient,
    error: ClientError,
    closes: int,
) -> None:
    """Test that a refused login closes the config connection, so the next request logs in again."""

    async def request() -> None:
        raise error

    with pytest.raises(type(error)):
        await runtime_of(init_integration).rpc.run(request)

    assert client.config_client.close.call_count == closes
    client.close.assert_not_called()


async def test_unload_awaits_a_request_in_flight(
    hass: HomeAssistant, init_integration: MockConfigEntry, client: FakeClient
) -> None:
    """Test that an entry unload waits for a request already sent, and only then closes the connection."""
    rpc = runtime_of(init_integration).rpc
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def request() -> None:
        started.set()
        await release.wait()
        finished.set()

    caller = hass.async_create_task(rpc.run(request))
    await started.wait()
    unload = hass.async_create_task(
        hass.config_entries.async_unload(init_integration.entry_id)
    )
    await asyncio.sleep(0.05)

    assert not unload.done()
    assert not finished.is_set()
    client.close.assert_not_called()

    release.set()
    assert await unload
    await caller
    assert finished.is_set()
    client.close.assert_called_once_with()
    assert init_integration.state is ConfigEntryState.NOT_LOADED
