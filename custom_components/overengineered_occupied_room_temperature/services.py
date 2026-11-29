"""Actions on room weight sensors: hold a room as person-occupied, or end the hold."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, service
import voluptuous as vol

from .const import DOMAIN

SERVICE_HOLD_ROOM: Final = "hold_room"
SERVICE_CANCEL_HOLD: Final = "cancel_hold"
ATTR_DURATION: Final = "duration"
MIN_HOLD: Final = timedelta(minutes=1)
MAX_HOLD: Final = timedelta(hours=24)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions; they reach only room weight sensors (no device class)."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_HOLD_ROOM,
        entity_domain=SENSOR_DOMAIN,
        entity_device_classes=[None],
        schema={
            vol.Required(ATTR_DURATION): vol.All(
                cv.time_period, vol.Range(min=MIN_HOLD, max=MAX_HOLD)
            )
        },
        func="async_hold_room",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_CANCEL_HOLD,
        entity_domain=SENSOR_DOMAIN,
        entity_device_classes=[None],
        schema=None,
        func="async_cancel_hold",
    )
