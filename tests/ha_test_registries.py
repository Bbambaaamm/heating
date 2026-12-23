"""Registry setup for the isolated Home Assistant test instances."""
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry, entity_registry


async def load_test_registries(hass: HomeAssistant) -> None:
    hass.config_entries = ConfigEntries(hass, {})
    # Core 2026.12.2 awaits this even when the entity registry is empty.
    # Run the actual initializer on the temporary test directory.
    if hasattr(hass.config_entries, "async_wait_initialized"):
        await hass.config_entries.async_initialize()
    device_registry.async_setup(hass)
    await device_registry.async_load(hass, load_empty=True)
    await entity_registry.async_load(hass, load_empty=True)
