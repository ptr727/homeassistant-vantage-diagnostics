"""Run requests on the shared config connection, which a cancelled caller leaves running."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from aiovantage.errors import (
    ClientConnectionError,
    LoginFailedError,
    LoginRequiredError,
)

from .const import LOGGER, UNLOADED

# How long an unload waits for requests already sent
SHUTDOWN_TIMEOUT = 10.0


class SharedRpc:
    """Run each request in a task of its own, so cancelling the caller can't cancel it.

    Every reader in this integration shares one config connection.
    A cancelled request leaves its reply unread, and the next request would read it.
    So a request already sent runs on, and only the wait for it is cancelled.
    The shutdown alone cancels one, just before the connection closes.
    """

    def __init__(self, close_connection: Callable[[], None]) -> None:
        """Initialize the runner."""
        self._close_connection = close_connection
        self._tasks: set[asyncio.Future[Any]] = set()
        self._closed = False

    @property
    def usable(self) -> bool:
        """Return whether a new request may still be sent."""
        return not self._closed

    async def run[T](self, request: Callable[[], Awaitable[T]]) -> T:
        """Send a request, unless this runner is shut down."""
        task: asyncio.Future[T] = asyncio.ensure_future(self._send(request))
        self._tasks.add(task)
        task.add_done_callback(self._done)

        # Shielded, so cancelling this wait leaves the request running
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # The shutdown gave up on the request, while this caller is not being cancelled itself
            if (
                task.cancelled()
                and (current := asyncio.current_task()) is not None
                and not current.cancelling()
            ):
                raise ClientConnectionError(UNLOADED) from None
            raise

    async def _send[T](self, request: Callable[[], Awaitable[T]]) -> T:
        # Checked in the task rather than in run(), since the task's first step comes later and the shutdown may have started by then
        if not self.usable:
            raise ClientConnectionError(UNLOADED)
        try:
            return await request()
        except LoginFailedError, LoginRequiredError:
            # The aiovantage library leaves the connection open, and only logs in on a new one.
            # The next request would go out without a login, and fail with another error.
            self._close_connection()
            raise

    def _done(self, task: asyncio.Future[Any]) -> None:
        self._tasks.discard(task)

        # Nobody may still wait for the result, so don't leave its error unretrieved
        if not task.cancelled():
            task.exception()

    def close(self) -> None:
        """Refuse new requests."""
        self._closed = True

    async def async_shutdown(self) -> None:
        """Refuse new requests, then wait for those already sent.

        A request still running at the timeout is cancelled, since the connection closes next.
        """
        self.close()
        if not self._tasks:
            return

        _, pending = await asyncio.wait(set(self._tasks), timeout=SHUTDOWN_TIMEOUT)
        if pending:
            LOGGER.debug("Cancelling %d request(s) still running", len(pending))
            for task in pending:
                task.cancel()
            await asyncio.wait(pending)
