"""Small helpers shared across the integration."""

import asyncio
from enum import IntEnum
from typing import TYPE_CHECKING, Protocol

from homeassistant.util.json import JsonValueType

from .const import DOMAIN

# These import aiovantage, and this module has to load without it
if TYPE_CHECKING:
    from aiovantage.objects import SystemObject

    from .aiovantage_diag import ModuleInfo

STORAGE_VERSION = 1


class SocketConnection(Protocol):
    """An aiovantage connection, which keeps its socket's stream writer private."""

    _writer: asyncio.StreamWriter | None


def storage_key(entry_id: str) -> str:
    """Return the key of the store keeping an entry's fault reports."""
    return f"{DOMAIN}.fault_reports.{entry_id}"


def error_text(err: Exception) -> str:
    """Return an error as text, since a read timeout or dropped connection has no message."""
    return str(err) or type(err).__name__


def peer_address(connection: SocketConnection) -> str | None:
    """Return the address a connection's socket is connected to, or None while it has none.

    It is the address actually in use, so it needs no DNS lookup of the configured host.
    """
    # The aiovantage connection keeps its socket private, and exposes only the host as configured
    writer = connection._writer  # noqa: SLF001  # pyright: ignore[reportPrivateUsage] - aiovantage exposes the socket only as BaseConnection._writer
    if writer is None:
        return None

    peer = writer.get_extra_info("peername")
    return str(peer[0]) if peer else None


def parent_vid(obj: object) -> int | None:
    """Return the VID of an object's parent, eg. a module's enclosure or a load's module."""
    return getattr(getattr(obj, "parent", None), "vid", None)


def module_fields(
    module: SystemObject, online: bool | None, info: ModuleInfo | None
) -> dict[str, JsonValueType]:
    """Describe a module and its bus status, with None for what isn't known."""
    return {
        "module_id": module.vid,
        # None when the module's enclosure couldn't be read
        "online": online,
        "address": info.address if info else None,
        "model": info.model if info else None,
        "revision": info.revision if info else None,
        "version": info.version if info else None,
        "errors": info.errors if info else None,
    }


def position(obj: object) -> int | None:
    """Return an object's position under its parent, eg. a load's channel."""
    return getattr(getattr(obj, "parent", None), "position", None)


def enum_name(enum_cls: type[IntEnum], value: int | None) -> str:
    """Return the snake case name of an enum value, eg. "out_of_range".

    A value the enum doesn't know reads "unknown_<value>", and a missing one "unknown".
    """
    if value is None:
        return "unknown"

    try:
        return enum_cls(value).name.lower()
    except ValueError:
        return f"unknown_{value}"
