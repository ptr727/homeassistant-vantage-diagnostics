"""Base entities, attached to the stock integration's module and controller devices."""

from collections.abc import Callable, Sequence
from typing import override

from aiovantage.events import ObjectAdded
from aiovantage.objects import SystemObject

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .aiovantage_diag import ModuleInfo
from .config_entry import VantageDiagnosticsConfigEntry
from .const import LOGGER, VANTAGE_DOMAIN
from .module_status import ModuleStatusCoordinator

type EntityBuilder = Callable[[SystemObject, dr.DeviceEntry], Sequence[Entity]]


def stock_device(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry, vid: int
) -> dr.DeviceEntry | None:
    """Return the stock integration's device for an object, which it owns."""
    return dr.async_get(hass).async_get_device_by_identifier(
        (VANTAGE_DOMAIN, str(vid)), entry.runtime_data.vantage_entry_id
    )


def async_add_stock_device_entities(
    hass: HomeAssistant,
    entry: VantageDiagnosticsConfigEntry,
    async_add_entities: AddEntitiesCallback,
    build_module: EntityBuilder,
    build_controller: EntityBuilder,
) -> None:
    """Add the entities of each module and of the connected controller, once the object and its stock device are both known."""
    client = entry.runtime_data.client
    added: set[int] = set()

    @callback
    def add_entities(_event: object = None) -> None:
        objects: list[tuple[SystemObject, EntityBuilder]] = [
            (module, build_module) for module in client.modules
        ]
        objects += [
            (master, build_controller)
            for master in client.masters
            if master.number == client.master_number
        ]
        entities: list[Entity] = []
        for obj, build in objects:
            if obj.vid in added:
                continue
            # The device belongs to the stock entry, so look it up rather than create it
            if (device := stock_device(hass, entry, obj.vid)) is None:
                LOGGER.debug("No stock device for object %d, skipping it", obj.vid)
                continue
            added.add(obj.vid)
            entities.extend(build(obj, device))
        if entities:
            async_add_entities(entities)

    @callback
    def on_device_created(_event: object) -> None:
        async_relink_entities(hass, entry)
        add_entities()

    @callback
    def device_created(data: dr.EventDeviceRegistryUpdatedData) -> bool:
        return data["action"] == "create"

    add_entities()

    # Each integration reads the project by itself, so either can learn of an object first
    for controller in (client.modules, client.masters):
        entry.async_on_unload(controller.subscribe(ObjectAdded, add_entities))
    entry.async_on_unload(
        hass.bus.async_listen(
            dr.EVENT_DEVICE_REGISTRY_UPDATED,
            on_device_created,
            event_filter=device_created,
        )
    )


@callback
def async_relink_entities(
    hass: HomeAssistant, entry: VantageDiagnosticsConfigEntry
) -> None:
    """Link the entities that lost their stock device to the one that took its place."""
    # The stock integration removes a device missing from its project, and creates it again once it is back
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        vid = int(entity.unique_id.split(":")[1])
        if entity.device_id is None and (device := stock_device(hass, entry, vid)):
            registry.async_update_entity(entity.entity_id, device_id=device.id)  # pyright: ignore[reportUnknownMemberType] - Home Assistant's async_update_entity has partly unknown Undefined defaults


class VantageDiagnosticsEntity(Entity):
    """An entity of this integration, attached to a device the stock integration owns."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_should_poll = False

    def _attach(
        self,
        entry: VantageDiagnosticsConfigEntry,
        vid: int,
        key: str,
        device: dr.DeviceEntry,
    ) -> None:
        """Name the entity for the object with this VID, and link it to the object's stock device."""
        self._entry = entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.runtime_data.vantage_entry_id}:{vid}:{key}"

        # Home Assistant links the entity to this device, which another integration owns
        self.device_entry = device

    @override
    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                self._entry.runtime_data.signal_connection_changed,
                self.async_write_ha_state,
            )
        )


class VantageModuleEntity(
    CoordinatorEntity[ModuleStatusCoordinator], VantageDiagnosticsEntity
):
    """An entity reporting what the controller reads of a module on its enclosure bus.

    Every module entity shares one bus poll, so more of them listening adds no polling.
    """

    def __init__(
        self,
        entry: VantageDiagnosticsConfigEntry,
        obj: SystemObject,
        key: str,
        device: dr.DeviceEntry,
    ) -> None:
        """Initialize a module entity."""
        super().__init__(entry.runtime_data.module_status)
        self._attach(entry, obj.vid, key, device)
        self.obj = obj

    @property
    @override
    def available(self) -> bool:  # pyright: ignore[reportIncompatibleVariableOverride] - Home Assistant's Entity.available is a cached_property
        # The last bus read must have succeeded, the event stream must be up, and the project must still have the module
        runtime_data = self._entry.runtime_data
        return (
            self.coordinator.last_update_success
            and runtime_data.connected
            and runtime_data.client.modules.get(self.obj.vid) is not None
        )

    @property
    def _last_info(self) -> ModuleInfo | None:
        """The module's last bus status, kept while it is off the bus, when the controller no longer lists it."""
        return self.coordinator.last_info.get(self.obj.vid)
